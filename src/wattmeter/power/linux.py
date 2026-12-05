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


_ADAPTER_TYPES = {"mains", "usb", "usb_c", "usb_pd", "usb_pd_drp", "usb_dcp", "usb_cdp", "usb_aca", "wireless"}


def _supply_type(supply: Path) -> str:
    return (_read_text(supply / "type") or "").lower()


def _is_system_battery(supply: Path) -> bool:
    stype = _supply_type(supply)
    if stype:
        # scope=Device marks peripheral batteries (wireless mice, keyboards, headsets).
        return stype == "battery" and (_read_text(supply / "scope") or "").lower() != "device"
    return supply.name.startswith("BAT")


def _is_adapter(supply: Path) -> bool:
    stype = _supply_type(supply)
    if stype:
        return stype in _ADAPTER_TYPES
    return supply.name.startswith(("AC", "ADP", "ACAD", "ucsi"))


def _battery_watts(bat: Path) -> float:
    power_uw = _read_int(bat / "power_now")
    if power_uw is not None:
        return abs(power_uw) / 1_000_000.0
    current_ua = _read_int(bat / "current_now") or 0
    voltage_uv = _read_int(bat / "voltage_now") or 0
    return abs(current_ua) * (voltage_uv / 1_000_000.0) / 1_000_000.0


def read_linux_power(
    charger_efficiency: float = 0.88,
    ac_load_estimate_watts: float = 15.0,
    power_supply_dir: Path = Path("/sys/class/power_supply"),
    timestamp: float | None = None,
) -> PowerReading:
    if not power_supply_dir.exists():
        raise PowerReadError("Linux /sys/class/power_supply directory not found.")

    efficiency = min(1.0, max(0.5, charger_efficiency))
    supplies = sorted(power_supply_dir.iterdir())
    batteries = [p for p in supplies if _is_system_battery(p)]
    adapters = [p for p in supplies if _is_adapter(p)]

    external_connected = any(_read_int(ac / "online") == 1 for ac in adapters)

    battery_percent = 0
    is_charging = False
    fully_charged = False
    cycle_count = 0
    voltage_v = 0.0
    battery_signed_w = 0.0

    if batteries:
        statuses: list[str] = []
        capacities: list[int] = []
        energy_now = 0
        energy_full = 0
        voltages: list[float] = []

        # Sum across all system batteries (e.g. ThinkPads with BAT0 + BAT1).
        for bat in batteries:
            status = (_read_text(bat / "status") or "").lower()
            statuses.append(status)
            watts = _battery_watts(bat)
            if status == "discharging":
                battery_signed_w -= watts
            elif status == "charging":
                battery_signed_w += watts

            cap = _read_int(bat / "capacity")
            if cap is not None:
                capacities.append(cap)
            for now_name, full_name in (("energy_now", "energy_full"), ("charge_now", "charge_full")):
                now_val = _read_int(bat / now_name)
                full_val = _read_int(bat / full_name)
                if now_val is not None and full_val:
                    energy_now += now_val
                    energy_full += full_val
                    break

            cycle_count = max(cycle_count, _read_int(bat / "cycle_count") or 0)
            v_uv = _read_int(bat / "voltage_now")
            if v_uv:
                voltages.append(v_uv / 1_000_000.0)

        is_charging = "charging" in statuses
        fully_charged = all(st == "full" for st in statuses)
        if any(st in ("charging", "full", "not charging") for st in statuses):
            external_connected = True

        if len(batteries) > 1 and energy_full > 0:
            battery_percent = round(energy_now / energy_full * 100.0)
        elif capacities:
            battery_percent = round(sum(capacities) / len(capacities))
        battery_percent = min(100, max(0, battery_percent))
        voltage_v = (sum(voltages) / len(voltages)) if voltages else 0.0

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
        timestamp=time.time() if timestamp is None else timestamp,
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
