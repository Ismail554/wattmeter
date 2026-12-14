from __future__ import annotations

import csv
import ctypes
import io
import platform
from datetime import datetime, timezone

from wattmeter.billing import BillBreakdown, BillingCalculator
from wattmeter.config import WattMeterConfig
from wattmeter.database import DailyEnergyRow, SampleRow
from wattmeter.models import PowerReading


def enable_windows_ansi() -> None:
    if platform.system().lower() != "windows":
        return
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        if not handle or handle == -1:
            return
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


class ANSI:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    MAGENTA = "\033[35m"
    CLEAR = "\033[2J\033[H"


def format_duration(seconds: float) -> str:
    total = max(0, round(seconds))
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_energy(wh: float) -> str:
    if wh >= 1000.0:
        return f"{wh / 1000.0:.3f} kWh"
    return f"{wh:.2f} Wh"


def progress_bar(value: float, max_value: float, width: int = 18) -> str:
    if max_value <= 0:
        return "░" * width
    ratio = min(1.0, max(0.0, value / max_value))
    filled = round(ratio * width)
    return ("█" * filled) + ("░" * max(0, width - filled))


def format_snapshot(reading: PowerReading, config: WattMeterConfig) -> str:
    calc = BillingCalculator(config)
    hourly_wall = calc.hourly_cost(reading.wall_ac_watts)
    daily_at_current = hourly_wall * 24.0

    lines: list[str] = [
        f"{ANSI.BOLD}{ANSI.CYAN}⚡ WattMeter — Live Device Power{ANSI.RESET}",
        "─" * 56,
    ]

    source_color = ANSI.GREEN if reading.external_connected else ANSI.YELLOW
    lines.append(f"  Power Source   : {source_color}{reading.power_source_label}{ANSI.RESET}")

    if reading.adapter_rated_watts:
        name = f" ({reading.adapter_name})" if reading.adapter_name else ""
        lines.append(f"  Charger        : {reading.adapter_rated_watts}W Adapter{name}")
    elif reading.adapter_name:
        lines.append(f"  Charger        : {reading.adapter_name}")

    temp_str = f"  |  {reading.temperature_celsius:.1f}°C" if reading.temperature_celsius is not None else ""
    cycle_str = f"  ({reading.cycle_count} cycles{temp_str})" if reading.cycle_count or temp_str else ""
    lines.append(f"  Battery        : {reading.battery_percent}%{cycle_str}")
    lines.append("")

    max_scale = max(float(reading.adapter_rated_watts or 65), reading.wall_ac_watts, reading.system_load_watts, 30.0)

    lines.append(
        f"  {ANSI.BOLD}Wall AC Draw   :{ANSI.RESET} {reading.wall_ac_watts:6.2f} W  "
        f"{ANSI.GREEN}{progress_bar(reading.wall_ac_watts, max_scale)}{ANSI.RESET}"
    )
    lines.append(
        f"  Charger DC In  : {reading.charger_dc_watts:6.2f} W  "
        f"{ANSI.CYAN}{progress_bar(reading.charger_dc_watts, max_scale)}{ANSI.RESET}"
    )
    lines.append(
        f"  System Load    : {reading.system_load_watts:6.2f} W  "
        f"{ANSI.MAGENTA}{progress_bar(reading.system_load_watts, max_scale)}{ANSI.RESET}"
    )

    if reading.battery_charge_watts > 0.05:
        lines.append(
            f"  Battery Charge : +{reading.battery_charge_watts:5.2f} W  "
            f"{ANSI.GREEN}{progress_bar(reading.battery_charge_watts, max_scale)}{ANSI.RESET}"
        )
    elif reading.battery_discharge_watts > 0.05:
        lines.append(
            f"  Battery Drain  : -{reading.battery_discharge_watts:5.2f} W  "
            f"{ANSI.YELLOW}{progress_bar(reading.battery_discharge_watts, max_scale)}{ANSI.RESET}"
        )
    else:
        lines.append(f"  Battery Flow   :   0.00 W  {ANSI.DIM}(idle){ANSI.RESET}")

    lines.append("")
    if reading.battery_voltage_v > 0:
        lines.append(
            f"  {ANSI.DIM}Battery V / A  : {reading.battery_voltage_v:.2f} V  /  {reading.battery_amperage_a:+.2f} A{ANSI.RESET}"
        )
    lines.append(
        f"  {ANSI.DIM}Adapter Eff.   : {round(config.charger_efficiency * 100)}%  |  "
        f"Tariff: {config.currency_symbol}{config.rate_per_kwh:.2f}/kWh ({config.currency_code}){ANSI.RESET}"
    )
    lines.append("─" * 56)

    if reading.external_connected:
        lines.append(
            f"  {ANSI.BOLD}Live Cost Rate :{ANSI.RESET} {ANSI.GREEN}{calc.format_currency(hourly_wall)}/hr{ANSI.RESET}  "
            f"({calc.format_currency(daily_at_current)}/day at current draw)"
        )
    else:
        equiv_hourly = calc.hourly_cost(reading.battery_discharge_watts / config.charger_efficiency)
        lines.append(
            f"  {ANSI.BOLD}Live Cost Rate :{ANSI.RESET} {ANSI.YELLOW}{config.currency_symbol}0.00/hr on wall{ANSI.RESET}  "
            f"(~{calc.format_currency(equiv_hourly)}/hr when recharged)"
        )

    if not reading.has_direct_wall_telemetry and reading.external_connected:
        lines.append(
            f"  {ANSI.DIM}Note: AC system load estimated at {config.ac_load_estimate_watts:.1f}W "
            f"(calibrate with: wattmeter config --ac-load <W>).{ANSI.RESET}"
        )

    return "\n".join(lines)


