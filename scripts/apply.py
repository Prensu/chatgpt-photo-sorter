"""Export validated labels as a fresh set of copies and two CSV reports."""

import csv
import os
import shutil
import sys
from pathlib import Path

from common import DATA, LABELS, categories, folder_name, load, output_path, save
from label_chatgpt import signature


def apply(dest=""):
    src_info = load(Path(DATA, "source.json"), {})
    recs = load(Path(DATA, "inventory.json"), [])
    cats = categories()
    by_key = {c["key"]: c for c in cats}
    current = load(LABELS, {})
    labels = current.get("labels", {})
    if not recs or current.get("signature") != signature(recs, cats):
        raise ValueError("Scan and label this folder with the current rules first.")
    if any(by_key.get(labels.get(str(r["id"])), {}).get("kind") != r["kind"] for r in recs):
        raise ValueError("Missing or invalid labels. Resume the ChatGPT step first.")
    dupes = load(Path(DATA, "dupes.json"))
    if dupes is None:
        raise ValueError("Run duplicate detection before exporting.")
    dupe_of = {d: g for g in dupes for d in g["dupes"]}
    by_id = {r["id"]: r for r in recs}
    out = Path(output_path(src_info["source"], dest))
    out.mkdir(parents=True, exist_ok=True)
    with (
        (out / "sorted.csv").open("x", newline="", encoding="utf-8") as fc,
        (out / "duplicates.csv").open("x", newline="", encoding="utf-8") as fd,
    ):
        wc, wd = csv.writer(fc), csv.writer(fd)
        wc.writerow(["file", "folder", "original_path"])
        wd.writerow(["duplicate", "kept_copy", "type", "duplicate_path", "kept_path"])
        for n, r in enumerate(recs, 1):
            folder = folder_name(by_key[labels[str(r["id"])]])
            if r["id"] in dupe_of:
                group = dupe_of[r["id"]]
                keeper = by_id[group["keep"]]
                wd.writerow([r["name"], keeper["name"], group["type"], r["path"], keeper["path"]])
                folder = os.path.join("_Review", "duplicates")
            directory = out / folder
            directory.mkdir(parents=True, exist_ok=True)
            if directory.resolve() != directory:
                raise ValueError("Unexpected link in the export folder.")
            src = Path(r["path"])
            if src.is_symlink() or src.stat().st_size != r["bytes"]:
                raise ValueError("A source file changed during sorting. Scan again.")
            target = directory / src.name
            index = 2
            while os.path.lexists(target):
                target = directory / f"{src.stem}__{index}{src.suffix}"
                index += 1
            with src.open("rb") as reader, target.open("xb") as writer:
                shutil.copyfileobj(reader, writer, length=1024 * 1024)
            shutil.copystat(src, target)
            wc.writerow([str(target.relative_to(out)), folder, str(src)])
            if n % 25 == 0 or n == len(recs):
                print(f"PROGRESS {n} {len(recs)}", flush=True)
    save(Path(DATA, "categories.json"), cats)
    save(Path(DATA, "labels.json"), labels)
    save(Path(DATA, "source.json"), {**src_info, "sorted": str(out)})
    print(f"Sorted {len(recs)} files into {out}. {len(dupe_of)} copies to review.")


if __name__ == "__main__":
    try:
        apply(sys.argv[1] if len(sys.argv) > 1 else "")
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
