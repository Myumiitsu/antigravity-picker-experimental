import hashlib
from pathlib import Path
import tempfile
import unittest
from image_tool import request
from test_studio import studio


class Images(unittest.TestCase):
    def test_once_and_decline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertIn('declined', request(root, 'test', lambda *_: False, self.fail))
            self.assertEqual(list(root.iterdir()), [])
            calls = []
            def run(prompt, target):
                calls.append(prompt)
                self.assertNotEqual(target.parent, root)
                target.write_bytes(studio.BLANK)
            result = request(root, 'test', lambda action, text: action == 'image' and '"test"' in text, run)
            self.assertEqual(calls, ['test'])
            self.assertIn(hashlib.sha256(studio.BLANK).hexdigest(), result)
            self.assertEqual(next(root.iterdir()).read_bytes(), studio.BLANK)

    def test_invalid_or_linked_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            original = root/'existing.png'
            original.write_bytes(studio.BLANK)
            for run in (lambda _, p: p.symlink_to(original), lambda _, p: p.write_bytes(b'bad')):
                with self.assertRaises((ValueError, OSError)):
                    request(root, 'test', lambda *_: True, run)
                self.assertEqual(list(root.iterdir()), [original])
