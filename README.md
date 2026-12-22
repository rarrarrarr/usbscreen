# usbscreen

Shows anything you like on the cheap USB "PC monitor" screens sold on AliExpress. No vendor app needed.

<div align="center">

![The Claude usage display: session and weekly usage bars, each with a countdown to its reset](docs/claude.png)

*The built-in [Claude usage](#claude-usage) display, as sent to the screen.*

</div>

It's written for the screen that identifies itself as `UsbMonitor`, with USB ID `1A86:5722` and serial
`USB35INCHIPSV2`. Mine reports itself as the 320x480 model. The code also accepts the 480x800 and
600x1024 models that use the same protocol, but those haven't been tested.

## Install

With [uv](https://docs.astral.sh/uv/), from this folder:

```powershell
uv tool install .
```

That makes the `usbscreen` command work in any terminal. It's a copy, so after changing the code, stop
the Claude display if it's running (`usbscreen claude --stop`) and run `uv tool install --reinstall .`

## Command line

```powershell
usbscreen info                              # identify the screen
usbscreen test                              # test card
usbscreen image photo.jpg --fit cover       # contain (default), cover or stretch
usbscreen image animation.gif               # plays until Ctrl+C
usbscreen text "Back at\n3:30" --color gold
usbscreen mirror --monitor 2                # live copy of a monitor
usbscreen mirror --region 0 0 640 960       # live copy of part of the desktop: X Y W H
usbscreen brightness 60
usbscreen off                               # and: on, clear [color]
usbscreen --rotate 90 image photo.jpg       # 0, 90, 180 or 270; goes before the command
```

## Claude usage

```powershell
usbscreen --rotate 90 claude                # session and weekly usage, until Ctrl+C
usbscreen --rotate 90 claude --startup on   # run in the background, now and at every Windows login
usbscreen claude --stop                     # stop it, to use the screen for something else
usbscreen claude --startup off              # stop it and don't run it at login
```

This needs [Claude Code](https://code.claude.com) installed and signed in with a Claude subscription.
It runs `claude -p "/usage"` every 30 seconds (`--interval` changes that), which uses no tokens.

Bars turn amber at 75% and red at 90%. The faint line on each bar shows how much of the session or week
has passed: if the bar is behind it, you're on pace to stay under the limit. If updates fail for 15
minutes, it shows "No data" instead of old numbers.

On Windows, the screen goes dark when Windows turns off all of the computer's displays, and lights up
again when they come back on. It returns to the brightness last set with `usbscreen brightness`, or 70%.
`usbscreen brightness` also works while this display is running, without stopping it.

`/usage` output is meant for people, so a Claude Code update could change it and break this. The text
matching is at the top of [usbscreen/claude.py](usbscreen/claude.py).

## Python

Draw any Pillow image and show it. Only the parts that changed are sent.

```python
import time
from PIL import Image
from usbscreen import Screen, text_image

with Screen(rotation=90) as screen:
    while True:
        screen.show(text_image(time.strftime("%H:%M:%S"), screen.size))
        time.sleep(0.2)
```

## Limits

- **Speed:** the screen accepts about 222 kB/s. A full 320x480 redraw takes about 1.4 seconds, while a
  small moving object runs at about 26 updates per second. Dashboards, clocks and photos work well;
  full-screen video doesn't.
- **Not a Windows display:** the screen is a serial port, so it doesn't appear in Display settings.
  To use it as extra desktop space, install a virtual display driver and run `usbscreen mirror`
  on the virtual monitor.
- **One program at a time** can use the screen.

## Development

```powershell
uv run usbscreen info          # run the code in this folder, without installing it
uv run python -m unittest      # tests; they use a simulated panel, so no screen is needed
```

The protocol is described at the top of
[usbscreen/device.py](usbscreen/device.py).

## Credits

The screen's basic protocol was worked out by
[turing-smart-screen-python](https://github.com/mathoudebine/turing-smart-screen-python): the commands and
how they're packed, the pixel format, the brightness scale and the panel sizes. This driver is a separate
implementation, written after reading that project's source. The speed and packet-size behavior described
in `device.py` came from testing a real screen.

That project is also worth a look if you want a ready-made PC stats monitor.

## License

[MIT](LICENSE)
