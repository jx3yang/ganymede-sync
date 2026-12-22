import tempfile
from pathlib import Path
import unittest

import quests


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.db = quests.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executemany('INSERT INTO characters VALUES (?,?)', [('a', 'A'), ('b', 'B')])
        self.db.commit()

    def patch(self, patch, images=(), **kwargs):
        return quests.update(self.db, 'A', patch, images, **kwargs)

    def test_partial_and_completion(self):
        self.patch({'active': {'L’île': {'found': 2}, 'Other': None}})
        self.patch({'active': {"L'île": None}})
        self.assertEqual(quests.state(self.db, 'a')["l'île"]['details'], {'found': 2})
        self.patch({'completed': ["L'île"]})
        a = quests.state(self.db, 'A')
        self.assertEqual(a["l'île"]['status'], 'completed')
        self.assertEqual(a['other']['status'], 'active')
        self.assertEqual(quests.state(self.db, 'B'), {})
        self.assertEqual(self.db.execute('SELECT count(*) FROM events').fetchone()[0], 3)

    def test_atomic_conflict_and_correction(self):
        self.patch({'completed': ['First']})
        with self.assertRaises(ValueError):
            self.patch({'active': {'Second': None, 'First': None}})
        self.assertNotIn('second', quests.state(self.db, 'A'))
        self.patch({'active': {'First': None}}, correct=True)
        self.assertEqual(quests.state(self.db, 'A')['first']['status'], 'active')
        self.patch({'removed': ['First']}, correct=True)
        self.assertEqual(quests.state(self.db, 'A'), {})

    def test_replay_and_images(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            path = Path(tmp) / '1.png'
            path.write_bytes(b'original')
            patch = {'active': {'Quest': {'found': 1}}}
            self.patch(patch, [path])
            self.patch({'active': {'Quest': {'found': 2}}})
            self.assertEqual(self.patch(patch, [path]), [])
            self.assertEqual(quests.state(self.db, 'A')['quest']['details']['found'], 2)
        self.assertEqual(self.db.execute('SELECT data FROM images').fetchone()[0], b'original')

    def test_guide(self):
        guide = {'steps': [{'web_text': '<span name="Quest" type="quest"></span>'}]*2}
        def signature():
            return quests.guide_signature(quests.state(self.db, 'A'), guide)
        before = signature()
        self.patch({'completed': ['Elsewhere']})
        self.assertEqual(before, signature())
        self.patch({'active': {'Quest': {'stage': 'Next'}}})
        self.assertNotEqual(before, signature())
        entry = quests.compare(quests.state(self.db, 'A'), guide)['Quest']
        self.assertEqual(entry['pages'], [1, 2])
        self.assertEqual(entry['status'], 'active')
