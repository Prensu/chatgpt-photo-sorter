"""Offline workflow tests. Never uses your library, Codex account or API keys."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import common
import label_chatgpt as chatgpt


def read(path):
    return json.loads(path.read_text())


def hashes(folder):
    return {
        str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in folder.rglob("*")
        if p.is_file()
    }


class Validation(unittest.TestCase):
    def test_schema_requires_every_id_and_correct_kind(self):
        batch = [{"id": 7, "kind": "photo"}, {"id": 112, "kind": "video"}]
        schema = chatgpt.schema_for(batch, common.load(common.CATEGORIES))
        valid = {"7": "travel", "112": "vtravel"}
        self.assertEqual(chatgpt.validate(valid, schema), valid)
        for wrong in [
            None,
            [],
            {},
            {"7": "travel"},
            {**valid, "1": "food"},
            {**valid, "7": "vtravel"},
            {**valid, "112": "no-such-key"},
        ]:
            with self.assertRaises(ValueError):
                chatgpt.validate(wrong, schema)

    def test_missing_cli(self):
        with (
            patch.object(shutil, "which", return_value=None),
            self.assertRaisesRegex(RuntimeError, "Install Codex"),
        ):
            chatgpt.check_login()

    def test_reject_unsafe_or_clashing_folders(self):
        cats = common.load(common.CATEGORIES)
        for name in ("..", "../outside", "/tmp/path", "_Review", "sorted.csv", "Selfies"):
            with self.assertRaises(ValueError):
                common.validate_categories([*cats, dict(cats[0], key="test", label=name)])


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / "app"
        self.photos = self.root / "private-name"
        self.dest = self.root / "export"
        self.photos.mkdir()
        shutil.copytree(ROOT / "scripts", self.app / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "categories.json", self.app)
        self.data = self.app / "dashboard" / "data"
        self.fake = self.root / "codex"
        shutil.copy(ROOT / "tests" / "fake_codex.py", self.fake)
        self.fake.chmod(0o755)
        self.env = dict(
            os.environ,
            PATH=str(self.root) + os.pathsep + os.environ["PATH"],
            OPENAI_API_KEY="dummy",
            CODEX_API_KEY="dummy",
            SORTER_MODEL="",
        )
        self.source = {"source": str(self.photos), "dest": str(self.dest), "consent": True}

    def picture(self, name, seed):
        path = self.photos / name
        path.parent.mkdir(parents=True, exist_ok=True)
        import random

        raster = random.Random(seed).randbytes(128 * 128 * 3)
        Image.frombytes("RGB", (128, 128), raster).save(path)
        return path

    def script(self, name, *args, ok=True):
        result = subprocess.run(
            [sys.executable, self.app / "scripts" / (name + ".py"), *args],
            capture_output=True,
            text=True,
            env=self.env,
            timeout=40,
            check=False,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def server(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}/api/"
        process = subprocess.Popen(
            [sys.executable, self.app / "scripts/server.py"],
            env=dict(self.env, PORT=str(port)),
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.terminate)
        for _ in range(80):
            try:
                return self.api("state")
            except urllib.error.URLError:
                time.sleep(0.05)
        self.fail("Dashboard server did not start")

    def api(self, endpoint, body=None, status=200, **headers):
        req = urllib.request.Request(
            self.url + endpoint,
            json.dumps(body).encode() if body is not None else None,
            {"Content-Type": "application/json", **headers},
        )
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            data = json.load(response)
            self.assertEqual(response.code, status, data)
            return data

    def finish(self):
        for _ in range(400):
            state = self.api("state")
            if not state["job"]["running"]:
                self.assertEqual(state["job"]["code"], 0, state["job"]["log"])
                return state
            time.sleep(0.1)
        self.fail("Dashboard job timed out")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
    def test_dashboard_photos_video_duplicates_resort_and_override(self):
        first = self.picture("one/a.jpg", 1)
        self.picture("two/a.jpg", 2)
        self.picture("three/a.jpg", 3)
        shutil.copy(first, self.photos / "copy.jpg")
        self.picture(".hidden/test.jpg", 5)
        (self.photos / "link.jpg").symlink_to(first)
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x180:r=5",
                "-t",
                "1",
                "-c:v",
                "mpeg4",
                self.photos / "clip.mp4",
            ],
            check=True,
        )
        before = hashes(self.photos)
        self.assertTrue(self.server()["codex_cli"])
        self.assertTrue(self.api("login", {})["ok"])
        info = self.api("peek", self.source)
        self.assertEqual((info["photos"], info["videos"]), (4, 1))
        self.api("sort", self.source)
        state = self.finish()
        self.assertEqual(state["sorted"], str(self.dest))
        self.assertEqual(len(self.api("labels")), 5)
        self.assertEqual(len(list((self.dest / "Travel and nature").glob("*.jpg"))), 3)
        self.assertEqual(len(list((self.dest / "_Review/duplicates").iterdir())), 1)
        self.assertTrue((self.dest / "Travel clips/clip.mp4").is_file())
        self.assertTrue((self.dest / "duplicates.csv").is_file())
        self.assertEqual(len(read(self.root / "calls")), 4)
        self.assertEqual(hashes(self.photos), before)
        prior = hashes(self.dest)
        recs = read(self.data / "inventory.json")
        i = next(r["id"] for r in recs if r["path"] == str(first))
        self.api("move", {"id": i, "key": "vtravel"}, status=400)
        self.api("move", {"id": i, "key": "food"})
        self.api("sort", self.source)
        second = self.finish()
        self.assertTrue((Path(second["sorted"]) / "Food and drinks/a.jpg").is_file())
        self.assertEqual(hashes(self.dest), prior)
        self.assertEqual(hashes(self.photos), before)
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 1)

    def test_preflight_rejects_missing_consent_bad_login_and_nested_path(self):
        self.server()
        self.api("sort", {**self.source, "consent": False}, status=400)
        self.api("sort", self.source, status=403, Origin="https://example.org")
        for name in (self.photos, self.photos / "child", self.root):
            self.api("sort", {**self.source, "dest": str(name)}, status=400)
        (self.root / "api-key").touch()
        error = self.api("sort", self.source, status=400)
        self.assertIn("codex login", error["error"])
        self.assertFalse(self.dest.exists())

    def test_partial_failure_resumes_and_new_rules_invalidate_cache(self):
        for i in range(21):
            self.picture(f"{i:02}.jpg", i)
        self.script("scan", self.photos)
        self.script("dupes")
        flag = self.root / "fail"
        flag.touch()
        self.assertIn("limit", self.script("label_chatgpt", ok=False))
        self.assertIn("Missing", self.script("apply", self.dest, ok=False))
        self.assertFalse(self.dest.exists())
        flag.unlink()
        self.script("label_chatgpt")
        calls = self.root / "calls"
        self.assertEqual([len(json.loads(line)) for line in calls.read_text().splitlines()], [20, 1, 1])
        cats = read(self.app / "categories.json")
        cats[0]["rule"] = "Updated category rule"
        (self.app / "categories.json").write_text(json.dumps(cats))
        self.script("apply", self.dest, ok=False)
        self.script("label_chatgpt")
        self.assertEqual(len(calls.read_text().splitlines()), 5)
        self.picture("00.jpg", 999)
        self.script("scan", self.photos)
        self.script("label_chatgpt")
        self.assertEqual(json.loads(calls.read_text().splitlines()[-1]), ["0"])

    def test_incomplete_reply_stops_before_copy(self):
        self.picture("one.png", 3)
        self.script("scan", self.photos)
        (self.root / "incomplete").touch()
        self.assertIn("invalid labels", self.script("label_chatgpt", ok=False))
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 2)
        self.assertFalse(self.dest.exists())

    def test_unreadable_media_and_existing_destination(self):
        (self.photos / "bad.jpg").write_bytes(b"not an image")
        self.dest.mkdir()
        (self.dest / "sorted.csv").write_text("file\n../private-name/bad.jpg\n")
        self.script("scan", self.photos)
        self.script("dupes")
        self.script("label_chatgpt")
        self.script("apply", self.dest)
        self.assertFalse((self.root / "calls").exists())
        self.assertTrue((self.photos / "bad.jpg").exists())
        self.assertTrue((self.root / "export (2)/Other photos/bad.jpg").exists())
