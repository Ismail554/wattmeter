from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from wattmeter import __version__
from wattmeter.billing import BillingCalculator
from wattmeter.config import (
    WattMeterConfig,
    get_config_file,
    get_database_file,
)
from wattmeter.daemon import (
    daemon_status,
    install_daemon,
    run_daemon_loop,
    start_daemon,
    stop_daemon,
    uninstall_daemon,
)
from wattmeter.database import EnergyDatabase
from wattmeter.formatter import (
    ANSI,
    enable_windows_ansi,
    format_csv,
    format_report,
    format_snapshot,
)
from wattmeter.live import run_live_dashboard
from wattmeter.power import read_power


def resolve_date_range(range_arg: str) -> tuple[str, float | None, float | None]:
    now = datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    key = range_arg.lower()

    if key == "today":
        return "Today", today_start.timestamp(), None
    if key == "yesterday":
        start = today_start - timedelta(days=1)
        return "Yesterday", start.timestamp(), today_start.timestamp()
    if key in ("week", "7d"):
        start = today_start - timedelta(days=6)
        return "Last 7 Days", start.timestamp(), None
    if key in ("month", "30d"):
        start = today_start - timedelta(days=29)
        return "Last 30 Days", start.timestamp(), None
    if key == "all":
        return "All Time", None, None

    try:
        parsed = datetime.strptime(range_arg, "%Y-%m-%d")
        end = parsed + timedelta(days=1)
        return range_arg, parsed.timestamp(), end.timestamp()
    except ValueError as exc:
        raise ValueError(
            f"Invalid range '{range_arg}'. Use: today, yesterday, week, month, all, or YYYY-MM-DD."
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wattmeter",
        description="Cross-platform device electricity & bill tracker (macOS, Windows, Linux).",
    )
    parser.add_argument("-v", "--version", action="version", version=f"wattmeter {__version__}")

    sub = parser.add_subparsers(dest="command")

    # now
    p_now = sub.add_parser("now", help="Show instant power draw (wall AC, charger, battery)")
    p_now.add_argument("--json", action="store_true", help="Output reading as JSON")

    # live
    p_live = sub.add_parser("live", help="Live-updating terminal dashboard")
    p_live.add_argument("--interval", type=int, default=2, help="Refresh interval in seconds (default: 2)")
    p_live.add_argument("--record", action="store_true", help="Also log samples to SQLite database")

    # report
    p_report = sub.add_parser("report", help="Show electricity consumption and bill report")
    p_report.add_argument(
        "range",
        nargs="?",
        default="today",
        help="Date range: today (default), yesterday, week, month, all, or YYYY-MM-DD",
    )
    p_report.add_argument("--json", action="store_true", help="Output report as JSON")

    # config
    p_cfg = sub.add_parser("config", help="View or update tariff & tracking settings")
    p_cfg.add_argument("--rate", type=float, help="Electricity price per kWh (e.g. 8.50)")
    p_cfg.add_argument("--currency", type=str, help="Currency code (e.g. BDT, USD, EUR)")
    p_cfg.add_argument("--symbol", type=str, help="Currency symbol (e.g. ৳, $, €)")
    p_cfg.add_argument("--efficiency", type=float, help="Charger efficiency (0.50-1.00 or 50-100)")
    p_cfg.add_argument("--interval", type=int, help="Daemon sampling interval in seconds")
    p_cfg.add_argument("--max-gap", type=int, help="Max seconds between samples before treating it as sleep (default: 60)")
    p_cfg.add_argument("--ac-load", type=float, help="Windows/Linux estimated AC system load in watts (default: 15)")

    # daemon
    p_daemon = sub.add_parser("daemon", help="Manage background tracker (LaunchAgent / Task Scheduler / systemd)")
    p_daemon.add_argument(
        "action",
        choices=["install", "uninstall", "start", "stop", "status", "run"],
        help="Daemon action",
    )

    # export
    p_exp = sub.add_parser("export", help="Export recorded power samples to CSV")
    p_exp.add_argument("--range", default="month", help="Date range (default: month)")
    p_exp.add_argument("--out", type=str, help="Output CSV file path (prints to stdout if omitted)")

    return parser


