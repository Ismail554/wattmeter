import unittest

from wattmeter.power.windows import parse_windows_telemetry


class TestWindowsPowerParser(unittest.TestCase):
    def test_windows_charging_on_ac(self) -> None:
        payload = {
            "PowerOnline": True,
            "Charging": True,
            "Discharging": False,
            "ChargeRate": 29000,  # 29.0 W into battery
            "DischargeRate": 0,
            "Voltage": 15200,  # 15.2 V
            "RemainingCapacity": 32000,
            "FullChargedCapacity": 50000,
            "CycleCount": 88,
            "EstimatedChargeRemaining": 64,
        }

        reading = parse_windows_telemetry(
            payload,
            charger_efficiency=0.88,
            ac_load_estimate_watts=15.0,
            timestamp=1700000000.0,
        )
        self.assertTrue(reading.external_connected)
        self.assertTrue(reading.is_charging)
        self.assertEqual(reading.battery_percent, 64)
        self.assertEqual(reading.cycle_count, 88)
        self.assertAlmostEqual(reading.battery_charge_watts, 29.0, places=3)
        self.assertAlmostEqual(reading.system_load_watts, 15.0, places=3)
        self.assertAlmostEqual(reading.charger_dc_watts, 44.0, places=3)  # 15 + 29
        self.assertAlmostEqual(reading.wall_ac_watts, 50.0, places=3)  # 44 / 0.88
        self.assertFalse(reading.has_direct_wall_telemetry)

    def test_windows_discharging_on_battery(self) -> None:
        payload = {
            "PowerOnline": False,
            "Charging": False,
            "Discharging": True,
            "ChargeRate": 0,
            "DischargeRate": 14500,  # 14.5 W
            "Voltage": 14500,  # 14.5 V
            "RemainingCapacity": 40000,
            "FullChargedCapacity": 50000,
            "CycleCount": 90,
            "EstimatedChargeRemaining": None,
        }

        reading = parse_windows_telemetry(payload, timestamp=1700000000.0)
        self.assertFalse(reading.external_connected)
        self.assertEqual(reading.battery_percent, 80)
        self.assertAlmostEqual(reading.wall_ac_watts, 0.0, places=3)
        self.assertAlmostEqual(reading.battery_discharge_watts, 14.5, places=3)
        self.assertAlmostEqual(reading.system_load_watts, 14.5, places=3)
        self.assertAlmostEqual(reading.battery_amperage_a, -1.0, places=3)
        self.assertTrue(reading.has_direct_wall_telemetry)

    def test_windows_filters_bogus_sentinel_rate(self) -> None:
        payload = {
            "PowerOnline": True,
            "Charging": False,
            "Discharging": False,
            "ChargeRate": 4294967295,  # 0xFFFFFFFF unknown sentinel
            "DischargeRate": 0,
            "Voltage": 12000,
            "EstimatedChargeRemaining": 100,
        }
        reading = parse_windows_telemetry(payload, ac_load_estimate_watts=12.0, timestamp=1700000000.0)
        self.assertTrue(reading.fully_charged)
        self.assertAlmostEqual(reading.battery_charge_watts, 0.0, places=3)
        self.assertAlmostEqual(reading.charger_dc_watts, 12.0, places=3)


if __name__ == "__main__":
    unittest.main()
