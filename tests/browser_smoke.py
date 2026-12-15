"""Smoke test a clean disposable checkout, isolated from personal media and Codex."""

import os
import pathlib
import shutil
import socket
import subprocess
import tempfile

from playwright.sync_api import expect, sync_playwright

app = pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    root = pathlib.Path(tmp) / "app"
    root.mkdir()
    for folder in ["scripts", "dashboard"]:
        shutil.copytree(
            app / folder, root / folder, ignore=shutil.ignore_patterns("data", "peek", "demo", "__pycache__")
        )
    for f in ["start.sh", "categories.json", "requirements.txt"]:
        shutil.copy2(app / f, root)
    (root / ".venv").symlink_to(app / ".venv")
    photos = root.parent / "photos"
    photos.mkdir()
    subprocess.run([app / ".venv/bin/python", "scripts/demo.py"], cwd=root, check=True)
    for i in [10, 121, 435, 575, 805]:
        shutil.copy(root / "dashboard/demo/thumbs" / f"{i}.jpg", photos)
    shutil.copy(photos / "121.jpg", photos / "123.jpg")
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
            photos / "clip.mp4",
        ],
        check=True,
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    shutil.copy(app / "tests/fake_codex.py", root / "codex")
    (root / "codex").chmod(0o755)
    proc = subprocess.Popen(
        ["./start.sh", "--demo"],
        cwd=root,
        env=dict(
            os.environ,
            PORT=str(port),
            DISPLAY="",
            WAYLAND_DISPLAY="",
            PATH=f"{root}:" + os.environ["PATH"],
            NO_BROWSER="1",
        ),
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        for line in proc.stdout:
            print(line)
            if "Ctrl+C" in line:
                break
        base = f"http://127.0.0.1:{port}/"
        b = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM_PATH") or None,
            headless=True,
            args=["--disable-dev-shm-usage"],
        )
        p = b.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(10000)
        button = lambda name: p.get_by_role("button", name=name, exact=True)
        p.goto(base + "?demo&d=1")
        expect(p.locator("#bigN")).to_have_text("1,097")
        button("Replay sort").click()
        expect(p.locator("#pilltext")).to_contain_text("Replaying")
        expect(p.locator("#pilltext")).to_have_text("Sorted · demo", timeout=15000)
        print("Passed demo & replay")
        button("Exit demo").click()
        expect(p.get_by_text("Choose your photos", exact=True).first).to_be_visible()
        button("Check login").click()
        expect(p.get_by_text("✓ Signed in with ChatGPT")).to_be_visible()
        print("Passed setup")
        p.set_viewport_size({"width": 390, "height": 850})
        expect(button("Sort with ChatGPT")).to_be_in_viewport()
        p.set_viewport_size({"width": 1366, "height": 768})
        if button("or type a path").count():
            button("or type a path").click()
        p.get_by_label("Photo folder", exact=True).fill(str(root.parent / "photos"))
        button("Use").click()
        expect(p.get_by_text("6 photos", exact=False)).to_be_visible()
        if button("Next to my photos").count():
            button("Next to my photos").click()
        else:
            p.get_by_text("Use " + str(root.parent / "photos") + " (sorted)").click()
        button("Advanced").click()
        p.get_by_label("Try 20 random files first").check()
        button("Start sorting").click()
        expect(p.get_by_text("Sort 7 files?")).to_be_visible()
        button("Cancel").click()
        assert not (root / "calls").exists()
        button("Start sorting").click()
        p.get_by_role("dialog").get_by_role("button", name="Sort with ChatGPT").click()
        expect(p.locator("body")).to_have_attribute("data-mode", "running")
        expect(p.locator("#pilltext")).to_have_text("Sorted", timeout=18000)
        expect(p.locator("#bigN")).to_have_text("7")
        expect(p.locator("#k-dupes")).to_have_text("1")
        expect(p.locator("#k-videos")).to_have_text("1")
        print("Passed sample sort & consent")
        p.reload()
        expect(p.locator("#bigN")).to_have_text("7")
        p.get_by_role("button", name="Travel & nature").click()
        p.get_by_role("dialog").get_by_role("button", name="10.jpg", exact=True).click()
        p.get_by_label("Move to folder").select_option("food")
        expect(p.locator("#toast")).to_contain_text("Food")
        p.reload()
        expect(p.locator("#photos .card").filter(has_text="Food").locator(".mx-count")).to_have_text("1")
        button("New sort").click()
        button("Edit folders").click()
        expect(p.get_by_role("dialog")).to_be_visible()
        button("Save folders").click()
        expect(p.get_by_role("dialog")).not_to_be_visible()
        print("Passed browser restart, edits and relabel")
        assert not errors, errors
        print("PASS browser smoke test, no page errors")
    finally:
        proc.terminate()
        proc.wait()
