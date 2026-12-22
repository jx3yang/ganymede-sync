"""Local French Dofus companion. No game controls or network access."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata

import quests


def norm(text):
    text = unicodedata.normalize('NFKD', text.casefold().replace('œ', 'oe'))
    return ' '.join(re.findall('[a-z0-9]+', ''.join(c for c in text if not unicodedata.combining(c))))


def index(names):
    result = {}
    for name in names:
        k = norm(name)
        if k:
            result[k] = name if k not in result else None
    return result


def character_for(title, characters):
    parts = title.split(' - ')
    if len(parts) < 3 or not re.fullmatch(r'\d+(?:\.\d+){1,4}', parts[2].strip()):
        return None
    candidates = [c for c in characters if [norm(x) for x in c.split(';')] ==
                  [norm(x) for x in parts[:2]]]
    return candidates[0] if len(candidates) == 1 else None


def journal(frame, names):
    """Require a highlighted tab, a catalog title in the detail pane and an objective header."""
    lines = sorted(frame['lines'], key=lambda l: l['y'])
    headers = [l for l in lines if norm(l['text']) == 'objectifs']
    if len(headers) != 1:
        return
    header = headers[0]
    x, y = header['x'], header['y']
    tabs = []
    for line in lines:
        if not line.get('yellow') or line['x'] >= x or line['y'] >= y:
            continue
        label = norm(line['text'])
        if re.fullmatch(r'en cours( \d+)?', label):
            tabs.append((line, 'active'))
        elif re.fullmatch(r'termn?inees( \d+)?', label):
            tabs.append((line, 'completed'))
    if len(tabs) != 1:
        return
    tab, status = tabs[0]
    # Quest pane has a fixed layout relative to the highlighted tab and the objective label.
    scale = (x - tab['x']) / (470 if status == 'active' else 350)
    if scale <= 0 or not 90 < (y-tab['y'])/scale < 500:
        return
    titles = [names[norm(l['text'])] for l in lines
              if 12*scale < l['y']-tab['y'] < 85*scale and l['x'] >= x
              and names.get(norm(l['text']))]
    if len(titles) != 1:
        return
    objectives = []
    for line in lines:
        if line['y'] <= y + 10*scale or line['x'] < x-4*scale:
            continue
        text = line['text'].strip()
        if norm(text) in ('masquer', 'suivre', 'recompenses', 'ne plus suivre'):
            break
        if line['y'] > min(y+340*scale, tab['y']+600*scale):
            break
        text = re.sub(r'^[^\w]+', '', text)
        if line['x']-x < 65*scale and len(norm(text)) >= 6:
            objectives.append({'text': text[:240], 'tick_seen': bool(line.get('checked'))})
    return titles[0], status, objectives


def notifications(frame, names):
    # Treat chat text as untrusted. Only keep exact catalog matches as hints.
    lines = frame['lines']
    for line in lines:
        label = norm(line['text'])
        if label in ('quete terminee', 'nouvelle quete', 'quete mise a jour'):
            height = line.get('h', 0)
            center = line['x'] + line.get('w', 0)/2
            titles = [names[norm(other['text'])] for other in lines
                      if 0.7*height < other['y']-line['y'] < 3*height
                      and abs(other['x'] + other.get('w', 0)/2 - center) < 4*height
                      and names.get(norm(other['text']))]
            if len(titles) == 1:
                yield titles[0], label
            continue
        match = re.fullmatch(r'(quete terminee|nouvelle quete|quete mise a jour) (.+)',
                             norm(line['text']))
        if match and names.get(match[2]):
            yield names[match[2]], match[1]


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS observations(
        id INTEGER PRIMARY KEY, character TEXT, quest TEXT, source TEXT,
        status TEXT, details TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute('CREATE INDEX IF NOT EXISTS observed ON observations(character,quest,source,id)')


def observe(db, character, name, source, status, details):
    fields = (quests.key(character), name, source)
    value = json.dumps(details, ensure_ascii=False)
    with db:
        old = db.execute('SELECT status,details FROM observations WHERE character=? AND quest=? '
                         'AND source=? ORDER BY id DESC LIMIT 1', fields).fetchone()
        if old and tuple(old) == (status, value):
            return False
        db.execute('INSERT INTO observations(character,quest,source,status,details) VALUES(?,?,?,?,?)',
                   (*fields, status, value))
    return True


class Watcher:
    def __init__(self, db, names, apply):
        self.db, self.names, self.apply = db, names, apply
        self.characters = [row[0] for row in db.execute('SELECT name FROM characters')]
        self.previous = None
        self.last_pull = {}
        setup(db)

    def feed(self, frame):
        char = character_for(frame['title'], self.characters)
        previous, self.previous = self.previous, None
        if not char:
            return []
        now = time.monotonic()
        if now - self.last_pull.get(char, -100) > 30:
            quests.refresh(self.db, char)
            self.last_pull[char] = now
        events = []
        for name, hint in notifications(frame, self.names):
            if not self.apply or observe(self.db, char, name, 'notification', hint, []):
                events.append((char, 'hint', hint, name))
        result = journal(frame, self.names)
        if not result:
            return events
        name, status, details = result
        self.previous = (char, name, status, details)
        if previous != self.previous:
            return events
        if not self.apply:
            return events + [(char, 'preview', status, name, details)]
        record = quests.state(self.db, char).get(quests.key(name))
        if not record or (record['status'] != status and status == 'completed'):
            patch = {'completed': [name]} if status == 'completed' else {'active': {name: None}}
            quests.update(self.db, char, patch, [])
        if observe(self.db, char, name, 'journal', status, details):
            events.append((char, 'observed', status, name, details))
        return events


def frames():
    script = Path(__file__).with_name('capture.ps1').resolve()
    if os.name == 'nt':
        path = str(script)
    else:
        try:
            path = subprocess.check_output(['wslpath', '-w', str(script)], text=True,
                                           stderr=subprocess.PIPE).strip()
        except (OSError, subprocess.CalledProcessError):
            raise SystemExit('Windows interop unavailable. Run in a normal WSL terminal or use --stdin.')
    cmd = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
           '-File', path]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, encoding='utf-8-sig') as proc:
        try:
            for line in proc.stdout:
                yield json.loads(line)
            if proc.wait():
                raise SystemExit('Windows capture failed. Check the error above.')
        finally:
            if proc.poll() is None:
                proc.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Save confirmed journal reads and OCR hints')
    parser.add_argument('--recent', metavar='CHARACTER', help='Show the last 30 local observations')
    parser.add_argument('--content', type=Path, help='Dofus StreamingAssets/Content folder')
    parser.add_argument('--stdin', action='store_true', help='Read local OCR frames as JSON lines')
    args = parser.parse_args()
    os.umask(0o077)
    db = quests.connect()
    if args.recent:
        setup(db)
        quests.refresh(db, args.recent)
        for r in db.execute('SELECT created,source,quest,status,details FROM observations '
                            'WHERE character=? ORDER BY id DESC LIMIT 30', (quests.key(args.recent),)):
            print(*r)
        return
    from local_catalog import load
    content = args.content
    if not content:
        local = (Path(os.environ['LOCALAPPDATA']) if os.name == 'nt'
                 else quests.CONFIG.resolve().parent.parent.parent / 'Local')
        content = local / 'Ankama/Games/dofus/Dofus_Data/StreamingAssets/Content'
    names = index(load(content).values())
    # Prefer existing spelling when the journal uses typographic punctuation.
    for row in db.execute('SELECT DISTINCT name FROM current WHERE status != "removed"'):
        name = row[0]
        if names.get(norm(name)) and quests.key(names[norm(name)]) == quests.key(name):
            names[norm(name)] = name
    watcher = Watcher(db, names, args.apply)
    if not watcher.characters:
        raise SystemExit('Create a character first with quests.py create "Name; Class".')
    print('Saving observations' if args.apply else 'Preview only', '— open the French quest panel '
          'and leave each quest selected for two reads. Ctrl+C stops.', flush=True)
    stream = (json.loads(line) for line in sys.stdin) if args.stdin else frames()
    last_title = None
    for frame in stream:
        if frame['title'] != last_title:
            last_title = frame['title']
            character = character_for(last_title, watcher.characters)
            print(f'Reading {character}' if character else 'Skipping unregistered or ambiguous character.',
                  flush=True)
        for event in watcher.feed(frame):
            print(*event, flush=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
