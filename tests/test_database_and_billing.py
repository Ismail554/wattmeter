import tempfile
import unittest
from pathlib import Path

from wattmeter.billing import BillingCalculator
from wattmeter.config import WattMeterConfig
from wattmeter.database import EnergyDatabase
from wattmeter.models import PowerReading


def _make_reading(
    ts: float,
    ac: bool,
    wall_w: float,
    dc_w: float,
    load_w: float,
    batt_chg_w: float,
    batt_dis_w: float,
) -> PowerReading:
    return PowerReading(
        timestamp=ts,
        external_connected=ac,
        is_charging=batt_chg_w > 0,
        fully_charged=False,
        battery_percent=80,
        cycle_count=100,
        temperature_celsius=30.0,
        adapter_rated_watts=67 if ac else None,
        adapter_name="67W USB-C" if ac else None,
        wall_ac_watts=wall_w,
        charger_dc_watts=dc_w,
        system_load_watts=load_w,
        battery_signed_watts=batt_chg_w - batt_dis_w,
        battery_charge_watts=batt_chg_w,
        battery_discharge_watts=batt_dis_w,
        battery_voltage_v=12.0,
        battery_amperage_a=1.0,
        has_direct_wall_telemetry=True,
        telemetry_source="test",
    )


class TestDatabaseAndBilling(unittest.TestCase):
    def test_integration_and_sleep_gap_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            with EnergyDatabase(db_path) as db:
                t0 = 1_700_000_000.0
                t1 = t0 + 36.0  # 0.01 h on AC
                t2 = t1 + 3600.0  # 1 h sleep gap (> 60s -> must integrate 0 Wh)
                t3 = t2 + 36.0  # 0.01 h on battery

                r0 = _make_reading(t0, True, 50.0, 44.0, 14.0, 30.0, 0.0)
                r1 = _make_reading(t1, True, 50.0, 44.0, 14.0, 30.0, 0.0)
                r2 = _make_reading(t2, False, 0.0, 0.0, 10.0, 0.0, 10.0)
                r3 = _make_reading(t3, False, 0.0, 0.0, 10.0, 0.0, 10.0)

                db.record(r0, previous=None, max_gap_seconds=60.0)
                db.record(r1, previous=r0, max_gap_seconds=60.0)
                db.record(r2, previous=r1, max_gap_seconds=60.0)
                db.record(r3, previous=r2, max_gap_seconds=60.0)

                s = db.summary()
                self.assertEqual(s.sample_count, 4)
                self.assertAlmostEqual(s.tracked_seconds, 72.0, places=2)
                self.assertAlmostEqual(s.ac_seconds, 36.0, places=2)
                self.assertAlmostEqual(s.battery_seconds, 36.0, places=2)
                self.assertAlmostEqual(s.wall_ac_wh, 0.50, places=4)
                self.assertAlmostEqual(s.charger_dc_wh, 0.44, places=4)
                self.assertAlmostEqual(s.battery_charge_wh, 0.30, places=4)
                self.assertAlmostEqual(s.battery_discharge_wh, 0.10, places=4)

                daily = db.daily_breakdown()
                self.assertEqual(len(daily), 1)
                self.assertAlmostEqual(daily[0].wall_ac_wh, 0.50, places=4)

    def test_billing_calculator(self) -> None:
        cfg = WattMeterConfig(
            rate_per_kwh=10.0,
            currency_code="BDT",
            currency_symbol="৳",
            charger_efficiency=0.88,
        )
        calc = BillingCalculator(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bill.db"
            with EnergyDatabase(db_path) as db:
                # 1 hour at 100W wall AC -> 100 Wh = 0.1 kWh -> ৳1.00
                t0 = 1_700_000_000.0
                prev = _make_reading(t0, True, 100.0, 88.0, 88.0, 0.0, 0.0)
                db.record(prev, previous=None, max_gap_seconds=60.0)
                for i in range(1, 61):
                    cur = _make_reading(t0 + i * 60.0, True, 100.0, 88.0, 88.0, 0.0, 0.0)
                    db.record(cur, previous=prev, max_gap_seconds=60.0)
                    prev = cur

                summary = db.summary()
                bill = calc.calculate(summary, active_day_count=1)
                self.assertAlmostEqual(bill.billed_wall_cost, 1.0, places=3)
                self.assertAlmostEqual(bill.projected_monthly_cost or 0.0, 30.0, places=3)
                self.assertEqual(calc.format_currency(bill.billed_wall_cost), "৳1.00")


if __name__ == "__main__":
    unittest.main()