def format_report(
    title: str,
    breakdown: BillBreakdown,
    daily: list[DailyEnergyRow],
    config: WattMeterConfig,
) -> str:
    calc = BillingCalculator(config)
    s = breakdown.summary

    lines: list[str] = [
        f"{ANSI.BOLD}{ANSI.CYAN}⚡ WattMeter — Electricity Report ({title}){ANSI.RESET}",
        "═" * 64,
    ]

    if s.sample_count == 0:
        lines.append("  No energy data recorded for this period yet.")
        lines.append(f"  Run {ANSI.BOLD}wattmeter daemon install{ANSI.RESET} to track electricity in the background,")
        lines.append(f"  or run {ANSI.BOLD}wattmeter live --record{ANSI.RESET} to start logging immediately.")
        return "\n".join(lines)

    lines.append(
        f"  Tracked Time      : {format_duration(s.tracked_seconds)}  "
        f"(AC: {format_duration(s.ac_seconds)} | Battery: {format_duration(s.battery_seconds)})"
    )
    lines.append(
        f"  Tariff Rate       : {config.currency_symbol}{config.rate_per_kwh:.2f} / kWh ({config.currency_code})  |  "
        f"Charger Eff: {round(config.charger_efficiency * 100)}%"
    )
    lines.append("")
    lines.append(f"  {ANSI.BOLD}BILLABLE ELECTRICITY (Wall Outlet){ANSI.RESET}")
    lines.append(f"  Wall AC Energy    : {ANSI.BOLD}{s.wall_ac_kwh:.4f} kWh{ANSI.RESET}  ({format_energy(s.wall_ac_wh)})")
    lines.append(f"  Estimated Bill    : {ANSI.BOLD}{ANSI.GREEN}{calc.format_currency(breakdown.billed_wall_cost)}{ANSI.RESET}")
    if breakdown.projected_monthly_cost is not None and breakdown.projected_monthly_kwh is not None:
        lines.append(
            f"  30-Day Projection : {ANSI.YELLOW}{calc.format_currency(breakdown.projected_monthly_cost)}/month{ANSI.RESET}  "
            f"({breakdown.projected_monthly_kwh:.2f} kWh)"
        )

    lines.append("")
    lines.append(f"  {ANSI.BOLD}CHARGER & BATTERY BREAKDOWN{ANSI.RESET}")
    lines.append(f"  Charger DC Input  : {format_energy(s.charger_dc_wh)}")
    lines.append(f"  Adapter Heat Loss : {format_energy(s.adapter_loss_wh)}  ({calc.format_currency(breakdown.adapter_loss_cost)})")
    lines.append(
        f"  System Load Total : {format_energy(s.system_load_wh)}  "
        f"(avg {s.avg_system_load_watts:.1f} W, peak {s.peak_system_load_watts:.1f} W)"
    )
    lines.append(f"  Battery Charged   : {format_energy(s.battery_charge_wh)}  {ANSI.DIM}(included in Wall AC above){ANSI.RESET}")
    lines.append(
        f"  Battery Discharged: {format_energy(s.battery_discharge_wh)}  "
        f"{ANSI.DIM}(~{calc.format_currency(breakdown.battery_discharge_equivalent_cost)} wall-equiv when recharged){ANSI.RESET}"
    )
    lines.append(f"  Wall AC Power     : avg {s.avg_wall_ac_watts:.1f} W  |  peak {s.peak_wall_ac_watts:.1f} W")

    if daily:
        lines.append("")
        lines.append(f"  {ANSI.BOLD}DAILY BREAKDOWN{ANSI.RESET}")
        # Column widths must match the row f-string below (date is 10 chars + 1 space).
        lines.append("  Date       │ Time    │ Wall AC    │ Battery Out │ Bill")
        lines.append("  ───────────┼─────────┼────────────┼─────────────┼───────────")
        max_wh = max((r.wall_ac_wh for r in daily), default=1.0)
        costs = [calc.format_currency(calc.cost_for_kwh(r.wall_ac_kwh)) for r in daily]
        cost_width = max(len(c) for c in costs)
        for row, cost_str in zip(daily, costs):
            mini = progress_bar(row.wall_ac_wh, max_wh, width=10)
            lines.append(
                f"  {row.day} │ {format_duration(row.tracked_seconds):<7} │ "
                f"{format_energy(row.wall_ac_wh):>10} │ {format_energy(row.battery_discharge_wh):>11} │ "
                f"{cost_str:<{cost_width}} {ANSI.GREEN}{mini}{ANSI.RESET}"
            )

    lines.append("═" * 64)
    return "\n".join(lines)


