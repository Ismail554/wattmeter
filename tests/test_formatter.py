import re
import unittest

from wattmeter.billing import BillingCalculator
from wattmeter.config import WattMeterConfig
from wattmeter.database import DailyEnergyRow, EnergySummary
from wattmeter.formatter import format_report

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _summary() -> EnergySummary:
    return EnergySummary(
        sample_count=10, tracked_seconds=7200, ac_seconds=3600, battery_seconds=3600,
        wall_ac_wh=200.0, charger_dc_wh=176.0, system_load_wh=150.0,
        battery_charge_wh=40.0, battery_discharge_wh=30.0,
        avg_wall_ac_watts=40.0, peak_wall_ac_watts=60.0,
        avg_system_load_watts=14.0, peak_system_load_watts=30.0,
        first_timestamp=0.0, last_timestamp=7200.0,
    )


class TestReportFormatting(unittest.TestCase):
    def test_daily_table_columns_line_up(self) -> None:
        cfg = WattMeterConfig(rate_per_kwh=0.16)
        daily = [
            DailyEnergyRow("2026-12-01", 5, 36000, 160.0, 140.0, 120.0, 20.0, 25.0),
            DailyEnergyRow("2026-12-02", 5, 2880, 30.0, 26.0, 20.0, 5.0, 0.0),  # sub-cent bill
        ]
        breakdown = BillingCalculator(cfg).calculate(_summary(), active_day_count=2)
        text = ANSI_RE.sub("", format_report("Test", breakdown, daily, cfg))

        lines = text.splitlines()
        start = next(i for i, ln in enumerate(lines) if "Date" in ln and "│" in ln)
        table = lines[start:start + 2 + len(daily)]

        def seps(line: str) -> list[int]:
            return [i for i, ch in enumerate(line) if ch in "│┼"]

        expected = seps(table[0])
        self.assertEqual(len(expected), 4)
        for line in table[1:]:
            self.assertEqual(seps(line), expected, line)

        # Mini bars start in the same column even when bill strings differ in length.
        bar_cols = {ln.index(next(ch for ch in ln if ch in "█░")) for ln in table[2:]}
        self.assertEqual(len(bar_cols), 1)

    def test_no_samples_shows_getting_started_hint(self) -> None:
        cfg = WattMeterConfig()
        empty = EnergySummary(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, None, None)
        breakdown = BillingCalculator(cfg).calculate(empty)
        text = ANSI_RE.sub("", format_report("Today", breakdown, [], cfg))
        self.assertIn("No energy data recorded", text)
        self.assertIn("wattmeter daemon install", text)
        self.assertNotIn("DAILY BREAKDOWN", text)

    def test_empty_daily_list_omits_table(self) -> None:
        cfg = WattMeterConfig()
        breakdown = BillingCalculator(cfg).calculate(_summary(), active_day_count=0)
        text = ANSI_RE.sub("", format_report("Today", breakdown, [], cfg))
        self.assertIn("BILLABLE ELECTRICITY", text)
        self.assertNotIn("DAILY BREAKDOWN", text)

    def test_zero_energy_day_renders_empty_bar(self) -> None:
        cfg = WattMeterConfig()
        daily = [DailyEnergyRow("2026-12-01", 1, 0, 0.0, 0.0, 0.0, 0.0, 0.0)]
        breakdown = BillingCalculator(cfg).calculate(_summary(), active_day_count=1)
        text = ANSI_RE.sub("", format_report("Day", breakdown, daily, cfg))
        row = next(ln for ln in text.splitlines() if ln.strip().startswith("2026-12-01"))
        self.assertIn("$0.00", row)
        self.assertIn("░" * 10, row)
        self.assertNotIn("█", row)

    def test_largest_day_gets_full_bar(self) -> None:
        cfg = WattMeterConfig()
        daily = [
            DailyEnergyRow("2026-12-01", 1, 86400, 1500.0, 0, 0, 0, 0),  # kWh-scale day
            DailyEnergyRow("2026-12-02", 1, 60, 0.01, 0, 0, 0, 0),
        ]
        breakdown = BillingCalculator(cfg).calculate(_summary(), active_day_count=2)
        text = ANSI_RE.sub("", format_report("Range", breakdown, daily, cfg))
        rows = [ln for ln in text.splitlines() if ln.strip().startswith("2026-12-0")]
        self.assertIn("█" * 10, rows[0])
        self.assertIn("1.500 kWh", rows[0])
        self.assertIn("24h 00m", rows[0])


if __name__ == "__main__":
    unittest.main()
