from __future__ import annotations

import time
from pathlib import Path

from wattmeter.models import PowerReadError, PowerReading


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _read_int(path: Path) -> int | None:
    txt = _read_text(path)
    if txt is None:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


def read_linux_power(
    charger_efficiency: float = 0.88,
    ac_load_estimate_watts: float = 15.0,
    power_supply_dir: Path = Path("/sys/class/power_supply"),
) -> PowerReading:
    if not power_supply_dir.exists():
        raise PowerReadError("Linux /sys/class/power_supply directory not found.")

    efficiency = min(1.0, max(0.5, charger_efficiency))
    batteries = sorted(power_supply_dir.glob("BAT*"))
    adapters = sorted(
        p for p in power_supply_dir.iterdir()
        if p.name.startswith(("AC", "ADP", "ACAD", "ucsi"))
    )

    external_connected = False
    for ac in adapters:
        if _read_int(ac / "online") == 1:
            external_connected = True
            break

    battery_percent = 0
    is_charging = False
    fully_charged = False
    cycle_count = 0
    voltage_v = 0.0
    battery_signed_w = 0.0

    if batteries:
        bat = batteries[0]
        status = (_read_text(bat / "status") or "").lower()
        is_charging = status == "charging"
        fully_charged = status == "full"
        if status in ("charging", "full", "not charging"):
            external_connected = True

        battery_percent = _read_int(bat / "capacity") or 0
        cycle_count = _read_int(bat / "cycle_count") or 0

        voltage_uv = _read_int(bat / "voltage_now") or 0
        voltage_v = voltage_uv / 1_000_000.0

        power_uw = _read_int(bat / "power_now")
        if power_uw is not None:
            watts = abs(power_uw) / 1_000_000.0
        else:
            current_ua = _read_int(bat / "current_now") or 0
            watts = abs(current_ua) * voltage_v / 1_000_000.0

        if status == "discharging":
            battery_signed_w = -watts
        elif status == "charging":
            battery_signed_w = watts
        else:
            battery_signed_w = 0.0

    battery_charge_w = max(0.0, battery_signed_w)
    battery_discharge_w = max(0.0, -battery_signed_w)
    battery_amperage_a = (battery_signed_w / voltage_v) if voltage_v > 0 else 0.0

    if external_connected:
        system_load_w = max(0.0, ac_load_estimate_watts)
        charger_dc_w = system_load_w + battery_charge_w
        wall_ac_w = charger_dc_w / efficiency if charger_dc_w > 0 else 0.0
        has_direct = False
        source = "linux-sysfs-estimated-ac"
    else:
        system_load_w = battery_discharge_w
        charger_dc_w = 0.0
        wall_ac_w = 0.0
        has_direct = True
        source = "linux-sysfs-battery"

    return PowerReading(
        timestamp=time.time(),
        external_connected=external_connected,
        is_charging=is_charging,
        fully_charged=fully_charged,
        battery_percent=battery_percent,
        cycle_count=cycle_count,
        temperature_celsius=None,
        adapter_rated_watts=None,
        adapter_name="AC Power Adapter" if external_connected else None,
        wall_ac_watts=wall_ac_w,
        charger_dc_watts=charger_dc_w,
        system_load_watts=system_load_w,
        battery_signed_watts=battery_signed_w,
        battery_charge_watts=battery_charge_w,
        battery_discharge_watts=battery_discharge_w,
        battery_voltage_v=voltage_v,
        battery_amperage_a=battery_amperage_a,
        has_direct_wall_telemetry=has_direct,
        telemetry_source=source,
    )
