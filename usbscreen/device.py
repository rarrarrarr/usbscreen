"""Driver for "UsbMonitor" USB serial screens (USB ID 1A86:5722, serial USB35INCHIPSV2).

The basic protocol was worked out by the turing-smart-screen-python project
(https://github.com/mathoudebine/turing-smart-screen-python), and was learned from its source:

* The screen is a USB CDC serial port.
* A command is 6 bytes: x, y, ex, ey packed as 10-bit big-endian fields, then the command number.
* BITMAP is followed by raw RGB565 little-endian pixels for the inclusive rectangle x..ex, y..ey.
* Brightness runs backwards: 0 is brightest and 255 is darkest.
* The reply to HELLO says which size of panel it is.

These were found by testing a real 320x480 screen:

* It accepts about 222 kB/s, well above what the nominal baud rate would allow.
* Commands are recognised by USB packet size. Each must be sent in its own write, and any 6-byte
  packet is run as a command, even in the middle of image data. Image data whose length is
  6 mod 64 therefore ends in a packet that gets executed. TILE_W and TILE_H below prevent that.
"""

from __future__ import annotations

import numpy as np
import serial
from PIL import Image
from serial.tools import list_ports

USB_ID = (0x1A86, 0x5722)

CMD_HELLO = 69
CMD_CLEAR = 102
CMD_OFF = 108
CMD_ON = 109
CMD_BRIGHTNESS = 110
CMD_ORIENTATION = 121
CMD_BITMAP = 197

# HELLO reply -> panel size. Only the first has been tested here.
PANELS = {1: (320, 480), 2: (480, 800), 3: (600, 1024)}

# Updates are aligned to this grid. One tile is 8 * 4 * 2 = 64 bytes, exactly one USB packet, so
# image data never ends in a short packet that the screen could mistake for a command.
TILE_W, TILE_H = 8, 4

WRITE_CHUNK = 16384  # a multiple of 64, small enough that Ctrl+C responds quickly


class ScreenError(Exception):
    """The screen is missing, busy, or stopped responding."""


class ScreenBusy(ScreenError):
    """Another program has the screen open."""


def find_port() -> str:
    """Return the serial port of the first connected screen."""
    for port in list_ports.comports():
        if (port.vid, port.pid) == USB_ID:
            return port.device
    raise ScreenError("No screen found (looked for USB ID 1A86:5722). Is it plugged in?")


def command(number: int, x: int = 0, y: int = 0, ex: int = 0, ey: int = 0) -> bytes:
    packed = (x << 30) | (y << 20) | (ex << 10) | ey
    return packed.to_bytes(5, "big") + bytes([number])


def to_rgb565(image: Image.Image) -> np.ndarray:
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)).astype("<u2")


def dirty_rects(old: np.ndarray | None, new: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Return (x0, y0, x1, y1) rectangles, ends exclusive, that cover every changed pixel."""
    height, width = new.shape
    if old is None:
        return [(0, 0, width, height)]
    tiles = (old != new).reshape(height // TILE_H, TILE_H, width // TILE_W, TILE_W).any(axis=(1, 3))

    rects = []
    open_runs: dict[tuple[int, int], int] = {}  # (first column, end column) -> starting row
    for row in range(tiles.shape[0] + 1):
        runs = set()
        if row < tiles.shape[0]:
            edges = np.flatnonzero(np.diff(np.r_[False, tiles[row], False].astype(np.int8)))
            runs = {(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])}
        for run in [r for r in open_runs if r not in runs]:
            top = open_runs.pop(run)
            rects.append((run[0] * TILE_W, top * TILE_H, run[1] * TILE_W, row * TILE_H))
        for run in runs:
            open_runs.setdefault(run, row)
    return sorted(rects, key=lambda r: (r[1], r[0]))


class Screen:
    """A connected screen.

    `rotation` is 0, 90, 180 or 270 degrees clockwise; 90 and 270 give a landscape canvas.
    `size` is the (width, height) to draw at, after rotation.
    """

    def __init__(self, port: str | None = None, rotation: int = 0):
        if rotation not in (0, 90, 180, 270):
            raise ValueError("rotation must be 0, 90, 180 or 270")
        self.port = port or find_port()
        self.rotation = rotation
        self._shown: np.ndarray | None = None  # what the panel displays; None = unknown
        try:
            self._serial = serial.Serial(self.port, 115200, timeout=1, write_timeout=10, rtscts=True)
        except serial.SerialException as e:
            if "PermissionError" in str(e):
                raise ScreenBusy(f"Another program is using the screen on {self.port}.") from e
            raise ScreenError(f"Can't open {self.port}: {e}") from e
        try:
            self.panel_size = self._identify()
            w, h = self.panel_size
            # Rotation is done on the PC, so the panel always stays in its native orientation.
            self._write(command(CMD_ORIENTATION) + bytes([100, w >> 8, w & 255, h >> 8, h & 255]) + bytes(5))
        except BaseException:
            self.close()
            raise

    @property
    def size(self) -> tuple[int, int]:
        w, h = self.panel_size
        return (h, w) if self.rotation in (90, 270) else (w, h)

    def show(self, image: Image.Image) -> int:
        """Display an image of exactly `size`. Sends only what changed; returns bytes sent."""
        if image.size != self.size:
            raise ValueError(f"image is {image.size}, screen is {self.size}; see usbscreen.fit()")
        frame = np.ascontiguousarray(np.rot90(to_rgb565(image), k=-self.rotation // 90))
        rects = dirty_rects(self._shown, frame)
        # If a write fails part way, the panel's contents are unknown and the next frame is sent whole.
        self._shown = None
        sent = 0
        for x0, y0, x1, y1 in rects:
            data = frame[y0:y1, x0:x1].tobytes()
            self._write(command(CMD_BITMAP, x0, y0, x1 - 1, y1 - 1))
            for i in range(0, len(data), WRITE_CHUNK):
                self._write(data[i : i + WRITE_CHUNK])
            sent += len(data)
        self._shown = frame
        return sent

    def clear(self, color: str | tuple[int, int, int] = "black") -> None:
        self.show(Image.new("RGB", self.size, color))

    def brightness(self, percent: int) -> None:
        if not 0 <= percent <= 100:
            raise ValueError("brightness must be 0 to 100")
        self._write(command(CMD_BRIGHTNESS, x=round(255 * (100 - percent) / 100)))  # 0 is brightest

    def on(self, brightness: int) -> None:
        self._write(command(CMD_ON))
        self.brightness(brightness)

    def off(self) -> None:
        """Go dark. Brightness goes to 0 too, because CMD_OFF alone leaves the backlight glowing."""
        self._write(command(CMD_OFF))
        self.brightness(0)
        self._shown = None  # send the next image whole, in case the panel forgets its contents

    def sync(self) -> None:
        """Wait until the screen has processed everything sent so far."""
        self._identify()

    def close(self) -> None:
        self._serial.close()

    def __enter__(self) -> Screen:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _identify(self) -> tuple[int, int]:
        try:
            self._serial.reset_input_buffer()
            self._write(bytes([CMD_HELLO] * 6))
            reply = self._serial.read(6)
        except serial.SerialException as e:
            raise ScreenError(f"Lost connection to the screen: {e}") from e
        if len(reply) != 6 or len(set(reply)) != 1 or reply[0] not in PANELS:
            raise ScreenError(f"Unexpected reply from {self.port}: {reply.hex(' ') or 'nothing'}")
        return PANELS[reply[0]]

    def _write(self, data: bytes) -> None:
        try:
            self._serial.write(data)
        except serial.SerialException as e:
            raise ScreenError(f"Lost connection to the screen: {e}") from e