def main(argv: list[str] | None = None) -> int:
    if sys.stdout is not None and sys.stdout.isatty():
        enable_windows_ansi()
    # Ensure UTF-8 output on Windows consoles when possible
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    try:
        if args.command == "now":
            cfg = WattMeterConfig.load()
            reading = read_power(
                charger_efficiency=cfg.charger_efficiency,
                ac_load_estimate_watts=cfg.ac_load_estimate_watts,
            )
            if args.json:
                print(json.dumps(reading.to_dict(), indent=2, sort_keys=True))
            else:
                print(format_snapshot(reading, cfg))
            return 0

        if args.command == "live":
            cfg = WattMeterConfig.load()
            run_live_dashboard(
                interval_seconds=max(1, args.interval),
                record_to_db=args.record,
                config=cfg,
            )
            return 0

        if args.command == "report":
            cfg = WattMeterConfig.load()
            title, start_ts, end_ts = resolve_date_range(args.range)
            with EnergyDatabase() as db:
                summary = db.summary(start_ts=start_ts, end_ts=end_ts)
                daily = db.daily_breakdown(start_ts=start_ts, end_ts=end_ts)
            calc = BillingCalculator(cfg)
            breakdown = calc.calculate(summary, active_day_count=len(daily))
            if args.json:
                payload = {
                    "range": title,
                    "breakdown": breakdown.to_dict(),
                    "daily": [d.to_dict() for d in daily],
                }
                print(json.dumps(payload, indent=2, sort_keys=True))
            else:
                print(format_report(title, breakdown, daily, cfg))
            return 0

        if args.command == "config":
            cfg = WattMeterConfig.load()
            modified = False
            if args.rate is not None:
                cfg.rate_per_kwh = max(0.0, args.rate)
                modified = True
            if args.currency is not None:
                cfg.currency_code = args.currency.upper()
                modified = True
            if args.symbol is not None:
                cfg.currency_symbol = args.symbol
                modified = True
            if args.efficiency is not None:
                eff = args.efficiency / 100.0 if args.efficiency > 1.0 else args.efficiency
                cfg.charger_efficiency = min(1.0, max(0.5, eff))
                modified = True
            if args.interval is not None:
                cfg.sample_interval_seconds = max(1, args.interval)
                modified = True
            if args.max_gap is not None:
                cfg.max_integration_gap_seconds = max(10, args.max_gap)
                modified = True
            if args.ac_load is not None:
                cfg.ac_load_estimate_watts = max(0.0, args.ac_load)
                modified = True

            if modified:
                cfg.save()
                print(f"{ANSI.GREEN}Configuration updated and saved.{ANSI.RESET}")

            print(f"{ANSI.BOLD}WattMeter Configuration{ANSI.RESET} ({get_config_file()})")
            print(f"  Electricity Rate   : {cfg.currency_symbol}{cfg.rate_per_kwh:.4f} / kWh ({cfg.currency_code})")
            print(f"  Charger Efficiency : {round(cfg.charger_efficiency * 100)}%")
            print(f"  Sample Interval    : {cfg.sample_interval_seconds}s")
            effective_gap = cfg.effective_max_gap_seconds()
            gap_note = f" (effective {effective_gap:.0f}s for this interval)" if effective_gap > cfg.max_integration_gap_seconds else ""
            print(f"  Max Sleep Gap      : {cfg.max_integration_gap_seconds}s{gap_note}")
            print(f"  AC Load Estimate   : {cfg.ac_load_estimate_watts:.1f}W (used on Windows/Linux AC)")
            print(f"  Database Path      : {get_database_file()}")
            return 0

        if args.command == "daemon":
            action = args.action
            if action == "install":
                st = install_daemon()
                print(f"{ANSI.GREEN}Background daemon installed and started.{ANSI.RESET}")
                print(f"  Platform : {st.os_name}")
                print(f"  Service  : {st.service_path}")
                print(f"  Logs     : {st.log_path}")
            elif action == "uninstall":
                uninstall_daemon()
                print(f"{ANSI.YELLOW}Background daemon stopped and uninstalled.{ANSI.RESET}")
            elif action == "start":
                start_daemon()
                print(f"{ANSI.GREEN}Background daemon started.{ANSI.RESET}")
            elif action == "stop":
                stop_daemon()
                print(f"{ANSI.YELLOW}Background daemon stopped.{ANSI.RESET}")
            elif action == "status":
                st = daemon_status()
                pid_str = f" (PID {st.pid})" if st.pid else ""
                state_str = f"{ANSI.GREEN}Running{ANSI.RESET}{pid_str}" if st.running else f"{ANSI.YELLOW}Stopped{ANSI.RESET}"
                print(f"{ANSI.BOLD}WattMeter Daemon Status{ANSI.RESET}")
                print(f"  Platform  : {st.os_name}")
                print(f"  State     : {state_str}")
                print(f"  Installed : {'Yes' if st.installed else 'No'}")
                print(f"  Service   : {st.service_path}")
                print(f"  Log File  : {st.log_path}")
            elif action == "run":
                run_daemon_loop()
            return 0

        if args.command == "export":
            _, start_ts, end_ts = resolve_date_range(args.range)
            with EnergyDatabase() as db:
                rows = db.samples(start_ts=start_ts, end_ts=end_ts)
            csv_text = format_csv(rows)
            if args.out:
                out_path = Path(args.out)
                out_path.write_text(csv_text, encoding="utf-8")
                print(f"Exported {len(rows)} samples to {out_path.resolve()}")
            else:
                sys.stdout.write(csv_text)
            return 0

    except Exception as exc:
        if sys.stderr is not None:  # None under pythonw.exe (Windows daemon)
            sys.stderr.write(f"{ANSI.RED}Error:{ANSI.RESET} {exc}\n")
        return 1

    return 0
