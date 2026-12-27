"""Exercise real worker processes with an offline ACP peer."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class Continuity(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        source = Path(__file__).resolve().parents[1] / 'bridge/cli-check'
        shutil.copy(source / 'conversation.py', self.root)
        (self.root / 'scratch').mkdir()
        self.model = 'gemini-4-hydrogen-medium'
        (self.root / 'selector.json').write_text(json.dumps([dict(id=self.model)]))
        peer = (source / 'fake-chat.py').read_text().replace(
            'result=dict(protocolVersion=1)', '''result=dict(protocolVersion=1,agentCapabilities=dict(sessionCapabilities=dict(resume={})))
    elif method=='session/resume':
        sid=a['sessionId']
        if pathlib.Path('../expired').exists():
            send(id=m['id'],error=dict(code=-32002,message="unknown session"))
            continue
        if pathlib.Path('../blocked').exists():
            send(id=m['id'],error=dict(code=-32000,message="denied"))
            continue''').replace("if text=='Test mismatch': sid='wrong'", """
        if 'interrupt' in text: sys.exit(1)
        """)
        (self.root / 'agy').write_text('#!/usr/bin/python3\n' + peer)
        (self.root / 'agy').chmod(0o700)
        self.state = self.root / ('.session-' + 'a'*64)

    def turn(self, previous='', current='1', key='a', text='continue', fail=False, checkpoint=None):
        binding = dict(key=key*64, previous=previous*64, current=current*64,
                       fallback=[dict(role='assistant', text='older excerpt')])
        request = dict(model=self.model, text=text, binding=binding,
                       context=[dict(role='assistant', text='intervening update')])
        if checkpoint is not None:
            request['transfer']=json.dumps(checkpoint)
        proc = subprocess.run(['/usr/bin/python3','-I',self.root/'conversation.py','--shared-chat','--usage'],
                              input=json.dumps(request), text=True, capture_output=True, timeout=10)
        frames = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(proc.returncode != 0, fail, frames)
        if fail:
            self.assertIn('failure', frames[-1])
            self.assertFalse(any('chunk' in f for f in frames))
            return
        self.assertEqual(frames[-1], dict(done=self.model))
        status, = [f['continuity'] for f in frames if 'continuity' in f]
        sent = ''.join(f.get('chunk','') for f in frames)
        self.sent = sent
        self.assertIn('intervening update' if status=='resumed' else 'older excerpt', sent)
        self.assertNotIn('older excerpt' if status=='resumed' else 'intervening update', sent)
        return status

    def test_disabled_claude_is_rejected_before_starting_acp(self):
        self.model = 'claude-opus-5-5-medium'
        (self.root / 'selector.json').write_text(json.dumps([dict(id=self.model)]))
        launched = self.root / 'launched'
        peer = self.root / 'agy'
        peer.write_text(f'#!/bin/sh\ntouch "{launched}"\nexit 1\n')
        self.turn(fail=True)
        self.assertFalse(launched.exists())

    def test_resume_is_scoped_to_thread_anchor_and_rules(self):
        self.assertEqual(self.turn(), 'new')
        record = self.state/'binding.json'
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('excerpt', record.read_text())
        self.assertEqual(self.turn('1','2',key='b'), 'new')
        self.assertEqual(self.turn('1','2'), 'resumed')
        self.assertEqual(self.turn('1','3'), 'new')
        (self.root/'global-instructions.md').write_text('new rules')
        self.assertEqual(self.turn('3','4'), 'new')

    def test_failed_prompt_invalidates_session(self):
        self.turn()
        self.turn('1','2',text='interrupt',fail=True)
        self.assertFalse((self.state/'binding.json').exists())
        self.assertEqual(self.turn('1','3'), 'new')

    def test_only_missing_session_allows_fallback(self):
        self.turn()
        (self.state/'blocked').touch()
        self.turn('1','2',fail=True)
        (self.state/'expired').touch()
        self.assertEqual(self.turn('1','2'), 'new')

    def test_checkpoint_delta_only_after_resume(self):
        background='original synthetic verification ' * 25
        checkpoint=dict(stop='unfinished',objective='Verify receipt',next='check output',
                        correction='use cyan',verification=background,decision='use fixture')
        self.assertEqual(self.turn(checkpoint=checkpoint), 'new')
        self.assertIn(background, self.sent)
        self.assertNotIn(background, (self.state/'binding.json').read_text())
        self.assertEqual(self.turn('1','2',key='b',checkpoint=checkpoint), 'new')
        self.assertIn(background, self.sent)
        self.assertEqual(self.turn('1','2',checkpoint=checkpoint), 'resumed')
        self.assertIn('Checkpoint delta:', self.sent)
        self.assertNotIn(background, self.sent)
        changed=dict(checkpoint,correction='use amber')
        del changed['decision']
        self.assertEqual(self.turn('2','3',checkpoint=changed), 'resumed')
        self.assertIn('"correction":"use amber"', self.sent)
        self.assertIn('"next":"check output"', self.sent)
        self.assertIn('"_removed":["decision"]', self.sent)
        (self.state/'expired').touch()
        self.assertEqual(self.turn('3','4',checkpoint=changed), 'new')
        self.assertIn(background, self.sent)
        self.assertNotIn('Checkpoint delta:', self.sent)

    def test_malformed_checkpoint_state_keeps_full_background(self):
        background='retain this synthetic verification detail ' * 25
        checkpoint=dict(stop='unfinished',verification=background,reported='intervening update')
        self.turn(checkpoint=dict(stop='unfinished', verification=background))
        record=self.state/'binding.json'
        saved=json.loads(record.read_text())
        saved['checkpoint_hashes']['unrecognized']='a'*64
        record.write_text(json.dumps(saved))
        self.assertEqual(self.turn('1','2',checkpoint=checkpoint), 'resumed')
        self.assertIn(background, self.sent)
        self.assertIn('intervening update', self.sent)
        self.assertNotIn('"reported":', self.sent)
        self.assertNotIn('Checkpoint delta:', self.sent)
