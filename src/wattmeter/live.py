from __future__ import annotations

import sys
import time
from datetime import datetime

from wattmeter.billing import BillingCalculator
from wattmeter.config import WattMeterConfig
from wattmeter.daemon import daemon_status
from wattmeter.database import EnergyDatabase
from wattmeter.formatter import ANSI, format_duration, format_energy, format_snapshot
from wattmeter.models import PowerReading
from wattmeter.power import read_power


def run_live_dashboard(
    interval_seconds: int,
    record_to_db: bool,
    config: WattMeterConfig,
) -> None:
    calc = BillingCalculator(config)
    max_gap = config.effective_max_gap_seconds(interval_seconds)

    daemon_note: str | None = None
    if record_to_db:
        try:
            daemon_running = daemon_status().running
        except Exception:
            daemon_running = False
        if daemon_running:
            # Both would write into the same samples table and every Wh would be
            # counted twice in reports, so let the daemon do the recording.
            record_to_db = False
            daemon_note = "Background daemon is already recording; --record ignored to avoid double counting"
    db = EnergyDatabase() if record_to_db else None

    previous: PowerReading | None = None
    session_wall_wh = 0.0
    session_load_wh = 0.0
    session_batt_out_wh = 0.0
    started_at = time.time()

    try:
        sys.stdout.write("\033[?25l")
        sys.stdout.flush()

        while True:
            reading = read_power(
                charger_efficiency=config.charger_efficiency,
                ac_load_estimate_watts=config.ac_load_estimate_watts,
            )

            if previous is not None:
                dt = reading.timestamp - previous.timestamp
                if 0.0 < dt <= max_gap:
                    hours = dt / 3600.0
                    session_wall_wh += ((previous.wall_ac_watts + reading.wall_ac_watts) * 0.5) * hours
                    session_load_wh += ((previous.system_load_watts + reading.system_load_watts) * 0.5) * hours
                    session_batt_out_wh += ((previous.battery_discharge_watts + reading.battery_discharge_watts) * 0.5) * hours

            if db is not None:
                db.record(
                    reading=reading,
                    previous=previous,
                    max_gap_seconds=max_gap,
                )
            previous = reading

            elapsed = time.time() - started_at
            lines = [
                ANSI.CLEAR + format_snapshot(reading, config),
                f"  {ANSI.BOLD}Session ({format_duration(elapsed)}):{ANSI.RESET} "
                f"Wall {format_energy(session_wall_wh)} ({calc.format_currency(calc.cost_for_wh(session_wall_wh))})  |  "
                f"Load {format_energy(session_load_wh)}  |  "
                f"Batt Out {format_energy(session_batt_out_wh)}",
            ]

            if db is not None:
                today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
                today_summary = db.summary(start_ts=today_start)
                today_cost = calc.cost_for_kwh(today_summary.wall_ac_kwh)
                lines.append(
                    f"  {ANSI.BOLD}Today Total  :{ANSI.RESET} "
                    f"Wall {format_energy(today_summary.wall_ac_wh)} "
                    f"({ANSI.GREEN}{calc.format_currency(today_cost)}{ANSI.RESET})"
                )

            if daemon_note:
                mode_note = daemon_note
            else:
                mode_note = "Recording to DB" if record_to_db else "Read-only (pass --record to log)"
            lines.append(
                f"\n  {ANSI.DIM}Refreshing every {interval_seconds}s  •  {mode_note}  •  Press Ctrl+C to quit{ANSI.RESET}"
            )

            sys.stdout.write("\n".join(lines) + "\n")
            sys.stdout.flush()
            time.sleep(max(1, interval_seconds))
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\033[?25h\nStopped.\n")
        sys.stdout.flush()
        if db is not None:
            db.close()
