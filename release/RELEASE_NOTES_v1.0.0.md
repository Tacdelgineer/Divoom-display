# AI Desk Dashboard v1.0.0

> **"I turned a tiny Bluetooth speaker into a physical dashboard for my AI agents, markets, and computers."**

AI Desk Dashboard is a 100% local Windows desktop companion and hardware display controller for the **Divoom MiniToo** (160×128 IPS LCD), with full standalone Desktop-Only support.

## Highlights

- **Modern Information-Dense Developer UI:** Dark graphite palette, collapsible sidebar (`Overview`, `AI Usage`, `Markets`, `System`, `Creator`, `Settings`), compact KPI ribbon, TradingView-style market watchlists with sparklines, and a persistent collapsible right-hand **MiniToo Inspector** (auto-collapses in Desktop-Only mode).
- **Reliable Bluetooth Classic SPP Link:** Single-owner serial connection, verified SPP handshake (`0xBD 0x13`), automatic COM port rediscovery, one-click **Fix connection**, audio coexistence (`LOW_INTERFERENCE` mode), and rotary knob page navigation.
- **Truthful Data Authority & Multi-Account AI Capacity:** Live remaining quota tracking (`% left` + reset countdowns) for **OpenAI Codex**, **Anthropic Claude** (first-party OAuth usage with 5-minute caching, `Retry-After` backoff, and isolated `CLAUDE_CONFIG_DIR` / `CODEX_HOME` multi-account support), and **Google Gemini / Antigravity**, consolidated into a deduplicated **Unified AI Capacity** desktop table and native **160×128 MiniToo page** (auto-paginated for >4 accounts).
- **Optional Remote Compute Queue (160×128 native):** When an SSH GPU host is configured (e.g., NVIDIA DGX Spark with `dgx-queue` / `dgx-gate`), displays live GPU load, temperature, unified memory %, current running workload, real job progress (never fabricated), queued job count, and next queued workload. Automatically hidden for users without a remote compute node.
- **Markets & Workstation Telemetry:** **Crypto** (BTC, ETH, SOL, DOGE, PEPE), **Top 10 US Equities** (`Market Cap` / `Volatile`), read-only **Polymarket** signals, **Local PC** GPU/CPU/RAM, and local services/git monitoring.
- **Creator Capture Mode:** Distraction-free 16:9 and 9:16 layouts (`Esc` to exit).

## Installation (Windows 10/11 64-bit)

1. Download **`AI-Desk-Dashboard-v1.0.0-win64.zip`** below and verify against **`SHA256SUMS.txt`**.
2. Extract and run **`AI Desk Dashboard.exe`**.
   > **Windows SmartScreen:** This binary is currently unsigned. Click **More info → Run anyway**, or run from source (`python dashboard_app.py`).
3. *(Optional — for Divoom MiniToo)* Pair **`Divoom MiniToo-Audio`** via **Windows Settings → Bluetooth & devices → Add device → Bluetooth** (Bluetooth Classic is required to create the outgoing SPP COM port).

## Verification

- 116/116 automated unit & integration tests passing.
- Verified live on physical Divoom MiniToo over Bluetooth Classic SPP (`COM5`) including native 160×128 `AI CAPACITY` and `DGX COMPUTE` screens and Windows Explorer / Taskbar shortcut launches.
- MIT Licensed · Zero cloud telemetry · Zero credential storage.
