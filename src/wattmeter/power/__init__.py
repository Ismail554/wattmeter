from __future__ import annotations

import platform

from wattmeter.models import PowerReadError, PowerReading
from wattmeter.power.linux import read_linux_power
from wattmeter.power.macos import read_macos_power
from wattmeter.power.windows import read_windows_power


def read_power(
    charger_efficiency: float = 0.88,
    ac_load_estimate_watts: float = 15.0,
) -> PowerReading:
    system = platform.system().lower()
    if system == "darwin":
        return read_macos_power(charger_efficiency=charger_efficiency)
    if system == "windows":
        return read_windows_power(
            charger_efficiency=charger_efficiency,
            ac_load_estimate_watts=ac_load_estimate_watts,
        )
    if system == "linux":
        return read_linux_power(
            charger_efficiency=charger_efficiency,
            ac_load_estimate_watts=ac_load_estimate_watts,
        )
    raise PowerReadError(f"Unsupported operating system: {platform.system()}")
