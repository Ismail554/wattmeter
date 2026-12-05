import unittest

from wattmeter.power.macos import parse_macos_properties


class TestMacOSPowerParser(unittest.TestCase):
    def test_apple_silicon_charging_telemetry(self) -> None:
        props = {
            "ExternalConnected": True,
            "IsCharging": True,
            "FullyCharged": False,
            "CurrentCapacity": 64,
            "MaxCapacity": 100,
            "CycleCount": 142,
            "Temperature": 3120,
            "Voltage": 12400,
            "InstantAmperage": 2500,
            "AdapterDetails": {
                "Watts": 67,
                "Name": "67W USB-C Power Adapter",
            },
            "PowerTelemetryData": {
                "SystemPowerIn": 44000,
                "SystemLoad": 13000,
                "BatteryPower": 31000,
            },
        }

        reading = parse_macos_properties(props, charger_efficiency=0.88, timestamp=1700000000.0)
        self.assertTrue(reading.external_connected)
        self.assertTrue(reading.is_charging)
        self.assertTrue(reading.has_direct_wall_telemetry)
        self.assertEqual(reading.battery_percent, 64)
        self.assertEqual(reading.cycle_count, 142)
        self.assertAlmostEqual(reading.temperature_celsius or 0.0, 31.2, places=2)
        self.assertEqual(reading.adapter_rated_watts, 67)
        self.assertAlmostEqual(reading.charger_dc_watts, 44.0, places=3)
        self.assertAlmostEqual(reading.wall_ac_watts, 50.0, places=3)
        self.assertAlmostEqual(reading.system_load_watts, 13.0, places=3)
        self.assertAlmostEqual(reading.battery_charge_watts, 31.0, places=3)
        self.assertAlmostEqual(reading.battery_discharge_watts, 0.0, places=3)

    def test_discharging_unsigned_64bit_amperage(self) -> None:
        # macOS plist may encode -1500 mA as uint64 (2^64 - 1500)
        neg_1500_u64 = (1 << 64) - 1500
        props = {
            "ExternalConnected": False,
            "IsCharging": False,
            "FullyCharged": False,
            "CurrentCapacity": 82,
            "MaxCapacity": 100,
            "Voltage": 12000,
            "InstantAmperage": neg_1500_u64,
        }

        reading = parse_macos_properties(props, charger_efficiency=0.88, timestamp=1700000000.0)
        self.assertFalse(reading.external_connected)
        self.assertAlmostEqual(reading.wall_ac_watts, 0.0, places=3)
        self.assertAlmostEqual(reading.battery_discharge_watts, 18.0, places=3)
        self.assertAlmostEqual(reading.system_load_watts, 18.0, places=3)
        self.assertAlmostEqual(reading.battery_amperage_a, -1.5, places=3)


if __name__ == "__main__":
    unittest.main()