def format_csv(samples: list[SampleRow]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "timestamp",
            "day",
            "dt_sec",
            "external_connected",
            "is_charging",
            "battery_pct",
            "wall_ac_w",
            "charger_dc_w",
            "system_load_w",
            "battery_charge_w",
            "battery_discharge_w",
            "wall_ac_wh",
            "charger_dc_wh",
            "system_load_wh",
            "battery_charge_wh",
            "battery_discharge_wh",
        ]
    )
    for r in samples:
        iso = datetime.fromtimestamp(r.timestamp, tz=timezone.utc).isoformat()
        writer.writerow(
            [
                iso,
                r.day,
                f"{r.dt_seconds:.2f}",
                1 if r.external_connected else 0,
                1 if r.is_charging else 0,
                r.battery_percent,
                f"{r.wall_ac_watts:.3f}",
                f"{r.charger_dc_watts:.3f}",
                f"{r.system_load_watts:.3f}",
                f"{r.battery_charge_watts:.3f}",
                f"{r.battery_discharge_watts:.3f}",
                f"{r.wall_ac_wh:.6f}",
                f"{r.charger_dc_wh:.6f}",
                f"{r.system_load_wh:.6f}",
                f"{r.battery_charge_wh:.6f}",
                f"{r.battery_discharge_wh:.6f}",
            ]
        )
    return buf.getvalue()
