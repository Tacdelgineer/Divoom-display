# Installation & Setup Guide

**AI Desk Dashboard** works out of the box on Windows 10/11 in either **MiniToo hardware mode** or **Desktop-Only mode**, with zero required API keys.

---

## Path A: Windows Standalone Release (Recommended)

1. Download `AI-Desk-Dashboard-v1.0.0-win64.zip` from [GitHub Releases](https://github.com/Tacdelgineer/Divoom-display/releases).
2. *(Optional)* Verify the SHA-256 checksum against `SHA256SUMS.txt`:
   ```powershell
   Get-FileHash .\AI-Desk-Dashboard-v1.0.0-win64.zip -Algorithm SHA256
   ```
3. Extract the ZIP to a folder of your choice and run `AI Desk Dashboard.exe`.
   > **Unsigned Binary Note:** Because this open-source release is not Authenticode-signed, Windows Defender SmartScreen may show a warning on first run. Click **More info → Run anyway** (or run from source via Path B).

### Pairing the Divoom MiniToo (Bluetooth Classic SPP)

The MiniToo displays custom 160×128 LCD frames over **Bluetooth Classic Serial Port Profile (SPP)**, not BLE:

1. Power on the MiniToo and disconnect it from your phone's Bluetooth if currently connected.
2. Open **Windows Settings → Bluetooth & devices → Add device → Bluetooth**.
3. Select **`Divoom MiniToo-Audio`** (not just `Divoom MiniToo-App`).
4. Once paired, Windows creates an outgoing *Standard Serial over Bluetooth link (`COMx`)*.
5. Open **AI Desk Dashboard** — it automatically detects the outgoing SPP COM port, verifies the Divoom handshake, enters Channel 5, and mirrors the active page.
6. If Windows ever reassigns the COM port or Bluetooth drops, click **Fix connection** in the right-hand **MiniToo Inspector**.

### Bluetooth Audio Coexistence

If you use Bluetooth headphones or speakers simultaneously with the MiniToo, open **Settings → MiniToo Hardware & Bluetooth** and switch **Audio coexistence mode** to `LOW_INTERFERENCE`. This throttles rotary knob polling to ~2.8 Hz and relaxes channel drift checks. See [docs/BLUETOOTH.md](BLUETOOTH.md).

---

## Optional Integrations

All integrations are optional and failure-safe:

- **OpenAI Codex:** Automatically reads `~/.codex/auth.json` when signed into Codex CLI and displays remaining 5-hour and weekly quota percentages.
- **Google Gemini / Antigravity:** Queries local `agy -p /usage` for live Pro and Flash remaining quota percentages.
- **Anthropic Claude:** Reads `~/.claude.json` for local account diagnostics (masked email `de***@example.com`, plan tier, auth type, env precedence). Quota percentages are shown as `N/A` because Claude Code CLI does not expose a local quota endpoint. Secondary isolated profiles are supported via `CLAUDE_CONFIG_DIR`.
- **Crypto, US Equities & Polymarket:** Public read-only endpoints (CoinGecko, Yahoo Finance, Polymarket Gamma API) — zero keys or wallets required.
- **Local PC Hardware:** Uses `nvidia-smi` (if an NVIDIA GPU is present) and `psutil` for CPU/RAM.
- **Remote GPU Node (Optional):** Hidden by default on fresh installs. To monitor a remote Linux GPU workstation (such as an NVIDIA DGX Spark), enter its SSH host alias or IP under **Settings → Optional Integrations & Workspace → Remote GPU SSH host**.

---

## Path B: Run From Source (Developers)

### Prerequisites
- Windows 10 or 11
- Python 3.10+
- Git

```powershell
git clone https://github.com/Tacdelgineer/Divoom-display.git
cd Divoom-display

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# Launch Desktop Companion
python dashboard_app.py

# Run test suite (close any running app instance first)
pytest tests/ -v

# Build standalone executable
pyinstaller "AI Desk Dashboard.spec"
```

Logs are written to `%APPDATA%\AiDeskDashboard\launch.log`, and user preferences are stored in `%APPDATA%\AiDeskDashboard\config.json` (zero secrets stored).
