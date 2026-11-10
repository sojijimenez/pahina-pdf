"""Make resources/app.ico: Pahina PDF's own icon in the USAD style (navy rounded square, white page with a folded
corner, gold accent). Needs Pillow, which is a build tool only (requirements-dev.txt), never shipped:
    .venv\\Scripts\\python tools\\make_icon.py"""
import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
PALETTE = json.loads((ROOT / "_working" / "design" / "palette.json").read_text("utf-8"))
NAVY, GOLD, WHITE, BORDER = PALETTE["brand"]["navy"], PALETTE["brand"]["gold"], PALETTE["neutrals"]["white"], PALETTE["neutrals"]["border"]


def icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = lambda v: round(v * size)  # positions are fractions of the icon size
    d.rounded_rectangle((s(1 / 32), s(1 / 32), size - s(1 / 32), size - s(1 / 32)), radius=s(1 / 7), fill=NAVY)
    left, top, right, bottom, fold = s(.27), s(.16), s(.73), s(.84), s(.17)
    d.polygon([(left, top), (right - fold, top), (right, top + fold), (right, bottom), (left, bottom)], fill=WHITE)  # the page
    d.polygon([(right - fold, top), (right - fold, top + fold), (right, top + fold)], fill=BORDER)  # the folded corner
    w = max(2, s(.055))
    d.line([(s(.36), s(.42)), (s(.64), s(.42))], fill=NAVY, width=w)
    d.line([(s(.36), s(.55)), (s(.64), s(.55))], fill=GOLD, width=w + max(1, s(.02)))  # the gold accent: a highlighted line
    d.line([(s(.36), s(.68)), (s(.54), s(.68))], fill=NAVY, width=w)
    return img


def main():
    out = ROOT / "resources"
    out.mkdir(exist_ok=True)
    icon(1024).save(out / "app.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    sheet = Image.new("RGBA", (16 + 32 + 48 + 256 + 50, 270), (240, 244, 250, 255))
    x = 10
    for n in (16, 32, 48, 256):
        sheet.paste(icon(n), (x, 6), icon(n))
        x += n + 10
    shots = ROOT / "_working" / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    sheet.save(shots / "17_icon.png")
    print("wrote", out / "app.ico")


if __name__ == "__main__":
    main()
