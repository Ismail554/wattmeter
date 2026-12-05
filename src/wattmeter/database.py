from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from wattmeter.config import get_database_file
from wattmeter.models import PowerReading


@dataclass(frozen=True)
class EnergySummary:
    sample_count: int
    tracked_seconds: float
    ac_seconds: float
    battery_seconds: float
    wall_ac_wh: float
    charger_dc_wh: float
    system_load_wh: float
    battery_charge_wh: float
    battery_discharge_wh: float
    avg_wall_ac_watts: float
    peak_wall_ac_watts: float
    avg_system_load_watts: float
    peak_system_load_watts: float
    first_timestamp: float | None
    last_timestamp: float | None

    @property
    def wall_ac_kwh(self) -> float:
        return self.wall_ac_wh / 1000.0

    @property
    def charger_dc_kwh(self) -> float:
        return self.charger_dc_wh / 1000.0

    @property
    def system_load_kwh(self) -> float:
        return self.system_load_wh / 1000.0

    @property
    def battery_charge_kwh(self) -> float:
        return self.battery_charge_wh / 1000.0

    @property
    def battery_discharge_kwh(self) -> float:
        return self.battery_discharge_wh / 1000.0

    @property
    def adapter_loss_wh(self) -> float:
        return max(0.0, self.wall_ac_wh - self.charger_dc_wh)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DailyEnergyRow:
    day: str
    sample_count: int
    tracked_seconds: float
    wall_ac_wh: float
    charger_dc_wh: float
    system_load_wh: float
    battery_charge_wh: float
    battery_discharge_wh: float

    @property
    def wall_ac_kwh(self) -> float:
        return self.wall_ac_wh / 1000.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SampleRow:
    timestamp: float
    day: str
    dt_seconds: float
    external_connected: bool
    is_charging: bool
    battery_percent: int
    wall_ac_watts: float
    charger_dc_watts: float
    system_load_watts: float
    battery_charge_watts: float
    battery_discharge_watts: float
    wall_ac_wh: float
    charger_dc_wh: float
    system_load_wh: float
    battery_charge_wh: float
    battery_discharge_wh: float


