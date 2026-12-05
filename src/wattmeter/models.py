from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class PowerReading:
    timestamp: float  # Unix epoch seconds
    external_connected: bool
    is_charging: bool
    fully_charged: bool
    battery_percent: int
    cycle_count: int
    temperature_celsius: float | None

    adapter_rated_watts: int | None
    adapter_name: str | None

    wall_ac_watts: float
    charger_dc_watts: float
    system_load_watts: float
    battery_signed_watts: float
    battery_charge_watts: float
    battery_discharge_watts: float

    battery_voltage_v: float
    battery_amperage_a: float

    has_direct_wall_telemetry: bool
    telemetry_source: str

    @property
    def power_source_label(self) -> str:
        if self.external_connected:
            if self.is_charging:
                return "AC Power (Charging)"
            if self.fully_charged:
                return "AC Power (Charged)"
            return "AC Power (Not Charging)"
        return "Battery"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["timestamp_iso"] = datetime.fromtimestamp(
            self.timestamp, tz=timezone.utc
        ).isoformat()
        data["power_source"] = self.power_source_label
        return data


class PowerReadError(RuntimeError):
    """Raised when hardware power telemetry cannot be read."""
