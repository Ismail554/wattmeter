#!/usr/bin/env python3
"""Regenerate the terminal screenshots used in README.md.

Runs the real WattMeter CLI against a throwaway home directory seeded with a
week of synthetic (but realistic) samples, captures the coloured terminal
output and renders it to SVG "terminal window" images.

Nothing touches your real config or database. Standard library only.

    python scripts/generate_screenshots.py            # writes docs/screenshots/*.svg
    python scripts/generate_screenshots.py --out /tmp/shots
"""
from __future__ import annotations

import argparse
import io
import os
import random
import re
import sys
import tempfile
import unicodedata
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

# Isolate config + database BEFORE importing wattmeter (paths derive from HOME / APPDATA).
_TMP_HOME = tempfile.mkdtemp(prefix="wattmeter-shots-")
os.environ["HOME"] = _TMP_HOME
os.environ["USERPROFILE"] = _TMP_HOME
os.environ["APPDATA"] = os.path.join(_TMP_HOME, "AppData", "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(_TMP_HOME, "AppData", "Local")

from wattmeter import cli, live  # noqa: E402
from wattmeter.config import WattMeterConfig  # noqa: E402
from wattmeter.database import EnergyDatabase  # noqa: E402
from wattmeter.models import PowerReading  # noqa: E402

EFFICIENCY = 0.88
# Fixed "now" so screenshots are reproducible and "today" has a full working day.
DEMO_NOW = datetime(2026, 12, 4, 17, 30)


class DemoDatetime(datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return DEMO_NOW if tz is None else DEMO_NOW.astimezone(tz)


# --------------------------------------------------------------------------- demo data

def make_reading(
    ts: float,
    *,
    ac: bool,
    load_w: float,
    charge_w: float = 0.0,
    pct: int = 80,
    adapter_w: int | None = 96,
) -> PowerReading:
    discharge_w = 0.0 if ac else load_w
    charger_dc = (load_w + charge_w) if ac else 0.0
    wall = charger_dc / EFFICIENCY if ac else 0.0
    voltage = 12.6
    signed = charge_w if ac else -discharge_w
    return PowerReading(
        timestamp=ts,
        external_connected=ac,
        is_charging=ac and charge_w > 0.05,
        fully_charged=ac and pct >= 100,
        battery_percent=pct,
        cycle_count=187,
        temperature_celsius=31.4,
        adapter_rated_watts=adapter_w if ac else None,
        adapter_name="96W USB-C Power Adapter" if ac and adapter_w else None,
        wall_ac_watts=wall,
        charger_dc_watts=charger_dc,
        system_load_watts=load_w,
        battery_signed_watts=signed,
        battery_charge_watts=charge_w if ac else 0.0,
        battery_discharge_watts=discharge_w,
        battery_voltage_v=voltage,
        battery_amperage_a=signed / voltage,
        has_direct_wall_telemetry=True,
        telemetry_source="macos-ioreg-telemetry",
    )


def seed_database(now: datetime) -> None:
    """A week of laptop use: AC at the desk by day, battery in the evening."""
    rng = random.Random(42)
    step = 60  # seconds between samples
    gap = 130.0
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    with EnergyDatabase() as db:
        for days_ago in range(6, -1, -1):
            day = today - timedelta(days=days_ago)
            weekend = day.weekday() >= 5
            sessions = (
                [(10, 13, True), (20, 22, False)]
                if weekend
                else [(9, 13, True), (14, 18, True), (19, 21, False)]
            )
            pct = 55.0
            for start_h, end_h, ac in sessions:
                previous: PowerReading | None = None
                t = day + timedelta(hours=start_h)
                end = day + timedelta(hours=end_h)
                while t < end and t < now:
                    heavy = rng.random() < 0.12  # builds, video calls, ...
                    load = rng.uniform(22, 38) if heavy else rng.uniform(7, 16)
                    if ac:
                        charge = rng.uniform(18, 26) if pct < 99 else 0.0
                        pct = min(100.0, pct + charge * step / 3600 / 0.7)
                    else:
                        charge = 0.0
                        pct = max(5.0, pct - load * step / 3600 / 0.7)
                    r = make_reading(t.timestamp(), ac=ac, load_w=load, charge_w=charge, pct=round(pct))
                    db.record(r, previous=previous, max_gap_seconds=gap)
                    previous = r
                    t += timedelta(seconds=step)


# --------------------------------------------------------------------------- capture

def run_cli(*argv: str) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf), mock.patch.object(cli, "datetime", DemoDatetime):
        cli.main(list(argv))
    return buf.getvalue()


def capture_live_frame(now: datetime) -> str:
    """Drive the live dashboard with a fake clock and keep its last frame."""
    clock = {"t": now.timestamp() - 1200}
    rng = random.Random(7)

    def fake_read_power(**_: object) -> PowerReading:
        return make_reading(
            clock["t"], ac=True, load_w=rng.uniform(13.5, 16.0), charge_w=rng.uniform(20.5, 22.0), pct=72
        )

    frames = {"left": 600}

    class FakeTime:
        @staticmethod
        def time() -> float:
            return clock["t"]

        @staticmethod
        def sleep(seconds: float) -> None:
            clock["t"] += seconds
            frames["left"] -= 1
            if frames["left"] <= 0:
                raise KeyboardInterrupt

    cfg = WattMeterConfig.load()
    with mock.patch.object(live, "datetime", DemoDatetime), \
         mock.patch.object(live, "read_power", fake_read_power), \
         mock.patch.object(live, "time", FakeTime), \
         mock.patch.object(live, "daemon_status", lambda: mock.Mock(running=False)):
        out = io.StringIO()
        with redirect_stdout(out):
            live.run_live_dashboard(interval_seconds=2, record_to_db=True, config=cfg)
    last = out.getvalue().split("\033[2J\033[H")[-1]
    return last.split("\033[?25h")[0].rstrip("\n")


def tidy_paths(text: str) -> str:
    return text.replace(_TMP_HOME, "~")


# --------------------------------------------------------------------------- ANSI -> SVG

PALETTE = {
    "fg": "#cdd6f4",
    "bg": "#1e1e2e",
    "bar": "#181825",
    "prompt": "#89b4fa",
    31: "#f38ba8",
    32: "#a6e3a1",
    33: "#f9e2af",
    34: "#89b4fa",
    35: "#cba6f7",
    36: "#89dceb",
}
SGR = re.compile(r"\x1b\[([0-9;]*)m")
OTHER_ESC = re.compile(r"\x1b\[[0-9;?]*[A-Za-ln-z]")  # everything except SGR (...m)
CHAR_W = 8.4
LINE_H = 19.0
FONT = 14


def char_cols(ch: str) -> int:
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def parse_line(line: str) -> list[tuple[str, dict]]:
    runs: list[tuple[str, dict]] = []
    style = {"bold": False, "dim": False, "color": None}
    pos = 0
    for m in SGR.finditer(line):
        if m.start() > pos:
            runs.append((line[pos:m.start()], dict(style)))
        for code in (m.group(1) or "0").split(";"):
            n = int(code or 0)
            if n == 0:
                style = {"bold": False, "dim": False, "color": None}
            elif n == 1:
                style["bold"] = True
            elif n == 2:
                style["dim"] = True
            elif 30 <= n <= 37:
                style["color"] = n
        pos = m.end()
    if pos < len(line):
        runs.append((line[pos:], dict(style)))
    return runs


def render_svg(title: str, command: str, output: str) -> str:
    lines = [f"\x1b[34m$\x1b[0m \x1b[1m{command}\x1b[0m"]
    lines += [OTHER_ESC.sub("", ln) for ln in output.rstrip("\n").split("\n")]

    max_cols = max(sum(char_cols(c) for c in SGR.sub("", ln)) for ln in lines)
    pad_x, top = 20.0, 52.0
    width = int(max(560, max_cols * CHAR_W + pad_x * 2))
    height = int(top + len(lines) * LINE_H + 18)

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
        f"<title>{escape(title)}</title>",
        "<style>text{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono','Liberation Mono',monospace;"
        f"font-size:{FONT}px;white-space:pre}}.b{{font-weight:700}}.d{{opacity:.55}}</style>",
        f'<rect width="{width}" height="{height}" rx="10" fill="{PALETTE["bg"]}"/>',
        f'<path d="M0 10a10 10 0 0 1 10-10h{width - 20}a10 10 0 0 1 10 10v22H0z" fill="{PALETTE["bar"]}"/>',
        '<circle cx="20" cy="16" r="6" fill="#f38ba8"/><circle cx="40" cy="16" r="6" fill="#f9e2af"/>'
        '<circle cx="60" cy="16" r="6" fill="#a6e3a1"/>',
        f'<text x="{width / 2}" y="21" text-anchor="middle" fill="#6c7086" font-size="12">{escape(title)}</text>',
    ]

    for row, line in enumerate(lines):
        y = top + row * LINE_H
        col = 0
        spans: list[str] = []
        for text, st in parse_line(line):
            if not text:
                continue
            xs = []
            for ch in text:
                xs.append(f"{pad_x + col * CHAR_W:.1f}")
                col += char_cols(ch)
            if not text.strip():
                continue
            cls = " ".join(c for c, on in (("b", st["bold"]), ("d", st["dim"])) if on)
            fill = PALETTE.get(st["color"], PALETTE["fg"]) if st["color"] else PALETTE["fg"]
            attrs = f' class="{cls}"' if cls else ""
            spans.append(f'<tspan x="{" ".join(xs)}" fill="{fill}"{attrs}>{escape(text)}</tspan>')
        if spans:
            out.append(f'<text y="{y:.1f}" xml:space="preserve">{"".join(spans)}</text>')

    out.append("</svg>")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "docs" / "screenshots")
    args = parser.parse_args()
    try:
        args.out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"error: cannot create output directory {args.out}: {exc}", file=sys.stderr)
        return 1

    now = DEMO_NOW
    run_cli("config", "--rate", "0.16", "--currency", "USD", "--symbol", "$")
    seed_database(now)

    snapshot = make_reading(now.timestamp(), ac=True, load_w=14.8, charge_w=21.3, pct=72)
    with mock.patch.object(cli, "read_power", lambda **_: snapshot):
        now_out = run_cli("now")

    shots = {
        "now": ("wattmeter now", "wattmeter now", now_out),
        "report-week": ("wattmeter report week", "wattmeter report week", run_cli("report", "week")),
        "report-today": ("wattmeter report today", "wattmeter report", run_cli("report", "today")),
        "config": (
            "wattmeter config",
            "wattmeter config --rate 0.16 --currency USD --symbol $",
            tidy_paths(run_cli("config", "--rate", "0.16", "--currency", "USD", "--symbol", "$")),
        ),
        "live": ("wattmeter live", "wattmeter live --record", capture_live_frame(now)),
    }

    for name, (title, command, output) in shots.items():
        path = args.out / f"{name}.svg"
        try:
            path.write_text(render_svg(title, command, output), encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {path}: {exc}", file=sys.stderr)
            return 1
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