class EnergyDatabase:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or get_database_file()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), timeout=5.0)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self._migrate()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> EnergyDatabase:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                day TEXT NOT NULL,
                dt_sec REAL NOT NULL,
                external_connected INTEGER NOT NULL,
                is_charging INTEGER NOT NULL,
                battery_pct INTEGER NOT NULL,
                wall_ac_w REAL NOT NULL,
                charger_dc_w REAL NOT NULL,
                system_load_w REAL NOT NULL,
                battery_charge_w REAL NOT NULL,
                battery_discharge_w REAL NOT NULL,
                wall_ac_wh REAL NOT NULL,
                charger_dc_wh REAL NOT NULL,
                system_load_wh REAL NOT NULL,
                battery_charge_wh REAL NOT NULL,
                battery_discharge_wh REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts);
            CREATE INDEX IF NOT EXISTS idx_samples_day ON samples(day);
            """
        )
        self._conn.commit()

    @staticmethod
    def day_string(timestamp: float) -> str:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")

    def record(
        self,
        reading: PowerReading,
        previous: PowerReading | None = None,
        max_gap_seconds: float = 60.0,
    ) -> None:
        dt = 0.0
        wall_ac_wh = 0.0
        charger_dc_wh = 0.0
        system_load_wh = 0.0
        battery_charge_wh = 0.0
        battery_discharge_wh = 0.0

        if previous is not None:
            raw_dt = reading.timestamp - previous.timestamp
            if 0.0 < raw_dt <= max_gap_seconds:
                dt = raw_dt
                hours = dt / 3600.0
                wall_ac_wh = ((previous.wall_ac_watts + reading.wall_ac_watts) * 0.5) * hours
                charger_dc_wh = ((previous.charger_dc_watts + reading.charger_dc_watts) * 0.5) * hours
                system_load_wh = ((previous.system_load_watts + reading.system_load_watts) * 0.5) * hours
                battery_charge_wh = ((previous.battery_charge_watts + reading.battery_charge_watts) * 0.5) * hours
                battery_discharge_wh = ((previous.battery_discharge_watts + reading.battery_discharge_watts) * 0.5) * hours

        day = self.day_string(reading.timestamp)
        self._conn.execute(
            """
            INSERT INTO samples (
                ts, day, dt_sec, external_connected, is_charging, battery_pct,
                wall_ac_w, charger_dc_w, system_load_w, battery_charge_w, battery_discharge_w,
                wall_ac_wh, charger_dc_wh, system_load_wh, battery_charge_wh, battery_discharge_wh
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                reading.timestamp,
                day,
                dt,
                1 if reading.external_connected else 0,
                1 if reading.is_charging else 0,
                reading.battery_percent,
                reading.wall_ac_watts,
                reading.charger_dc_watts,
                reading.system_load_watts,
                reading.battery_charge_watts,
                reading.battery_discharge_watts,
                wall_ac_wh,
                charger_dc_wh,
                system_load_wh,
                battery_charge_wh,
                battery_discharge_wh,
            ),
        )
        self._conn.commit()

    def _where_clause(
        self, start_ts: float | None, end_ts: float | None
    ) -> tuple[str, list[float]]:
        clauses: list[str] = []
        params: list[float] = []
        if start_ts is not None:
            clauses.append("ts >= ?")
            params.append(start_ts)
        if end_ts is not None:
            clauses.append("ts < ?")
            params.append(end_ts)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where, params

    def summary(
        self, start_ts: float | None = None, end_ts: float | None = None
    ) -> EnergySummary:
        where, params = self._where_clause(start_ts, end_ts)
        row = self._conn.execute(
            f"""
            SELECT
                COUNT(*),
                COALESCE(SUM(dt_sec), 0),
                COALESCE(SUM(CASE WHEN external_connected = 1 THEN dt_sec ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN external_connected = 0 THEN dt_sec ELSE 0 END), 0),
                COALESCE(SUM(wall_ac_wh), 0),
                COALESCE(SUM(charger_dc_wh), 0),
                COALESCE(SUM(system_load_wh), 0),
                COALESCE(SUM(battery_charge_wh), 0),
                COALESCE(SUM(battery_discharge_wh), 0),
                COALESCE(AVG(CASE WHEN external_connected = 1 THEN wall_ac_w END), 0),
                COALESCE(MAX(wall_ac_w), 0),
                COALESCE(AVG(system_load_w), 0),
                COALESCE(MAX(system_load_w), 0),
                MIN(ts),
                MAX(ts)
            FROM samples
            {where};
            """,
            params,
        ).fetchone()

        if not row:
            return EnergySummary(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, None, None)

        return EnergySummary(
            sample_count=int(row[0]),
            tracked_seconds=float(row[1]),
            ac_seconds=float(row[2]),
            battery_seconds=float(row[3]),
            wall_ac_wh=float(row[4]),
            charger_dc_wh=float(row[5]),
            system_load_wh=float(row[6]),
            battery_charge_wh=float(row[7]),
            battery_discharge_wh=float(row[8]),
            avg_wall_ac_watts=float(row[9]),
            peak_wall_ac_watts=float(row[10]),
            avg_system_load_watts=float(row[11]),
            peak_system_load_watts=float(row[12]),
            first_timestamp=float(row[13]) if row[13] is not None else None,
            last_timestamp=float(row[14]) if row[14] is not None else None,
        )

    def daily_breakdown(
        self, start_ts: float | None = None, end_ts: float | None = None
    ) -> list[DailyEnergyRow]:
        where, params = self._where_clause(start_ts, end_ts)
        rows = self._conn.execute(
            f"""
            SELECT
                day,
                COUNT(*),
                COALESCE(SUM(dt_sec), 0),
                COALESCE(SUM(wall_ac_wh), 0),
                COALESCE(SUM(charger_dc_wh), 0),
                COALESCE(SUM(system_load_wh), 0),
                COALESCE(SUM(battery_charge_wh), 0),
                COALESCE(SUM(battery_discharge_wh), 0)
            FROM samples
            {where}
            GROUP BY day
            ORDER BY day ASC;
            """,
            params,
        ).fetchall()

        return [
            DailyEnergyRow(
                day=str(r[0]),
                sample_count=int(r[1]),
                tracked_seconds=float(r[2]),
                wall_ac_wh=float(r[3]),
                charger_dc_wh=float(r[4]),
                system_load_wh=float(r[5]),
                battery_charge_wh=float(r[6]),
                battery_discharge_wh=float(r[7]),
            )
            for r in rows
        ]

    def samples(
        self, start_ts: float | None = None, end_ts: float | None = None
    ) -> list[SampleRow]:
        where, params = self._where_clause(start_ts, end_ts)
        rows = self._conn.execute(
            f"""
            SELECT
                ts, day, dt_sec, external_connected, is_charging, battery_pct,
                wall_ac_w, charger_dc_w, system_load_w, battery_charge_w, battery_discharge_w,
                wall_ac_wh, charger_dc_wh, system_load_wh, battery_charge_wh, battery_discharge_wh
            FROM samples
            {where}
            ORDER BY ts ASC;
            """,
            params,
        ).fetchall()

        return [
            SampleRow(
                timestamp=float(r[0]),
                day=str(r[1]),
                dt_seconds=float(r[2]),
                external_connected=bool(r[3]),
                is_charging=bool(r[4]),
                battery_percent=int(r[5]),
                wall_ac_watts=float(r[6]),
                charger_dc_watts=float(r[7]),
                system_load_watts=float(r[8]),
                battery_charge_watts=float(r[9]),
                battery_discharge_watts=float(r[10]),
                wall_ac_wh=float(r[11]),
                charger_dc_wh=float(r[12]),
                system_load_wh=float(r[13]),
                battery_charge_wh=float(r[14]),
                battery_discharge_wh=float(r[15]),
            )
            for r in rows
        ]
