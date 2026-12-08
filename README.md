<div align="center">

# AI Desk Dashboard

> **"I turned a tiny Bluetooth speaker into a physical dashboard for my AI agents, markets, and computers."**

A modern Windows desktop companion and physical desk display controller for the **Divoom MiniToo** (160×128 IPS LCD) — tracking live AI usage quotas, crypto & US equities, Polymarket signals, and workstation telemetry locally with zero cloud lock-in.

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6?style=flat-square&logo=windows)](https://www.microsoft.com/windows)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3B82F6?style=flat-square&logo=python)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E?style=flat-square)](LICENSE)
[![Release](https://img.shields.io/badge/Release-v1.0.0-3B82F6?style=flat-square)](https://github.com/Tacdelgineer/Divoom-display/releases)

<br/>

<img src="assets/screenshots/desktop-hero-device-preview.png" alt="AI Desk Dashboard — Developer Dashboard & Live MiniToo Inspector" width="960" />

</div>

---

## Views at a Glance

<div align="center">
<table>
<tr>
  <td align="center"><b>AI Usage & Diagnostics</b></td>
  <td align="center"><b>Markets (Crypto, US Equities & Signals)</b></td>
</tr>
<tr>
  <td><img src="assets/screenshots/desktop-ai-1080p.png" width="460" alt="AI Usage View" /></td>
  <td><img src="assets/screenshots/desktop-crypto-1080p.png" width="460" alt="Markets View" /></td>
</tr>
<tr>
  <td colspan="2" align="center"><b>System, Services & Optional Remote GPU</b></td>
</tr>
<tr>
  <td colspan="2" align="center"><img src="assets/screenshots/desktop-system-1080p.png" width="930" alt="System Hardware View" /></td>
</tr>
</table>
</div>

---

## Quick Start (Windows Standalone — No Python Required)

1. Download **`AI-Desk-Dashboard-v1.0.0-win64.zip`** from [GitHub Releases](https://github.com/Tacdelgineer/Divoom-display/releases) and verify its SHA-256 checksum against `SHA256SUMS.txt`.
2. Extract the archive and launch **`AI Desk Dashboard.exe`**.
   > **Windows SmartScreen Notice:** This open-source release is currently **unsigned**. On first launch, Windows Defender SmartScreen may display *"Windows protected your PC"* — click **More info → Run anyway** (or build from source below).
3. *(Optional — for physical Divoom MiniToo)* Pair your speaker via **Bluetooth Classic**:
   - Disconnect MiniToo from your phone's Bluetooth if currently connected.
   - Open **Windows Settings → Bluetooth & devices → Add device → Bluetooth**.
   - Pair **`Divoom MiniToo-Audio`** (Bluetooth Classic creates the outgoing SPP COM port; pairing only `Divoom MiniToo-App` BLE is not sufficient for LCD streaming).
4. Click any KPI card, watchlist row, or page in the right-hand **MiniToo Inspector** — or turn the MiniToo's **physical rotary knob** — to switch pages in real time.
5. If Windows reassigns the Bluetooth COM port or Bluetooth drops, click **Fix connection** in the MiniToo Inspector for single-click rediscovery and automatic page restoration.

### Desktop-Only Mode (No Hardware Required)

Select **Desktop** from the top bar device selector (or during first-run setup). The right-hand MiniToo Inspector automatically collapses and all background Bluetooth discovery stops.

---

## Developer Setup (From Source)

```powershell
git clone https://github.com/Tacdelgineer/Divoom-display.git
cd Divoom-display

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python dashboard_app.py
```

See [docs/INSTALL.md](docs/INSTALL.md) for optional integrations, Bluetooth coexistence tuning, and packaging steps.

---

## Supported Hardware & Modes

| Mode | Hardware | Transport | Notes |
| :--- | :--- | :--- | :--- |
| **MiniToo** | Divoom MiniToo (160×128 IPS LCD) | Bluetooth Classic SPP (RFCOMM) | Live pixel-art frames over Channel 5, rotary knob navigation, verified SPP handshake, automatic reconnect with backoff. |
| **Desktop-Only** | Any Windows 10/11 PC | Native GUI (`tkinter` + Pillow) | Full dashboard without physical hardware; right inspector auto-collapses. |
| **Ditoo *(experimental)*** | Divoom Ditoo / Ditoo Plus (16×16 LED) | Bluetooth LE GATT | Rotating 16×16 crypto & stock animations; auto-scans or accepts an optional MAC in Settings. |

---

## Integrations & Data Authority

Every card reports its data state truthfully (**Live**, **Stale**, **Unavailable / N/A**, or **Optional / Not configured**). Unavailable metrics are never fabricated.

| Integration | Status | Source | Notes |
| :--- | :--- | :--- | :--- |
| **OpenAI Codex Quota** | Live (`AUTHORITATIVE`) | `~/.codex/auth.json` + isolated `CODEX_HOME` profiles | Displays 5-hour & weekly `% left` + reset timers for primary and isolated secondary accounts. |
| **Google Gemini / Antigravity** | Live (`AUTHORITATIVE`) | Local `agy -p /usage` | Displays 5-hour & weekly `% left` + reset timers when Antigravity CLI is installed. |
| **Anthropic Claude** | Live (`AUTHORITATIVE`) or honest `UNAVAILABLE` | First-party OAuth (`api.anthropic.com/api/oauth/usage`) via isolated `CLAUDE_CONFIG_DIR` | Displays live 5-hour & weekly `% left`, reset timers, masked account (`de***@example.com`), plan tier, env precedence, and multi-account isolation. Automatically caches (5 min) and honors `Retry-After` backoff; truthfully reports `Auth Expired / N/A` when signed out. |
| **Unified AI Capacity *(160×128 native)*** | Live (`AUTHORITATIVE`) | Deduplicated across Codex, Claude & Gemini | Consolidated desktop account table + native 160×128 MiniToo page showing per-account 5H/WK `% left`, reset countdowns, next reset banner, and automatic pagination (>4 accounts). Never sums incompatible provider quotas. |
| **DGX Compute Queue *(optional, 160×128 native)*** | Optional (`AUTHORITATIVE` when set) | SSH (`dgx-queue` + `dgx-gate` + `nvidia-smi`) | Hidden until an SSH compute host is configured in Settings. Displays GPU load, temperature, unified memory %, running workload, genuine job progress (only when reported), queued job count, and next queued workload. |
| **Crypto Markets (BTC, ETH, SOL, DOGE, PEPE)** | Live (`AUTHORITATIVE`) | CoinGecko Public API | Zero API keys; 60s local cache (`STALE_CACHE` fallback when offline). |
| **US Equities (Top 10 Market Cap & Volatility)** | Live (`AUTHORITATIVE`) | Yahoo Finance Public | Share-class deduplicated (`GOOGL`, `BRK-B`), 1D sparklines, `Cap` / `Volatile` toggle. |
| **Polymarket Signals** | Live (`CALCULATED`) | Polymarket Gamma API + RSS | Public read-only market-implied probabilities (no wallets, no keys, no trading). |
| **Local PC Hardware** | Live (`AUTHORITATIVE`) | `nvidia-smi` + `psutil` | Live NVIDIA GPU load & temp, CPU, and RAM. Non-NVIDIA systems still report CPU/RAM cleanly. |
| **Remote GPU Node *(optional)*** | Optional (`AUTHORITATIVE` when set) | SSH (`nvidia-smi` + `/proc/meminfo`) | Hidden from Overview until an SSH host (e.g. NVIDIA DGX Spark) is configured in Settings. |
| **Workstation Services, Git & AI Agents** | Live (`CALCULATED`) | Local TCP probes, `git`, process list | Local non-blocking checks; no console window flashing on Windows. |

---

## Key Desktop Controls & Shortcuts

- **Collapsible Sidebar** (`☰`): Switch between **Overview**, **AI Usage**, **Markets**, **System**, **Creator**, and **Settings**.
- **Collapsible Right Inspector** (`◨ Inspector`): Live true-5:4 retro pixel MiniToo mirror, `Prev` / `Next` / `Cycle`, quick page selector, transport telemetry, and one-click **Fix connection**.
- **Creator Capture Mode**: Distraction-free 16:9 widescreen and 9:16 vertical views for OBS, YouTube Shorts, and X clips.
- **Keyboard Shortcuts:** `1–6` switch views · `Ctrl+,` opens Settings · `F11` toggles fullscreen · `Esc` exits Creator / Fullscreen.

---

## Privacy & Security

- **100% Local Execution:** All collectors, rendering, and Bluetooth communication run locally on your machine.
- **No Secret Storage:** `%APPDATA%\AiDeskDashboard\config.json` stores only UI and device preferences — never API keys, tokens, or passwords.
- **Masked Account Identities:** Account identifiers are masked in diagnostics (`de***@example.com`).
- **Safe Subprocess Handling:** All child processes (`nvidia-smi`, `git`, `ssh`, `agy`) run with `shell=False` and `CREATE_NO_WINDOW`.
- **Endpoint Transparency:** Claude quota (`api.anthropic.com/api/oauth/usage`, `platform.claude.com/v1/oauth/token`) and Codex quota (`chatgpt.com/backend-api/codex/usage`) rely on first-party undocumented OAuth/backend endpoints using your existing native CLI sessions. Both collectors cache responses locally (3–5 min) so countdowns tick locally without excessive polling, guard token refreshes against overwriting newer CLI credentials, and fall back cleanly to `UNAVAILABLE / N/A` if a provider changes its interface.

---

## Development & Testing

```powershell
# Run full unit test suite (116 tests)
pytest tests/ -v

# Headless terminal status report
python dashboard.py --status

# Build standalone Windows executable
pyinstaller "AI Desk Dashboard.spec"
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [CONTRIBUTING.md](CONTRIBUTING.md) for architecture details and contribution guidelines.

---

## Acknowledgments & Attribution

First-party OAuth usage & rate-limit-safe caching patterns for Claude Code were audited and adapted from MIT-licensed open-source references:
- [steipete/CodexBar](https://github.com/steipete/CodexBar) (MIT License, Copyright © 2026 Peter Steinberger)
- [ProtonDev-sys/CodexBar-Windows](https://github.com/ProtonDev-sys/CodexBar-Windows) (MIT License)
- [robinebers/openusage](https://github.com/robinebers/openusage) & [mesomya/openusage-windows](https://github.com/mesomya/openusage-windows) (MIT License, Copyright © 2026 Robin Ebers / mesomya)

## License

Released under the **MIT License**. See [LICENSE](LICENSE).
