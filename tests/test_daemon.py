import os
import plistlib
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from wattmeter import daemon
from wattmeter.config import WattMeterConfig


class TestDaemonDefinitions(unittest.TestCase):
    def test_uses_venv_interpreter_not_resolved_symlink(self) -> None:
        fake = os.path.join(os.sep, "home", "u", ".local", "pipx", "venvs", "wattmeter", "bin", "python")
        with mock.patch.object(sys, "executable", fake):
            self.assertEqual(daemon._python_executable(), os.path.abspath(fake))
            escaped = os.path.abspath(fake).replace("\\", "\\\\")
            self.assertIn(f'ExecStart="{escaped}"', daemon._linux_unit_text())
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

    def test_frozen_macos_and_linux_omit_dash_m(self) -> None:
        fake = os.path.join(os.sep, "usr", "local", "bin", "wattmeter")
        expected = os.path.abspath(fake)
        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "executable", fake),
        ):
            plist = plistlib.loads(daemon._macos_plist_xml().encode("utf-8"))
            self.assertEqual(plist["ProgramArguments"], [expected, "daemon", "run"])
            escaped = expected.replace("\\", "\\\\")
            self.assertIn(f'ExecStart="{escaped}" daemon run', daemon._linux_unit_text())

    def test_frozen_windows_prefers_wattmeterw_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wattmeter_exe = Path(tmp) / "wattmeter.exe"
            wattmeterw_exe = Path(tmp) / "wattmeterw.exe"
            wattmeter_exe.write_bytes(b"")
            wattmeterw_exe.write_bytes(b"")
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(sys, "executable", str(wattmeter_exe)),
            ):
                xml = daemon._windows_task_xml()
                expected = os.path.abspath(str(wattmeterw_exe))
                expected_cmd = f'"{expected}"' if " " in expected else expected
                self.assertIn(f"<Command>{expected_cmd}</Command>", xml)
                self.assertIn("<Arguments>daemon run</Arguments>", xml)

    def test_frozen_windows_falls_back_to_wattmeter_exe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wattmeter_exe = Path(tmp) / "wattmeter.exe"
            wattmeter_exe.write_bytes(b"")
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(sys, "executable", str(wattmeter_exe)),
            ):
                xml = daemon._windows_task_xml()
                expected = os.path.abspath(str(wattmeter_exe))
                expected_cmd = f'"{expected}"' if " " in expected else expected
                self.assertIn(f"<Command>{expected_cmd}</Command>", xml)
                self.assertIn("<Arguments>daemon run</Arguments>", xml)

    def test_windows_task_quotes_path_with_spaces(self) -> None:
        spaced = os.path.join(os.sep, "Users", "Jane Doe", "AppData", "wattmeter", "wattmeter.exe")
        expected = os.path.abspath(spaced)
        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "executable", spaced),
        ):
            xml = daemon._windows_task_xml()
            self.assertIn(f"<Command>&quot;{expected}&quot;</Command>", xml)
            self.assertIn("<Arguments>daemon run</Arguments>", xml)
            root = ET.fromstring(xml.encode("utf-16"))
            ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
            cmd_el = root.find(".//t:Exec/t:Command", ns)
            self.assertIsNotNone(cmd_el)
            self.assertEqual(cmd_el.text, f'"{expected}"')


class TestEffectiveGap(unittest.TestCase):
    def test_gap_always_exceeds_interval(self) -> None:
        cfg = WattMeterConfig(sample_interval_seconds=120, max_integration_gap_seconds=60)
        self.assertGreater(cfg.effective_max_gap_seconds(), 120)

    def test_configured_gap_kept_when_large_enough(self) -> None:
        cfg = WattMeterConfig(sample_interval_seconds=10, max_integration_gap_seconds=60)
        self.assertEqual(cfg.effective_max_gap_seconds(), 60.0)


if __name__ == "__main__":
    unittest.main()
