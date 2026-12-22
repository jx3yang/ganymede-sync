"""Local Dofus quest journal. Only update and create write character data."""
import argparse
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sqlite3
import sys
import unicodedata

DB = Path(__file__).with_name('journal.sqlite3')


def key(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Expected a nonempty name')
    return ' '.join(unicodedata.normalize('NFC', name).casefold().replace('’', "'").split())


def connect(path=DB):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS characters(id TEXT PRIMARY KEY, name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS images(hash TEXT PRIMARY KEY, data BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS batches(
        id INTEGER PRIMARY KEY, character TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
        hashes TEXT, fingerprint TEXT, UNIQUE(character, fingerprint));
    CREATE TABLE IF NOT EXISTS events(
        batch INTEGER, quest TEXT, name TEXT, status TEXT, details TEXT,
        PRIMARY KEY(batch, quest));
    CREATE VIEW IF NOT EXISTS current AS
        SELECT character, quest, name, status, details, max(batch) AS latest
        FROM events JOIN batches ON batch=batches.id GROUP BY character, quest;
    """)
    return db


def state(db, character):
    if not db.execute('SELECT 1 FROM characters WHERE id=?', (key(character),)).fetchone():
        raise ValueError('Unknown character. Use list or create.')
    return {r['quest']: dict(name=r['name'], status=r['status'], details=json.loads(r['details']))
            for r in db.execute('SELECT * FROM current WHERE character=? ORDER BY quest',
                                (key(character),)) if r['status'] != 'removed'}


def update(db, character, patch, paths, correct=False):
    if not isinstance(patch, dict) or not patch or patch.keys() - {'completed', 'active', 'removed'}:
        raise ValueError('Expected completed, active or removed fields')
    changes = {}
    for status, entries in patch.items():
        if status == 'active':
            if not isinstance(entries, dict):
                raise ValueError('active must map names to details or null')
        elif not isinstance(entries, list):
            raise ValueError('completed and removed must be lists')
        for name in entries:
            details = entries[name] if status == 'active' else None
            if details is not None and not isinstance(details, dict):
                raise ValueError('Invalid quest details')
            if key(name) in changes:
                raise ValueError(f'Duplicate quest: {name}')
            changes[key(name)] = (name.strip(), status, details)
    if not changes:
        raise ValueError('Empty update')
    images = {}
    for path in paths:
        data = Path(path).read_bytes()
        images[sha256(data).hexdigest()] = data
    hashes = json.dumps(sorted(images))
    fingerprint = sha256((hashes + json.dumps(patch, sort_keys=True)).encode()).hexdigest()
    cid = key(character)
    with db:
        db.execute('BEGIN IMMEDIATE')
        old = state(db, character)
        if not correct and db.execute('SELECT 1 FROM batches WHERE character=? AND fingerprint=?',
                                      (cid, fingerprint)).fetchone():
            return []
        if correct:
            fingerprint = None
        db.executemany('INSERT OR IGNORE INTO images VALUES(?,?)', images.items())
        batch = db.execute('INSERT INTO batches(character, hashes, fingerprint) VALUES(?,?,?)',
                           (cid, hashes, fingerprint)).lastrowid
        changed = []
        for q, (name, status, details) in changes.items():
            prev = old.get(q, {})
            if not correct and (status == 'removed' or
                                (prev.get('status') == 'completed' and status == 'active')):
                raise ValueError(f'Conflicting change to {name}. Review before using --correct.')
            if status == 'active' and details is None:
                details = prev.get('details')
            if (prev.get('status'), prev.get('details')) == (status, details):
                continue
            db.execute('INSERT INTO events VALUES(?,?,?,?,?)',
                       (batch, q, name, status, json.dumps(details, ensure_ascii=False)))
            changed.append(name)
        return changed


class Tags(HTMLParser):
    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if fields.get('type') == 'quest' and fields.get('name'):
            self.names.add(fields['name'])


def compare(records, guide):
    result = {}
    for page, step in enumerate(guide['steps'], 1):
        parser = Tags()
        parser.names = set()
        parser.feed(step['web_text'])
        for name in sorted(parser.names):
            entry = records.get(key(name), {'status': 'unknown'})
            result.setdefault(name, dict(entry, pages=[]))['pages'].append(page)
    return result


def guide_signature(records, guide):
    """Detect changed quest evidence before reusing a reviewed guide mapping."""
    matches = compare(records, guide)
    return sha256(json.dumps(matches, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('list')
    image = sub.add_parser('image', help='Recover an original screenshot by history hash')
    image.add_argument('hash')
    image.add_argument('output', type=Path)
    for action in ('create', 'show', 'history', 'update', 'guide'):
        p = sub.add_parser(action)
        p.add_argument('character')
        if action in ('show', 'history'):
            p.add_argument('search', nargs='?')
        if action == 'update':
            p.add_argument('images', nargs='*')
            p.add_argument('--correct', action='store_true')
        if action == 'guide':
            p.add_argument('file', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    db = connect()
    if args.action == 'image':
        row = db.execute('SELECT data FROM images WHERE hash=?', (args.hash,)).fetchone()
        if not row or sha256(row[0]).hexdigest() != args.hash:
            raise ValueError('Image missing or corrupt')
        with args.output.open('xb') as f:
            f.write(row[0])
        return
    if args.action == 'list':
        result = {name: Counter(v['status'] for v in state(db, name).values())
                  for name, in db.execute('SELECT name FROM characters')}
    elif args.action == 'create':
        with db:
            db.execute('INSERT INTO characters VALUES(?,?)', (key(args.character), args.character.strip()))
        result = args.character
    elif args.action == 'update':
        result = {'changed': update(db, args.character, json.load(sys.stdin), args.images, args.correct)}
    else:
        records = state(db, args.character)
        if args.action == 'guide':
            result = compare(records, json.loads(args.file.read_bytes()))
        elif args.action == 'show':
            result = [v for q, v in records.items() if not args.search or key(args.search) in q]
        else:
            result = [dict(r) for r in db.execute(
                'SELECT batch, created, hashes, quest, status, details FROM events JOIN batches '
                'ON batch=batches.id WHERE character=? ORDER BY batch DESC', (key(args.character),))
                if not args.search or key(args.search) in r['quest']]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
