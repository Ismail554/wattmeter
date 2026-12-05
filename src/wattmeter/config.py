from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def get_config_dir() -> Path:
    if platform.system().lower() == "windows":
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / "wattmeter"
    return Path.home() / ".config" / "wattmeter"


def get_data_dir() -> Path:
    if platform.system().lower() == "windows":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "wattmeter"
    return Path.home() / ".local" / "share" / "wattmeter"


def get_config_file() -> Path:
    return get_config_dir() / "config.json"


def get_database_file() -> Path:
    return get_data_dir() / "wattmeter.db"


def get_log_file() -> Path:
    return get_data_dir() / "daemon.log"


@dataclass
class WattMeterConfig:
    rate_per_kwh: float = 0.15
    currency_code: str = "USD"
    currency_symbol: str = "$"
    charger_efficiency: float = 0.88
    sample_interval_seconds: int = 10
    max_integration_gap_seconds: int = 60
    ac_load_estimate_watts: float = 15.0

    def __post_init__(self) -> None:
        self.rate_per_kwh = max(0.0, float(self.rate_per_kwh))
        self.currency_code = str(self.currency_code).upper()
        self.currency_symbol = str(self.currency_symbol)
        eff = float(self.charger_efficiency)
        if eff > 1.0:
            eff /= 100.0
        self.charger_efficiency = min(1.0, max(0.5, eff))
        self.sample_interval_seconds = max(1, int(self.sample_interval_seconds))
        self.max_integration_gap_seconds = max(10, int(self.max_integration_gap_seconds))
        self.ac_load_estimate_watts = max(0.0, float(self.ac_load_estimate_watts))

    def effective_max_gap_seconds(self, interval_seconds: float | None = None) -> float:
        """Largest gap between two samples that is still integrated as energy.

        The configured gap must always exceed the sampling interval, otherwise every
        sample would be treated as a sleep gap and nothing would ever be recorded
        (e.g. ``--interval 120`` with the default 60 s gap).
        """
        interval = float(interval_seconds if interval_seconds is not None else self.sample_interval_seconds)
        return max(float(self.max_integration_gap_seconds), interval * 2.0 + 5.0)

    def to_json_dict(self) -> dict[str, Any]:
        # Keeps camelCase keys compatible with existing ~/.config/wattmeter/config.json
        return {
            "acLoadEstimateWatts": self.ac_load_estimate_watts,
            "chargerEfficiency": self.charger_efficiency,
            "currencyCode": self.currency_code,
            "currencySymbol": self.currency_symbol,
            "maxIntegrationGapSeconds": self.max_integration_gap_seconds,
            "ratePerKWh": self.rate_per_kwh,
            "sampleIntervalSeconds": self.sample_interval_seconds,
        }

    @classmethod
    def from_json_dict(cls, data: dict[str, Any]) -> WattMeterConfig:
        return cls(
            rate_per_kwh=data.get("ratePerKWh", 0.15),
            currency_code=data.get("currencyCode", "USD"),
            currency_symbol=data.get("currencySymbol", "$"),
            charger_efficiency=data.get("chargerEfficiency", 0.88),
            sample_interval_seconds=data.get("sampleIntervalSeconds", 10),
            max_integration_gap_seconds=data.get("maxIntegrationGapSeconds", 60),
            ac_load_estimate_watts=data.get("acLoadEstimateWatts", 15.0),
        )

    @classmethod
    def load(cls, path: Path | None = None) -> WattMeterConfig:
        target = path or get_config_file()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return cls.from_json_dict(raw)
        except Exception:
            pass
        return cls()

    def save(self, path: Path | None = None) -> Path:
        target = path or get_config_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.to_json_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp.replace(target)
        return target
