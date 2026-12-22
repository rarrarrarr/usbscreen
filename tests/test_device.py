"""Runs the driver against a simulated panel, so no hardware is needed: python -m unittest"""

import random
import unittest
from unittest import mock

import numpy as np
from PIL import Image

from usbscreen import device


class FakePanel:
    """Follows the real screen's rules, including running any 6-byte packet as a command."""

    def __init__(self, *args, **kwargs):
        self.pixels = np.zeros((480, 320), "<u2")
        self.reply = b""
        self.rect = None
        self.data = b""
        self.commands = []

    def write(self, data):
        for i in range(0, len(data), 64):
            self._packet(data[i : i + 64])

    def _packet(self, packet):
        if len(packet) == 6:
            fields = int.from_bytes(packet[:5], "big")
            x, y, ex, ey = (fields >> 30) & 1023, (fields >> 20) & 1023, (fields >> 10) & 1023, fields & 1023
            self.commands.append((packet[5], x, y, ex, ey))
            if packet[5] == device.CMD_HELLO:
                self.reply += b"\x01" * 6
            elif packet[5] == device.CMD_BITMAP:
                self.rect, self.data = (x, y, ex + 1, ey + 1), b""
        elif self.rect:
            self.data += packet
            x0, y0, x1, y1 = self.rect
            if len(self.data) == (x1 - x0) * (y1 - y0) * 2:
                self.pixels[y0:y1, x0:x1] = np.frombuffer(self.data, "<u2").reshape(y1 - y0, x1 - x0)
                self.rect = None

    def read(self, n):
        out, self.reply = self.reply[:n], self.reply[n:]
        return out

    def reset_input_buffer(self):
        self.reply = b""

    def close(self):
        pass


def open_screen(rotation=0):
    with mock.patch.object(device.serial, "Serial", FakePanel):
        return device.Screen("FAKE", rotation)


class ScreenTest(unittest.TestCase):
    def test_random_updates_reach_the_panel_exactly(self):
        rng = random.Random(1)
        screen = open_screen()
        image = Image.new("RGB", screen.size)
        for _ in range(60):
            x, y = rng.randrange(320), rng.randrange(480)
            color = tuple(rng.randrange(256) for _ in range(3))
            image.paste(color, (x, y, x + rng.randrange(1, 90), y + rng.randrange(1, 90)))
            screen.show(image)
            np.testing.assert_array_equal(screen._serial.pixels, device.to_rgb565(image))

    def test_pixels_are_never_run_as_commands(self):
        screen = open_screen()
        image = Image.new("RGB", screen.size)
        screen.show(image)
        screen._serial.commands.clear()
        for width in range(1, 100):
            image.paste((width, 200, 40), (3, 5, 3 + width, 6))
            screen.show(image)
        self.assertEqual({c[0] for c in screen._serial.commands}, {device.CMD_BITMAP})

    def test_unchanged_frame_sends_nothing(self):
        screen = open_screen()
        image = Image.new("RGB", screen.size, "navy")
        self.assertEqual(screen.show(image), 320 * 480 * 2)
        self.assertEqual(screen.show(image), 0)
        image.putpixel((100, 100), (255, 255, 255))
        self.assertEqual(screen.show(image), 64)

    def test_rotation_is_clockwise(self):
        corners = {0: (0, 0), 90: (0, 319), 180: (479, 319), 270: (479, 0)}
        for rotation, corner in corners.items():
            screen = open_screen(rotation)
            self.assertEqual(screen.size, (480, 320) if rotation in (90, 270) else (320, 480))
            image = Image.new("RGB", screen.size)
            image.putpixel((0, 0), (255, 255, 255))
            screen.show(image)
            self.assertEqual(tuple(np.argwhere(screen._serial.pixels)[0]), corner, rotation)

    def test_failed_write_resends_everything(self):
        screen = open_screen()
        image = Image.new("RGB", screen.size)
        screen.show(image)
        image.paste("red", (0, 0, 50, 50))
        with mock.patch.object(screen._serial, "write", side_effect=device.serial.SerialException("gone")):
            with self.assertRaises(device.ScreenError):
                screen.show(image)
        self.assertEqual(screen.show(image), 320 * 480 * 2)

    def test_brightness_is_inverted(self):
        screen = open_screen()
        screen.brightness(100)
        screen.brightness(0)
        self.assertEqual([c[1] for c in screen._serial.commands[-2:]], [0, 255])

    def test_off_is_dark_and_on_restores_brightness(self):
        screen = open_screen()
        image = Image.new("RGB", screen.size)
        screen.show(image)
        screen.off()
        self.assertEqual([c[:2] for c in screen._serial.commands[-2:]], [(device.CMD_OFF, 0), (device.CMD_BRIGHTNESS, 255)])
        screen.on(100)
        self.assertEqual([c[:2] for c in screen._serial.commands[-2:]], [(device.CMD_ON, 0), (device.CMD_BRIGHTNESS, 0)])
        self.assertEqual(screen.show(image), 320 * 480 * 2)


if __name__ == "__main__":
    unittest.main()
