#!/usr/bin/env python3
"""
Claude Code local usage reader, live OAuth quota collector & multi-account diagnostics.

Reads:
- <config_dir>/.credentials.json for active OAuth context (never logs or exposes tokens)
- <config_dir>/.claude.json (or ~/.claude.json for primary) for account metadata & fallback cache
- <config_dir>/projects/*/*.jsonl for recent model history

Live OAuth usage & refresh protocol audited from MIT-licensed open-source references:
- steipete/CodexBar (MIT, Copyright (c) 2026 Peter Steinberger)
- ProtonDev-sys/CodexBar-Windows (MIT, Copyright (c) 2025 Peter Steinberger)
- robinebers/openusage & mesomya/openusage-windows (MIT, Copyright (c) 2026 Robin Ebers / mesomya)

Endpoints used (first-party Anthropic OAuth only):
- GET  https://api.anthropic.com/api/oauth/usage (header: anthropic-beta: oauth-2025-04-20)
- POST https://platform.claude.com/v1/oauth/token (grant_type=refresh_token, only when expired)

Safety & isolation guarantees:
- Strict 'XX% LEFT' remaining quota semantics; never fabricates quotas.
- 5-minute per-profile cache and HTTP 429 Retry-After backoff.
- Multi-account isolation strictly via distinct CLAUDE_CONFIG_DIR directories.
- Optional remote host summary runs remotely over SSH and returns only masked/aggregated
  quota telemetry — tokens never leave the host machine.
"""
from __future__ import annotations

import datetime
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from models import ClaudeAccountProfile

CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CLAUDE_REFRESH_URL = "https://platform.claude.com/v1/oauth/token"
CLAUDE_OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
CLAUDE_OAUTH_BETA_HEADER = "oauth-2025-04-20"

MIN_FETCH_INTERVAL_SEC = 300.0        # 5 minutes minimum between live API calls per profile
DEFAULT_RATE_LIMIT_BACKOFF_SEC = 300.0
REFRESH_BUFFER_MS = 5 * 60 * 1000     # Refresh if expiring within 5 minutes

_CACHE_LOCK = threading.Lock()
_USAGE_CACHE: Dict[str, Dict[str, Any]] = {}          # key -> {fetched_at_ts, data, auth_status}
_RATE_LIMIT_UNTIL: Dict[str, float] = {}              # key -> epoch seconds
_REMOTE_CACHE: Dict[str, Dict[str, Any]] = {}         # host -> {fetched_at_ts, summary}
_REFRESH_LOCKS: Dict[str, threading.Lock] = {}        # norm_path -> per-profile refresh lock


def _get_refresh_lock(path_key: str) -> threading.Lock:
    with _CACHE_LOCK:
        lk = _REFRESH_LOCKS.get(path_key)
        if lk is None:
            lk = threading.Lock()
            _REFRESH_LOCKS[path_key] = lk
        return lk


def mask_account_identifier(ident: str | None) -> str:
    """Anonymize email or account UUID to protect user privacy (e.g. 'de***@example.com')."""
    if not ident:
        return "UNKNOWN"
    s = ident.strip()
    if "@" in s:
        user, domain = s.split("@", 1)
        prefix = user[:2] if len(user) >= 2 else user[:1]
        return f"{prefix}***@{domain}"
    elif len(s) > 8:
        return f"{s[:4]}...{s[-4:]}"
    return f"{s[:2]}***"


def canonical_account_hash(ident: str | None) -> Optional[str]:
    """Return a short non-reversible SHA-256 fingerprint for cross-machine deduplication."""
    if not ident:
        return None
    norm = ident.strip().lower()
    if not norm or norm in ("unknown", "not configured", "none"):
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def get_claude_env_diagnostics() -> Dict[str, Any]:
    """
    Inspect whether environment variables are overriding Claude Code authentication.
    Reports presence and precedence without disclosing sensitive token values.
    """
    env_keys = [
        "ANTHROPIC_API_KEY",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_FOUNDRY",
    ]
    diag = {}
    for k in env_keys:
        diag[k] = "PRESENT" if k in os.environ and bool(os.environ[k].strip()) else "ABSENT"

    has_api_key = diag["ANTHROPIC_API_KEY"] == "PRESENT"
    has_oauth_token = diag["CLAUDE_CODE_OAUTH_TOKEN"] == "PRESENT"
    has_cloud = any(
        diag[c] == "PRESENT"
        for c in ["CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"]
    )

    if has_api_key:
        active_auth = "API Key (Overridden via ANTHROPIC_API_KEY)"
        precedence = "ENV_VAR_OVERRIDE"
    elif has_oauth_token:
        active_auth = "OAuth Token (Overridden via CLAUDE_CODE_OAUTH_TOKEN)"
        precedence = "ENV_VAR_OVERRIDE"
    elif has_cloud:
        active_auth = "Cloud Bedrock/Vertex/Foundry"
        precedence = "ENV_VAR_OVERRIDE"
    else:
        active_auth = "Subscription (OAuth from local ~/.claude/.credentials.json)"
        precedence = "LOCAL_SUBSCRIPTION_ACTIVE"

    return {
        "variables": diag,
        "active_auth_type": active_auth,
        "precedence": precedence,
    }


