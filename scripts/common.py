"""Shared local storage, folder checks and media paths."""

import json
import os
import re
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "dashboard", "data")
THUMBS = os.path.join(DATA, "thumbs")
WORK = os.path.join(ROOT, "work")
LABELS = os.path.join(WORK, "current.json")
OVERRIDES = os.path.join(WORK, "overrides.json")
CATEGORIES = os.path.join(ROOT, "categories.json")
CUSTOM = os.path.join(WORK, "folders.json")
IMG = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VID = {".mov", ".mp4", ".m4v", ".3gp", ".avi", ".mkv", ".webm"}


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, obj):
    """Readers polling for results should only see complete JSON."""
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=parent, delete=False, encoding="utf-8") as f:
        try:
            json.dump(obj, f, indent=1, ensure_ascii=False)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def folder_name(cat):
    return cat["label"].replace("&", "and")


def validate_categories(cats):
    names, keys, kinds = set(), set(), set()
    for cat in cats:
        name = folder_name(cat)
        key = cat["key"]
        if (
            not name.strip(" .")
            or name != name.strip(" .")
            or len(name.encode()) > 200
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or name.casefold() in {"_review", "sorted.csv", "duplicates.csv"}
        ):
            raise ValueError("Use a simple folder name without path separators or reserved characters.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key) or key in keys or name.casefold() in names:
            raise ValueError("Give every folder a different name and key.")
        if cat["kind"] not in ("photo", "video"):
            raise ValueError("Choose a photo or video folder.")
        keys.add(key)
        names.add(name.casefold())
        kinds.add(cat["kind"])
    if kinds != {"photo", "video"}:
        raise ValueError("Keep at least one photo folder and one video folder.")
    return cats


def categories():
    return validate_categories(load(CUSTOM) or load(CATEGORIES))


def source_path(raw):
    if not raw:
        raise ValueError("Choose the folder with your photos first.")
    src = Path(raw).expanduser().resolve()
    if not src.is_dir():
        raise ValueError("That photo folder does not exist.")
    if src.parent == src or any(p.name.lower().endswith(".photoslibrary") for p in (src, *src.parents)):
        raise ValueError("Choose a folder of exported photos.")
    for internal in (Path(ROOT, "dashboard"), Path(WORK), Path(ROOT, ".venv")):
        if src == internal or src in internal.parents or internal in src.parents:
            raise ValueError("Choose a photo folder outside the app's working folders.")
    return str(src)


def output_path(source, raw):
    """A repeat run never overwrites, deletes or trusts a previous export."""
    src = Path(source).resolve()
    dest = Path(raw or (str(src) + " (sorted)")).expanduser().resolve()
    if dest == src or src in dest.parents or dest in src.parents:
        raise ValueError("Choose a separate destination outside the photo folder.")
    if dest == Path(ROOT) or Path(ROOT) in dest.parents:
        raise ValueError("Keep sorted copies outside this project.")
    if dest.exists() and not dest.is_dir():
        raise ValueError("Choose a folder for sorted copies.")
    if dest.exists() and any(dest.iterdir()):
        base = dest
        n = 2
        while dest.exists():
            dest = base.with_name(f"{base.name} ({n})")
            n += 1
    return str(dest)


def in_place_destination(source, raw=''):
    src = Path(source_path(source))
    if raw and Path(raw).expanduser().resolve() != src:
        raise ValueError("In-place sorting requires the selected source as destination.")
    for name in (".sorter-moves.jsonl", ".sorter-moves.jsonl.pending"):
        if os.path.lexists(src / name):
            raise ValueError("This folder has a previous or interrupted sort. Undo it before sorting in place again.")
    return str(src)


def organized_names():
    return {"_review", *(folder_name(c).casefold() for c in categories())}


def media_files(source, in_place=False):
    """The picker count and the actual scan must cover exactly the same files."""
    protected = organized_names() if in_place else set()
    for dp, dirs, files in os.walk(source):
        if in_place and Path(dp) == Path(source):
            dirs[:] = [d for d in dirs if d.casefold() not in protected]
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.lower().endswith(".photoslibrary")]
        for f in files:
            path = os.path.join(dp, f)
            if (
                not f.startswith(".")
                and os.path.splitext(f)[1].lower() in IMG | VID
                and not os.path.islink(path)
                and os.path.isfile(path)
            ):
                yield path
