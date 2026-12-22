"""Shows Claude session and weekly usage, as reported by Claude Code's own `/usage` command."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

from .device import Screen, ScreenError
from .display import DisplayWatcher
from .render import load_font
from .state import saved_brightness, state_dir

AMBER_FROM, RED_FROM = 75, 90  # percent used
BACKGROUND = "#141413"
RETRY_SECONDS = 60
MAX_AGE_SECONDS = 15 * 60  # older numbers than this are replaced by "No data"
MAX_LIMITS = 3  # rows that fit on the screen

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "usbscreen-claude"

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
LIMIT_LINE = re.compile(r"^Current ([^:\n]+): (\d+(?:\.\d+)?)% used(.*)$", re.MULTILINE)
WINDOW_LENGTH = re.compile(r" of (\d+)h\b|\bday \d+ of (\d+)\b")  # "2h 25m of 5h" or "day 5 of 7"
RESET_TIME = re.compile(r"resets (?:([A-Z][a-z]{2}) (\d{1,2})(?:,| at) )?(\d{1,2})(?::(\d{2}))?(am|pm)")


class UsageError(Exception):
    """Usage couldn't be read this time; trying again later may work."""


class UnsupportedError(Exception):
    """This Claude Code version doesn't run /usage locally, so asking again could use up tokens."""


@dataclass
class Limit:
    name: str
    percent: float
    resets_at: datetime | None  # local time
    length: timedelta | None = None  # how long the window lasts

    def elapsed(self, now: datetime) -> float | None:
        """How much of the window has passed, from 0 to 1."""
        if not self.resets_at or not self.length:
            return None
        return min(1, max(0, 1 - (self.resets_at - now) / self.length))


def parse_reset(text: str, now: datetime) -> datetime | None:
    match = RESET_TIME.search(text)
    if not match or (match[1] and match[1] not in MONTHS):
        return None
    month, day, hour, minute, half = match.groups()
    try:
        at = now.replace(hour=int(hour) % 12 + 12 * (half == "pm"), minute=int(minute or 0), second=0, microsecond=0)
        if not month:
            return at if at > now else at + timedelta(days=1)
        at = at.replace(month=MONTHS.index(month) + 1, day=int(day))
        # The year isn't given. In late December, "Jan 2" means next year.
        return at.replace(year=at.year + 1) if at < now - timedelta(days=180) else at
    except ValueError:
        return None


def parse_length(text: str) -> timedelta | None:
    match = WINDOW_LENGTH.search(text)
    if not match:
        return None
    hours, days = int(match[1] or 0), int(match[2] or 0)
    return timedelta(days=days, hours=hours) or None


def parse_usage(text: str, now: datetime) -> list[Limit]:
    limits = []
    for name, percent, rest in LIMIT_LINE.findall(text):
        name = name.replace(" (all models)", "")
        limits.append(Limit(name[0].upper() + name[1:], float(percent), parse_reset(rest, now), parse_length(rest)))
    if not limits:
        raise UsageError("Claude Code's reply had no usage figures in it")
    return limits[:MAX_LIMITS]


