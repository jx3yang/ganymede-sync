import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import companion as c
import local_catalog
import probe
import quests


def line(text, x, y, **kw):
    return dict(text=text, x=x, y=y, w=100, h=12, **kw)


def panel():
    return dict(title='Demo - Mage - 3.8.4.9 - Release', lines=[
        line('En cours (2)', 90, 66, yellow=True),
        line('Terminées (40)', 210, 66, yellow=False),
        line('Le trésor', 790, 105), line('OBJECTIFS', 560, 286),
        line('Trouver le coffre', 592, 324, checked=True),
        line('Rapporter la clé', 592, 363), line('Suivre', 766, 694)])


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.db = quests.connect(':memory:')
        self.addCleanup(self.db.close)
        self.char = 'Demo; Mage'
        self.db.execute('INSERT INTO characters VALUES(?,?)', (quests.key(self.char), self.char))
        self.db.commit()
        self.names = c.index(['Le trésor', 'Autre'])
        self.watcher = c.Watcher(self.db, self.names, True)
        mock = patch('quests.refresh')
        self.refresh = mock.start()
        self.addCleanup(mock.stop)

    def test_two_reads_and_completion(self):
        f = panel()
        self.assertFalse(self.watcher.feed(f))
        self.refresh.assert_called_once()
        self.assertFalse(quests.state(self.db, self.char))
        self.assertTrue(self.watcher.feed(f))
        self.assertFalse(self.watcher.feed(f))
        details = json.loads(self.db.execute('SELECT details FROM observations').fetchone()[0])
        self.assertEqual([d['tick_seen'] for d in details], [True, False])
        f['lines'][0]['yellow'], f['lines'][1]['yellow'] = False, True
        self.watcher.feed(f)
        self.watcher.feed(f)
        self.assertEqual(quests.state(self.db, self.char)['le trésor']['status'], 'completed')
        self.watcher.feed(panel())
        self.watcher.feed(panel())
        self.assertEqual(quests.state(self.db, self.char)['le trésor']['status'], 'completed')

    def test_uncertain_or_wrong_character(self):
        for title in ['Other - Mage - 3.8 - Release', 'Demo - Knight - 3.8 - Release', 'Dofus']:
            self.watcher.feed(dict(panel(), title=title))
        self.refresh.assert_not_called()
        f = panel()
        f['lines'][1]['yellow'] = True
        self.assertIsNone(c.journal(f, self.names))
        self.assertIsNone(c.journal(panel(), c.index(['Le tresor', 'Le trésor'])))
        self.assertFalse(quests.state(self.db, self.char))

    def test_notification_is_only_a_hint(self):
        f = dict(panel(), lines=[line('Quête terminée : Le trésor', 100, 110)])
        self.assertEqual(self.watcher.feed(f)[0][1], 'hint')
        self.assertFalse(self.watcher.feed(f))
        self.assertFalse(quests.state(self.db, self.char))
        self.assertEqual(list(c.notifications({'lines': [line('Nouvelle quête', 50, 60),
                                                          line('Autre', 50, 82)]}, self.names)),
                         [('Autre', 'nouvelle quete')])

    def test_preserves_details_and_preview(self):
        quests.update(self.db, self.char, {'active': {'Le trésor': {'found': 3}}}, [])
        self.watcher.apply = False
        self.watcher.feed(panel())
        self.watcher.feed(panel())
        self.assertEqual(self.db.execute('SELECT count(*) FROM observations').fetchone()[0], 0)
        self.watcher.apply = True
        self.watcher.feed(panel())
        self.assertEqual(quests.state(self.db, self.char)['le trésor']['details'], {'found': 3})

    def test_decoding_and_logs(self):
        self.assertEqual(local_catalog._lz4_header(b'\x11a\x01\x00', 6), b'aaaaaa')
        with self.assertRaises(ValueError):
            local_catalog._unpack(b'bad')
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path = Path(folder)
            (path/'dofus.prev.10.log').write_text('request\nQuête terminée : secret\n', encoding='utf8')
            data = probe.probe(path, path/'absent')
            self.assertEqual((data['files'], data['marker_lines'], data['notification_lines']), (1,1,1))
            self.assertNotIn('secret', str(data))
