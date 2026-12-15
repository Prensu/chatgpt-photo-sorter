"""Render a numbered grid without filenames, paths, EXIF or audio."""

from pathlib import Path

from common import THUMBS
from PIL import Image, ImageDraw, ImageFont

BATCH = 20
CELL = 240
COLUMNS = 5


def make_sheet(records, path):
    rows = (len(records) + COLUMNS - 1) // COLUMNS
    image = Image.new("RGB", (min(COLUMNS, len(records)) * CELL, rows * CELL), "#181818")
    draw = ImageDraw.Draw(image)
    for name in ("DejaVuSans-Bold.ttf", "/System/Library/Fonts/Helvetica.ttc", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, 20)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default(size=20)
    for index, rec in enumerate(records):
        x, y = index % COLUMNS * CELL, index // COLUMNS * CELL
        with Image.open(Path(THUMBS, f"{rec['id']}.jpg")) as thumb:
            image.paste(thumb.resize((208, 208)), (x + 16, y + 30))
        tag = f"{rec['id']}  {rec['kind'].upper()}"
        if rec["kind"] == "video":
            tag += f" {rec.get('duration', 0):.0f}s"
        draw.text((x + 12, y + 3), tag, fill="#ffe679", font=font)
    image.save(path, quality=88)
