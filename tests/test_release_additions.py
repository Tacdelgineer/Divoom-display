#!/usr/bin/env python3
"""
Tests for pre-release additions:
1. Claude live OAuth usage fetch, rate-limit backoff, token refresh & Windows profile isolation.
2. Unified AI Capacity deduplication across machines, non-summing semantics, and native 160x128 pagination.
3. DGX Compute Queue optional mode, real-progress parsing (never fabricated), and native 160x128 rendering.
"""
from __future__ import annotations

import datetime
import json
import os
from unittest.mock import patch

import pytest

import ai_capacity
import claude_usage
import dgx_queue
from config import DashboardConfig
from models import DgxQueueStatus, PageData, UnifiedAccountQuota
from renderer import render_dashboard_page


# ==============================================================================
# 1. CLAUDE OAUTH USAGE, ISOLATION & DISCOVERY
# ==============================================================================
def test_claude_oauth_live_usage_and_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("AI_DESK_OFFLINE_TESTS", raising=False)
    prof_dir = tmp_path / ".claude-work"
    prof_dir.mkdir()
    future_ms = int((datetime.datetime.now(datetime.timezone.utc).timestamp() + 3600) * 1000)
    (prof_dir / ".credentials.json").write_text(json.dumps({
        "claudeAiOauth": {
            "accessToken": "sk-ant-oat01-fake-token",
            "refreshToken": "sk-ant-ort01-fake-refresh",
            "expiresAt": future_ms,
            "subscriptionType": "pro",
        }
    }), encoding="utf-8")
    (prof_dir / ".claude.json").write_text(json.dumps({
        "oauthAccount": {"emailAddress": "workuser@example.com", "organizationType": "claude_pro"}
    }), encoding="utf-8")

    fake_resp = {
        "five_hour": {"utilization": 18.0, "resets_at": "2026-12-08T08:30:00+00:00"},
        "seven_day": {"utilization": 26.0, "resets_at": "2026-12-14T04:00:00+00:00"},
    }
    claude_usage._USAGE_CACHE.clear()
    claude_usage._RATE_LIMIT_UNTIL.clear()

    with patch.object(claude_usage, "_call_claude_usage_endpoint", return_value=(fake_resp, 200, None)) as mock_api:
        prof = claude_usage.read_claude_account_profile(
            config_dir=str(prof_dir), user_label="Work", profile_id="work", is_active=False
        )
        assert prof.usage_available is True
        assert prof.authority == "AUTHORITATIVE"
        assert prof.five_hour_remaining_pct == 82.0
        assert prof.weekly_remaining_pct == 74.0
        assert prof.account_identity_masked == "wo***@example.com"
        assert mock_api.call_count == 1

        # Second call within 5 min must hit cache, not API
        res2 = claude_usage.fetch_claude_oauth_usage(str(prof_dir))
        assert res2["ok"] is True
        assert mock_api.call_count == 1


def test_claude_expired_empty_tokens_honest_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("AI_DESK_OFFLINE_TESTS", raising=False)
    prof_dir = tmp_path / ".claude-expired"
    prof_dir.mkdir()
    (prof_dir / ".credentials.json").write_text(json.dumps({
        "claudeAiOauth": {"accessToken": "", "refreshToken": "", "expiresAt": 0, "subscriptionType": "pro"}
    }), encoding="utf-8")
    res = claude_usage.fetch_claude_oauth_usage(str(prof_dir), force=True)
    assert res["ok"] is False
    assert res["auth_status"] == "AUTH EXPIRED"


def test_verify_profile_isolation_windows(tmp_path):
    primary = tmp_path / ".claude"
    primary.mkdir()
    secondary = tmp_path / ".claude-secondary"
    secondary.mkdir()
    (secondary / ".credentials.json").write_text("{}", encoding="utf-8")

    iso_ok = claude_usage.verify_profile_isolation(str(secondary), provider="claude", user_home=str(tmp_path))
    assert iso_ok["isolated"] is True
    assert iso_ok["credentials_present"] is True

    iso_bad = claude_usage.verify_profile_isolation(str(primary), provider="claude", user_home=str(tmp_path))
    assert iso_bad["isolated"] is False


