import os

# numpy's OpenBLAS reserves about 30 MB per CPU thread when it loads, and
# nothing here needs its threads. This must be set before numpy is imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from .device import Screen, ScreenError, find_port
from .render import fit, test_card, text_image

__all__ = ["Screen", "ScreenError", "find_port", "fit", "test_card", "text_image"]
