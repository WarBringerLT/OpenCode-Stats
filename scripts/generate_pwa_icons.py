"""Generate install icons matching static/favicon.svg (requires Pillow at build time)."""
from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1] / "static" / "icons"
SCALE = 16


def scaled_box(coords):
    return tuple(round(value * SCALE) for value in coords)


def main():
    image = Image.new("RGB", (64 * SCALE, 64 * SCALE), "#131918")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(scaled_box((1, 1, 63, 63)), radius=16 * SCALE,
                           fill="#131918", outline="#34433b", width=2 * SCALE)
    green = "#bcff4f"
    draw.line([(24 * SCALE, 20 * SCALE), (13 * SCALE, 32 * SCALE),
               (24 * SCALE, 44 * SCALE)], fill=green, width=5 * SCALE, joint="curve")
    for x, y, height in ((30, 35, 11), (40, 27, 19), (50, 18, 28)):
        draw.rounded_rectangle(scaled_box((x, y, x + 6, y + height)),
                               radius=2 * SCALE, fill=green)
    ROOT.mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):
        image.resize((size, size), Image.Resampling.LANCZOS).save(
            ROOT / f"icon-{size}.png")


if __name__ == "__main__":
    main()
