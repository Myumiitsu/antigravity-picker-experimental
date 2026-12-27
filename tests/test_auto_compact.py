import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class AutomaticCompaction(unittest.TestCase):
    def prompt(self, pairs):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = Path(__file__).resolve().parents[1] / 'bridge/cli-check'
            shutil.copy(source / 'conversation.py', root)
            (root / 'scratch').mkdir()
            model = 'gemini-4-hydrogen-medium'
            (root / 'selector.json').write_text(json.dumps([dict(id=model)]))
            fake = (source / 'fake-chat.py').read_text().replace(
                "if text=='Test mismatch': sid='wrong'",
                "pathlib.Path(__file__).with_name('sent').open('a').write(text.split('\\n',1)[1]+'\\n'); text='OK'")
            (root / 'agy').write_text('#!/usr/bin/python3\n' + fake)
            (root / 'agy').chmod(0o700)
            subprocess.run(['/usr/bin/python3','-I',root/'conversation.py','--shared-chat'],
                           input=json.dumps(dict(model=model,history=pairs,text='What next?')),
                           text=True, capture_output=True, timeout=15, check=True)
            sent = (root / 'sent').read_text().splitlines()
            self.assertEqual(len(sent), 1)
            data = json.loads(sent[0])
            self.assertEqual(data['current'], 'What next?')
            return data['earlier'], len(sent[0].encode())

    def test_below_threshold_preserves_exchanges(self):
        pairs = [dict(user='question',assistant='a'*3000)] * 2
        self.assertEqual(self.prompt(pairs)[0], pairs)

    def test_large_history_keeps_latest_and_excerpt_ends(self):
        pairs = [dict(user=str(i), assistant='start'+'a'*3000+'end') for i in range(3)]
        sent, size = self.prompt(pairs)
        self.assertLessEqual(size, 8192)
        self.assertEqual(sent[-1], pairs[-1])
        self.assertTrue(sent[0]['assistant'].startswith('start'))
        self.assertTrue(sent[0]['assistant'].endswith('end'))

    def test_unicode_budget_drops_oldest_before_latest(self):
        pairs = [dict(user=str(i), assistant='🌲'*240) for i in range(11)]
        pairs.append(dict(user='latest', assistant='語'*2400))
        sent, size = self.prompt(pairs)
        self.assertLessEqual(size, 8192)
        self.assertEqual(sent[-1], pairs[-1])
        self.assertEqual(sent[0]['user'], '10')

    def test_middle_decisions_survive_pressure(self):
        pairs = [dict(user='task', assistant='x'*2000+'\nDecision: keep SQLite\nTODO: check migration\n'+'y'*2000)] * 3
        sent, _ = self.prompt(pairs)
        self.assertIn('Decision: keep SQLite', sent[0]['assistant'])
        self.assertIn('TODO: check migration', sent[0]['assistant'])

    def test_old_constraint_outlasts_newer_filler(self):
        pairs = [dict(user='Constraint: retain accessibility', assistant='Understood')]
        pairs.extend(dict(user=str(i), assistant='🌲'*240) for i in range(10))
        pairs.append(dict(user='latest', assistant='語'*2400))
        sent, size = self.prompt(pairs)
        self.assertLessEqual(size, 8192)
        self.assertEqual(sent[0], pairs[0])
        self.assertEqual(sent[-1], pairs[-1])
        self.assertLess(len(sent), len(pairs))
