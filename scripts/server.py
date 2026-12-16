"""Local dashboard and the four-stage ChatGPT sorting pipeline."""

import csv
import io
import json
import mimetypes
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from common import (
    CUSTOM,
    DATA,
    IMG,
    LABELS,
    OVERRIDES,
    ROOT,
    categories,
    folder_name,
    load,
    media_files,
    output_path,
    in_place_destination,
    save,
    source_path,
    validate_categories,
)
from label_chatgpt import check_login, identity
from move_files import JOURNAL, create_journal, execute, undo, trash, read_journal, entry_path

PORT = int(os.environ.get("PORT", "8765"))
DASH = os.path.join(ROOT, "dashboard")
PEEK = os.path.join(DASH, "peek")
SCRIPTS = os.path.join(ROOT, "scripts")
MUTATION = threading.Lock()
job = {
    "step": None,
    "running": False,
    "log": [],
    "code": None,
    "phase": None,
    "phases": [],
    "done": 0,
    "total": 0,
    "started": None,
    "phase_started": None,
    "timings": {},
}


def move_info():
    src = load(Path(DATA, 'source.json'), {})
    dest = src.get('sorted')
    moved = src.get('sort_mode') in ('move', 'inplace')
    return src, dest, moved


def record_path(rec):
    _, dest, moved = move_info()
    if moved and dest:
        return str(entry_path(dest, rec['id']))
    return rec['path']


def convert_export():
    src, dest, moved = move_info()
    if moved or not dest or src.get('limit'):
        raise ValueError('A completed, full Copy-mode export is required.')
    if not Path(DATA, 'labels.json').exists():
        raise ValueError('No completed export found.')
    records = load(Path(DATA, 'inventory.json'), [])
    by_path = {r['path']: r for r in records}
    entries = []
    with (Path(dest) / 'sorted.csv').open(newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            r = by_path.pop(row['original_path'], None)
            if r is None:
                raise ValueError('Export manifest does not match current inventory.')
            entries.append({'id': r['id'], 'source': r['path'], 'target': str(Path(dest) / row['file']), 'sha256': r['sha256']})
    if by_path:
        raise ValueError('Export manifest is incomplete.')
    create_journal(src['source'], dest, entries, convert=True)
    save(Path(DATA, 'source.json'), {**src, 'sort_mode': 'move', 'move_complete': False})
    execute(dest)
    save(Path(DATA, 'source.json'), {**src, 'sort_mode': 'move', 'move_complete': True})


def undo_current():
    src, dest, moved = move_info()
    if not moved or not dest:
        raise ValueError('No current move journal.')
    result = undo(dest)
    if not result['conflicts']:
        save(Path(DATA, 'source.json'), {**src, 'sorted': None, 'sort_mode': 'copy', 'move_complete': False})
    return result


def state():
    inv = load(Path(DATA, "inventory.json"), [])
    src = load(Path(DATA, "source.json"), {})
    _, dest, moved = move_info()
    journal = bool(moved and dest and (Path(dest) / JOURNAL).is_file())
    available = None
    if journal and not job['running'] and src.get('move_complete'):
        try:
            _, entries = read_journal(dest)
            available = [e['id'] for e in entries if Path(e['target']).is_file() and not Path(e['source']).exists()]
        except (OSError, ValueError):
            pass
    return {
        'sort_mode': src.get('sort_mode') if moved else 'copy',
        'undo_available': journal,
        'can_convert': bool(dest and not moved and not src.get('limit') and Path(DATA, 'labels.json').exists()),
        'available_ids': available,
        "app": "chatgpt-photo-sorter",
        "categories": categories(),
        "source": src.get("source"),
        "limit": src.get("limit"),
        "sorted": src.get("sorted"),
        "files": len(inv),
        "bytes": sum(r["bytes"] for r in inv),
        "steps": {"apply": bool(src.get("sorted")) and Path(DATA, "labels.json").exists() and (not moved or (journal and src.get("move_complete")))},
        "codex_cli": bool(shutil.which("codex")),
        "video_ready": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "picker": sys.platform == "darwin"
        or bool(shutil.which("zenity") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))),
        "job": {**job, "log": job["log"][-40:], "now": time.time()},
        "platform": sys.platform,
    }


