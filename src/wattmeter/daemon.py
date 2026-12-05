from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from wattmeter.config import WattMeterConfig, get_data_dir, get_log_file
from wattmeter.database import EnergyDatabase
from wattmeter.models import PowerReading
from wattmeter.power import read_power


class DaemonError(RuntimeError):
    pass


@dataclass(frozen=True)
class DaemonStatus:
    os_name: str
    installed: bool
    running: bool
    pid: int | None
    service_path: str
    log_path: str


MACOS_LABEL = "com.wattmeter.daemon"
WINDOWS_TASK_NAME = "WattMeterDaemon"
LINUX_SERVICE_NAME = "wattmeter.service"


def _macos_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LABEL}.plist"


def _linux_service_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / LINUX_SERVICE_NAME


def _windows_pythonw() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        return str(pythonw)
    return str(exe)


def _run_cmd(args: list[str]) -> tuple[int, str]:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            creationflags=creation_flags,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        return proc.returncode, out
    except Exception as exc:
        return -1, str(exc)


# MARK: - macOS LaunchAgent

def _macos_plist_xml() -> str:
    log_path = str(get_log_file())
    python_exe = str(Path(sys.executable).resolve())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{MACOS_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python_exe}</string>
        <string>-m</string>
        <string>wattmeter</string>
        <string>daemon</string>
        <string>run</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ProcessType</key>
    <string>Background</string>
    <key>LowPriorityIO</key>
    <true/>
    <key>Nice</key>
    <integer>10</integer>
    <key>StandardOutPath</key>
    <string>{log_path}</string>
    <key>StandardErrorPath</key>
    <string>{log_path}</string>
</dict>
</plist>
"""


def _macos_install() -> None:
    plist = _macos_plist_path()
    plist.parent.mkdir(parents=True, exist_ok=True)
    get_data_dir().mkdir(parents=True, exist_ok=True)
    try:
        _macos_stop()
    except DaemonError:
        pass
    plist.write_text(_macos_plist_xml(), encoding="utf-8")
    _macos_start()


def _macos_uninstall() -> None:
    try:
        _macos_stop()
    except DaemonError:
        pass
    plist = _macos_plist_path()
    if plist.exists():
        plist.unlink()


def _macos_start() -> None:
    uid = os.getuid()  # type: ignore[attr-defined]
    plist = _macos_plist_path()
    rc, out = _run_cmd(["/bin/launchctl", "bootstrap", f"gui/{uid}", str(plist)])
    if rc != 0:
        rc2, out2 = _run_cmd(["/bin/launchctl", "kickstart", "-k", f"gui/{uid}/{MACOS_LABEL}"])
        if rc2 != 0:
            raise DaemonError(f"launchctl failed: {out or out2}")


def _macos_stop() -> None:
    uid = os.getuid()  # type: ignore[attr-defined]
    rc, out = _run_cmd(["/bin/launchctl", "bootout", f"gui/{uid}/{MACOS_LABEL}"])
    if rc != 0 and "Could not find service" not in out and "No such process" not in out:
        raise DaemonError(f"launchctl failed: {out}")


def _macos_status() -> DaemonStatus:
    plist = _macos_plist_path()
    installed = plist.exists()
    uid = os.getuid()  # type: ignore[attr-defined]
    rc, out = _run_cmd(["/bin/launchctl", "print", f"gui/{uid}/{MACOS_LABEL}"])
    pid: int | None = None
    running = False
    if rc == 0:
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith("pid = "):
                try:
                    pid = int(stripped.split("=", 1)[1].strip())
                except ValueError:
                    pass
        running = ("state = running" in out) or (pid is not None)
    return DaemonStatus(
        os_name="macOS (LaunchAgent)",
        installed=installed,
        running=running,
        pid=pid,
        service_path=str(plist),
        log_path=str(get_log_file()),
    )


# MARK: - Windows Task Scheduler

def _windows_install() -> None:
    get_data_dir().mkdir(parents=True, exist_ok=True)
    py_exe = _windows_pythonw()
    task_cmd = f'"{py_exe}" -m wattmeter daemon run'
    rc, out = _run_cmd(
        [
            "schtasks",
            "/Create",
            "/F",
            "/TN",
            WINDOWS_TASK_NAME,
            "/SC",
            "ONLOGON",
            "/TR",
            task_cmd,
        ]
    )
    if rc != 0:
        raise DaemonError(f"Failed to create Windows scheduled task: {out}")
    _windows_start()


def _windows_uninstall() -> None:
    try:
        _windows_stop()
    except DaemonError:
        pass
    rc, out = _run_cmd(["schtasks", "/Delete", "/F", "/TN", WINDOWS_TASK_NAME])
    if rc != 0 and "cannot find" not in out.lower():
        raise DaemonError(f"Failed to remove Windows scheduled task: {out}")


def _windows_start() -> None:
    rc, out = _run_cmd(["schtasks", "/Run", "/TN", WINDOWS_TASK_NAME])
    if rc != 0:
        raise DaemonError(f"Failed to start Windows scheduled task: {out}")


def _windows_stop() -> None:
    rc, out = _run_cmd(["schtasks", "/End", "/TN", WINDOWS_TASK_NAME])
    if rc != 0 and "cannot find" not in out.lower() and "not currently running" not in out.lower():
        raise DaemonError(f"Failed to stop Windows scheduled task: {out}")


def _windows_status() -> DaemonStatus:
    rc, out = _run_cmd(["schtasks", "/Query", "/TN", WINDOWS_TASK_NAME, "/FO", "LIST", "/V"])
    installed = rc == 0
    running = installed and ("Status: Running" in out or "Running" in out)
    return DaemonStatus(
        os_name="Windows (Task Scheduler)",
        installed=installed,
        running=running,
        pid=None,
        service_path=f"Task Scheduler \\{WINDOWS_TASK_NAME}",
        log_path=str(get_log_file()),
    )


# MARK: - Linux systemd user service

def _linux_install() -> None:
    unit = _linux_service_path()
    unit.parent.mkdir(parents=True, exist_ok=True)
    get_data_dir().mkdir(parents=True, exist_ok=True)
    py_exe = str(Path(sys.executable).resolve())
    unit.write_text(
        f"""[Unit]
