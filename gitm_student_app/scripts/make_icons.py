"""Create web icons from the official GITM logo without stretching it.

Usage:  python scripts/make_icons.py path/to/official_logo.jpg
Outputs (into static/img/): gitm_logo.png, favicon.png, apple-touch-icon.png,
icon-192.png, icon-512.png.  Icons are the full logo centred on a square white
canvas (aspect ratio preserved, nothing cropped or distorted).
"""
import sys
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "static" / "img"


def square_icon(logo: Image.Image, size: int, padding_ratio: float = 0.06) -> Image.Image:
    canvas = Image.new("RGB", (size, size), "white")
    inner = int(size * (1 - 2 * padding_ratio))
    scale = min(inner / logo.width, inner / logo.height)
    resized = logo.resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))), Image.LANCZOS)
    canvas.paste(resized, ((size - resized.width) // 2, (size - resized.height) // 2))
    return canvas


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/make_icons.py path/to/official_logo.jpg")
    logo = Image.open(sys.argv[1]).convert("RGB")
    OUT.mkdir(parents=True, exist_ok=True)
    logo.save(OUT / "gitm_logo.png", optimize=True)
    for name, size in (("favicon.png", 64), ("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
        square_icon(logo, size).save(OUT / name, optimize=True)
    print("Icons written to", OUT)


if __name__ == "__main__":
    main()
