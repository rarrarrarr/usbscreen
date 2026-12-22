"""Command line: python -m usbscreen --help"""

from __future__ import annotations

import argparse
import sys
import time

from PIL import Image, ImageOps, ImageSequence

from . import claude
from .device import Screen, ScreenBusy, ScreenError
from .render import FIT_MODES, fit, test_card, text_image
from .state import DEFAULT_BRIGHTNESS, save_brightness, saved_brightness


def show_image(screen: Screen, args) -> None:
    with Image.open(args.file) as source:
        if getattr(source, "n_frames", 1) == 1:
            screen.show(fit(ImageOps.exif_transpose(source), screen.size, args.fit))
            return
        frames = [
            (fit(frame, screen.size, args.fit), (frame.info.get("duration") or 100) / 1000)
            for frame in ImageSequence.Iterator(source)
        ]
    print("Playing animation. Press Ctrl+C to stop.")
    start = time.perf_counter()
    total = sum(duration for _, duration in frames)
    while True:
        # Pick the frame for the current time, so slow transfers drop frames instead of lagging.
        position = (time.perf_counter() - start) % total
        for image, duration in frames:
            if position < duration:
                break
            position -= duration
        if not screen.show(image):
            time.sleep(0.01)


def mirror(screen: Screen, args) -> None:
    import mss

    with mss.MSS() as capture:
        if args.region:
            x, y, w, h = args.region
            area = {"left": x, "top": y, "width": w, "height": h}
        else:
            monitors = capture.monitors[1:]
            if not 1 <= args.monitor <= len(monitors):
                raise ValueError(f"--monitor must be 1 to {len(monitors)}")
            area = monitors[args.monitor - 1]
        print(f"Mirroring {area['width']}x{area['height']} at {area['left']},{area['top']}. Press Ctrl+C to stop.")
        while True:
            started = time.perf_counter()
            shot = capture.grab(area)
            image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            screen.show(fit(image, screen.size, args.fit))
            time.sleep(max(0, 1 / args.fps - (time.perf_counter() - started)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="usbscreen", description="Show anything on a UsbMonitor USB screen.")
    parser.add_argument("--port", help="serial port, such as COM4 (default: find it)")
    parser.add_argument("--rotate", type=int, choices=(0, 90, 180, 270), default=0, help="degrees clockwise")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("info", help="identify the screen")
    commands.add_parser("test", help="show a test card")
    commands.add_parser("on", help="turn the display on")
    commands.add_parser("off", help="turn the display off")

    p = commands.add_parser("clear", help="fill with one colour")
    p.add_argument("color", nargs="?", default="black")

    p = commands.add_parser("brightness", help="set brightness")
    p.add_argument("percent", type=int)

    p = commands.add_parser("image", help="show a picture or play an animated GIF")
    p.add_argument("file")
    p.add_argument("--fit", choices=FIT_MODES, default="contain")

    p = commands.add_parser("text", help="show text as large as fits")
    p.add_argument("text", help=r"use \n for a line break")
    p.add_argument("--color", default="white")
    p.add_argument("--background", default="black")

    p = commands.add_parser("mirror", help="copy a monitor, or part of one, live")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--monitor", type=int, default=1, help="monitor number, from 1")
    where.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"), help="desktop pixels")
    p.add_argument("--fit", choices=FIT_MODES, default="contain")
    p.add_argument("--fps", type=float, default=15, help="maximum updates per second")

    p = commands.add_parser("claude", help="show Claude session and weekly usage")
    p.add_argument("--interval", type=float, default=30, metavar="SECONDS", help="time between updates (default: 30)")
    action = p.add_mutually_exclusive_group()
    action.add_argument("--startup", choices=("on", "off"), help="run in the background now and at every Windows login")
    action.add_argument("--stop", action="store_true", help="stop the copy that is running")
    return parser


def run_claude(args) -> None:
    if args.interval < 15:
        raise ValueError("--interval must be at least 15 seconds")
    if args.stop:
        print("Stopping." if claude.stop() else "It isn't running.")
    elif args.startup:
        options = ["--rotate", str(args.rotate), "claude", "--interval", f"{args.interval:g}"]
        if args.port:
            options = ["--port", args.port, *options]
        claude.set_startup(args.startup == "on", options)
        print("Running now, and at every login." if args.startup == "on" else "Stopped, and won't run at login.")
    else:
        claude.run(args.port, args.rotate, args.interval)


def set_brightness(args) -> None:
    if not 0 <= args.percent <= 100:
        raise ValueError("brightness must be 0 to 100")
    try:
        with Screen(args.port) as screen:
            screen.brightness(args.percent)
            screen.sync()
    except ScreenBusy:
        if not claude.is_running():
            raise
        # The Claude display has the screen, and applies the saved level itself.
    save_brightness(args.percent)


def run(args) -> None:
    if args.command == "claude":
        return run_claude(args)
    if args.command == "brightness":
        return set_brightness(args)
    with Screen(args.port, args.rotate) as screen:
        match args.command:
            case "info":
                w, h = screen.panel_size
                print(f"{screen.port}: UsbMonitor screen, {w}x{h}")
            case "test":
                screen.show(test_card(screen.size))
            case "on":
                screen.on(saved_brightness() or DEFAULT_BRIGHTNESS)
            case "off":
                screen.off()
            case "clear":
                screen.clear(args.color)
            case "image":
                show_image(screen, args)
            case "text":
                text = args.text.replace("\\n", "\n")
                screen.show(text_image(text, screen.size, args.color, args.background))
            case "mirror":
                mirror(screen, args)
        screen.sync()


def main() -> int:
    args = build_parser().parse_args()
    try:
        run(args)
    except KeyboardInterrupt:
        pass
    except (ScreenError, claude.UnsupportedError, ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