Description=WattMeter Device Electricity Tracker
After=default.target

[Service]
Type=simple
ExecStart={py_exe} -m wattmeter daemon run
Restart=always
RestartSec=5
Nice=10

[Install]
WantedBy=default.target
""",
        encoding="utf-8",
    )
    _run_cmd(["systemctl", "--user", "daemon-reload"])
    rc, out = _run_cmd(["systemctl", "--user", "enable", "--now", LINUX_SERVICE_NAME])
    if rc != 0:
        raise DaemonError(f"systemctl enable failed: {out}")


def _linux_uninstall() -> None:
    _run_cmd(["systemctl", "--user", "disable", "--now", LINUX_SERVICE_NAME])
    unit = _linux_service_path()
    if unit.exists():
        unit.unlink()
    _run_cmd(["systemctl", "--user", "daemon-reload"])


def _linux_start() -> None:
    rc, out = _run_cmd(["systemctl", "--user", "start", LINUX_SERVICE_NAME])
    if rc != 0:
        raise DaemonError(f"systemctl start failed: {out}")


def _linux_stop() -> None:
    rc, out = _run_cmd(["systemctl", "--user", "stop", LINUX_SERVICE_NAME])
    if rc != 0:
        raise DaemonError(f"systemctl stop failed: {out}")


def _linux_status() -> DaemonStatus:
    unit = _linux_service_path()
    rc, out = _run_cmd(["systemctl", "--user", "is-active", LINUX_SERVICE_NAME])
    running = rc == 0 and out.strip() == "active"
    return DaemonStatus(
        os_name="Linux (systemd --user)",
        installed=unit.exists(),
        running=running,
        pid=None,
        service_path=str(unit),
        log_path=str(get_log_file()),
    )


# MARK: - Public API

def install_daemon() -> DaemonStatus:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        _macos_install()
    elif sys_name == "windows":
        _windows_install()
    elif sys_name == "linux":
        _linux_install()
    else:
        raise DaemonError(f"Unsupported OS for daemon install: {platform.system()}")
    return daemon_status()


def uninstall_daemon() -> None:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        _macos_uninstall()
    elif sys_name == "windows":
        _windows_uninstall()
    elif sys_name == "linux":
        _linux_uninstall()
    else:
        raise DaemonError(f"Unsupported OS for daemon uninstall: {platform.system()}")


def start_daemon() -> None:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        _macos_start()
    elif sys_name == "windows":
        _windows_start()
    elif sys_name == "linux":
        _linux_start()
    else:
        raise DaemonError(f"Unsupported OS for daemon start: {platform.system()}")


def stop_daemon() -> None:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        _macos_stop()
    elif sys_name == "windows":
        _windows_stop()
    elif sys_name == "linux":
        _linux_stop()
    else:
        raise DaemonError(f"Unsupported OS for daemon stop: {platform.system()}")


def daemon_status() -> DaemonStatus:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return _macos_status()
    if sys_name == "windows":
        return _windows_status()
    if sys_name == "linux":
        return _linux_status()
    return DaemonStatus(
        os_name=platform.system(),
        installed=False,
        running=False,
        pid=None,
        service_path="N/A",
        log_path=str(get_log_file()),
    )


def run_daemon_loop() -> None:
    log_path = get_log_file()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(msg: str) -> None:
        ts = datetime.now(tz=timezone.utc).isoformat()
        line = f"[{ts}] {msg}\n"
        try:
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass

    previous: PowerReading | None = None
    with EnergyDatabase() as db:
        log(f"WattMeter daemon started (os={platform.system()}, db={db.path})")
        while True:
            cfg = WattMeterConfig.load()
            try:
                reading = read_power(
                    charger_efficiency=cfg.charger_efficiency,
                    ac_load_estimate_watts=cfg.ac_load_estimate_watts,
                )
                db.record(
                    reading=reading,
                    previous=previous,
                    max_gap_seconds=float(cfg.max_integration_gap_seconds),
                )
                previous = reading
            except KeyboardInterrupt:
                log("WattMeter daemon stopped by interrupt.")
                break
            except Exception as exc:
                log(f"Sampling error: {exc}")
            time.sleep(max(1, cfg.sample_interval_seconds))
