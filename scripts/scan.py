"""Step 1: inventory a photo folder (any folder, Google Takeout, Apple Photos export...).

  python scripts/scan.py "/path/to/photos"              # everything
  python scripts/scan.py "/path/to/photos" --limit 20  # try a sample first

Records size, sha256, dimensions, video length and (for Google Takeout) the .json sidecar
date for each file, and makes a 256px square preview in dashboard/data/thumbs/.
Read-only on your photos.
"""

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import imagehash
from PIL import Image, ImageOps

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:
    pass

sys.path.insert(0, os.path.dirname(__file__))
from common import DATA, LABELS, THUMBS, VID, media_files, save, source_path, in_place_destination

ap = argparse.ArgumentParser()
ap.add_argument("source")
ap.add_argument("--limit", type=int, default=0, help="only scan a random sample of N files")
ap.add_argument("--in-place", action="store_true", help="skip existing category and review folders")
args = ap.parse_args()
try:
    src = source_path(args.source)
except ValueError as e:
    sys.exit(str(e))
if args.limit < 0:
    sys.exit("Sample size must be positive.")
if args.in_place:
    if args.limit:
        sys.exit("In-place sorts cannot be samples.")
    try:
        in_place_destination(src)
    except ValueError as e:
        sys.exit(str(e))
files = sorted(media_files(src, in_place=args.in_place))
if not files:
    sys.exit("No photos or videos found in that folder.")
for path in [LABELS] + [
    os.path.join(DATA, name + ".json") for name in ("inventory", "labels", "dupes", "source")
]:
    if os.path.isfile(path):
        os.remove(path)

HAS_FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
MINI = os.path.join(DATA, "mini")  # 72px copies for the animation, so hundreds can move smoothly
for d in (THUMBS, MINI):
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(d)


@lru_cache(maxsize=32)
def sidecars(folder):
    return tuple(name for name in os.listdir(folder) if name.endswith(".json"))


def sidecar(path):
    """Google Takeout writes '<file>.json' or '<file>.supplemental-metadata.json' (often truncated)."""
    d, name = os.path.split(path)
    m = re.match(r"(.*?)(\(\d+\))(\.\w+)$", name)  # IMG_1(1).JPG -> IMG_1.JPG...(1).json
    for f in sidecars(d):
        if os.path.islink(os.path.join(d, f)):
            continue
        if m and f.startswith(m.group(1) + m.group(3)) and f.endswith(m.group(2) + ".json"):
            return os.path.join(d, f)
        if not m and f.startswith(name + ".") and not re.search(r"\(\d+\)\.json$", f):
            return os.path.join(d, f)
    return None


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def square(im, size=256):
    im = im.convert("RGB")
    return ImageOps.pad(im, (size, size), color=(24, 24, 24))


def video_info(path, thumb):
    if not HAS_FFMPEG:
        return 0, 0, 0.0
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:stream_tags=rotate:format=duration",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    j = json.loads(r.stdout or "{}")
    s = (j.get("streams") or [{}])[0]
    w, h = s.get("width", 0), s.get("height", 0)
    if str(s.get("tags", {}).get("rotate", "0")) in ("90", "-90", "270"):
        w, h = h, w
    dur = float(j.get("format", {}).get("duration", 0) or 0)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-threads",
            "2",
            "-ss",
            "1" if dur > 2 else "0",
            "-i",
            path,
            "-frames:v",
            "1",
            "-vf",
            "scale=256:256:force_original_aspect_ratio=decrease,pad=256:256:(ow-iw)/2:(oh-ih)/2",
            "-threads",
            "1",
            thumb,
        ],
        timeout=60,
        check=True,
        capture_output=True,
    )
    return w, h, dur


def process(args):
    i, path = args
    ext = os.path.splitext(path)[1].lower()
    kind = "video" if ext in VID else "photo"
    rec = {
        "id": i,
        "path": path,
        "name": os.path.basename(path),
        "ext": ext,
        "kind": kind,
        "bytes": os.path.getsize(path),
        "sha256": sha(path),
    }
    thumb = os.path.join(THUMBS, f"{i}.jpg")
    try:
        if kind == "video":
            rec["w"], rec["h"], rec["duration"] = video_info(path, thumb)
            if not os.path.exists(thumb):  # no ffmpeg: grey placeholder so the dashboard still works
                raise ValueError("No video preview. Check ffmpeg and ffprobe.")
        else:
            with Image.open(path) as im:
                rec["w"], rec["h"] = im.size
                im.draft("RGB", (512, 512))
                square(ImageOps.exif_transpose(im)).save(thumb, quality=80)
        with Image.open(thumb) as t:
            rec["phash"] = str(imagehash.phash(t))
            t.convert("RGB").resize((72, 72)).save(os.path.join(MINI, f"{i}.jpg"), quality=72)
    except Exception as e:  # unreadable file: keep it in the inventory, flag it
        rec["error"] = str(e)[:200]
        Image.new("RGB", (256, 256), (230, 228, 222)).save(thumb)
        Image.new("RGB", (72, 72), (230, 228, 222)).save(os.path.join(MINI, f"{i}.jpg"))
    sc = sidecar(path)
    if sc:
        try:
            with open(sc, encoding="utf-8") as metadata:
                j = json.load(metadata)
            rec["taken"] = int(j.get("photoTakenTime", {}).get("timestamp", 0)) or None
        except (OSError, ValueError, TypeError, AttributeError):
            rec["taken"] = None
    return rec


if args.limit and args.limit < len(files):
    files = sorted(random.Random(0).sample(files, args.limit))
print(f"Scanning {len(files)} files...", flush=True)
if not HAS_FFMPEG and any(os.path.splitext(f)[1].lower() in VID for f in files):
    print("  note: ffmpeg not installed, videos will go to the last video folder without AI labels")

with ThreadPoolExecutor(8) as ex:
    recs = []
    for n, r in enumerate(ex.map(process, enumerate(files)), 1):
        recs.append(r)
        if n % 20 == 0 or n == len(files):
            print(f"PROGRESS {n} {len(files)}", flush=True)
        if n % 200 == 0:
            print(f"  {n}/{len(files)}", flush=True)

save(os.path.join(DATA, "inventory.json"), recs)
save(os.path.join(DATA, "source.json"), {"source": src, "limit": args.limit, "in_place": args.in_place})
bad = [r["name"] for r in recs if "error" in r]
print(
    f"Done: {len(recs)} files ({sum(r['kind'] == 'video' for r in recs)} videos), "
    f"{sum(r['bytes'] for r in recs) / 1e9:.1f} GB" + (f", {len(bad)} unreadable: {bad[:5]}" if bad else "")
)
