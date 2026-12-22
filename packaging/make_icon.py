"""Draws the application icon (a small mass spectrum) and writes it in the
formats the build needs:  python packaging/make_icon.py <output folder>
-> msparser.png (1024 px), msparser.ico (Windows), msparser.icns (macOS)."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BLUE, WHITE = (42, 120, 214, 255), (255, 255, 255, 255)


def draw(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size // 16
    d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=size // 5, fill=BLUE)
    base = int(size * 0.76)
    d.line([(int(size * 0.2), base), (int(size * 0.8), base)], fill=WHITE, width=size // 40)
    bars = [(0.28, 0.30), (0.38, 0.55), (0.48, 0.22), (0.58, 0.40), (0.68, 0.12)]  # (x, top) as fractions
    for x, top in bars:
        cx, w = int(size * x), size // 22
        d.rounded_rectangle([cx - w // 2, int(size * top), cx + w // 2, base], radius=w // 3, fill=WHITE)
    return img


def main(out: str) -> None:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    img = draw()
    img.save(folder / "msparser.png")
    img.save(folder / "msparser.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    try:
        img.save(folder / "msparser.icns")
    except (OSError, KeyError, ValueError) as e:  # ICNS writing is not available everywhere
        print(f"icns not written ({e}); PyInstaller converts the PNG instead")
    print(f"icons written to {folder}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/icon")
