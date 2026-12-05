# ⚡ WattMeter

A lightweight, **zero-dependency** cross-platform CLI & background daemon for **macOS, Windows, and Linux** that tracks your device's electricity consumption (**charger AC wall draw + battery charge/discharge**) and calculates your electricity bill.

---

## Features

- **Cross-Platform**: Works on **macOS** (Apple Silicon & Intel), **Windows 10/11**, and **Linux**.
- **Zero External Dependencies**: Built purely with the Python 3.10+ standard library (`sqlite3`, `plistlib`, `ctypes`, `csv`, `json`).
- **Accurate Bill Accounting (No Double-Counting)**:
  - Tracks **Wall AC Energy** (`Charger DC / adapter efficiency`) — what your electricity meter actually bills you for (includes running the device on AC + charging the battery).
  - Tracks **Charger DC Input**, **Adapter Heat Loss**, **System Load**, and **Battery Charged / Discharged** separately.
  - **Sleep-Safe Integration**: Uses trapezoidal energy integration (Wh) and automatically ignores sleep/downtime gaps > 60s.
- **Background Auto-Tracking Daemon**:
  - **macOS**: Native `LaunchAgent` (`~/Library/LaunchAgents/com.wattmeter.daemon.plist`)
  - **Windows**: Native `Task Scheduler` task (`WattMeterDaemon`, runs silently with `pythonw.exe` at logon)
  - **Linux**: Native `systemd --user` service
- **Reports & Exports**: Live terminal dashboard (`wattmeter live`), daily/weekly/monthly bill reports with 30-day projections, JSON output, and CSV export.

---

## Installation

Requires **Python 3.10+**.

### macOS & Linux

```bash
# Option 1: Install directly from GitHub with pip
pip install git+https://github.com/Ismail554/wattmeter.git

# Option 2: Isolated CLI install with pipx or uv (recommended)
pipx install git+https://github.com/Ismail554/wattmeter.git
# or
uv tool install git+https://github.com/Ismail554/wattmeter.git
```

### Windows (PowerShell)

```powershell
# Option 1: Install directly from GitHub with pip
py -m pip install git+https://github.com/Ismail554/wattmeter.git

# Option 2: Isolated CLI install with pipx or uv (recommended)
pipx install git+https://github.com/Ismail554/wattmeter.git
# or
uv tool install git+https://github.com/Ismail554/wattmeter.git
```

> **Windows Tip**: If `wattmeter` is not recognized after `pip install`, make sure Python's `Scripts` folder is in your `PATH`, or run `py -m wattmeter ...`.

### From Source (All Platforms)

```bash
git clone https://github.com/Ismail554/wattmeter.git
cd wattmeter
pip install .
```

---

## Quick Start

### 1. Set Your Electricity Rate & Currency

```bash
# Example: Bangladesh (BDT)
wattmeter config --rate 8.50 --currency BDT --symbol ৳

# Example: United States (USD)
wattmeter config --rate 0.16 --currency USD --symbol $

# Example: Europe (EUR)
wattmeter config --rate 0.30 --currency EUR --symbol €
```

### 2. Install & Start the Background Tracker

Runs automatically on login and logs a power sample every 10 seconds to a local SQLite database:

```bash
wattmeter daemon install
wattmeter daemon status
```

### 3. Check Live Power & Electricity Bills

```bash
wattmeter now                        # Instant snapshot (Wall AC, Charger DC, Battery, hourly cost)
wattmeter now --json                 # Machine-readable JSON snapshot
wattmeter live                       # Live-updating terminal dashboard (Ctrl+C to quit)
wattmeter live --interval 1 --record # Live dashboard while also recording to DB
wattmeter report today               # Today's kWh & electricity bill
wattmeter report yesterday           # Yesterday's bill
wattmeter report week                # Last 7 days + daily bar chart
wattmeter report month               # Last 30 days + 30-day bill projection
wattmeter report 2026-12-01          # Specific date
wattmeter report month --json        # JSON report
wattmeter export --range month --out electricity.csv
```

---

## Platform Power Telemetry Notes

| Platform | Hardware Source | Wall AC Accuracy |
|---|---|---|
| **macOS (Apple Silicon)** | `ioreg` `AppleSmartBattery` → `PowerTelemetryData` (`SystemPowerIn`, `SystemLoad`, `BatteryPower`) | **Direct hardware sensor** (`SystemPowerIn / efficiency`) |
| **macOS (Intel)** | `ioreg` `AppleSmartBattery` (`Voltage × InstantAmperage`, `AdapterDetails`) | Battery V×A + adapter info |
| **Windows 10/11** | WMI `root\wmi` `BatteryStatus` (`ChargeRate`, `DischargeRate`, `Voltage`, `PowerOnline`) + Win32 `GetSystemPowerStatus` fallback | **Exact** on battery & battery charging; AC system load uses configurable `--ac-load` (default `15W`) |
| **Linux** | `/sys/class/power_supply` batteries & adapters (detected by `type`; multiple batteries summed) | **Exact** on battery & battery charging; AC system load uses `--ac-load` |

### Calibrating Windows / Linux AC System Load

Most Windows laptops report exact battery `ChargeRate` and `DischargeRate` (mW), but do not expose total AC adapter wattage when the battery is full. You can calibrate your laptop's typical AC system load:

1. Unplug your laptop for a minute and run `wattmeter now` to see your typical `System Load` (e.g., `12W` for an ultrabook, `35W` for a gaming laptop).
2. Save that value:
   ```powershell
   wattmeter config --ac-load 12
   ```

---

## All CLI Commands

| Command | Description |
|---|---|
| `wattmeter now [--json]` | Instant power snapshot and live hourly cost |
| `wattmeter live [--interval N] [--record]` | Real-time terminal power monitor |
| `wattmeter report [today\|yesterday\|week\|month\|all\|YYYY-MM-DD] [--json]` | Electricity consumption & bill breakdown |
| `wattmeter config [--rate R] [--currency C] [--symbol S] [--efficiency E] [--interval N] [--max-gap S] [--ac-load W]` | View or update settings |
| `wattmeter daemon <install\|uninstall\|start\|stop\|status\|run>` | Manage background auto-tracking daemon |
| `wattmeter export [--range R] [--out FILE]` | Export recorded samples to CSV |

---

## Data & Config Locations

| File | macOS / Linux | Windows |
|---|---|---|
| Config | `~/.config/wattmeter/config.json` | `%APPDATA%\wattmeter\config.json` |
| SQLite DB | `~/.local/share/wattmeter/wattmeter.db` | `%LOCALAPPDATA%\wattmeter\wattmeter.db` |
| Daemon Log | `~/.local/share/wattmeter/daemon.log` | `%LOCALAPPDATA%\wattmeter\daemon.log` |
| Background Service | `~/Library/LaunchAgents/com.wattmeter.daemon.plist` | Task Scheduler `\WattMeterDaemon` |

---

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
