from __future__ import annotations

import ctypes
import json
import subprocess
import time
from dataclasses import replace
from typing import Any

from wattmeter.models import PowerReadError, PowerReading

_POWERSHELL_QUERY = r"""
$ErrorActionPreference = 'SilentlyContinue'
$status = Get-CimInstance -Namespace root\wmi -ClassName BatteryStatus | Select-Object -First 1
$full = Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity | Select-Object -First 1
$cycle = Get-CimInstance -Namespace root\wmi -ClassName BatteryCycleCount | Select-Object -First 1
$win32 = Get-CimInstance -ClassName Win32_Battery | Select-Object -First 1
[PSCustomObject]@{
    PowerOnline = if ($status) { [bool]$status.PowerOnline } elseif ($win32) { $win32.BatteryStatus -in @(2,6,7,8,9) } else { $null }
    Charging = if ($status) { [bool]$status.Charging } else { $false }
    Discharging = if ($status) { [bool]$status.Discharging } else { $false }
    ChargeRate = if ($status) { [int64]$status.ChargeRate } else { 0 }
    DischargeRate = if ($status) { [int64]$status.DischargeRate } else { 0 }
    Voltage = if ($status) { [int64]$status.Voltage } else { 0 }
    RemainingCapacity = if ($status) { [int64]$status.RemainingCapacity } else { 0 }
    FullChargedCapacity = if ($full) { [int64]$full.FullChargedCapacity } else { 0 }
    CycleCount = if ($cycle) { [int64]$cycle.CycleCount } else { 0 }
    EstimatedChargeRemaining = if ($win32) { [int]$win32.EstimatedChargeRemaining } else { $null }
    HasWmiBattery = [bool]($null -ne $status)
} | ConvertTo-Json -Compress
"""


def _clean_zero(value: float) -> float:
    return 0.0 if abs(value) < 1e-9 else value


def parse_windows_telemetry(
    data: dict[str, Any],
    charger_efficiency: float = 0.88,
    ac_load_estimate_watts: float = 15.0,
    timestamp: float | None = None,
) -> PowerReading:
    ts = time.time() if timestamp is None else timestamp
    efficiency = min(1.0, max(0.5, charger_efficiency))
    ac_load_est = max(0.0, ac_load_estimate_watts)

    external_connected = bool(data.get("PowerOnline", False))
    is_charging = bool(data.get("Charging", False))
    is_discharging = bool(data.get("Discharging", False))

    # Windows WMI reports ChargeRate & DischargeRate in milliwatts (mW).
    # Some drivers return 0xFFFFFFFF (4294967295) when unknown; filter out bogus values > 500W.
    raw_charge_mw = int(data.get("ChargeRate") or 0)
    raw_discharge_mw = int(data.get("DischargeRate") or 0)
    charge_mw = raw_charge_mw if 0 < raw_charge_mw < 500_000 else 0
    discharge_mw = raw_discharge_mw if 0 < raw_discharge_mw < 500_000 else 0

    raw_voltage_mv = int(data.get("Voltage") or 0)
    voltage_v = (raw_voltage_mv / 1000.0) if 0 < raw_voltage_mv < 100_000 else 0.0

    rem_cap = int(data.get("RemainingCapacity") or 0)
    full_cap = int(data.get("FullChargedCapacity") or 0)
    est_pct = data.get("EstimatedChargeRemaining")

    if est_pct is not None:
        battery_percent = min(100, max(0, int(est_pct)))
    elif full_cap > 0 and rem_cap >= 0:
        battery_percent = min(100, max(0, round((rem_cap / full_cap) * 100.0)))
    else:
        battery_percent = 0

    fully_charged = external_connected and not is_charging and battery_percent >= 99
    cycle_count = max(0, int(data.get("CycleCount") or 0))

    battery_charge_w = charge_mw / 1000.0 if (is_charging or charge_mw > 0) else 0.0
    battery_discharge_w = discharge_mw / 1000.0 if (is_discharging or (not external_connected and discharge_mw > 0)) else 0.0
    battery_signed_w = battery_charge_w - battery_discharge_w
    battery_amperage_a = (battery_signed_w / voltage_v) if voltage_v > 0 else 0.0

    if external_connected:
        # Windows laptops expose exact battery ChargeRate, but rarely expose direct AC adapter SystemPowerIn.
        # Combine calibrated system AC load with exact battery charge rate.
        system_load_w = ac_load_est
        charger_dc_w = system_load_w + battery_charge_w
        wall_ac_w = charger_dc_w / efficiency if charger_dc_w > 0 else 0.0
        has_direct_wall = False
        source = "windows-wmi-estimated-ac"
    else:
        system_load_w = battery_discharge_w
        charger_dc_w = 0.0
        wall_ac_w = 0.0
        has_direct_wall = True  # On battery, DischargeRate is directly measured from hardware
        source = "windows-wmi-battery"

    return PowerReading(
        timestamp=ts,
        external_connected=external_connected,
        is_charging=is_charging,
        fully_charged=fully_charged,
        battery_percent=battery_percent,
        cycle_count=cycle_count,
        temperature_celsius=None,
        adapter_rated_watts=None,
        adapter_name="AC Power Adapter" if external_connected else None,
        wall_ac_watts=_clean_zero(wall_ac_w),
        charger_dc_watts=_clean_zero(charger_dc_w),
        system_load_watts=_clean_zero(system_load_w),
        battery_signed_watts=_clean_zero(battery_signed_w),
        battery_charge_watts=_clean_zero(battery_charge_w),
        battery_discharge_watts=_clean_zero(battery_discharge_w),
        battery_voltage_v=_clean_zero(voltage_v),
        battery_amperage_a=_clean_zero(battery_amperage_a),
        has_direct_wall_telemetry=has_direct_wall,
        telemetry_source=source,
    )