def sort_all(args):
    if args.get("consent") is not True:
        raise ValueError("Confirm sending small previews to OpenAI before sorting.")
    source = source_path(args.get("source", ""))
    limit = int(args.get("limit") or 0)
    if limit < 0:
        raise ValueError("Invalid sample size.")
    sort_mode = args.get('sort_mode', 'copy')
    if sort_mode not in ('copy', 'move', 'inplace'):
        raise ValueError('Unknown sorting mode.')
    dest = (in_place_destination(source, args.get("dest", "").strip()) if sort_mode == 'inplace'
            else output_path(source, args.get("dest", "").strip()))
    prior, prior_dest, moved = move_info()
    if moved and not prior.get('move_complete'):
        raise ValueError('Undo the interrupted move before starting another sort.')
    if sort_mode == 'move':
        # Moving a previously organized in-place library would invalidate its undo paths.
        in_place_destination(source)
    if sort_mode != 'copy' and (limit or args.get('move_consent') is not True):
        raise ValueError('Move mode requires a full sort and explicit confirmation.')
    if sort_mode == 'inplace' and not any(media_files(source, in_place=True)):
        raise ValueError('No unsorted photos or videos found outside the existing category folders.')
    check_login()
    phases = {
        "scan": ["scan.py", source, "--limit", str(limit), *(["--in-place"] if sort_mode == "inplace" else [])],
        "dupes": ["dupes.py"],
        "label": ["label_chatgpt.py"],
        "apply": ["apply.py", dest, sort_mode],
    }
    now = time.time()
    job.update(
        step="sort",
        running=True,
        log=[],
        code=None,
        phase="scan",
        phases=list(phases),
        done=0,
        total=0,
        started=now,
        phase_started=now,
        timings={},
        source=source,
        dest=dest,
        limit=limit,
        sort_mode=sort_mode,
    )

    def body():
        try:
            for name, (script, *params) in phases.items():
                job.update(phase=name, done=0, total=0, phase_started=time.time())
                command = [sys.executable, "-u", os.path.join(SCRIPTS, script), *params]
                with subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    cwd=ROOT,
                ) as proc:
                    for line in proc.stdout:
                        progress = re.match(r"PROGRESS (\d+) (\d+)", line)
                        if progress:
                            job.update(done=int(progress[1]), total=int(progress[2]))
                        else:
                            job["log"].append(line.rstrip())
                job["timings"][name] = round(time.time() - job["phase_started"], 1)
                if proc.returncode:
                    job["code"] = proc.returncode
                    return
            job.update(code=0, phase="done")
        except Exception as error:
            job["log"].append(str(error))
            job["code"] = 1
        finally:
            job["running"] = False

    threading.Thread(target=body, daemon=True).start()


