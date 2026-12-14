import sys
import tempfile
import unittest
from pathlib import Path

from wattmeter.power.linux import read_linux_power


def _supply(root: Path, name: str, **files: object) -> None:
    d = root / name
    d.mkdir()
    for key, value in files.items():
        (d / key).write_text(f"{value}\n", encoding="utf-8")


class TestLinuxPowerReader(unittest.TestCase):
    def test_dual_battery_discharge_is_summed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _supply(root, "AC", type="Mains", online=0)
            _supply(root, "BAT0", type="Battery", status="Discharging", capacity=80,
                    power_now=6_000_000, voltage_now=12_000_000,
                    energy_now=40_000_000, energy_full=50_000_000, cycle_count=10)
            _supply(root, "BAT1", type="Battery", status="Discharging", capacity=20,
                    power_now=4_000_000, voltage_now=12_000_000,
                    energy_now=5_000_000, energy_full=25_000_000, cycle_count=30)
            # Wireless mouse battery must be ignored.
            _supply(root, "hid-mouse-battery", type="Battery", scope="Device",
                    status="Discharging", capacity=5, power_now=99_000_000)

            r = read_linux_power(power_supply_dir=root, timestamp=1.0)
            self.assertFalse(r.external_connected)
            self.assertAlmostEqual(r.battery_discharge_watts, 10.0, places=3)
            self.assertAlmostEqual(r.system_load_watts, 10.0, places=3)
            self.assertEqual(r.battery_percent, 60)  # 45 Wh / 75 Wh
            self.assertEqual(r.cycle_count, 30)
            self.assertAlmostEqual(r.battery_amperage_a, -10.0 / 12.0, places=3)

    def test_adapter_detected_by_type_not_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adapter_name = "ucsi-source-psy-USBC000-001" if sys.platform == "win32" else "ucsi-source-psy-USBC000:001"
            _supply(root, adapter_name, type="USB", online=1)
            _supply(root, "CMB0", type="Battery", status="Charging", capacity=50,
                    current_now=2_000_000, voltage_now=15_000_000)

            r = read_linux_power(charger_efficiency=0.9, ac_load_estimate_watts=15.0,
                                 power_supply_dir=root, timestamp=1.0)
            self.assertTrue(r.external_connected)
            self.assertTrue(r.is_charging)
            self.assertAlmostEqual(r.battery_charge_watts, 30.0, places=3)
            self.assertAlmostEqual(r.charger_dc_watts, 45.0, places=3)
            self.assertAlmostEqual(r.wall_ac_watts, 50.0, places=3)

    def test_legacy_names_without_type_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _supply(root, "ADP1", online=1)
            _supply(root, "BAT0", status="Full", capacity=100)
            r = read_linux_power(power_supply_dir=root, timestamp=1.0)
            self.assertTrue(r.external_connected)
            self.assertTrue(r.fully_charged)
            self.assertEqual(r.battery_percent, 100)


if __name__ == "__main__":
    unittest.main()
