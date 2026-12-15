"""Export validated labels as copies or journaled original moves."""
import csv
import os
import shutil
import sys
from pathlib import Path
from common import DATA, LABELS, categories, folder_name, load, output_path, save
from label_chatgpt import signature
from move_files import create_journal, execute


def progress(n, total):
    if n % 25 == 0 or n == total:
        print(f'PROGRESS {n} {total}', flush=True)


def apply(dest='', mode='copy'):
    if mode not in ('copy', 'move'):
        raise ValueError('Unknown sorting mode.')
    src_info = load(Path(DATA, 'source.json'), {})
    recs = load(Path(DATA, 'inventory.json'), [])
    cats = categories()
    by_key = {c['key']: c for c in cats}
    current = load(LABELS, {})
    labels = current.get('labels', {})
    if not recs or current.get('signature') != signature(recs, cats):
        raise ValueError('Scan and label this folder with the current rules first.')
    if any(by_key.get(labels.get(str(r['id'])), {}).get('kind') != r['kind'] for r in recs):
        raise ValueError('Missing or invalid labels. Resume the ChatGPT step first.')
    dupes = load(Path(DATA, 'dupes.json'))
    if dupes is None:
        raise ValueError('Run duplicate detection before exporting.')
    if mode == 'move' and src_info.get('limit'):
        raise ValueError('Move mode is not available for sample sorts.')
    dupe_of = {d: g for g in dupes for d in g['dupes']}
    by_id = {r['id']: r for r in recs}
    out = Path(output_path(src_info['source'], dest))
    out.mkdir(parents=True, exist_ok=True)
    entries, allocated = [], set()
    with (out / 'sorted.csv').open('x', newline='', encoding='utf-8') as fc, (out / 'duplicates.csv').open('x', newline='', encoding='utf-8') as fd:
        wc, wd = csv.writer(fc), csv.writer(fd)
        wc.writerow(['file', 'folder', 'original_path'])
        wd.writerow(['duplicate', 'kept_copy', 'type', 'duplicate_path', 'kept_path'])
        for n, r in enumerate(recs, 1):
            folder = folder_name(by_key[labels[str(r['id'])]])
            if r['id'] in dupe_of:
                group = dupe_of[r['id']]; keeper = by_id[group['keep']]
                wd.writerow([r['name'], keeper['name'], group['type'], r['path'], keeper['path']])
                folder = os.path.join('_Review', 'duplicates')
            directory = out / folder
            directory.mkdir(parents=True, exist_ok=True)
            if directory.resolve() != directory:
                raise ValueError('Unexpected link in the export folder.')
            src = Path(r['path'])
            if src.is_symlink() or src.stat().st_size != r['bytes']:
                raise ValueError('A source file changed during sorting. Scan again.')
            target = directory / src.name
            index = 2
            while os.path.lexists(target) or target in allocated:
                target = directory / f'{src.stem}__{index}{src.suffix}'; index += 1
            allocated.add(target)
            if mode == 'copy':
                with src.open('rb') as reader, target.open('xb') as writer:
                    shutil.copyfileobj(reader, writer, length=1024 * 1024)
                shutil.copystat(src, target)
                progress(n, len(recs))
            else:
                entries.append({'id': r['id'], 'source': str(src), 'target': str(target), 'sha256': r['sha256']})
            wc.writerow([str(target.relative_to(out)), folder, str(src)])
    if mode == 'move':
        create_journal(src_info['source'], out, entries)
        save(Path(DATA, 'source.json'), {**src_info, 'sorted': str(out), 'sort_mode': 'move', 'move_complete': False})
        execute(out, progress)
    save(Path(DATA, 'categories.json'), cats)
    save(Path(DATA, 'labels.json'), labels)
    save(Path(DATA, 'source.json'), {**src_info, 'sorted': str(out), 'sort_mode': mode, 'move_complete': mode == 'move'})
    print(f'Sorted {len(recs)} files into {out}. {len(dupe_of)} files to review.')


if __name__ == '__main__':
    try:
        apply(sys.argv[1] if len(sys.argv) > 1 else '', sys.argv[2] if len(sys.argv) > 2 else 'copy')
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
