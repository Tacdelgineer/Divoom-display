#!/usr/bin/env python3
"""
Unified AI Capacity collector for AI Desk Dashboard.

Consolidates authorized accounts across:
- OpenAI Codex (primary ~/.codex + any isolated CODEX_HOME profiles)
- Anthropic Claude (primary ~/.claude + isolated CLAUDE_CONFIG_DIR profiles + optional remote host summary)
- Google Gemini / Antigravity (local agy CLI)

Design invariants:
- NEVER sums incompatible quota percentages across providers.
- Deduplicates the same account across machines using canonical account fingerprints
  (provider + email/account_id hash), preferring live AUTHORITATIVE data over expired/cached.
- Never fabricates quotas; unavailable values remain None / "N/A".
- Never transfers or logs authentication tokens.
"""
from __future__ import annotations

import datetime
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import claude_usage
from config import DashboardConfig
from models import MetricItem, PageData, UnifiedAccountQuota
from providers import CodexProvider, GeminiProvider


_AUTHORITY_RANK = {
    "AUTHORITATIVE": 3,
    "AUTHORITATIVE_ACCOUNT_DATA / UNOFFICIAL_INTERFACE": 3,
    "STALE_CACHE": 2,
    "UNAVAILABLE": 1,
}


def _authority_score(auth: str) -> int:
    return _AUTHORITY_RANK.get((auth or "").upper(), 1)


def _format_reset_short(seconds: Optional[float], fallback: Optional[str] = None) -> str:
    if seconds is not None:
        return claude_usage.format_compact_countdown(seconds)
    if fallback and fallback != "N/A":
        return fallback
    return "--:--"


def _format_next_reset_banner(seconds: Optional[float]) -> str:
    if seconds is None or seconds <= 0:
        return "ALL READY"
    total_mins = int(round(seconds / 60.0))
    if total_mins < 60:
        return f"NEXT RESET: {max(1, total_mins)}M"
    hours = total_mins // 60
    mins = total_mins % 60
    if hours < 24:
        return f"NEXT RESET: {hours}H {mins:02d}M"
    days = hours // 24
    rem_h = hours % 24
    return f"NEXT RESET: {days}D {rem_h}H"


def _deduplicate_accounts(accounts: List[UnifiedAccountQuota]) -> List[UnifiedAccountQuota]:
    """
    Deduplicate accounts with the same canonical account_key across machines/profiles.
    Keeps the higher-authority / fresher entry while preserving active status & user nickname.
    """
    by_key: Dict[str, UnifiedAccountQuota] = {}
    order: List[str] = []

    for acc in accounts:
        key = acc.account_key
        if key not in by_key:
            by_key[key] = acc
            order.append(key)
            continue

        existing = by_key[key]
        new_score = (
            _authority_score(acc.authority),
            1 if acc.five_hour_remaining_pct is not None else 0,
            1 if acc.source_host == "local" else 0,
        )
        old_score = (
            _authority_score(existing.authority),
            1 if existing.five_hour_remaining_pct is not None else 0,
            1 if existing.source_host == "local" else 0,
        )
        if new_score > old_score:
            # Preserve local nickname and active flag if existing was the primary local profile
            if existing.is_active:
                acc.is_active = True
            if existing.source_host == "local" and existing.nickname:
                acc.nickname = existing.nickname
            if existing.config_dir and not acc.config_dir:
                acc.config_dir = existing.config_dir
            by_key[key] = acc
        else:
            if acc.is_active:
                existing.is_active = True

    return [by_key[k] for k in order]


def is_account_available(acc: UnifiedAccountQuota) -> bool:
    """
    True when the account is authenticated and has usable capacity (>0% on 5h window
    if known, and >0% on weekly window if known).
    """
    if acc.auth_status not in ("AUTHENTICATED", "ACTIVE", "READY", "CONFIGURED"):
        return False
    if acc.five_hour_remaining_pct is None and acc.weekly_remaining_pct is None:
        return False
    if acc.five_hour_remaining_pct is not None and acc.five_hour_remaining_pct <= 0:
        return False
    if acc.weekly_remaining_pct is not None and acc.weekly_remaining_pct <= 0:
        return False
    return True


