from __future__ import annotations

import plistlib
import subprocess
import time
from typing import Any

from wattmeter.models import PowerReadError, PowerReading


def _to_signed_int64(value: Any) -> int | None:
    if value is None:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    if n >= (1 << 63):
        n -= 1 << 64
    return n


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _clean_zero(value: float) -> float:
    return 0.0 if abs(value) < 1e-9 else value


def parse_macos_properties(
    props: dict[str, Any],
    charger_efficiency: float = 0.88,
    timestamp: float | None = None,
) -> PowerReading:
    ts = time.time() if timestamp is None else timestamp
    efficiency = min(1.0, max(0.5, charger_efficiency))

    external_connected = bool(props.get("ExternalConnected", False))
    is_charging = bool(props.get("IsCharging", False))
    fully_charged = bool(props.get("FullyCharged", False))

    current_cap = _to_int(props.get("CurrentCapacity")) or 0
    max_cap = _to_int(props.get("MaxCapacity")) or 100
    if max_cap > 0 and max_cap != 100:
        battery_percent = min(100, max(0, round((current_cap / max_cap) * 100.0)))
    else:
        battery_percent = min(100, max(0, current_cap))

    cycle_count = _to_int(props.get("CycleCount")) or 0

    temp_raw = _to_float(props.get("Temperature"))
    temperature_celsius: float | None = None
    if temp_raw is not None:
        if temp_raw > 1000:
            temperature_celsius = temp_raw / 100.0
        elif temp_raw > 100:
            temperature_celsius = temp_raw / 10.0
        else:
            temperature_celsius = temp_raw

    voltage_mv = _to_float(props.get("Voltage")) or 0.0
    amperage_ma = float(_to_signed_int64(props.get("InstantAmperage")) or 0)
    battery_voltage_v = voltage_mv / 1000.0
    battery_amperage_a = amperage_ma / 1000.0

    adapter_details = props.get("AdapterDetails")
    if not isinstance(adapter_details, dict):
        adapter_details = {}
    adapter_rated_watts = _to_int(adapter_details.get("Watts"))
    adapter_name = adapter_details.get("Name") or adapter_details.get("Description")
    if adapter_name is not None:
        adapter_name = str(adapter_name)
    adapter_voltage_mv = _to_float(adapter_details.get("AdapterVoltage")) or 0.0
    adapter_current_ma = _to_float(adapter_details.get("Current")) or 0.0

    telemetry = props.get("PowerTelemetryData")
    if not isinstance(telemetry, dict):
        telemetry = {}
    has_telemetry = len(telemetry) > 0

    sys_power_in_mw = _to_float(telemetry.get("SystemPowerIn"))
    sys_load_mw = _to_float(telemetry.get("SystemLoad"))
    batt_power_mw_raw = _to_signed_int64(telemetry.get("BatteryPower"))
    batt_power_mw = float(batt_power_mw_raw) if batt_power_mw_raw is not None else None
    sys_voltage_in_mv = _to_float(telemetry.get("SystemVoltageIn")) or 0.0
    sys_current_in_ma = _to_float(telemetry.get("SystemCurrentIn")) or 0.0

    # 1. Battery power (signed: + charging, - discharging)
    if batt_power_mw is not None:
        battery_signed_w = batt_power_mw / 1000.0
    else:
        battery_signed_w = battery_voltage_v * battery_amperage_a

    battery_charge_w = _clean_zero(battery_signed_w if battery_signed_w > 0 else 0.0)
    battery_discharge_w = _clean_zero(-battery_signed_w if battery_signed_w < 0 else 0.0)

    # 2. Charger DC input watts
    if external_connected:
        if sys_power_in_mw is not None and sys_power_in_mw > 0:
            charger_dc_w = sys_power_in_mw / 1000.0
        elif sys_voltage_in_mv > 0 and sys_current_in_ma > 0:
            charger_dc_w = (sys_voltage_in_mv * sys_current_in_ma) / 1_000_000.0
        elif sys_load_mw is not None and sys_load_mw > 0:
            charger_dc_w = max(0.0, (sys_load_mw / 1000.0) + battery_signed_w)
        elif adapter_voltage_mv > 0 and adapter_current_ma > 0:
            charger_dc_w = (adapter_voltage_mv * adapter_current_ma) / 1_000_000.0
        else:
            charger_dc_w = battery_charge_w
    else:
        charger_dc_w = 0.0

    # 3. System load watts
    if sys_load_mw is not None and sys_load_mw > 0:
        system_load_w = sys_load_mw / 1000.0
    elif external_connected:
        system_load_w = max(0.0, charger_dc_w - battery_signed_w)
    else:
        system_load_w = battery_discharge_w

    # 4. Wall AC watts
    wall_ac_w = (charger_dc_w / efficiency) if (external_connected and charger_dc_w > 0) else 0.0

    source = "macos-ioreg-telemetry" if has_telemetry else "macos-ioreg-battery"

    return PowerReading(
        timestamp=ts,
        external_connected=external_connected,
        is_charging=is_charging,
        fully_charged=fully_charged,
        battery_percent=battery_percent,
        cycle_count=cycle_count,
        temperature_celsius=temperature_celsius,
        adapter_rated_watts=adapter_rated_watts,
        adapter_name=adapter_name,
        wall_ac_watts=_clean_zero(wall_ac_w),
        charger_dc_watts=_clean_zero(charger_dc_w),
        system_load_watts=_clean_zero(system_load_w),
        battery_signed_watts=_clean_zero(battery_signed_w),
        battery_charge_watts=battery_charge_w,
        battery_discharge_watts=battery_discharge_w,
        battery_voltage_v=_clean_zero(battery_voltage_v),
        battery_amperage_a=_clean_zero(battery_amperage_a),
        has_direct_wall_telemetry=has_telemetry,
        telemetry_source=source,
    )


def _find_battery_dict(node: Any) -> dict[str, Any] | None:
    if isinstance(node, dict):
        if "ExternalConnected" in node or "PowerTelemetryData" in node or "Voltage" in node:
            return node
        for key in ("IORegistryEntryChildren",):
            children = node.get(key)
            if isinstance(children, list):
                for child in children:
                    found = _find_battery_dict(child)
                    if found:
                        return found
    elif isinstance(node, list):
        for item in node:
            found = _find_battery_dict(item)
            if found:
                return found
    return None


def read_macos_power(charger_efficiency: float = 0.88) -> PowerReading:
    try:
        proc = subprocess.run(
            ["/usr/sbin/ioreg", "-rw0", "-a", "-c", "AppleSmartBattery"],
            capture_output=True,
            check=True,
            timeout=5,
        )
    except Exception as exc:
        raise PowerReadError(f"Failed to query macOS AppleSmartBattery via ioreg: {exc}") from exc

    if not proc.stdout.strip():
        raise PowerReadError("AppleSmartBattery returned no data (no battery or restricted access).")

    try:
        parsed = plistlib.loads(proc.stdout)
    except Exception as exc:
        raise PowerReadError(f"Failed to parse ioreg plist output: {exc}") from exc

    props = _find_battery_dict(parsed)
    if not props:
        raise PowerReadError("Could not locate AppleSmartBattery properties in ioreg output.")

    return parse_macos_properties(props, charger_efficiency=charger_efficiency)