def fetch_usage() -> list[Limit]:
    claude = shutil.which("claude")
    if not claude:
        raise UsageError("the claude command wasn't found")
    try:
        result = subprocess.run(
            [claude, "-p", "/usage", "--output-format", "json", "--no-session-persistence"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            cwd=tempfile.gettempdir(),  # so no project's settings are loaded
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        reply = json.loads(result.stdout)
        turns, failed, text = reply["num_turns"], reply["is_error"], reply["result"]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as e:
        raise UsageError(f"couldn't get usage from Claude Code ({type(e).__name__})") from e
    if turns:
        raise UnsupportedError("This version of Claude Code doesn't support reading /usage from a script.")
    if failed:
        raise UsageError(f"Claude Code reported: {text}")
    return parse_usage(text, datetime.now())


def clock(at: datetime) -> str:
    return at.strftime("%I:%M %p").lstrip("0")


def reset_text(at: datetime | None, now: datetime) -> str:
    if at is None:
        return ""
    minutes = max(1, int((at - now).total_seconds() / 60 + 0.5))
    days, hours = minutes // 1440, minutes % 1440 // 60
    left = f"{days}d {hours}h" if days else f"{hours}h {minutes % 60}m" if hours else f"{minutes}m"
    day = "" if at.date() == now.date() else at.strftime("%a ")
    return f"Resets in {left}  ({day}{clock(at)})"


def draw_usage(size: tuple[int, int], limits: list[Limit] | None, updated: datetime | None, now: datetime) -> Image.Image:
    """Draw the panel. With `limits` None it says there's no data."""
    w, h = size
    margin, header = 16, 44
    image = Image.new("RGB", size, BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.text((margin, header / 2 + 4), "Claude", fill="#d97757", font=load_font(26, bold=True), anchor="lm")
    if updated:
        draw.text((w - margin, header / 2 + 5), f"Updated {clock(updated)}", fill="#8f8d86", font=load_font(16), anchor="rm")
    if limits is None:
        draw.text((w / 2, h / 2), "No data", fill="#8f8d86", font=load_font(44), anchor="mm")
        return image

    row = (h - header) / len(limits)
    big = int(min(row * 0.38, row - 64, 72))  # the rest of a row needs 62 pixels
    for i, limit in enumerate(limits):
        # Once a window has reset, the old percentage is wrong until the next update.
        expired = limit.resets_at is not None and limit.resets_at <= now
        percent = 0 if expired else limit.percent
        color = "#e5484d" if percent >= RED_FROM else "#f5a524" if percent >= AMBER_FROM else "#5bb98b"
        top = header + i * row + (row - (big + 62)) / 2
        draw.text((margin, top + big), limit.name, fill="#faf9f5", font=load_font(24), anchor="ls")
        value = "--" if expired else f"{limit.percent:.0f}%"
        draw.text((w - margin, top + big), value, fill=color, font=load_font(big, bold=True), anchor="rs")
        bar = (margin, top + big + 12, w - margin, top + big + 30)
        draw.rounded_rectangle(bar, radius=9, fill="#3d3d3a")
        if percent > 0:
            length = max(18, (w - 2 * margin) * min(percent, 100) / 100)
            draw.rounded_rectangle((margin, bar[1], margin + length, bar[3]), radius=9, fill=color)
        elapsed = limit.elapsed(now)
        if elapsed is not None and not expired:  # pace marker: where the bar would be at an even pace
            x = round(margin + (w - 2 * margin) * elapsed)
            x = min(max(x, margin + 4), w - margin - 5)  # stay inside the rounded ends
            r, g, b = image.getpixel((x, round((bar[1] + bar[3]) / 2)))
            passed = percent / 100 > elapsed
            shade = (r * 7 // 10, g * 7 // 10, b * 7 // 10) if passed else (r + 40, g + 40, b + 40)
            draw.rectangle((x, bar[1] + 4, x + 1, bar[3] - 4), fill=shade)
        note = "Just reset, updating" if expired else reset_text(limit.resets_at, now)
        draw.text((margin, top + big + 38), note, fill="#b8b5a9", font=load_font(17))
    return image


def _run_file() -> Path:
    return state_dir() / "claude.pid"


def is_running() -> bool:
    """Whether a copy seems to be running. Can be wrong if one was killed, so check the screen is busy too."""
    return _run_file().exists()


def stop() -> bool:
    """Ask a running copy to exit. It notices within a second or so."""
    try:
        _run_file().unlink()
        return True
    except FileNotFoundError:
        return False


def run(port: str | None, rotation: int, interval: float) -> None:
    """Update usage every `interval` seconds until Ctrl+C, `stop()`, or another copy starts.

    While Windows has the computer's displays off, the screen is dark and usage isn't checked.
    """
    # The running copy is whichever one's process ID is in this file.
    run_file, me = _run_file(), str(os.getpid())
    run_file.write_text(me)

    def still_wanted() -> bool:
        try:
            return run_file.read_text() == me
        except OSError:
            return False

    screen, limits, updated = None, None, None
    next_fetch = next_connect = last_try = 0.0
    lit = None  # whether the screen is on; None = just connected, so unknown
    brightness = None  # the level last sent to the screen
    last_message = None
    display = DisplayWatcher()

    def report(message: str) -> None:
        nonlocal last_message
        if message != last_message:
            print(message, flush=True)
            last_message = message

    try:
        while still_wanted():
            display.changed.clear()
            display_on = display.on
            waking = display_on and lit is False  # light up with what we have, then check usage
            now = datetime.now()
            expired = any(x.resets_at and x.resets_at <= now for x in limits or [])
            # Wall-clock time, so waking from sleep triggers an update straight away.
            due = time.time() >= next_fetch or (expired and time.time() >= last_try + RETRY_SECONDS)
            if due and display_on and not waking:
                last_try = time.time()
                try:
                    limits, updated = fetch_usage(), datetime.now()
                    next_fetch = time.time() + interval
                    report("Showing Claude usage. Press Ctrl+C to stop.")
                except UsageError as e:
                    next_fetch = time.time() + RETRY_SECONDS
                    report(f"No update: {e}. Retrying every minute.")
                now = datetime.now()
            fresh = updated and (now - updated).total_seconds() < max(MAX_AGE_SECONDS, 3 * interval)

            if screen is None and time.time() >= next_connect:
                try:
                    screen, lit = Screen(port, rotation), None
                except ScreenError as e:
                    next_connect = time.time() + 10
                    report(f"{e} Waiting for it.")
            if screen:
                try:
                    if display_on:
                        screen.show(draw_usage(screen.size, limits if fresh else None, updated, now))
                        wanted = saved_brightness()  # `usbscreen brightness` can change it at any time
                        if not lit:
                            screen.on(wanted)
                        elif wanted != brightness:
                            screen.brightness(wanted)
                        lit, brightness = True, wanted
                    elif lit is not False:
                        screen.off()
                        lit, next_fetch = False, 0.0  # check usage as soon as the display is back
                    screen.sync()  # notices an unplugged screen even when nothing changed
                except ScreenError as e:
                    screen.close()
                    screen, next_connect = None, time.time() + 3
                    report(f"{e} Waiting for it.")
            display.changed.wait(1)
    finally:
        display.close()
        if still_wanted():
            run_file.unlink(missing_ok=True)
        if screen:
            try:
                screen.clear()  # don't leave old numbers on display
                if lit is False:
                    screen.on(saved_brightness())  # so other commands can be seen
                screen.sync()
            except ScreenError:
                pass
            screen.close()


def set_startup(enabled: bool, options: list[str]) -> None:
    """Start at Windows login, and now; or undo that. `options` are the full command-line options."""
    if sys.platform != "win32":
        raise ValueError("--startup only works on Windows")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if not enabled:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass
            stop()
            return
        pythonw = Path(sys.executable).with_name("pythonw.exe")  # Python without a console window
        command = [str(pythonw), "-m", "usbscreen", *options]
        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command))
    subprocess.Popen(command, cwd=Path.home(), creationflags=subprocess.DETACHED_PROCESS, close_fds=True)
