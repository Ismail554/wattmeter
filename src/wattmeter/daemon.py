from __future__ import annotations

import ctypes
import os
import platform
import plistlib
import subprocess
import sys
import tempfile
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


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _python_executable() -> str:
    """Absolute path of the interpreter running WattMeter.

    Deliberately NOT ``Path.resolve()``: inside a venv / pipx / uv install the
    interpreter is a symlink to the base Python, and resolving it would launch the
    base interpreter, which does not have ``wattmeter`` installed.
    """
    return os.path.abspath(sys.executable)


def _daemon_command() -> list[str]:
    if _is_frozen():
        return [_python_executable(), "daemon", "run"]
    return [_python_executable(), "-m", "wattmeter", "daemon", "run"]


def _windows_pythonw() -> str:
    exe = Path(_python_executable())
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        return str(pythonw)
    return str(exe)


def _windows_daemon_command() -> tuple[str, str]:
    if _is_frozen():
        exe = Path(_python_executable())
        windowed = exe.with_name("wattmeterw.exe")
        if windowed.exists():
            return str(windowed), "daemon run"
        return str(exe), "daemon run"
    return _windows_pythonw(), "-m wattmeter daemon run"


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
    plist = {
        "Label": MACOS_LABEL,
        "ProgramArguments": _daemon_command(),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": 10,
        "StandardOutPath": log_path,
        "StandardErrorPath": log_path,
    }
    # plistlib escapes paths containing &, <, > etc. correctly.
    return plistlib.dumps(plist).decode("utf-8")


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

def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _windows_task_xml() -> str:
    """Task Scheduler definition for the daemon.

    ``schtasks /Create /SC ONLOGON`` cannot change the default power conditions,
    which are "don't start on battery" and "stop when switching to battery" plus a
    72 h run limit. For a battery tracker that silently stops all tracking as soon
    as the laptop is unplugged, so the task is registered from XML instead.
    """
    cmd, args = _windows_daemon_command()
    if " " in cmd and not (cmd.startswith('"') and cmd.endswith('"')):
        cmd = f'"{cmd}"'
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN", "")
    user_id = f"{domain}\\{user}" if domain and user else user
    user_xml = f"<UserId>{_xml_escape(user_id)}</UserId>" if user_id else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>WattMeter device electricity tracker</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      {user_xml}
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      {user_xml}
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{_xml_escape(cmd)}</Command>
      <Arguments>{_xml_escape(args)}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _windows_install() -> None:
    get_data_dir().mkdir(parents=True, exist_ok=True)
    fd, xml_path = tempfile.mkstemp(prefix="wattmeter-task-", suffix=".xml")
    os.close(fd)
    try:
        # schtasks expects task XML encoded as UTF-16 (with BOM).
        Path(xml_path).write_text(_windows_task_xml(), encoding="utf-16")
        rc, out = _run_cmd(["schtasks", "/Create", "/F", "/TN", WINDOWS_TASK_NAME, "/XML", xml_path])
    finally:
        try:
            os.unlink(xml_path)
        except OSError:
            pass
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
    running = installed and any(
        line.strip().lower().startswith("status:") and "running" in line.lower()
        for line in out.splitlines()
    )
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
    unit.write_text(_linux_unit_text(), encoding="utf-8")
    _run_cmd(["systemctl", "--user", "daemon-reload"])
    rc, out = _run_cmd(["systemctl", "--user", "enable", "--now", LINUX_SERVICE_NAME])
    if rc != 0:
        raise DaemonError(f"systemctl enable failed: {out}")


def _linux_unit_text() -> str:
    # Quote the interpreter path so paths with spaces work. No After=default.target:
    # combined with WantedBy=default.target it creates an ordering cycle.
    cmd = _daemon_command()
    exe_escaped = cmd[0].replace("\\", "\\\\").replace('"', '\\"')
    args_str = " ".join(cmd[1:])
    return f"""[Unit]
Description=WattMeter Device Electricity Tracker

[Service]
Type=simple
ExecStart="{exe_escaped}" {args_str}
Restart=always
RestartSec=5
Nice=10

[Install]
WantedBy=default.target
"""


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


MAX_LOG_BYTES = 1_000_000


def _rotate_log(log_path: Path) -> None:
    try:
        if log_path.stat().st_size > MAX_LOG_BYTES:
            log_path.replace(log_path.with_name(log_path.name + ".1"))
    except OSError:
        pass


def _detach_owned_windows_console() -> None:
    if platform.system().lower() != "windows" or not _is_frozen():
        return
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        pids = (ctypes.c_uint32 * 2)()
        if kernel32.GetConsoleProcessList(pids, 2) == 1:
            kernel32.FreeConsole()
    except Exception:
        pass


def run_daemon_loop() -> None:
    _detach_owned_windows_console()
    log_path = get_log_file()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    last_error: str | None = None

    def log(msg: str) -> None:
        _rotate_log(log_path)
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
        try:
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
                        max_gap_seconds=cfg.effective_max_gap_seconds(),
                    )
                    previous = reading
                    if last_error is not None:
                        log("Sampling recovered.")
                        last_error = None
                except Exception as exc:
                    # Log each distinct error once instead of every few seconds forever.
                    msg = str(exc)
                    if msg != last_error:
                        log(f"Sampling error: {msg}")
                        last_error = msg
                time.sleep(max(1, cfg.sample_interval_seconds))
        except KeyboardInterrupt:
            log("WattMeter daemon stopped by interrupt.")