# ==============================================================================
# 2. UNIFIED AI CAPACITY DEDUPLICATION & 160x128 PAGINATION
# ==============================================================================
def test_unified_ai_capacity_deduplication_prefers_live():
    local_expired = UnifiedAccountQuota(
        account_key="claude:abc123",
        provider="CLAUDE",
        nickname="CLAUDE 1",
        account_identity_masked="se***@gmail.com",
        plan="Claude Pro",
        is_active=True,
        five_hour_remaining_pct=None,
        weekly_remaining_pct=None,
        freshness="UNAVAILABLE",
        auth_status="AUTH EXPIRED",
        authority="UNAVAILABLE",
        source_host="local",
    )
    remote_live = UnifiedAccountQuota(
        account_key="claude:abc123",
        provider="CLAUDE",
        nickname="CLAUDE 1",
        account_identity_masked="se***@gmail.com",
        plan="Claude Pro",
        is_active=True,
        five_hour_remaining_pct=91.0,
        five_hour_reset="4:30",
        five_hour_reset_seconds=16200.0,
        weekly_remaining_pct=92.0,
        weekly_reset="6D00H",
        weekly_reset_seconds=518400.0,
        freshness="LIVE",
        auth_status="AUTHENTICATED",
        authority="AUTHORITATIVE",
        source_host="dgx",
    )
    deduped = ai_capacity._deduplicate_accounts([local_expired, remote_live])
    assert len(deduped) == 1
    assert deduped[0].five_hour_remaining_pct == 91.0
    assert deduped[0].source_host == "dgx"
    assert deduped[0].is_active is True


def test_unified_ai_capacity_native_160x128_and_pagination():
    accts = [
        UnifiedAccountQuota("codex:1", "CODEX", "CODEX", "u1***@x.com", "Plus", True, 97.0, "4:51", 17460.0, 63.0, "5D", 432000.0, "LIVE", "AUTHENTICATED", "AUTHORITATIVE"),
        UnifiedAccountQuota("claude:1", "CLAUDE", "CLAUDE 1", "u2***@x.com", "Pro", True, 0.0, "0:42", 2520.0, 42.0, "4D", 345600.0, "LIVE", "AUTHENTICATED", "AUTHORITATIVE"),
        UnifiedAccountQuota("claude:2", "CLAUDE", "CLAUDE 2", "u3***@x.com", "Pro", False, 82.0, "3:12", 11520.0, 74.0, "6D", 518400.0, "LIVE", "AUTHENTICATED", "AUTHORITATIVE"),
        UnifiedAccountQuota("gemini:1", "GEMINI", "GEMINI", "agy", "AI Pro", True, 51.0, "2:28", 8880.0, 34.0, "5D", 432000.0, "LIVE", "AUTHENTICATED", "AUTHORITATIVE"),
        UnifiedAccountQuota("codex:2", "CODEX", "CODEX 2", "u4***@x.com", "Plus", False, 100.0, "--:--", None, 95.0, "6D", 518400.0, "LIVE", "AUTHENTICATED", "AUTHORITATIVE"),
    ]
    avail, total, next_s, banner = ai_capacity.compute_capacity_summary(accts)
    assert avail == 4
    assert total == 5
    assert next_s == 2520.0
    assert "42M" in banner

    page = PageData(
        page_id="ai_capacity",
        title="AI CAPACITY",
        badge=f"{avail}/{total}",
        badge_color="green",
        footer_left=banner,
        unified_accounts=accts,
    )
    img_p0 = render_dashboard_page(page, sub_page=0)
    img_p1 = render_dashboard_page(page, sub_page=1)
    assert img_p0.size == (160, 128)
    assert img_p1.size == (160, 128)
    assert img_p0.tobytes() != img_p1.tobytes()


# ==============================================================================
# 3. DGX COMPUTE QUEUE OPTIONAL MODE, REAL PROGRESS & 160x128 RENDERING
# ==============================================================================
def test_dgx_queue_optional_when_unconfigured():
    cfg = DashboardConfig(dgx_host="")
    assert "dgx_queue" not in cfg.get_active_pages()
    assert "dgx_queue" not in cfg.get_desktop_pages()

    pd = dgx_queue.DgxQueueCollector(host="").collect()
    assert pd.is_offline is True
    assert pd.badge == "NOT CONFIGURED"
    img = render_dashboard_page(pd)
    assert img.size == (160, 128)


def test_dgx_queue_real_progress_never_fabricated():
    assert dgx_queue.parse_real_progress_pct("") is None
    assert dgx_queue.parse_real_progress_pct("Starting worker...\nLoaded scene.blend\n") is None
    assert dgx_queue.parse_real_progress_pct("Rendering... Sample 32/64") == 50.0
    assert dgx_queue.parse_real_progress_pct(" 64%|██████    | 64/100") == 64.0


