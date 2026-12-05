# ⚡ WattMeter

[![CI](https://github.com/Ismail554/wattmeter/actions/workflows/ci.yml/badge.svg)](https://github.com/Ismail554/wattmeter/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
A lightweight, **zero-dependency** CLI and background daemon for **macOS, Windows and Linux** that measures how much electricity your laptop pulls from the wall (charger draw + battery charge/discharge) and turns it into a real electricity bill.

<p align="center">
  <img src="docs/screenshots/now.svg" alt="wattmeter now — instant power snapshot showing wall AC draw, charger input, system load, battery charge and live cost per hour" width="680">
</p>

---

## Contents

- [Features](#features)
- [Screenshots](#screenshots)
- [Installation](#installation)
- [Quick Start (2 minutes)](#quick-start-2-minutes)
- [User Guide](#user-guide)
  - [1. Configure your tariff](#1-configure-your-tariff)
  - [2. Track in the background](#2-track-in-the-background)
  - [3. Check what you're drawing right now](#3-check-what-youre-drawing-right-now)
  - [4. Read your bill](#4-read-your-bill)
  - [5. Export your data](#5-export-your-data)
  - [Understanding the numbers](#understanding-the-numbers)
  - [Tuning accuracy](#tuning-accuracy)
  - [Troubleshooting](#troubleshooting)
  - [Uninstalling](#uninstalling)
- [Command Reference](#command-reference)
- [Platform Telemetry Notes](#platform-telemetry-notes)
- [Data & Config Locations](#data--config-locations)
- [Development](#development)

---

## Features

- **Cross-platform** — macOS (Apple Silicon & Intel), Windows 10/11, Linux.
- **Zero external dependencies** — pure Python 3.10+ standard library (`sqlite3`, `plistlib`, `ctypes`, `csv`, `json`).
- **Bills what your meter bills** — tracks **Wall AC energy** (`charger DC ÷ adapter efficiency`) with no double counting of battery charging.
- **Full breakdown** — charger DC input, adapter heat loss, system load, battery charged / discharged, kept separately.
- **Sleep-safe** — trapezoidal energy integration that ignores sleep / shutdown gaps.
- **Native background service** — LaunchAgent (macOS), Task Scheduler (Windows, keeps running on battery), `systemd --user` (Linux).
- **Reports & exports** — live dashboard, daily / weekly / monthly reports with 30-day projections, JSON output, CSV export.

---

## Screenshots

| Live dashboard (`wattmeter live`) | Weekly bill (`wattmeter report week`) |
|---|---|
| <img src="docs/screenshots/live.svg" alt="wattmeter live dashboard with session and today totals" width="100%"> | <img src="docs/screenshots/report-week.svg" alt="wattmeter weekly report with billable energy, projection and daily breakdown" width="100%"> |

| Today's report (`wattmeter report`) | Settings (`wattmeter config`) |
|---|---|
| <img src="docs/screenshots/report-today.svg" alt="wattmeter report for today" width="100%"> | <img src="docs/screenshots/config.svg" alt="wattmeter config output" width="100%"> |

> Screenshots are generated from the real CLI with demo data by [`scripts/generate_screenshots.py`](scripts/generate_screenshots.py) (see [Development](#development)).

---

## Installation

Requires **Python 3.10+**.

**macOS & Linux**

```bash
# Recommended: isolated CLI install
pipx install git+https://github.com/Ismail554/wattmeter.git
# or
uv tool install git+https://github.com/Ismail554/wattmeter.git

# Or plain pip
pip install git+https://github.com/Ismail554/wattmeter.git
```

**Windows (PowerShell)**

```powershell
pipx install git+https://github.com/Ismail554/wattmeter.git
# or
py -m pip install git+https://github.com/Ismail554/wattmeter.git
```

> **Windows tip:** if `wattmeter` is not recognized after `pip install`, add Python's `Scripts` folder to your `PATH`, or run `py -m wattmeter ...` instead.

**From source**

```bash
git clone https://github.com/Ismail554/wattmeter.git
cd wattmeter
pip install .
```

Check it works:

```bash
wattmeter --version
wattmeter now
```

---

## Quick Start (2 minutes)

```bash
wattmeter config --rate 0.16 --currency USD --symbol '$'   # 1. your price per kWh
wattmeter daemon install                                   # 2. track in the background
wattmeter now                                              # 3. see current draw
wattmeter report                                           # 4. later: today's bill
```

That's it — the daemon starts at every login and records a sample every 10 seconds.

---

## User Guide

### 1. Configure your tariff

Find the price per kWh on your electricity bill and set it with your currency:

```bash
wattmeter config --rate 8.50 --currency BDT --symbol ৳    # Bangladesh
wattmeter config --rate 0.16 --currency USD --symbol '$'  # United States
wattmeter config --rate 0.30 --currency EUR --symbol €    # Europe
```

Run `wattmeter config` with no options to see the current settings:

<img src="docs/screenshots/config.svg" alt="wattmeter config output" width="620">

> Quote `$` in bash/zsh (`'$'`) so the shell doesn't treat it as a variable. Changing the rate applies to all reports, including past days.

### 2. Track in the background

```bash
wattmeter daemon install    # register + start the service (runs at every login)
wattmeter daemon status     # Running / Stopped, PID, service file, log path
wattmeter daemon stop       # pause tracking
wattmeter daemon start      # resume tracking
```

| OS | What `install` creates |
|---|---|
| macOS | `~/Library/LaunchAgents/com.wattmeter.daemon.plist` (LaunchAgent, low priority) |
| Windows | Task Scheduler task `\WattMeterDaemon`, runs hidden via `pythonw.exe`, **keeps running on battery** |
| Linux | `~/.config/systemd/user/wattmeter.service` (`systemctl --user`) |

No admin / sudo rights are needed. Install the daemon from the **same Python environment** you'll keep WattMeter in (e.g. your pipx install) — the service points at that interpreter.

> **Linux:** to keep tracking when you're logged out, run `loginctl enable-linger $USER` once.

### 3. Check what you're drawing right now

**One-shot snapshot**

```bash
wattmeter now          # human-readable
wattmeter now --json   # for scripts / status bars
```

**Live dashboard** — refreshes in place until you press `Ctrl+C`:

```bash
wattmeter live                      # read-only, every 2 s
wattmeter live --interval 1         # faster refresh
wattmeter live --record             # also save samples to the database
```

<img src="docs/screenshots/live.svg" alt="wattmeter live dashboard" width="680">

The **Session** line shows energy and cost since you opened the dashboard. With `--record` you also get **Today Total** from the database.

> If the background daemon is already running, `--record` is ignored automatically so energy isn't counted twice.

### 4. Read your bill

```bash
wattmeter report                 # today (default)
wattmeter report yesterday
wattmeter report week            # last 7 days, with a daily table
wattmeter report month           # last 30 days + 30-day projection
wattmeter report all             # everything recorded
wattmeter report 2026-12-01      # one specific day
wattmeter report month --json    # machine-readable
```

<img src="docs/screenshots/report-week.svg" alt="wattmeter weekly report" width="680">

How to read it:

- **Wall AC Energy / Estimated Bill** — what your electricity meter actually charged you. This is the number to trust.
- **30-Day Projection** — average daily usage × 30.
- **Adapter Heat Loss** — energy wasted as heat in the charger (already included in the bill).
- **Battery Charged** — part of the wall energy that went into the battery (already included above, not added again).
- **Battery Discharged** — energy used while unplugged. Free right now, but you'll pay roughly the shown amount when you recharge it.
- **Daily Breakdown** — one row per day; the bar compares each day to the busiest one.

### 5. Export your data

```bash
wattmeter export --range month --out electricity.csv   # to a file
wattmeter export --range all > all-samples.csv         # to stdout
```

`--range` accepts the same values as `report`. Each row is one sample with timestamp, power-source state, battery %, instantaneous watts and integrated Wh — ready for Excel, Google Sheets or pandas.

### Understanding the numbers

```
 Wall outlet ──▶ Charger ──▶ Charger DC In ──┬──▶ System Load (CPU, screen, …)
   (billed)     (heat loss)                  └──▶ Battery Charge
```

- **Wall AC** = Charger DC In ÷ adapter efficiency (default 88%).
- On **battery**, wall draw is `0` — the laptop runs from stored energy (shown as *Battery Drain*).
- Energy (Wh) is integrated between consecutive samples; gaps longer than the *max sleep gap* (default 60 s, automatically raised to ~2× your sample interval) are treated as sleep and not counted.

### Tuning accuracy

| Setting | Command | When to change it |
|---|---|---|
| Adapter efficiency | `wattmeter config --efficiency 90` | You know your charger's efficiency (most are 85–92%). |
| Sample interval | `wattmeter config --interval 30` | Fewer samples / smaller DB. Default 10 s. |
| Max sleep gap | `wattmeter config --max-gap 120` | Samples are being dropped on a heavily loaded machine. |
| AC load estimate | `wattmeter config --ac-load 12` | **Windows / Linux** — see below. |

**Calibrating Windows / Linux AC load.** Most Windows laptops (and many Linux ones) report exact battery charge/discharge rates but not the total adapter wattage once the battery is full. To calibrate:

1. Unplug the laptop, use it normally for a minute, run `wattmeter now` and note **System Load** (e.g. `12 W` for an ultrabook, `35 W` for a gaming laptop).
2. Save it: `wattmeter config --ac-load 12`

On Apple Silicon Macs this isn't needed — the wall input is read directly from a hardware sensor.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `wattmeter: command not found` | Python's scripts dir isn't on `PATH`. Use `pipx`, or run `python3 -m wattmeter …` (`py -m wattmeter …` on Windows). |
| Report says *No energy data recorded* | Nothing has been recorded yet. Run `wattmeter daemon install` (or `wattmeter live --record`) and check back in a few minutes. |
| `daemon status` shows *Stopped* | Run `wattmeter daemon start`, then inspect the log file shown by `daemon status`. |
| Daemon stopped working after reinstalling Python / pipx | The service still points at the old interpreter. Run `wattmeter daemon install` again. |
| Windows: numbers look flat while plugged in | Expected when the battery is full — calibrate `--ac-load` (see above). |
| Linux desktop / VM: wattage never changes | There's no battery in `/sys/class/power_supply`, so the reading is just your `--ac-load` estimate. WattMeter is designed for battery-powered devices. |

The daemon log (`daemon.log`, see [locations](#data--config-locations)) records errors once per distinct problem and rotates at ~1 MB.

### Uninstalling

```bash
wattmeter daemon uninstall      # remove the background service
pipx uninstall wattmeter        # or: pip uninstall wattmeter
```

Then delete the config and data folders listed below if you also want to remove your history.

---

## Command Reference

| Command | Description |
|---|---|
| `wattmeter now [--json]` | Instant power snapshot and live hourly cost |
| `wattmeter live [--interval N] [--record]` | Real-time terminal power monitor |
| `wattmeter report [today\|yesterday\|week\|month\|all\|YYYY-MM-DD] [--json]` | Electricity consumption & bill breakdown |
| `wattmeter config [--rate R] [--currency C] [--symbol S] [--efficiency E] [--interval N] [--max-gap S] [--ac-load W]` | View or update settings |
| `wattmeter daemon <install\|uninstall\|start\|stop\|status\|run>` | Manage the background tracker |
| `wattmeter export [--range R] [--out FILE]` | Export recorded samples to CSV |
| `wattmeter --version` / `--help` | Version / help (also `wattmeter <command> --help`) |

---

## Platform Telemetry Notes

| Platform | Hardware Source | Wall AC Accuracy |
|---|---|---|
| **macOS (Apple Silicon)** | `ioreg` `AppleSmartBattery` → `PowerTelemetryData` (`SystemPowerIn`, `SystemLoad`, `BatteryPower`) | **Direct hardware sensor** (`SystemPowerIn / efficiency`) |
| **macOS (Intel)** | `ioreg` `AppleSmartBattery` (`Voltage × InstantAmperage`, `AdapterDetails`) | Battery V×A + adapter info |
| **Windows 10/11** | WMI `root\wmi` `BatteryStatus` (`ChargeRate`, `DischargeRate`, `Voltage`, `PowerOnline`) + Win32 `GetSystemPowerStatus` fallback | **Exact** on battery & while charging; AC system load uses `--ac-load` (default `15W`) |
| **Linux** | `/sys/class/power_supply` batteries & adapters (detected by `type`; multiple batteries summed, peripheral batteries ignored) | **Exact** on battery & while charging; AC system load uses `--ac-load` |

---

## Data & Config Locations

| File | macOS / Linux | Windows |
|---|---|---|
| Config | `~/.config/wattmeter/config.json` | `%APPDATA%\wattmeter\config.json` |
| SQLite DB | `~/.local/share/wattmeter/wattmeter.db` | `%LOCALAPPDATA%\wattmeter\wattmeter.db` |
| Daemon log | `~/.local/share/wattmeter/daemon.log` | `%LOCALAPPDATA%\wattmeter\daemon.log` |
| Background service | macOS: `~/Library/LaunchAgents/com.wattmeter.daemon.plist`<br>Linux: `~/.config/systemd/user/wattmeter.service` | Task Scheduler `\WattMeterDaemon` |

Everything stays on your machine — WattMeter makes no network calls.

---

## Development

```bash
git clone https://github.com/Ismail554/wattmeter.git
cd wattmeter
pip install -e .

python3 -m unittest discover -s tests -v       # run the test suite
python3 scripts/generate_screenshots.py        # regenerate docs/screenshots/*.svg
```

The screenshot script runs the real CLI renderers against a temporary home directory seeded with a week of demo data, so it never touches your own config or database. Re-run it after changing any output format.

## License

MIT — see [LICENSE](LICENSE).