def compute_capacity_summary(accounts: List[UnifiedAccountQuota]) -> Tuple[int, int, Optional[float], str]:
    """
    Compute (available_count, total_count, next_reset_seconds, next_reset_banner).
    Counts only configured/authenticated accounts in the denominator when any exist.
    """
    configured = [a for a in accounts if a.auth_status != "NOT CONFIGURED"]
    pool = configured if configured else accounts
    avail = sum(1 for a in pool if is_account_available(a))
    total = len(pool)

    # Next reset: earliest positive 5H reset across accounts with active usage (<100% left or exhausted)
    candidate_secs: List[float] = []
    for a in pool:
        if a.five_hour_reset_seconds is not None and a.five_hour_reset_seconds > 0:
            if a.five_hour_remaining_pct is None or a.five_hour_remaining_pct < 100.0:
                candidate_secs.append(a.five_hour_reset_seconds)
    if not candidate_secs:
        for a in pool:
            if a.five_hour_reset_seconds is not None and a.five_hour_reset_seconds > 0:
                candidate_secs.append(a.five_hour_reset_seconds)

    next_sec = min(candidate_secs) if candidate_secs else None
    return avail, total, next_sec, _format_next_reset_banner(next_sec)


class UnifiedAiCapacityCollector:
    """Collects and deduplicates multi-provider, multi-account AI capacity."""

    def __init__(self, config: Optional[DashboardConfig] = None, dgx_host: str = ""):
        self.config = config
        self.dgx_host = dgx_host

    def _collect_codex_accounts(self, cfg: DashboardConfig) -> List[UnifiedAccountQuota]:
        profiles = list(getattr(cfg, "codex_profiles", []) or [])
        if not profiles:
            profiles = [{"id": "codex_primary", "user_label": "CODEX", "config_dir": os.path.expanduser("~/.codex")}]

        rows: List[UnifiedAccountQuota] = []
        for idx, p_cfg in enumerate(profiles):
            cdir = os.path.expanduser(p_cfg.get("config_dir") or "~/.codex")
            nickname = (p_cfg.get("user_label") or ("CODEX" if idx == 0 else f"CODEX {idx+1}")).strip()
            auth_exists = os.path.exists(os.path.join(cdir, "auth.json"))
            if not auth_exists and idx > 0:
                continue

            u = CodexProvider(codex_home=cdir).get_usage()
            has_data = u.normalized_primary_remaining is not None or u.normalized_secondary_remaining is not None
            auth_status = "AUTHENTICATED" if has_data else ("AUTH EXPIRED" if auth_exists else "NOT CONFIGURED")
            freshness = "LIVE" if has_data else "UNAVAILABLE"
            authority = "AUTHORITATIVE" if has_data else "UNAVAILABLE"
            acc_key = u.account_key or f"codex:{os.path.normcase(os.path.abspath(cdir))}"

            rows.append(
                UnifiedAccountQuota(
                    account_key=acc_key,
                    provider="CODEX",
                    nickname=nickname,
                    account_identity_masked=u.account_identity or "Not Configured",
                    plan=f"ChatGPT {(u.plan_tier or 'Plus').title()}",
                    is_active=(idx == 0),
                    five_hour_remaining_pct=float(u.normalized_primary_remaining) if u.normalized_primary_remaining is not None else None,
                    five_hour_reset=_format_reset_short(u.primary_reset_seconds, u.primary_reset),
                    five_hour_reset_seconds=u.primary_reset_seconds,
                    weekly_remaining_pct=float(u.normalized_secondary_remaining) if u.normalized_secondary_remaining is not None else None,
                    weekly_reset=_format_reset_short(u.secondary_reset_seconds, u.secondary_reset),
                    weekly_reset_seconds=u.secondary_reset_seconds,
                    freshness=freshness,
                    auth_status=auth_status,
                    authority=authority,
                    source_host="local",
                    config_dir=cdir,
                    fetched_at=u.fetched_at,
                )
            )
        return rows

    def _collect_claude_accounts(self, cfg: DashboardConfig, dgx_host: str) -> List[UnifiedAccountQuota]:
        profiles = list(getattr(cfg, "claude_profiles", []) or [])
        if not profiles:
            profiles = [{"id": "personal", "user_label": "CLAUDE 1", "config_dir": os.path.expanduser("~/.claude")}]

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        rows: List[UnifiedAccountQuota] = []
        env_diag = claude_usage.get_claude_env_diagnostics()
        env_override = env_diag.get("precedence") == "ENV_VAR_OVERRIDE"

        for idx, p_cfg in enumerate(profiles):
            cdir = os.path.expanduser(p_cfg.get("config_dir") or "~/.claude")
            raw_lbl = (p_cfg.get("user_label") or "").strip()
            if not raw_lbl or raw_lbl.lower() == "personal":
                nickname = "CLAUDE 1" if len(profiles) > 1 else "CLAUDE"
            elif raw_lbl.lower() == "secondary":
                nickname = "CLAUDE 2"
            else:
                nickname = raw_lbl.upper()

            prof = claude_usage.read_claude_account_profile(
                config_dir=cdir,
                user_label=nickname,
                profile_id=p_cfg.get("id", f"claude_{idx}"),
                is_active=(idx == 0),
            )

            # Determine canonical dedup key from raw email in .claude.json (without storing raw email)
            raw_email = None
            norm_dir = os.path.abspath(cdir)
            default_primary = os.path.abspath(os.path.join(os.path.expanduser("~"), ".claude"))
            cand_paths = [os.path.join(cdir, ".claude.json")]
            if os.path.normcase(norm_dir) == os.path.normcase(default_primary):
                cand_paths.append(os.path.join(os.path.expanduser("~"), ".claude.json"))
            for cj in cand_paths:
                if os.path.exists(cj):
                    try:
                        jd = json.load(open(cj, encoding="utf-8", errors="ignore"))
                        raw_email = (jd.get("oauthAccount") or {}).get("emailAddress")
                        if raw_email:
                            break
                    except Exception:
                        pass

            email_hash = claude_usage.canonical_account_hash(raw_email)
            acc_key = f"claude:{email_hash}" if email_hash else f"claude:dir:{os.path.normcase(norm_dir)}"

            # Compute exact reset seconds if live cache has them
            fh_sec = None
            wk_sec = None
            if prof.usage_available:
                live_res = claude_usage.fetch_claude_oauth_usage(cdir)
                if live_res.get("ok") and isinstance(live_res.get("data"), dict):
                    parsed = claude_usage._extract_windows_from_usage_dict(live_res["data"], now_utc)
                    fh_sec = parsed["five_hour_reset_sec"]
                    wk_sec = parsed["week_reset_sec"]

            if prof.status_text in ("NOT_CONFIGURED", "NOT CONFIGURED"):
                auth_status = "NOT CONFIGURED"
                freshness = "UNAVAILABLE"
            elif env_override and idx == 0:
                auth_status = "ENV OVERRIDE"
                freshness = "LIVE" if prof.usage_available else "UNAVAILABLE"
            elif prof.usage_available:
                auth_status = "AUTHENTICATED"
                freshness = "LIVE"
            elif prof.authority == "STALE_CACHE":
                auth_status = "AUTHENTICATED"
                freshness = "STALE"
            elif prof.status_text == "AUTH EXPIRED":
                auth_status = "AUTH EXPIRED"
                freshness = "UNAVAILABLE"
            else:
                auth_status = prof.status_text or "UNAVAILABLE"
                freshness = "UNAVAILABLE"

            rows.append(
                UnifiedAccountQuota(
                    account_key=acc_key,
                    provider="CLAUDE",
                    nickname=nickname,
                    account_identity_masked=prof.account_identity_masked,
                    plan=prof.plan,
                    is_active=(idx == 0),
                    five_hour_remaining_pct=prof.five_hour_remaining_pct,
                    five_hour_reset=_format_reset_short(fh_sec, prof.five_hour_reset),
                    five_hour_reset_seconds=fh_sec,
                    weekly_remaining_pct=prof.weekly_remaining_pct,
                    weekly_reset=_format_reset_short(wk_sec, prof.weekly_reset),
                    weekly_reset_seconds=wk_sec,
                    freshness=freshness,
                    auth_status=auth_status,
                    authority=prof.authority,
                    source_host="local",
                    config_dir=cdir,
                    fetched_at=prof.fetched_at,
                )
            )

        # Optional remote host sanitized summary (deduplicated by canonical account_hash; zero tokens transferred)
        if dgx_host and os.environ.get("AI_DESK_OFFLINE_TESTS") != "1":
            remote = claude_usage.fetch_remote_claude_usage(dgx_host)
            if remote and remote.get("ok"):
                parsed = claude_usage._extract_windows_from_usage_dict(
                    {
                        "five_hour": {
                            "utilization": remote.get("five_hour_used"),
                            "resets_at": remote.get("five_hour_resets_at"),
                        },
                        "seven_day": {
                            "utilization": remote.get("seven_day_used"),
                            "resets_at": remote.get("seven_day_resets_at"),
                        },
                    },
                    now_utc,
                )
                r_hash = remote.get("account_hash")
                r_key = f"claude:{r_hash}" if r_hash else f"claude:remote:{dgx_host}"
                existing_keys = {r.account_key for r in rows}
                # If remote is a different account from local primary, give it a clear distinct nickname
                r_nick = "CLAUDE 1" if r_key in existing_keys else f"CLAUDE {dgx_host[:3].upper()}"
                rows.append(
                    UnifiedAccountQuota(
                        account_key=r_key,
                        provider="CLAUDE",
                        nickname=r_nick,
                        account_identity_masked=remote.get("masked_email") or f"remote@{dgx_host}",
                        plan=remote.get("plan") or "Claude Pro",
                        is_active=True,
                        five_hour_remaining_pct=parsed["five_hour_rem"],
                        five_hour_reset=_format_reset_short(parsed["five_hour_reset_sec"], parsed["five_hour_reset_str"]),
                        five_hour_reset_seconds=parsed["five_hour_reset_sec"],
                        weekly_remaining_pct=parsed["week_rem"],
                        weekly_reset=_format_reset_short(parsed["week_reset_sec"], parsed["week_reset_str"]),
                        weekly_reset_seconds=parsed["week_reset_sec"],
                        freshness="LIVE",
                        auth_status="AUTHENTICATED",
                        authority="AUTHORITATIVE",
                        source_host=dgx_host,
                        config_dir=f"ssh://{dgx_host}/~/.claude",
                        fetched_at=remote.get("fetched_at"),
                    )
                )

        return rows

    def _collect_gemini_accounts(self) -> List[UnifiedAccountQuota]:
        u = GeminiProvider().get_usage()
        is_live = u.freshness == "LIVE"
        return [
            UnifiedAccountQuota(
                account_key=u.account_key or "gemini:primary",
                provider="GEMINI",
                nickname="GEMINI",
                account_identity_masked=u.account_identity or "Antigravity CLI",
                plan=(u.plan_tier or "Google AI Pro").title(),
                is_active=True,
                five_hour_remaining_pct=float(u.normalized_primary_remaining) if u.normalized_primary_remaining is not None else None,
                five_hour_reset=_format_reset_short(u.primary_reset_seconds, u.primary_reset),
                five_hour_reset_seconds=u.primary_reset_seconds,
                weekly_remaining_pct=float(u.normalized_secondary_remaining) if u.normalized_secondary_remaining is not None else None,
                weekly_reset=_format_reset_short(u.secondary_reset_seconds, u.secondary_reset),
                weekly_reset_seconds=u.secondary_reset_seconds,
                freshness="LIVE" if is_live else "UNAVAILABLE",
                auth_status="AUTHENTICATED" if is_live else "NOT CONFIGURED",
                authority="AUTHORITATIVE" if is_live else "UNAVAILABLE",
                source_host="local",
                config_dir="agy CLI",
                fetched_at=u.fetched_at,
            )
        ]

    def collect(self) -> PageData:
        cfg = self.config or DashboardConfig.load()
        host = (self.dgx_host or cfg.dgx_host or "").strip()

        raw_accounts: List[UnifiedAccountQuota] = []
        raw_accounts.extend(self._collect_codex_accounts(cfg))
        raw_accounts.extend(self._collect_claude_accounts(cfg, host))
        raw_accounts.extend(self._collect_gemini_accounts())

        accounts = _deduplicate_accounts(raw_accounts)

        # Apply MiniToo selection preferences (hide unconfigured placeholders from MiniToo by default)
        hidden_keys = set(getattr(cfg, "ai_capacity_hidden_accounts", []) or [])
        for acc in accounts:
            acc.selected_for_minitoo = (
                acc.account_key not in hidden_keys
                and acc.auth_status != "NOT CONFIGURED"
            )

        avail, total, next_sec, next_banner = compute_capacity_summary(accounts)
        badge_str = f"{avail}/{total}"
        badge_color = "green" if avail > 0 else ("amber" if total > 0 else "gray")

        return PageData(
            page_id="ai_capacity",
            title="AI CAPACITY",
            badge=badge_str,
            badge_color=badge_color,
            primary_metric=MetricItem(
                label="AVAILABLE",
                value=f"{avail}/{total}",
                pct=None,  # Never sum incompatible provider percentages
                reset=next_banner,
                authority="AUTHORITATIVE" if avail > 0 else "UNAVAILABLE",
            ),
            secondary_metric=MetricItem(
                label="NEXT RESET",
                value=next_banner.replace("NEXT RESET: ", ""),
                pct=None,
                authority="AUTHORITATIVE" if next_sec is not None else "UNAVAILABLE",
            ),
            footer_left=next_banner,
            footer_right=f"{len(accounts)} ACCTS",
            source_info="Unified local + optional remote OAuth summary (deduplicated)",
            metrics_provenance={a.nickname: f"{a.provider} ({a.authority}, {a.source_host})" for a in accounts},
            unified_accounts=accounts,
        )