def _read_win32_fallback(
    charger_efficiency: float,
    ac_load_estimate_watts: float,
) -> PowerReading:
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            # BYTE is unsigned; with c_byte the "unknown" value 255 reads as -1,
            # which made BatteryFlag look like "charging" and the percent negative.
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    status = SYSTEM_POWER_STATUS()
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    if not kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        raise PowerReadError("Windows GetSystemPowerStatus failed.")

    ac_online = status.ACLineStatus == 1
    pct = status.BatteryLifePercent if status.BatteryLifePercent <= 100 else 0
    battery_flag_known = status.BatteryFlag != 255
    charging = battery_flag_known and bool(status.BatteryFlag & 8)

    data = {
        "PowerOnline": ac_online,
        "Charging": charging,
        "Discharging": not ac_online,
        "ChargeRate": 0,
        "DischargeRate": 0,
        "Voltage": 0,
        "EstimatedChargeRemaining": pct,
        "CycleCount": 0,
    }
    reading = parse_windows_telemetry(
        data,
        charger_efficiency=charger_efficiency,
        ac_load_estimate_watts=ac_load_estimate_watts,
    )
    return replace(
        reading,
        has_direct_wall_telemetry=False,
        telemetry_source="windows-win32-fallback",
    )


def read_windows_power(
    charger_efficiency: float = 0.88,
    ac_load_estimate_watts: float = 15.0,
) -> PowerReading:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _POWERSHELL_QUERY,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=creation_flags,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            payload = json.loads(proc.stdout.strip())
            if payload.get("PowerOnline") is not None:
                return parse_windows_telemetry(
                    payload,
                    charger_efficiency=charger_efficiency,
                    ac_load_estimate_watts=ac_load_estimate_watts,
                )
    except Exception:
        pass

    return _read_win32_fallback(
        charger_efficiency=charger_efficiency,
        ac_load_estimate_watts=ac_load_estimate_watts,
    )