def peek(source):
    source = source_path(source)
    photos, videos, size, pics = 0, 0, 0, []
    for path in media_files(source):
        if os.path.splitext(path)[1].lower() in IMG:
            photos += 1
            pics.append(path)
        else:
            videos += 1
        size += os.path.getsize(path)
    shutil.rmtree(PEEK, ignore_errors=True)
    os.makedirs(PEEK)
    from PIL import Image, ImageOps

    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except ImportError:
        pass
    out, stamp = [], int(time.time())
    for i, p in enumerate(random.Random(3).sample(pics, min(60, len(pics)))):
        try:
            with Image.open(p) as im:
                im.draft("RGB", (160, 160))
                im = ImageOps.exif_transpose(im).convert("RGB")
                s = min(im.size)
                im = im.crop(
                    ((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)
                ).resize((64, 64))
                im.save(os.path.join(PEEK, f"{i}.jpg"), quality=70)
                out.append(f"peek/{i}.jpg?{stamp}")
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    in_place = {"photos": 0, "videos": 0, "bytes": 0}
    for path in media_files(source, in_place=True):
        in_place["photos" if os.path.splitext(path)[1].lower() in IMG else "videos"] += 1
        in_place["bytes"] += os.path.getsize(path)
    return {
        "in_place": in_place,
        "source": source,
        "photos": photos,
        "videos": videos,
        "bytes": size,
        "previews": out,
        "suggested_dest": source + " (sorted)",
    }


def open_path(path, reveal=False):
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", path] if reveal else ["open", path], check=False)
    elif sys.platform.startswith("win"):
        subprocess.run(["explorer", "/select," + path] if reveal else ["explorer", path], check=False)
    else:
        subprocess.run(["xdg-open", os.path.dirname(path) if reveal else path], check=False)


def pick_folder(destination):
    prompt = "Choose a destination for copies" if destination else "Choose the folder with your photos"
    if sys.platform == "darwin":
        cmd = ["osascript", "-e", f'POSIX path of (choose folder with prompt "{prompt}")']
    elif shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", "--title", prompt]
    else:
        return None
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return result.stdout.strip() or None


def find_record(i):
    return next((r for r in load(Path(DATA, "inventory.json"), []) if r["id"] == int(i)), None)


def set_override(i, key):
    if move_info()[2]:
        raise ValueError("Use your file manager to reorganize moved files.")
    rec = find_record(i)
    if not rec or not any(c["key"] == key and c["kind"] == rec["kind"] for c in categories()):
        raise ValueError("Choose a matching folder for this file.")
    if any(rec["id"] in group["dupes"] for group in load(Path(DATA, "dupes.json"), [])):
        raise ValueError("Duplicate copies stay in the review folder.")
    labels = load(Path(DATA, "labels.json"), {})
    if str(i) not in labels:
        raise ValueError("Finish sorting before changing labels.")
    overrides = load(OVERRIDES, {})
    overrides[rec["path"]] = {"identity": identity(rec), "key": key}
    save(OVERRIDES, overrides)
    labels[str(i)] = key
    save(Path(DATA, "labels.json"), labels)


def open_result(body):
    if body.get("id") is not None:
        rec = find_record(body["id"])
        if not rec:
            raise ValueError("File not found.")
        return open_path(record_path(rec), reveal=True)
    dest = load(Path(DATA, "source.json"), {}).get("sorted")
    if not dest or not os.path.isdir(dest):
        raise ValueError("No export found.")
    folder = body.get("folder", "")
    if folder not in ["", "_Review/duplicates", *(folder_name(c) for c in categories())]:
        raise ValueError("Unknown folder.")
    path = os.path.join(dest, folder)
    open_path(path if os.path.isdir(path) else dest)


class H(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DASH, **kwargs)

    def log_message(self, *args):
        pass

    def local_request(self):
        hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        host = self.headers.get("Host")
        return host in hosts and self.headers.get("Origin") in (None, "http://" + host)

    def send_json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        )
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)

    def do_HEAD(self):
        if not self.local_request():
            return self.send_error(403)
        return super().do_HEAD()

    def do_GET(self):
        if not self.local_request():
            return self.send_json({"error": "Forbidden"}, 403)
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/state":
            return self.send_json(state())
        if path == "/api/labels":
            return self.send_json(load(LABELS, {}).get("labels", {}))
        m = re.fullmatch(r"/api/file/(\d+)", path)
        if m:
            return self.send_original(int(m[1]))
        return super().do_GET()

    def send_original(self, i):
        rec = find_record(i)
        if not rec:
            return self.send_error(404)
        try:
            path = record_path(rec)
        except (OSError, ValueError):
            return self.send_error(404)
        if not os.path.isfile(path) or os.path.islink(path):
            return self.send_error(404)
        if rec["ext"] in (".heic", ".heif", ".tif", ".tiff", ".bmp"):  # browsers can't show these: convert
            from PIL import Image, ImageOps

            try:
                from pillow_heif import register_heif_opener

                register_heif_opener()
            except ImportError:
                pass
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
            im.thumbnail((2400, 2400))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
            b = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if rec["ext"] == ".mov":
            ctype = "video/mp4"  # most iPhone .mov files play fine as mp4
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                start = int(m.group(1) or 0)
                end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        if not self.local_request() or self.headers.get_content_type() != "application/json":
            return self.send_json({"error": "Forbidden"}, 403)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 256 * 1024:
                raise ValueError("Invalid request length.")
            body = json.loads(self.rfile.read(n))
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/pick":
                return self.send_json({"path": pick_folder(body.get("destination"))})
            if path == "/api/open":
                open_result(body)
                return self.send_json({"ok": True})
            if path == "/api/login":
                check_login()
                return self.send_json({"ok": True})
            with MUTATION:
                if job["running"]:
                    return self.send_json({"error": "Wait for sorting to finish."}, 409)
                if path == "/api/sort":
                    sort_all(body)
                elif path == '/api/convert-export':
                    if body.get('confirm') is not True:
                        raise ValueError('Confirm conversion first.')
                    convert_export()
                elif path == '/api/undo-sort':
                    if body.get('confirm') is not True:
                        raise ValueError('Confirm undo first.')
                    return self.send_json(undo_current())
                elif path == '/api/trash':
                    src, dest, moved = move_info()
                    if not moved or not src.get('move_complete') or body.get('confirm') is not True:
                        raise ValueError('Trash requires a completed Move-mode export and confirmation.')
                    trash(dest, body['id'])
                elif path == "/api/peek":
                    return self.send_json(peek(body.get("source", "")))
                elif path == "/api/categories":
                    save(CUSTOM, validate_categories(body["categories"]))
                elif path == "/api/move":
                    set_override(body["id"], body["key"])
                else:
                    return self.send_json({"error": "Unknown request"}, 404)
        except (RuntimeError, OSError, TypeError, ValueError, KeyError, AttributeError, subprocess.CalledProcessError) as error:
            return self.send_json({"error": str(error)}, 400)
        return self.send_json(state())


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"ChatGPT Photo Sorter at http://127.0.0.1:{PORT}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
