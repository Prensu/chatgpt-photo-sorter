# ChatGPT Photo Sorter

Sort a folder of photos and videos into new folders on your computer. A local dashboard shows previews, progress, duplicate groups and the finished library. The classifier uses **Codex CLI signed in with ChatGPT**. You don't need a separate OpenAI API key.

### Before you sort

The demo runs offline after setup. A real sort sends small preview grids and your folder definitions to OpenAI. Previews can show faces, private messages and documents. Only select media you are comfortable sharing. Copy mode preserves originals; Move and in-place modes change their locations only after confirmation.

## Try the demo on Ubuntu

Use a GitHub account with access to this repository. If you already have Git and Python with venv, you can skip their installation.

```bash
sudo apt install git python3 python3-venv ffmpeg zenity
git clone https://github.com/Prensu/chatgpt-photo-sorter.git
cd chatgpt-photo-sorter
./start.sh --demo
```

The first launch creates a Python environment and installs dependencies. The dashboard opens at [127.0.0.1:8765](http://127.0.0.1:8765/?demo&auto) with a simulated camera roll. **Replay sort** uses saved labels. Choose **Exit demo** to open the real sorter.

If Git prompts for credentials, use your usual GitHub authentication or clone with `gh repo clone Prensu/chatgpt-photo-sorter` from an authenticated GitHub CLI. On macOS, install Python 3.10+ and FFmpeg, then run the same clone and launch commands. The macOS launcher is also available after setup.

## Sort your photos with ChatGPT

Install the [Codex CLI](https://developers.openai.com/codex/cli/) if needed. The npm install command below requires Node.js and npm. If `codex login status` already reports ChatGPT, skip installation and login.

```bash
npm install -g @openai/codex@latest
codex login
codex login status
```

Select **Sign in with ChatGPT** in the browser. Your account or workspace needs access to Codex. Sorting uses your Codex allowance. The app checks for ChatGPT login and stops if you are using an API key.

From the project folder, run `./start.sh` whenever you want to sort. Leave the terminal open. Press Ctrl+C to stop the server after the sort finishes.

1. Select **Check login**. Pick the source folder or enter its path. Use an exported folder for Apple Photos or Google Takeout. Hidden files, symlinks and Apple Photos library packages are skipped.
2. Choose **Sort in current folder** to move originals into category folders inside your selected folder, or choose a separate destination outside both the source and the project. Copy mode requires enough disk space for a full copy; Move mode requires the same filesystem. The default is a sibling folder ending in ` (sorted)`. If a destination is already populated, the sorter creates a numbered sibling.
3. In Copy mode, open **Advanced** and select **Try 20 random files first**. Use **Edit folders** to change the rules. The last photo and video folders are fallbacks.
4. Choose **Start sorting**. Read the preview-sharing notice and confirm with **Sort with ChatGPT**. Leave the source files unchanged until the sort finishes.
5. Browse any folder and use the arrow keys to review items. **Next export** saves a correction for future exports of that file. Existing copies stay as they are. Choose **New sort** and clear the sample checkbox to process the full folder.

For a GoPro card, copy the DCIM folder to disk first. You can add a video folder named **Trekking** and give it a rule such as “Hiking trails, mountain passes, suspension bridges and first-person walking footage.” A video is classified from one frame, so review clips whose content changes over time.

## What the app writes

| Location | Contents |
| --- | --- |
| Destination folders | Full-size files (copies or moved originals) retaining filenames where possible |
| `_Review/duplicates/` | Duplicate candidates for you to inspect |
| `sorted.csv` and `duplicates.csv` | Copy paths, source paths and the member kept in each duplicate group |
| `dashboard/data/` and `dashboard/peek/` | Local inventory, thumbnails, labels and temporary previews |
| `work/` | Saved rules, manual corrections, a duplicate preview and reusable classification results |

Copy mode never moves or deletes source media. Move mode requires explicit confirmation and the same filesystem; it moves original files into the destination and keeps a journal. Review duplicates before using system Trash. Duplicate detection compares file hashes for photos and videos. It also looks for similar **photos** using perceptual hashes and an extra pixel check for PNGs. Review candidates before deleting anything yourself. The duplicate-size figure reports the size of the review files, not freed space. Trash can be emptied separately after review.

The local server binds to loopback only. Keep it private and use it on a trusted machine. The generated folders listed above are excluded from Git. They can contain sensitive images and paths. After stopping the server, you can remove the generated `dashboard/data/`, `dashboard/peek/` and `work/` folders to clear that local history. This also clears custom rules, corrections and the label cache.

## How classification works

- Python scans the selected files, makes thumbnails and extracts one frame per video with FFmpeg. Unreadable previews go to the fallback folder for that media type.
- Each [Codex execution](https://developers.openai.com/codex/noninteractive/) uses a temporary working folder, a read-only sandbox, a numbered JPEG grid of up to 20 previews and a JSON schema. The app supplies folder rules, media types and video durations. It omits source paths, filenames, embedded metadata and audio from the classifier input.
- Each ID must have a valid folder of the right media type. An invalid batch is retried once. If classification still fails, the export stops before copying. Press **Try again** after addressing the error.
- A fresh scan on each run detects changes. The cache reuses validated results by file content, media type, category definitions and configured model. Identical copies can share a label. Manual corrections also require the same file path and content.

### Troubleshooting

| Problem | What to do |
| --- | --- |
| CLI missing or unsupported flags | Update with `npm install -g @openai/codex@latest`, then relaunch from that terminal. |
| Login or access error | Run `codex login status`. Follow the [authentication guide](https://developers.openai.com/codex/auth/) to sign in with ChatGPT. |
| Usage limit reached | Wait for your allowance to reset and retry. Completed batches are cached. |
| Video previews missing | Install both `ffmpeg` and `ffprobe`. On Ubuntu they come in the `ffmpeg` package. |
| Model lacks image support | Set `SORTER_MODEL` to an image-capable model available in your Codex account. The default uses the CLI default with user configuration ignored. |
| Port in use | Try `PORT=8766 ./start.sh`. Set `NO_BROWSER=1` to avoid automatic opening. |

## Test locally

After setup, run the offline tests with Python 3.10+ on Linux or macOS. FFmpeg enables the video integration test. The tests create temporary files and simulate Codex responses. They do not measure live model accuracy.

```bash
.venv/bin/python -m unittest discover -s tests -v
```

For the optional Chromium test, install Playwright and FFmpeg.

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser_smoke.py
```

## Credits

Adapted from [Prensu/claude-photo-sorter at 0d08676](https://github.com/Prensu/claude-photo-sorter/tree/0d08676b52eceeb06ed8a74c412b2e986a289f4c), originally by Divy Kairoth. See the [MIT license](LICENSE). This is an independent project.

## Sort in current folder (in-place)

Choose **Sort in current folder** at the destination step or in Sorting settings. It moves full-size originals into category folders under the selected folder, with duplicate candidates in `_Review/duplicates/`. No new sibling folder or extra full-size copies are made. Existing top-level category folders (using current folder rules) and `_Review` are excluded from the scan; collisions receive a numbered suffix such as `photo__2.jpg`. Other subfolders are scanned recursively, and empty source folders and non-media files are retained.

In-place sorts require a full scan, explicit confirmation and a single filesystem that supports hard links. The hidden `.sorter-moves.jsonl` journal is stored in the selected folder; reports are stored in a new hidden `.sorter-report-*` folder. An active journal blocks another in-place sort or a separate Move sort from that source, so already-sorted files cannot accidentally be moved again. To repeat an in-place sort, first undo the previous one. A successful undo archives the journal and leaves category folders in place. Restore any trashed media to its sorted path before undoing. Do not remove the journal to bypass this protection.

## Move mode and recovery (Ubuntu)

Choose **Move files** for a full sort, or use **Convert to Move mode** on a completed copy export. Conversion verifies SHA-256 for every original and sorted copy before removing matching originals; it keeps the existing full-size sorted copies and does not call Codex. Do not edit files during a move. Sample sorts stay in Copy mode. Non-media sidecars are not moved.

Open a sorted photo and choose **Move to Trash** to use GNOME/GIO system Trash. Restore trashed files through the system Trash before undoing. **Undo sort** restores files to their original paths without overwriting existing files; conflicts are reported. The destination's hidden `.sorter-moves.jsonl` is the recovery journal. Keep it. To undo an older or interrupted sort directly, stop the app and run `python3 scripts/move_files.py undo "/path/to/sorted-folder"`. If you manually rename, edit or delete files, undo may refuse to restore them. Keep a backup of important photos.
