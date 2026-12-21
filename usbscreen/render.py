"""Helpers that turn pictures and text into images the size of the screen."""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont, ImageOps

FIT_MODES = ("contain", "cover", "stretch")


def fit(image: Image.Image, size: tuple[int, int], mode: str = "contain", background="black") -> Image.Image:
    """Scale to `size`: contain adds bars, cover crops, stretch distorts."""
    if mode not in FIT_MODES:
        raise ValueError(f"mode must be one of {FIT_MODES}")
    image = image.convert("RGBA")
    if mode == "cover":
        image = ImageOps.fit(image, size, Image.Resampling.LANCZOS)
    elif mode == "stretch":
        image = image.resize(size, Image.Resampling.LANCZOS)
    else:
        image = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size, background)
    canvas.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2), image)
    return canvas


def load_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def text_image(text: str, size: tuple[int, int], color="white", background="black") -> Image.Image:
    """Draw text centred, as large as fits. Line breaks are kept; lines aren't wrapped."""
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    margin = 12
    low, high = 8, max(size)
    while low < high:  # largest font size that fits
        middle = (low + high + 1) // 2
        left, top, right, bottom = draw.multiline_textbbox((0, 0), text, font=load_font(middle))
        if right - left <= size[0] - 2 * margin and bottom - top <= size[1] - 2 * margin:
            low = middle
        else:
            high = middle - 1
    font = load_font(low)
    left, top, right, bottom = draw.multiline_textbbox((0, 0), text, font=font, align="center")
    corner = ((size[0] - left - right) / 2, (size[1] - top - bottom) / 2)
    draw.multiline_text(corner, text, fill=color, font=font, align="center")
    return image


def test_card(size: tuple[int, int]) -> Image.Image:
    """A pattern that shows wrong colours, cropping, mirroring or rotation at a glance."""
    w, h = size
    image = Image.new("RGB", size, "black")
    draw = ImageDraw.Draw(image)
    names = ["red", "lime", "blue", "white"]
    for i, name in enumerate(names):
        x0, x1 = w * i // 4, w * (i + 1) // 4
        draw.rectangle((x0, h // 3, x1 - 1, h * 2 // 3), fill=name)
        label = "green" if name == "lime" else name
        draw.text(((x0 + x1) / 2, h / 2), label, fill="black" if i in (1, 3) else "white", font=load_font(20), anchor="mm")
    draw.rectangle((0, 0, w - 1, h - 1), outline="yellow")
    font = load_font(22)
    draw.text((8, 4), "TOP LEFT", fill="white", font=font)
    draw.text((w - 8, h - 6), "BOTTOM RIGHT", fill="white", font=font, anchor="rd")
    draw.text((w / 2, h / 6 + 10), f"{w} x {h}", fill="white", font=load_font(40), anchor="mm")
    for x in range(w):  # grey ramp
        v = 255 * x // (w - 1)
        draw.line((x, h * 2 // 3 + 10, x, h * 2 // 3 + 50), fill=(v, v, v))
    return image
