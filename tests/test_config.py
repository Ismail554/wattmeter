import tempfile
import unittest
from pathlib import Path

from wattmeter.config import WattMeterConfig


class TestConfig(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            saved = WattMeterConfig(
                rate_per_kwh=8.5,
                currency_code="BDT",
                currency_symbol="৳",
                charger_efficiency=0.90,
                sample_interval_seconds=15,
                max_integration_gap_seconds=90,
                ac_load_estimate_watts=18.0,
            )
            saved.save(cfg_path)
            loaded = WattMeterConfig.load(cfg_path)
            self.assertEqual(saved, loaded)


if __name__ == "__main__":
    unittest.main()
