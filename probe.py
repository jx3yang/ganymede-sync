"""Check Dofus game logs for quest signals without printing any log text or paths."""
import argparse
import json
import os
from pathlib import Path
import re
import struct
import unicodedata

LOGS = 'zaap2/repositories/production/dofus/dofus3/windows/logs'
FR_BIN = 'Ankama/Games/dofus/Dofus_Data/StreamingAssets/Content/I18n/fr.bin'
GAME_LOG = re.compile(r'dofus\.(?:prev\.)?[0-9]+\.log', re.I)
# Include diagnostic symbols such as QuestStepValidated but exclude "request".
MARKER = re.compile(r'(?<![a-z])(?:quest|qu[eê]te|objecti(?:ve|f)|achievement|succ[eè]s)', re.I)
TEMPLATES = {
    5308: 'Quête terminée : <b>$quest{0}</b>',
    5309: 'Quête mise à jour : <b>$quest{0}</b>',
    5347: 'Nouvelle quête : <b>$quest{0}</b>',
}


def decode_string(data, offset):
    """Read a .NET 7-bit encoded byte count followed by UTF-8 text."""
    length = 0
    for shift in range(0, 35, 7):
        if offset >= len(data):
            break
        byte = data[offset]
        offset += 1
        length |= (byte & 127) << shift
        if byte < 128:
            if length > 65536 or offset + length > len(data):
                break
            return data[offset:offset + length].decode('utf-8')
    raise ValueError('Invalid string length')


def decode_templates(path):
    data = path.read_bytes()
    if len(data) < 7 or data[:3] != b'\x02fr':
        raise ValueError('Unexpected locale header')
    end = 7 + 8 * struct.unpack_from('<I', data, 3)[0]
    if end > len(data):
        raise ValueError('Truncated index')
    found = {}
    for number, offset in struct.iter_unpack('<II', memoryview(data)[7:end]):
        if number in TEMPLATES:
            if offset < end or number in found:
                raise ValueError('Invalid string index')
            found[number] = decode_string(data, offset)
    return found


def probe(logs, fr_bin):
    try:
        decoded = decode_templates(fr_bin)
        # Print only known templates, even if the path points to unrelated data.
        templates = {number: text if decoded.get(number) == text else 'changed or missing'
                     for number, text in TEMPLATES.items()}
    except (OSError, ValueError):
        templates = 'unavailable or invalid'
    result = dict(files=0, unreadable=0, lines=0, marker_lines=0,
                  notification_lines=0, templates=templates)
    notification = re.compile('|'.join(re.escape(t.split(' :')[0]) + r'\s*:'
                                       for t in TEMPLATES.values()), re.I)
    try:
        paths = list(logs.iterdir())
    except OSError:
        return dict(result, error='Log directory unavailable')
    for path in paths:
        if not GAME_LOG.fullmatch(path.name) or path.is_symlink() or not path.is_file():
            continue
        try:
            with path.open(encoding='utf-8-sig', errors='replace') as stream:
                for line in stream:
                    text = unicodedata.normalize('NFC', line)
                    result['lines'] += 1
                    result['marker_lines'] += bool(MARKER.search(text))
                    result['notification_lines'] += bool(notification.search(text))
            result['files'] += 1
        except OSError:
            result['unreadable'] += 1
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--logs', type=Path, help='Folder with current and rotated Dofus logs')
    parser.add_argument('--fr-bin', type=Path, help='French game localization file')
    args = parser.parse_args()
    # Under WSL use the same Windows user as the journal when available.
    config = os.environ.get('GANYMEDE_CONFIG')
    if not config and os.name != 'nt' and Path(__file__).with_name('quests.py').is_file():
        from quests import CONFIG
        config = CONFIG
    roaming = Path(config).parent.parent if config else Path(os.environ.get('APPDATA', '.'))
    local = Path(os.environ.get('LOCALAPPDATA', roaming.parent / 'Local'))
    result = probe(args.logs or roaming / LOGS, args.fr_bin or local / FR_BIN)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result['files'] and not result['unreadable'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
