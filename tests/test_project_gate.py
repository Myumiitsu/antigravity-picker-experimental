import unittest
import test_project_handoff as fixture
import project_gate as gate

class Gate(unittest.TestCase):
    def setUp(self):
        self.p=fixture.Project()
        self.p.setUp()
        self.addCleanup(self.p.doCleanups)

    def request(self,approve,worker):
        return gate.run(self.p.r,self.p.v,'src/game.txt','hidden-thread','gemini-4-hydrogen-medium','Append faster',worker,approve)

    def test_decline_before_launch(self):
        self.assertIn('Declined',self.request(lambda *_:False,self.fail))
        self.assertFalse(gate.h.journal(self.p.v,self.p.r))

    def test_scope_changed_during_approval(self):
        def approve(*_):
            self.p.f.write_text('new data')
            return True
        with self.assertRaises(ValueError):self.request(approve,self.fail)
        self.assertEqual(self.p.f.read_text(),'new data')

    def test_exact_payload_and_log(self):
        def worker(model,payload):
            self.assertEqual(payload,dict(file='src/game.txt',content='staged\nunfinished\n',objective='Append faster'))
            return payload['content']+'faster\n'
        seen=[]
        def approve(kind,description):
            seen.append(kind)
            self.assertNotIn('hidden-thread',description)
            self.assertNotIn('excluded',description)
            if kind=='merge':self.assertIn('+faster',description)
            return True
        self.assertIn('Applied',self.request(approve,worker))
        self.assertEqual(seen,['delegate','merge'])
        self.assertEqual(self.p.f.read_text(),'staged\nunfinished\nfaster\n')
        self.assertEqual(gate.h.git(self.p.r,'show',':src/game.txt'),b'staged\n')
        self.assertEqual(gate.h.journal(self.p.v,self.p.r)[0]['status'],'applied')

    def test_untrusted_result(self):
        with self.assertRaises(ValueError):
            self.request(lambda kind,_:kind=='delegate',lambda *_:'\x1b[2Jhidden')
        self.assertEqual(gate.h.journal(self.p.v,self.p.r)[0]['status'],'blocked')
        self.assertEqual(self.p.f.read_text(),'staged\nunfinished\n')
