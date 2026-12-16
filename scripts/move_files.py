"""Local move journal: same-filesystem, no overwrite, verified content, recoverable after interruption."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path

JOURNAL = '.sorter-moves.jsonl'


def digest(path):
    p = Path(path)
    if p.resolve() != p or not p.is_file() or p.is_symlink():
        raise ValueError(f'Not a regular, non-symlink file: {p}')
    h = hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def exists(p):
    return os.path.lexists(p)


def checked(path, sha):
    if digest(path) != sha:
        raise ValueError(f'File changed; not moving: {path}')


def validate_entry(e, source, destination):
    a, b = Path(e['source']), Path(e['target'])
    if not a.is_absolute() or not b.is_absolute() or a == b or source not in a.parents or destination not in b.parents:
        raise ValueError('Invalid move journal path.')
    if a.resolve() != a or b.resolve() != b:
        raise ValueError('Symlink in move path.')
    return a, b


def read_journal(destination):
    d = Path(destination).resolve()
    p = d / JOURNAL
    if p.is_symlink():
        raise ValueError('Invalid journal symlink.')
    with p.open(encoding='utf-8') as f:
        header = json.loads(f.readline())
        entries = [json.loads(line) for line in f if line.strip()]
    if header.get('version') != 1 or header.get('destination') != str(d) or header.get('count') != len(entries):
        raise ValueError('Invalid or incomplete move journal.')
    source = Path(header['source'])
    in_place = header.get('in_place', False)
    if not source.is_absolute() or source.resolve() != source or (source == d) != in_place or source in d.parents or d in source.parents or (in_place and header.get('convert')):
        raise ValueError('Invalid journal roots.')
    paths = [validate_entry(e, source, d) for e in entries]
    if len({a for a, b in paths}) != len(paths) or len({b for a, b in paths}) != len(paths) or {a for a, b in paths} & {b for a, b in paths}:
        raise ValueError('Overlapping move journal paths.')
    return header, entries


def fsync_dir(p):
    fd = os.open(p, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def create_journal(source, destination, entries, convert=False, in_place=False):
    s, d = Path(source).resolve(), Path(destination).resolve()
    if (s == d) != in_place or s in d.parents or d in s.parents or (in_place and convert):
        raise ValueError('Source and destination must be separate.')
    if not entries:
        raise ValueError('No files to move.')
    if exists(d / JOURNAL):
        raise ValueError('A move journal already exists. Undo or choose a new destination.')
    seen_a, seen_b, seen_ids = set(), set(), set()
    for e in entries:
        a, b = validate_entry(e, s, d)
        if a in seen_a or b in seen_b or e['id'] in seen_ids:
            raise ValueError('Repeated path or file ID in move plan.')
        seen_a.add(a); seen_b.add(b); seen_ids.add(e['id'])
        checked(a, e['sha256'])
        if a.stat().st_dev != b.parent.stat().st_dev:
            raise ValueError('Move mode requires source and destination on the same filesystem. Use Copy mode across drives.')
        if convert:
            checked(b, e['sha256'])
        elif exists(b):
            raise ValueError(f'Destination already exists: {b}')
    if seen_a & seen_b:
        raise ValueError('Source and target paths must not overlap.')
    # Publish an entire durable plan before modifying any originals.
    tmp = d / (JOURNAL + '.pending')
    try:
        with tmp.open('x', encoding='utf-8') as f:
            f.write(json.dumps({'version': 1, 'source': str(s), 'destination': str(d), 'convert': convert, 'in_place': in_place, 'count': len(entries)}) + '\n')
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')
            f.flush(); os.fsync(f.fileno())
        os.link(tmp, d / JOURNAL)
        fsync_dir(d)
    finally:
        # Only the temporary journal is removed, never a media file.
        if tmp.exists() and (d / JOURNAL).exists():
            tmp.unlink()
    return d / JOURNAL


def move_one(a, b, sha):
    checked(a, sha)
    if b.resolve() != b:
        raise ValueError('Symlink in destination.')
    b.parent.mkdir(parents=True, exist_ok=True)
    # Hard-link creation is atomic and refuses an existing destination.
    os.link(a, b, follow_symlinks=False)
    fsync_dir(b.parent)
    if not os.path.samefile(a, b):
        raise ValueError('File changed during move; inspect both paths.')
    a.unlink()
    fsync_dir(a.parent)


def execute(destination, progress=lambda n, total: None):
    header, entries = read_journal(destination)
    for n, e in enumerate(entries, 1):
        a, b = Path(e['source']), Path(e['target'])
        if header['convert']:
            # The pre-existing export is byte-for-byte verified again before the original is removed.
            checked(a, e['sha256']); checked(b, e['sha256'])
            with b.open('rb') as f:
                os.fsync(f.fileno())
            fsync_dir(b.parent)
            a.unlink(); fsync_dir(a.parent)
        else:
            move_one(a, b, e['sha256'])
        progress(n, len(entries))


def undo(destination):
    header, entries = read_journal(destination)
    restored, conflicts = 0, []
    for e in reversed(entries):
        a, b = Path(e['source']), Path(e['target'])
        try:
            if exists(a):
                checked(a, e['sha256'])
                if exists(b):
                    if os.path.samefile(a, b):
                        checked(a, e['sha256']); b.unlink(); fsync_dir(b.parent)
                    elif not header['convert']:
                        raise ValueError('Original path occupied; refusing overwrite.')
                    else:
                        checked(a, e['sha256']); checked(b, e['sha256'])
                continue
            if not exists(b):
                raise ValueError('Sorted file missing (possibly in Trash). Restore it first.')
            move_one(b, a, e['sha256']); restored += 1
        except (OSError, ValueError) as err:
            conflicts.append(f'{a}: {err}')
    if header.get('in_place') and not conflicts:
        # Retain the journal for audit, but release the folder for a fresh sort.
        d = Path(destination).resolve()
        (d / JOURNAL).rename(d / (JOURNAL + '.undone-' + uuid.uuid4().hex))
        fsync_dir(d)
    return {'restored': restored, 'conflicts': conflicts}


def entry_path(destination, file_id):
    _, entries = read_journal(destination)
    for e in entries:
        if e['id'] == int(file_id):
            return Path(e['target'])
    raise ValueError('File not found in move journal.')


def trash(destination, file_id):
    _, entries = read_journal(destination)
    e = next((e for e in entries if e['id'] == int(file_id)), None)
    if not e:
        raise ValueError('File not found in move journal.')
    p = Path(e['target'])
    if exists(e['source']):
        raise ValueError('Move not completed; do not trash this file.')
    checked(p, e['sha256'])
    gio = shutil.which('gio')
    if not gio:
        raise ValueError('System Trash unavailable (gio missing); no file deleted.')
    subprocess.run([gio, 'trash', '--', str(p)], check=True, capture_output=True, text=True)


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != 'undo':
        sys.exit('Usage: python scripts/move_files.py undo /path/to/sorted-folder')
    result = undo(sys.argv[2])
    print(json.dumps(result, indent=2, ensure_ascii=False))
    sys.exit(bool(result['conflicts']))
