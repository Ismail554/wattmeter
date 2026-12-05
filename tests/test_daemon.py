import os
import plistlib
import sys
import unittest
from unittest import mock

from wattmeter import daemon
from wattmeter.config import WattMeterConfig


class TestDaemonDefinitions(unittest.TestCase):
    def test_uses_venv_interpreter_not_resolved_symlink(self) -> None:
        fake = os.path.join(os.sep, "home", "u", ".local", "pipx", "venvs", "wattmeter", "bin", "python")
        with mock.patch.object(sys, "executable", fake):
            self.assertEqual(daemon._python_executable(), os.path.abspath(fake))
            self.assertIn(f'ExecStart="{os.path.abspath(fake)}"', daemon._linux_unit_text())
            plist = plistlib.loads(daemon._macos_plist_xml().encode("utf-8"))
            self.assertEqual(plist["ProgramArguments"][0], os.path.abspath(fake))

    def test_plist_escapes_special_characters(self) -> None:
        fake = os.path.join(os.sep, "Users", "a&b", "<venv>", "bin", "python")
        with mock.patch.object(sys, "executable", fake):
            plist = plistlib.loads(daemon._macos_plist_xml().encode("utf-8"))
            self.assertEqual(plist["ProgramArguments"][0], os.path.abspath(fake))
            self.assertTrue(plist["KeepAlive"])

    def test_systemd_unit_has_no_ordering_cycle(self) -> None:
        unit = daemon._linux_unit_text()
        self.assertNotIn("After=default.target", unit)
        self.assertIn("WantedBy=default.target", unit)

    def test_windows_task_keeps_running_on_battery(self) -> None:
        xml = daemon._windows_task_xml()
        self.assertIn("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", xml)
        self.assertIn("<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>", xml)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", xml)
        self.assertIn("<Arguments>-m wattmeter daemon run</Arguments>", xml)


class TestEffectiveGap(unittest.TestCase):
    def test_gap_always_exceeds_interval(self) -> None:
        cfg = WattMeterConfig(sample_interval_seconds=120, max_integration_gap_seconds=60)
        self.assertGreater(cfg.effective_max_gap_seconds(), 120)

    def test_configured_gap_kept_when_large_enough(self) -> None:
        cfg = WattMeterConfig(sample_interval_seconds=10, max_integration_gap_seconds=60)
        self.assertEqual(cfg.effective_max_gap_seconds(), 60.0)


if __name__ == "__main__":
    unittest.main()