def test_dgx_queue_parse_and_render_160x128():
    col = dgx_queue.DgxQueueCollector(host="dgx")
    raw = {
        "gpu_name": "NVIDIA GB10",
        "gpu_util": 81.0,
        "gpu_temp": 46,
        "mem_total_gib": 120.0,
        "mem_avail_gib": 70.8,
        "queue": {
            "telemetry": {"gpu_util_pct": 81.0, "comfyui": {}},
            "summary": {
                "gpu": {
                    "running": [{"id": 12, "label": "Blender Render"}],
                    "queued": [{"id": 13, "label": "Robot Sim"}, {"id": 14, "label": "LoRA Eval"}],
                },
                "cpu": {"running": [], "queued": []},
            },
        },
        "gate": {"reason": "production", "production": ["dgx-queue:12"]},
        "running_log_tail": "Fra:128 Mem:2100M | Sample 32/50\n",
    }
    st = col._parse_snapshot(raw)
    assert st.online is True
    assert st.gpu_util_pct == 81.0
    assert st.gpu_temp_c == 46
    assert st.mem_util_pct == 41.0
    assert st.running_job_label == "BLENDER RENDER"
    assert st.running_job_progress_pct == 64.0
    assert st.queued_count == 2
    assert st.next_queued_label == "ROBOT SIM"

    page = PageData(
        page_id="dgx_queue",
        title="DGX COMPUTE",
        badge="BUSY",
        badge_color="amber",
        dgx_queue_data=st,
    )
    img = render_dashboard_page(page)
    assert img.size == (160, 128)


def test_claude_refresh_does_not_overwrite_newer_cli_credentials(tmp_path):
    """If Claude Code CLI already refreshed .credentials.json, collector adopts it without HTTP or disk write."""
    cred_path = tmp_path / ".credentials.json"
    future_ms = int((datetime.datetime.now(datetime.timezone.utc).timestamp() + 7200) * 1000)
    cred_path.write_text(json.dumps({
        "claudeAiOauth": {
            "accessToken": "sk-ant-oat01-newer-from-cli",
            "refreshToken": "sk-ant-ort01-newer-refresh",
            "expiresAt": future_ms,
            "subscriptionType": "pro",
        }
    }), encoding="utf-8")

    stale_in_mem = {"accessToken": "old-tok", "refreshToken": "old-ref", "expiresAt": 1000}
    with patch("urllib.request.urlopen", side_effect=AssertionError("Must not call HTTP when disk already has fresh token!")):
        tok = claude_usage._refresh_claude_oauth_token(str(cred_path), {"claudeAiOauth": stale_in_mem}, stale_in_mem)
    assert tok == "sk-ant-oat01-newer-from-cli"
    on_disk = json.loads(cred_path.read_text(encoding="utf-8"))["claudeAiOauth"]
    assert on_disk["accessToken"] == "sk-ant-oat01-newer-from-cli"


def test_local_countdown_ticks_without_repolling(tmp_path, monkeypatch):
    """Cached Claude usage recomputes remaining reset seconds locally without re-hitting API."""
    monkeypatch.delenv("AI_DESK_OFFLINE_TESTS", raising=False)
    prof_dir = tmp_path / ".claude-tick"
    prof_dir.mkdir()
    future_ms = int((datetime.datetime.now(datetime.timezone.utc).timestamp() + 3600) * 1000)
    (prof_dir / ".credentials.json").write_text(json.dumps({
        "claudeAiOauth": {
            "accessToken": "sk-ant-oat01-tick",
            "refreshToken": "",
            "expiresAt": future_ms,
            "subscriptionType": "pro",
        }
    }), encoding="utf-8")

    reset_dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=45)
    fake_resp = {
        "five_hour": {"utilization": 20.0, "resets_at": reset_dt.isoformat()},
        "seven_day": {"utilization": 10.0, "resets_at": (reset_dt + datetime.timedelta(days=3)).isoformat()},
    }
    claude_usage._USAGE_CACHE.clear()
    with patch.object(claude_usage, "_call_claude_usage_endpoint", return_value=(fake_resp, 200, None)) as mock_api:
        r1 = claude_usage.fetch_claude_oauth_usage(str(prof_dir))
        p1 = claude_usage._extract_windows_from_usage_dict(r1["data"], datetime.datetime.now(datetime.timezone.utc))
        r2 = claude_usage.fetch_claude_oauth_usage(str(prof_dir))
        p2 = claude_usage._extract_windows_from_usage_dict(r2["data"], datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=90))
        assert mock_api.call_count == 1
        assert p2["five_hour_reset_sec"] < p1["five_hour_reset_sec"]