def parse_iso(ts_str: str | None) -> datetime.datetime | None:
    if not ts_str:
        return None
    try:
        ts_str = ts_str.replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(ts_str)
    except Exception:
        return None


def format_timedelta(delta: datetime.timedelta) -> str:
    if delta.total_seconds() <= 0:
        return "NOW"
    days = delta.days
    hours = delta.seconds // 3600
    minutes = (delta.seconds % 3600) // 60
    if days > 0:
        return f"{days}D {hours}H"
    elif hours > 0:
        return f"{hours}H {minutes:02d}M"
    else:
        return f"{minutes}M"


def format_compact_countdown(seconds: Optional[float]) -> str:
    """Format seconds into compact H:MM or XdXh for 160x128 MiniToo display."""
    if seconds is None:
        return "--:--"
    if seconds <= 0:
        return "0:00"
    total_mins = int(seconds // 60)
    days = total_mins // (24 * 60)
    hours = (total_mins % (24 * 60)) // 60
    mins = total_mins % 60
    if days > 0:
        return f"{days}D{hours:02d}H"
    return f"{hours}:{mins:02d}"


def _atomic_write_json(path: str, payload: Dict[str, Any]) -> None:
    """Atomically write JSON to disk so concurrent readers never see partial credentials."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".cred_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _refresh_claude_oauth_token(
    credentials_path: str,
    full_cred: Dict[str, Any],
    oauth: Dict[str, Any],
    timeout: float = 8.0,
) -> Optional[str]:
    """
    Refresh an expired Claude OAuth access token using its refreshToken.

    Race-safety guarantees (preserves active Claude Code sessions):
    1. Serialized per-profile via a dedicated lock.
    2. Re-reads disk before refreshing: if Claude Code already wrote a fresher token,
       adopts it immediately without calling the refresh endpoint or writing disk.
    3. Optimistic mtime/token check before atomic write-back: if Claude Code modified
       .credentials.json while the refresh HTTP request was in flight, aborts the write
       so newer Claude Code credentials are NEVER overwritten.
    """
    path_key = os.path.normcase(os.path.abspath(credentials_path))
    with _get_refresh_lock(path_key):
        # 1. Re-read disk in case Claude Code CLI already refreshed the token
        orig_mtime_ns = None
        orig_access = (oauth.get("accessToken") or "").strip()
        orig_refresh = (oauth.get("refreshToken") or "").strip()
        try:
            st = os.stat(credentials_path)
            orig_mtime_ns = st.st_mtime_ns
            with open(credentials_path, "r", encoding="utf-8") as f:
                disk_full = json.load(f)
            disk_oauth = disk_full.get("claudeAiOauth") or {}
            disk_access = (disk_oauth.get("accessToken") or "").strip()
            disk_exp = disk_oauth.get("expiresAt") or 0
            now_ms = int(time.time() * 1000)
            if disk_access and isinstance(disk_exp, (int, float)) and disk_exp > now_ms + REFRESH_BUFFER_MS:
                return disk_access
            # Use latest disk snapshot as base
            full_cred = disk_full
            oauth = disk_oauth
            orig_access = disk_access
            orig_refresh = (disk_oauth.get("refreshToken") or "").strip()
        except Exception:
            pass

        if not orig_refresh:
            return None

        body: Dict[str, Any] = {
            "grant_type": "refresh_token",
            "refresh_token": orig_refresh,
            "client_id": CLAUDE_OAUTH_CLIENT_ID,
        }
        scopes = oauth.get("scopes")
        if isinstance(scopes, list) and scopes:
            body["scope"] = " ".join(str(s) for s in scopes)

        req = urllib.request.Request(
            CLAUDE_REFRESH_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "anthropic-beta": CLAUDE_OAUTH_BETA_HEADER,
                "User-Agent": "ai-desk-dashboard/1.1",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                refreshed = json.loads(resp.read().decode("utf-8"))
            new_access = (refreshed.get("access_token") or "").strip()
            if not new_access:
                return None
            expires_in = int(refreshed.get("expires_in") or 3600)
            new_expires_ms = int((time.time() + expires_in) * 1000)

            # 2. Optimistic check: abort disk write if Claude Code updated the file concurrently
            should_write = True
            try:
                cur_st = os.stat(credentials_path)
                if orig_mtime_ns is not None and cur_st.st_mtime_ns != orig_mtime_ns:
                    with open(credentials_path, "r", encoding="utf-8") as f:
                        latest_oauth = (json.load(f).get("claudeAiOauth") or {})
                    if (latest_oauth.get("accessToken") or "").strip() != orig_access:
                        should_write = False
            except Exception:
                should_write = False

            if should_write:
                oauth["accessToken"] = new_access
                oauth["expiresAt"] = new_expires_ms
                if refreshed.get("refresh_token"):
                    oauth["refreshToken"] = refreshed["refresh_token"]
                if refreshed.get("scope"):
                    oauth["scopes"] = str(refreshed["scope"]).split()
                full_cred["claudeAiOauth"] = oauth
                try:
                    _atomic_write_json(credentials_path, full_cred)
                except Exception:
                    pass
            return new_access
        except Exception:
            return None


def _call_claude_usage_endpoint(access_token: str, timeout: float = 6.0) -> Tuple[Optional[Dict[str, Any]], int, Optional[float]]:
    """
    Call Anthropic's first-party OAuth usage endpoint.
    Returns (parsed_json_or_None, http_status_code, retry_after_seconds_or_None).
    """
    req = urllib.request.Request(
        CLAUDE_USAGE_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "anthropic-beta": CLAUDE_OAUTH_BETA_HEADER,
            "Accept": "application/json",
            "User-Agent": "ai-desk-dashboard/1.1",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data, getattr(resp, "status", 200), None
    except urllib.error.HTTPError as e:
        retry_after = None
        try:
            ra_hdr = e.headers.get("Retry-After") if e.headers else None
            if ra_hdr:
                retry_after = float(ra_hdr)
        except Exception:
            retry_after = None
        return None, e.code, retry_after
    except Exception:
        return None, 0, None


def fetch_claude_oauth_usage(config_dir: str, force: bool = False) -> Dict[str, Any]:
    """
    Fetch live Claude usage from Anthropic OAuth endpoint for an isolated config_dir.
    Honors 5-minute cache and HTTP 429 Retry-After backoff.
    Never exposes or logs tokens.
    """
    norm_dir = os.path.abspath(os.path.expanduser(config_dir))
    cred_path = os.path.join(norm_dir, ".credentials.json")

    if not os.path.exists(cred_path):
        return {"ok": False, "auth_status": "NOT CONFIGURED", "data": None}

    try:
        with open(cred_path, "r", encoding="utf-8") as f:
            full_cred = json.load(f)
    except Exception:
        return {"ok": False, "auth_status": "UNREADABLE", "data": None}

    oauth = full_cred.get("claudeAiOauth")
    if not isinstance(oauth, dict):
        return {"ok": False, "auth_status": "NOT CONFIGURED", "data": None}

    access_tok = (oauth.get("accessToken") or "").strip()
    refresh_tok = (oauth.get("refreshToken") or "").strip()
    expires_at_ms = oauth.get("expiresAt") or 0

    if not access_tok and not refresh_tok:
        return {"ok": False, "auth_status": "AUTH EXPIRED", "data": None}

    now = time.time()
    cache_key = norm_dir.lower()

    with _CACHE_LOCK:
        cached = _USAGE_CACHE.get(cache_key)
        rl_until = _RATE_LIMIT_UNTIL.get(cache_key, 0.0)
        if not force:
            if cached and (now - cached["fetched_at_ts"] < MIN_FETCH_INTERVAL_SEC):
                return dict(cached["result"])
            if now < rl_until:
                if cached and cached["result"].get("data"):
                    res = dict(cached["result"])
                    res["from_cache"] = True
                    return res
                return {"ok": False, "auth_status": "RATE LIMITED", "data": None}

    # Check if expired (or empty access token with valid refresh token)
    now_ms = int(now * 1000)
    is_expired = (not access_tok) or (isinstance(expires_at_ms, (int, float)) and expires_at_ms > 0 and expires_at_ms <= now_ms + REFRESH_BUFFER_MS)
    if is_expired and refresh_tok:
        refreshed_tok = _refresh_claude_oauth_token(cred_path, full_cred, oauth)
        if refreshed_tok:
            access_tok = refreshed_tok

    if not access_tok:
        return {"ok": False, "auth_status": "AUTH EXPIRED", "data": None}

    data, status_code, retry_after = _call_claude_usage_endpoint(access_tok)

    # Retry once after token refresh on 401
    if status_code == 401 and refresh_tok:
        refreshed_tok = _refresh_claude_oauth_token(cred_path, full_cred, oauth)
        if refreshed_tok:
            data, status_code, retry_after = _call_claude_usage_endpoint(refreshed_tok)

    if status_code == 200 and isinstance(data, dict):
        result = {
            "ok": True,
            "auth_status": "AUTHENTICATED",
            "data": data,
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "from_cache": False,
        }
        with _CACHE_LOCK:
            _USAGE_CACHE[cache_key] = {"fetched_at_ts": time.time(), "result": result}
            _RATE_LIMIT_UNTIL.pop(cache_key, None)
        return result

    if status_code == 429:
        backoff = max(DEFAULT_RATE_LIMIT_BACKOFF_SEC, retry_after or DEFAULT_RATE_LIMIT_BACKOFF_SEC)
        with _CACHE_LOCK:
            _RATE_LIMIT_UNTIL[cache_key] = time.time() + backoff
            cached = _USAGE_CACHE.get(cache_key)
            if cached and cached["result"].get("data"):
                res = dict(cached["result"])
                res["from_cache"] = True
                return res
        return {"ok": False, "auth_status": "RATE LIMITED", "data": None}

    if status_code in (401, 403):
        result = {"ok": False, "auth_status": "AUTH EXPIRED", "data": None}
        with _CACHE_LOCK:
            _USAGE_CACHE[cache_key] = {"fetched_at_ts": time.time(), "result": result}
        return result

    # Network error — serve cached data if available
    with _CACHE_LOCK:
        cached = _USAGE_CACHE.get(cache_key)
        if cached and cached["result"].get("data"):
            res = dict(cached["result"])
            res["from_cache"] = True
            return res
    return {"ok": False, "auth_status": "NETWORK ERROR", "data": None}


def fetch_remote_claude_usage(dgx_host: str, force: bool = False) -> Optional[Dict[str, Any]]:
    """
    Query sanitized Claude usage summary from a configured remote host over SSH.
    Executes entirely on the remote host and returns ONLY masked email, account hash,
    plan tier, and quota percentages/resets — NEVER transfers or prints any token.
    Cached for 5 minutes to keep SSH polling lightweight.
    """
    host = (dgx_host or "").strip()
    if not host:
        return None

    now = time.time()
    with _CACHE_LOCK:
        cached = _REMOTE_CACHE.get(host)
        if not force and cached and (now - cached["fetched_at_ts"] < MIN_FETCH_INTERVAL_SEC):
            return cached["summary"]

    from subproc import run_hidden

    remote_py = (
        "import json,os,hashlib,urllib.request,urllib.error\n"
        "h=os.path.expanduser('~')\n"
        "cp=os.path.join(h,'.claude','.credentials.json')\n"
        "jp=os.path.join(h,'.claude.json')\n"
        "out={'ok':False,'auth_status':'NOT CONFIGURED'}\n"
        "email=None; plan='Claude Pro'\n"
        "if os.path.exists(jp):\n"
        "  try:\n"
        "    jd=json.load(open(jp,encoding='utf-8'))\n"
        "    oa=jd.get('oauthAccount') or {}\n"
        "    email=oa.get('emailAddress')\n"
        "    ot=(oa.get('organizationType') or '').lower()\n"
        "    if 'team' in ot: plan='Claude Team'\n"
        "    elif 'enterprise' in ot: plan='Claude Enterprise'\n"
        "    elif 'max' in ot: plan='Claude Max'\n"
        "  except Exception: pass\n"
        "if email:\n"
        "  u,d=email.split('@',1) if '@' in email else (email,'')\n"
        "  out['masked_email']=(u[:2]+'***@'+d) if d else (email[:2]+'***')\n"
        "  out['account_hash']=hashlib.sha256(email.strip().lower().encode()).hexdigest()[:16]\n"
        "out['plan']=plan\n"
        "if os.path.exists(cp):\n"
        "  try:\n"
        "    o=(json.load(open(cp,encoding='utf-8')).get('claudeAiOauth') or {})\n"
        "    st=(o.get('subscriptionType') or '').lower()\n"
        "    if st=='max': out['plan']='Claude Max'\n"
        "    elif st=='pro': out['plan']='Claude Pro'\n"
        "    tok=(o.get('accessToken') or '').strip()\n"
        "    if tok:\n"
        "      req=urllib.request.Request('https://api.anthropic.com/api/oauth/usage',headers={'Authorization':'Bearer '+tok,'anthropic-beta':'oauth-2025-04-20','Accept':'application/json','User-Agent':'ai-desk-dashboard/1.1'})\n"
        "      try:\n"
        "        with urllib.request.urlopen(req,timeout=5) as r:\n"
        "          u=json.loads(r.read().decode('utf-8'))\n"
        "        fh=u.get('five_hour') or {}\n"
        "        sd=u.get('seven_day') or {}\n"
        "        out.update({'ok':True,'auth_status':'AUTHENTICATED','five_hour_used':fh.get('utilization'),'five_hour_resets_at':fh.get('resets_at'),'seven_day_used':sd.get('utilization'),'seven_day_resets_at':sd.get('resets_at')})\n"
        "      except urllib.error.HTTPError as e:\n"
        "        out['auth_status']='AUTH EXPIRED' if e.code in (401,403) else ('RATE LIMITED' if e.code==429 else f'HTTP {e.code}')\n"
        "    else:\n"
        "      out['auth_status']='AUTH EXPIRED'\n"
        "  except Exception: pass\n"
        "print(json.dumps(out))\n"
    )
    cmd = [
        "ssh",
        "-o", "ConnectTimeout=2",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=no",
        host,
        "python3", "-",
    ]
    summary = None
    try:
        res = run_hidden(cmd, input=remote_py, capture_output=True, text=True, timeout=6.0)
        if res.returncode == 0 and res.stdout.strip():
            summary = json.loads(res.stdout.strip().splitlines()[-1])
            summary["source_host"] = host
            summary["fetched_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    except Exception:
        summary = None

    with _CACHE_LOCK:
        _REMOTE_CACHE[host] = {"fetched_at_ts": time.time(), "summary": summary}
    return summary


def _extract_windows_from_usage_dict(
    u: Dict[str, Any],
    now_utc: datetime.datetime,
) -> Dict[str, Any]:
    """Parse Anthropic five_hour and seven_day objects into remaining % and reset timers."""
    fh = u.get("five_hour") or {}
    sd = u.get("seven_day") or {}

    five_hour_used = None
    five_hour_rem = None
    five_hour_reset_str = None
    five_hour_reset_sec = None
    if fh.get("utilization") is not None:
        five_hour_used = float(fh["utilization"])
        five_hour_rem = max(0.0, min(100.0, 100.0 - five_hour_used))
        fh_res = parse_iso(fh.get("resets_at"))
        if fh_res:
            delta = fh_res - now_utc
            five_hour_reset_sec = max(0.0, delta.total_seconds())
            five_hour_reset_str = format_timedelta(delta)

    week_used = None
    week_rem = None
    week_reset_str = None
    week_reset_sec = None
    if sd.get("utilization") is not None:
        week_used = float(sd["utilization"])
        week_rem = max(0.0, min(100.0, 100.0 - week_used))
        sd_res = parse_iso(sd.get("resets_at"))
        if sd_res:
            delta = sd_res - now_utc
            week_reset_sec = max(0.0, delta.total_seconds())
            week_reset_str = format_timedelta(delta)

    return {
        "five_hour_used": five_hour_used,
        "five_hour_rem": five_hour_rem,
        "five_hour_reset_str": five_hour_reset_str,
        "five_hour_reset_sec": five_hour_reset_sec,
        "week_used": week_used,
        "week_rem": week_rem,
        "week_reset_str": week_reset_str,
        "week_reset_sec": week_reset_sec,
    }


def read_claude_account_profile(
    config_dir: Optional[str] = None,
    user_label: str = "Personal",
    profile_id: str = "personal",
    is_active: bool = True,
    allow_live_fetch: bool = True,
) -> ClaudeAccountProfile:
    """
    Read an isolated Claude Code configuration directory into a ClaudeAccountProfile.
    Queries live OAuth usage when valid local credentials exist; falls back to
    cachedUsageUtilization if present. Never copies secrets or modifies another session.
    """
    home = os.path.expanduser("~")
    dir_path = os.path.expanduser(config_dir) if config_dir else os.path.join(home, ".claude")

    # Locate .claude.json: inside config_dir first; fallback to ~/.claude.json ONLY for primary ~/.claude
    norm_dir = os.path.abspath(dir_path)
    default_primary = os.path.abspath(os.path.join(home, ".claude"))
    claude_json_candidates = [os.path.join(dir_path, ".claude.json")]
    if os.path.normcase(norm_dir) == os.path.normcase(default_primary):
        claude_json_candidates.append(os.path.join(home, ".claude.json"))

    claude_json_path = None
    for c in claude_json_candidates:
        if os.path.exists(c):
            claude_json_path = c
            break

    credentials_path = os.path.join(dir_path, ".credentials.json")

    masked_email = "Not Configured"
    plan_tier = "Claude Pro"
    auth_type = "Subscription"
    status_text = "READY"
    usage_available = False
    authority = "UNAVAILABLE"
    has_live_token = False

    # 1. Inspect credentials metadata if present (never log token values)
    if os.path.exists(credentials_path):
        try:
            with open(credentials_path, "r", encoding="utf-8") as f:
                cred = json.load(f)
                oauth = cred.get("claudeAiOauth", {})
                if isinstance(oauth, dict) and oauth:
                    stype = (oauth.get("subscriptionType") or "pro").strip()
                    plan_tier = f"Claude {stype.capitalize()}"
                    auth_type = "Subscription (OAuth)"
                    has_live_token = bool((oauth.get("accessToken") or "").strip() or (oauth.get("refreshToken") or "").strip())
                    status_text = "AUTHENTICATED" if has_live_token else "AUTH EXPIRED"
        except Exception:
            pass

    five_hour_used: Optional[float] = None
    five_hour_rem: Optional[float] = None
    five_hour_reset_str: Optional[str] = None
    week_used: Optional[float] = None
    week_rem: Optional[float] = None
    week_reset_str: Optional[str] = None
    fetched_at_str: Optional[str] = None

    now_utc = datetime.datetime.now(datetime.timezone.utc)

    # 2. Inspect .claude.json for account identity & cached usage fallback
    if claude_json_path and os.path.exists(claude_json_path):
        try:
            with open(claude_json_path, "r", encoding="utf-8", errors="ignore") as f:
                cdata = json.load(f)
                oauth_acc = cdata.get("oauthAccount") or {}
                raw_email = oauth_acc.get("emailAddress")
                if raw_email:
                    masked_email = mask_account_identifier(raw_email)
                    if status_text not in ("AUTH EXPIRED",):
                        status_text = "ACTIVE" if is_active else "CONFIGURED"

                org_type = (oauth_acc.get("organizationType") or "claude_pro").lower()
                if "max" in org_type:
                    plan_tier = "Claude Max"
                elif "pro" in org_type:
                    plan_tier = "Claude Pro"
                elif "team" in org_type:
                    plan_tier = "Claude Team"
                elif "enterprise" in org_type:
                    plan_tier = "Claude Enterprise"

                cached_util = cdata.get("cachedUsageUtilization") or {}
                if cached_util:
                    fms = cached_util.get("fetchedAtMs")
                    if fms:
                        fdt = datetime.datetime.fromtimestamp(fms / 1000, tz=datetime.timezone.utc)
                        fetched_at_str = fdt.isoformat()
                        age_days = (now_utc - fdt).total_seconds() / 86400.0
                        if age_days < 1.0:
                            usage_available = True
                            authority = "AUTHORITATIVE"
                        else:
                            usage_available = False
                            authority = "STALE_CACHE"

                    parsed = _extract_windows_from_usage_dict(cached_util.get("utilization") or {}, now_utc)
                    five_hour_used = parsed["five_hour_used"]
                    five_hour_rem = parsed["five_hour_rem"]
                    five_hour_reset_str = parsed["five_hour_reset_str"]
                    week_used = parsed["week_used"]
                    week_rem = parsed["week_rem"]
                    week_reset_str = parsed["week_reset_str"]
        except Exception:
            pass

    # 3. Live OAuth usage fetch when valid local credentials exist
    if allow_live_fetch and has_live_token and os.environ.get("AI_DESK_OFFLINE_TESTS") != "1":
        live_res = fetch_claude_oauth_usage(dir_path)
        if live_res.get("ok") and isinstance(live_res.get("data"), dict):
            parsed = _extract_windows_from_usage_dict(live_res["data"], now_utc)
            if parsed["five_hour_rem"] is not None or parsed["week_rem"] is not None:
                five_hour_used = parsed["five_hour_used"]
                five_hour_rem = parsed["five_hour_rem"]
                five_hour_reset_str = parsed["five_hour_reset_str"]
                week_used = parsed["week_used"]
                week_rem = parsed["week_rem"]
                week_reset_str = parsed["week_reset_str"]
                usage_available = True
                authority = "AUTHORITATIVE"
                status_text = "ACTIVE" if is_active else "AUTHENTICATED"
                fetched_at_str = live_res.get("fetched_at") or now_utc.isoformat()
        elif live_res.get("auth_status") == "AUTH EXPIRED":
            status_text = "AUTH EXPIRED"

    # If directory doesn't exist, report pending setup
    if not os.path.exists(dir_path) and profile_id != "personal":
        status_text = "NOT_CONFIGURED"
        masked_email = "None (Setup Pending)"

    return ClaudeAccountProfile(
        id=profile_id,
        user_label=user_label,
        account_identity_masked=masked_email,
        plan=plan_tier,
        auth_type=auth_type,
        status_text=status_text,
        five_hour_used_pct=five_hour_used,
        five_hour_remaining_pct=five_hour_rem,
        five_hour_reset=five_hour_reset_str,
        weekly_used_pct=week_used,
        weekly_remaining_pct=week_rem,
        weekly_reset=week_reset_str,
        authority=authority,
        usage_available=usage_available,
        is_active=is_active,
        fetched_at=fetched_at_str,
        config_dir=dir_path,
    )


def read_claude_usage(
    user_home: str | None = None,
    dgx_host: str = "",
    allow_live_fetch: bool = True,
) -> dict[str, Any]:
    """
    Read Claude Code usage and active account profile.
    If local Windows OAuth token is expired and a remote dgx_host is configured with
    the same authenticated account, uses the remote host's sanitized usage summary
    (without ever transferring tokens) so Claude quota displays live percentages.
    """
    home = user_home or os.path.expanduser("~")
    projects_dir = os.path.join(home, ".claude", "projects")

    active_profile = read_claude_account_profile(
        config_dir=os.path.join(home, ".claude"),
        user_label="Personal",
        profile_id="personal",
        is_active=True,
        allow_live_fetch=allow_live_fetch,
    )

    source_desc = "~/.claude.json"
    if active_profile.usage_available and active_profile.authority == "AUTHORITATIVE":
        source_desc = "api.anthropic.com/api/oauth/usage (local OAuth)"

    # Optional remote host fallback when local token is unavailable/expired (zero tokens copied)
    if (
        allow_live_fetch
        and not active_profile.usage_available
        and dgx_host
        and os.environ.get("AI_DESK_OFFLINE_TESTS") != "1"
    ):
        remote = fetch_remote_claude_usage(dgx_host)
        if remote and remote.get("ok"):
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            parsed = _extract_windows_from_usage_dict(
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
            if parsed["five_hour_rem"] is not None or parsed["week_rem"] is not None:
                active_profile.five_hour_used_pct = parsed["five_hour_used"]
                active_profile.five_hour_remaining_pct = parsed["five_hour_rem"]
                active_profile.five_hour_reset = parsed["five_hour_reset_str"]
                active_profile.weekly_used_pct = parsed["week_used"]
                active_profile.weekly_remaining_pct = parsed["week_rem"]
                active_profile.weekly_reset = parsed["week_reset_str"]
                active_profile.usage_available = True
                active_profile.authority = "AUTHORITATIVE"
                active_profile.status_text = "ACTIVE"
                active_profile.fetched_at = remote.get("fetched_at")
                if active_profile.account_identity_masked in ("Not Configured", "UNKNOWN") and remote.get("masked_email"):
                    active_profile.account_identity_masked = remote["masked_email"]
                if remote.get("plan"):
                    active_profile.plan = remote["plan"]
                source_desc = f"ssh://{dgx_host} OAuth summary (no local token copy)"

    env_diag = get_claude_env_diagnostics()

    # Model and session log reading
    latest_msg_time = None
    latest_model = "Sonnet"
    jsonl_files = glob.glob(os.path.join(projects_dir, "*", "*.jsonl"))
    for file_path in jsonl_files:
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if '"model":' not in line:
                        continue
                    try:
                        record = json.loads(line)
                        msg = record.get("message")
                        if isinstance(msg, dict):
                            model = msg.get("model")
                            ts = parse_iso(record.get("timestamp"))
                            if ts and (latest_msg_time is None or ts > latest_msg_time):
                                latest_msg_time = ts
                                if model:
                                    latest_model = model
                    except Exception:
                        pass
        except Exception:
            pass

    clean_model = "CLAUDE"
    if "opus" in latest_model.lower():
        clean_model = "OPUS 5" if "5" in latest_model else "OPUS"
    elif "sonnet" in latest_model.lower():
        clean_model = "SONNET 4.5" if "4-5" in latest_model or "4.5" in latest_model else "SONNET"
    elif "haiku" in latest_model.lower():
        clean_model = "HAIKU"

    return {
        "account_profile": active_profile,
        "env_diagnostics": env_diag,
        "masked_account": active_profile.account_identity_masked,
        "plan_tier": active_profile.plan,
        "auth_type": active_profile.auth_type,
        "five_hour_used_pct": active_profile.five_hour_used_pct,
        "five_hour_remaining_pct": active_profile.five_hour_remaining_pct,
        "five_hour_reset_str": active_profile.five_hour_reset or "N/A",
        "week_used_pct": active_profile.weekly_used_pct,
        "week_remaining_pct": active_profile.weekly_remaining_pct,
        "week_reset_str": active_profile.weekly_reset or "N/A",
        "model_name": clean_model,
        "raw_model": latest_model,
        "is_live": active_profile.usage_available,
        "is_stale": active_profile.authority == "STALE_CACHE",
        "authority": active_profile.authority,
        "fetched_at": active_profile.fetched_at,
        "source_description": source_desc,
    }


def find_claude_binary() -> Optional[str]:
    """Locate the native Claude Code CLI executable on Windows/Linux/macOS."""
    p = shutil.which("claude")
    if p and os.path.exists(p):
        return p
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".local", "bin", "claude.exe"),
        os.path.join(home, ".local", "bin", "claude"),
        os.path.join(os.environ.get("APPDATA", ""), "npm", "claude.cmd"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def find_codex_binary() -> Optional[str]:
    """Locate the native OpenAI Codex CLI executable."""
    p = shutil.which("codex")
    if p and os.path.exists(p):
        return p
    candidates = [
        os.path.join(os.environ.get("APPDATA", ""), "npm", "codex.cmd"),
        os.path.join(os.environ.get("APPDATA", ""), "npm", "codex.ps1"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def discover_local_ai_profiles(user_home: Optional[str] = None) -> Dict[str, List[Dict[str, str]]]:
    """
    Discover existing isolated Claude and Codex profile directories under user home.
    Never modifies files or reads secret token values.
    """
    home = user_home or os.path.expanduser("~")
    discovered: Dict[str, List[Dict[str, str]]] = {"claude": [], "codex": []}

    # Primary Claude
    primary_claude = os.path.join(home, ".claude")
    discovered["claude"].append({
        "id": "personal",
        "user_label": "Claude 1",
        "config_dir": primary_claude,
    })
    # Secondary / additional Claude directories (~/.claude-*)
    for entry in sorted(glob.glob(os.path.join(home, ".claude-*"))):
        if not os.path.isdir(entry):
            continue
        name = os.path.basename(entry)
        # Skip empty scratch dirs unless they hold credentials or .claude.json with oauthAccount
        has_cred = os.path.exists(os.path.join(entry, ".credentials.json"))
        has_acct = False
        cj = os.path.join(entry, ".claude.json")
        if os.path.exists(cj):
            try:
                jd = json.load(open(cj, encoding="utf-8", errors="ignore"))
                has_acct = bool((jd.get("oauthAccount") or {}).get("emailAddress"))
            except Exception:
                pass
        if has_cred or has_acct or name == ".claude-secondary":
            slug = name.lstrip(".").replace("claude-", "") or "secondary"
            label = "Claude 2" if slug == "secondary" else f"Claude ({slug})"
            discovered["claude"].append({
                "id": slug,
                "user_label": label,
                "config_dir": entry,
            })

    # Primary Codex
    primary_codex = os.path.join(home, ".codex")
    discovered["codex"].append({
        "id": "codex_primary",
        "user_label": "Codex",
        "config_dir": primary_codex,
    })
    for entry in sorted(glob.glob(os.path.join(home, ".codex-*"))):
        if not os.path.isdir(entry):
            continue
        if os.path.exists(os.path.join(entry, "auth.json")):
            slug = os.path.basename(entry).lstrip(".").replace("codex-", "") or "secondary"
            discovered["codex"].append({
                "id": f"codex_{slug}",
                "user_label": f"Codex ({slug})",
                "config_dir": entry,
            })

    return discovered


def verify_profile_isolation(config_dir: str, provider: str = "claude", user_home: Optional[str] = None) -> Dict[str, Any]:
    """
    Verify that a secondary profile directory is strictly isolated from the primary
    profile on Windows (distinct realpath, not a symlink/junction to primary, separate
    credential store file).
    """
    home = user_home or os.path.expanduser("~")
    primary_name = ".claude" if provider.lower() == "claude" else ".codex"
    cred_filename = ".credentials.json" if provider.lower() == "claude" else "auth.json"
    primary_dir = os.path.realpath(os.path.join(home, primary_name))
    target_expanded = os.path.abspath(os.path.expanduser(config_dir))
    target_real = os.path.realpath(target_expanded)

    same_as_primary = os.path.normcase(target_real) == os.path.normcase(primary_dir)
    is_symlink = os.path.islink(target_expanded)
    dir_exists = os.path.isdir(target_expanded)
    cred_exists = os.path.isfile(os.path.join(target_expanded, cred_filename))
    primary_cred_exists = os.path.isfile(os.path.join(primary_dir, cred_filename))

    isolated = (not same_as_primary) and (not is_symlink)
    if same_as_primary:
        reason = "Points to primary profile directory (not isolated)."
    elif is_symlink:
        reason = "Directory is a symlink/junction (isolation not guaranteed)."
    elif dir_exists and cred_exists:
        reason = f"Verified isolated: separate {cred_filename} in {target_expanded}."
    elif dir_exists:
        reason = f"Isolated directory ready; sign in via native CLI to create {cred_filename}."
    else:
        reason = f"Isolated directory path valid; will be created on sign-in ({target_expanded})."

    return {
        "isolated": isolated,
        "provider": provider.lower(),
        "target_dir": target_expanded,
        "primary_dir": primary_dir,
        "dir_exists": dir_exists,
        "credentials_present": cred_exists,
        "primary_credentials_present": primary_cred_exists,
        "reason": reason,
    }


def launch_native_profile_login(provider: str, config_dir: str) -> Tuple[bool, str]:
    """
    Launch an interactive PowerShell terminal for native provider OAuth sign-in
    with the isolated environment variable pre-configured.
    Never scrapes cookies, steals tokens, or modifies existing sessions.
    """
    prov = provider.strip().lower()
    target_dir = os.path.abspath(os.path.expanduser(config_dir))
    os.makedirs(target_dir, exist_ok=True)

    if prov == "claude":
        bin_path = find_claude_binary()
        if not bin_path:
            return False, "Claude Code CLI not found. Install Claude Code first, then retry."
        env_var = "CLAUDE_CONFIG_DIR"
        login_args = "auth login"
    elif prov == "codex":
        bin_path = find_codex_binary()
        if not bin_path:
            return False, "Codex CLI not found. Install Codex CLI first, then retry."
        env_var = "CODEX_HOME"
        login_args = "login"
    else:
        return False, f"Native profile login is supported for Claude and Codex (got '{provider}')."

    if sys.platform != "win32":
        return False, f"Run in your shell: {env_var}='{target_dir}' '{bin_path}' {login_args}"

    # Safely quote for PowerShell -NoExit interactive window so user sees native login URL/status
    ps_cmd = (
        f"$env:{env_var} = '{target_dir.replace(chr(39), chr(39)*2)}'; "
        f"Write-Host '=== AI Desk Dashboard: Native {prov.upper()} Sign-In ===' -ForegroundColor Cyan; "
        f"Write-Host '{env_var} = ' $env:{env_var} -ForegroundColor DarkGray; "
        f"& '{bin_path.replace(chr(39), chr(39)*2)}' {login_args}; "
        f"Write-Host ''; Write-Host 'Sign-in finished. You can close this window and click Refresh in AI Desk Dashboard.' -ForegroundColor Green"
    )
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_cmd],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010),
        )
        return True, f"Opened native {prov.upper()} sign-in window with {env_var}={target_dir}"
    except Exception as e:
        return False, f"Could not launch PowerShell: {e}"


if __name__ == "__main__":
    data = read_claude_usage()
    print("=== Active Claude Account & Usage ===")
    print(f"Account: {data['masked_account']}")
    print(f"Plan:    {data['plan_tier']}")
    print(f"Auth:    {data['auth_type']}")
    print(f"Model:   {data['model_name']}")
    print(f"5-Hour:  {data['five_hour_remaining_pct']}% LEFT (Used: {data['five_hour_used_pct']}%)")
    print(f"Weekly:  {data['week_remaining_pct']}% LEFT (Used: {data['week_used_pct']}%)")
    print(f"Authority: {data['authority']}")
    print(f"Source:  {data.get('source_description')}")
    print("\n=== Environment Diagnostics ===")
    for k, v in data["env_diagnostics"]["variables"].items():
        print(f"  {k:<28}: {v}")
    print(f"Precedence: {data['env_diagnostics']['precedence']}")
