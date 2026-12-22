"""Tells whether the computer's own displays are on, using Windows power notifications."""

from __future__ import annotations

import ctypes
import sys
import threading
import uuid

GUID_CONSOLE_DISPLAY_STATE = uuid.UUID("6fe69556-704a-47a0-8f24-c28d936fda47")  # 0 off, 1 on, 2 dimmed
DEVICE_NOTIFY_CALLBACK = 2
PBT_POWERSETTINGCHANGE = 0x8013


class PowerSetting(ctypes.Structure):  # POWERBROADCAST_SETTING
    _fields_ = [("guid", ctypes.c_ubyte * 16), ("length", ctypes.c_uint32), ("value", ctypes.c_uint32)]


class DisplayWatcher:
    """`on` is False while Windows has all displays turned off. `changed` is set when that changes.

    On other systems, or if Windows refuses the request, `on` stays True.
    """

    def __init__(self) -> None:
        self.on = True
        self.changed = threading.Event()
        self._handle = ctypes.c_void_p()
        if sys.platform != "win32":
            return

        callback_type = ctypes.WINFUNCTYPE(ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p)

        class Subscription(ctypes.Structure):  # DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS
            _fields_ = [("callback", callback_type), ("context", ctypes.c_void_p)]

        # Windows keeps pointers to these, so they must live as long as the watcher does.
        self._subscription = Subscription(callback_type(self._notify), None)
        self._guid = (ctypes.c_ubyte * 16)(*GUID_CONSOLE_DISPLAY_STATE.bytes_le)
        # Windows reports the current state straight after this, then every change.
        self.error = ctypes.windll.powrprof.PowerSettingRegisterNotification(
            ctypes.byref(self._guid),
            DEVICE_NOTIFY_CALLBACK,
            ctypes.byref(self._subscription),
            ctypes.byref(self._handle),
        )

    def _notify(self, context, event, setting) -> int:  # runs on a Windows thread
        if event == PBT_POWERSETTINGCHANGE and setting:
            data = PowerSetting.from_address(setting)
            if bytes(data.guid) == GUID_CONSOLE_DISPLAY_STATE.bytes_le:
                self.on = data.value != 0
                self.changed.set()
        return 0

    def close(self) -> None:
        if self._handle:
            ctypes.windll.powrprof.PowerSettingUnregisterNotification(self._handle)
            self._handle = ctypes.c_void_p()
