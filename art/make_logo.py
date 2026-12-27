"""Draws the logo: the CaptinAI girl wearing our headphones. Needs Pillow.
    python3 art/make_logo.py    # writes headset_deck/logo.png and logo-small.png"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "headset_deck"
BIG, BLUE, WHITE, DARK = 1024, (31, 182, 255, 255), (232, 238, 245, 255), (13, 24, 36, 255)


def headphones(size, thick):
    """Drawn upright around the middle, then tilted to match her head."""
    layer = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(layer)
    k = size / 512

    def box(*xy):
        return [v * k for v in xy]
    # Her head: middle about (296, 240), ears about 128 either side.
    left, right, top, ear = 152, 440, 26, 262
    d.arc(box(left - 6, top - 5, right + 6, top + 2 * (ear - top)), 180, 360, DARK, round((thick + 10) * k))
    d.arc(box(left, top, right, top + 2 * (ear - top)), 180, 360, WHITE, round(thick * k))
    for x, inner in ((left, 1), (right, -1)):
        d.rounded_rectangle(box(x - 30, ear - 60, x + 30, ear + 62), 25 * k, BLUE, DARK, round(5 * k))
        d.rounded_rectangle(box(x - 8 - inner * 8, ear - 34, x + 8 - inner * 8, ear + 36), 8 * k, (150, 222, 255, 255))
    return layer.rotate(-12, Image.Resampling.BICUBIC, center=(296 * k, 240 * k))


def logo(thick, crop, name, size):
    face = Image.open(HERE / "captinai-face.png").convert("RGBA").resize((BIG, BIG), Image.Resampling.LANCZOS)
    phones = headphones(BIG, thick)
    shadow = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 150))
    shadow.putalpha(phones.getchannel("A").point(lambda a: a * 150 // 255))
    face = Image.alpha_composite(face, shadow.filter(ImageFilter.GaussianBlur(14)))
    face = Image.alpha_composite(face, phones)
    # Zoom to crop, with room to spare filled in the picture's own background.
    x, y, w = (round(v * BIG / 512) for v in crop)
    page = Image.new("RGBA", (w, w), face.getpixel((4, 4)))
    page.paste(face, (-x, -y))
    page = page.resize((BIG, BIG), Image.Resampling.LANCZOS)
    mask = Image.new("L", (BIG, BIG))
    ImageDraw.Draw(mask).rounded_rectangle((16, 16, BIG - 16, BIG - 16), 220, 255)
    page.putalpha(mask)
    page.resize((size, size), Image.Resampling.LANCZOS).save(OUT / name, optimize=True)


logo(24, (0, -12, 524), "logo.png", 512)
logo(34, (72, -14, 440), "logo-small.png", 128)
