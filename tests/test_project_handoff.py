import unittest,tempfile,json,subprocess
from pathlib import Path
from project_handoff import snapshot,stage,git
class Project(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        base=Path(t.name).resolve();r=self.r=base/'synthetic';r.mkdir();self.v=base/'private';self.v.mkdir(mode=0o700)
        git(r,'init','-q');(r/'src').mkdir();self.f=r/'src/game.txt';self.f.write_text('base\n');(r/'private.txt').write_text('excluded')
        git(r,'add','src/game.txt','private.txt');git(r,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','synthetic baseline')
        self.f.write_text('staged\n');git(r,'add','src/game.txt');self.f.write_text('staged\nunfinished\n')
        self.scope=snapshot(r,['src/game.txt'])
    def launch(self):return stage(self.v,self.scope,'thread-A','Change speed')
    def test_dirty(self):
        with self.launch() as w:
            self.assertEqual(sorted(str(p.relative_to(w)) for p in w.rglob('*')),['src','src/game.txt'])
            self.assertEqual((w/'src/game.txt').read_text(),'staged\nunfinished\n');(w/'src/game.txt').write_text('staged\nunfinished\nfaster\n')
            with self.assertRaises(BlockingIOError):
                with self.launch():self.fail()
        self.assertEqual(snapshot(self.r,['src/game.txt']),self.scope)
        patch=(w.parent/'review.patch').read_text();self.assertIn('+faster',patch);self.assertNotIn('+unfinished',patch)
        self.assertEqual(json.loads((w.parent/'task.json').read_text())['status'],'review')
    def test_stale(self):
        self.f.write_text('changed')
        with self.assertRaises(ValueError):
            with self.launch():self.fail()
    def test_concurrent(self):
        with self.launch() as w:
            (w/'src/game.txt').write_text('candidate');self.f.write_text('new user work')
        with self.assertRaises(Conflict):preview_merge(w.parent,self.r)
        self.assertEqual(self.f.read_text(),'new user work')
    def test_midrun_and_followup(self):
        self.f.write_text('top\n1\n2\n3\n4\nend\n');self.scope=snapshot(self.r,['src/game.txt'])
        with self.launch() as w:
            (w/'src/game.txt').write_text(self.f.read_text().replace('top','agent'))
            self.f.write_text(self.f.read_text().replace('end','mine'))
        d=w.parent;review=preview_merge(d,self.r);apply_review(d,self.r,review)
        self.scope=snapshot(self.r,['src/game.txt'])
        with self.launch() as w:
            f=w/'src/game.txt';self.assertEqual(f.read_text(),'agent\n1\n2\n3\n4\nmine\n');f.write_text(f.read_text()+'next')
        review=preview_merge(w.parent,self.r);self.assertIn('No newline',review['diff'])
        apply_review(w.parent,self.r,review);self.assertTrue(self.f.read_text().endswith('mine\nnext'))
    def test_index_change(self):
        d=self.proposal();git(self.r,'add','src/game.txt')
        with self.assertRaises(ValueError):preview_merge(d,self.r)
    def test_paths(self):
        for n in ['../private.txt','/etc/passwd','.git/config']:
            with self.assertRaises(ValueError):snapshot(self.r,[n])
        for attack in ['extra','link','hardlink']:
            with self.assertRaises((ValueError,OSError)):
                with self.launch() as w:
                    f=w/'src/game.txt'
                    if attack=='extra':(w/'extra').write_text('oops')
                    else:
                        f.unlink()
                        if attack=='link':f.symlink_to(self.f)
                        else:f.hardlink_to(self.f)
            if f.exists():f.unlink()
            self.assertFalse((w.parent/'review.patch').exists())
    def proposal(self):
        self.f.write_text('start\n1\n2\n3\n4\nfinish\n')
        self.scope=snapshot(self.r,['src/game.txt'])
        with self.launch() as w:(w/'src/game.txt').write_text(self.f.read_text().replace('start','agent'))
        return w.parent
    def test_merge(self):
        d=self.proposal();self.f.write_text(self.f.read_text().replace('finish','mine'))
        review=preview_merge(d,self.r)
        self.assertIn('+agent',review['diff']);self.assertNotIn('+mine',review['diff'])
        self.assertEqual(apply_review(d,self.r,review),['src/game.txt'])
        self.assertEqual(self.f.read_text(),'agent\n1\n2\n3\n4\nmine\n')
        self.assertEqual(git(self.r,'show',':src/game.txt'),b'staged\n')
        self.assertEqual([p.name for p in d.iterdir()],['task.json'])
        with self.assertRaises(ValueError):apply_review(d,self.r,review)
    def test_conflict(self):
        d=self.proposal();self.f.write_text(self.f.read_text().replace('start','mine'));prior=self.f.read_bytes()
        with self.assertRaises(Conflict):preview_merge(d,self.r)
        self.assertEqual(self.f.read_bytes(),prior)
    def test_review_stale(self):
        d=self.proposal();review=preview_merge(d,self.r);self.f.write_text(self.f.read_text()+'more\n')
        with self.assertRaises(ValueError):apply_review(d,self.r,review)
        self.assertTrue(self.f.read_text().endswith('more\n'))
    def test_altered_candidate(self):
        d=self.proposal();review=preview_merge(d,self.r);(d/'candidate/src/game.txt').write_text('different')
        with self.assertRaises(ValueError):apply_review(d,self.r,review)
    def test_partial_failure(self):
        from unittest.mock import patch
        import project_handoff as ph
        names=['src/game.txt','private.txt'];self.scope=snapshot(self.r,names)
        with self.launch() as w:
            for n in names:(w/n).write_text('candidate')
        d=w.parent;review=preview_merge(d,self.r);real=ph.replace_text
        def fail(root,n,*args):
            if n=='src/game.txt':raise OSError('simulated write failure')
            real(root,n,*args)
        with patch.object(ph,'replace_text',fail),self.assertRaises(OSError):apply_review(d,self.r,review)
        self.assertEqual(snapshot(self.r,names),self.scope)
        self.assertEqual(json.loads((d/'task.json').read_text())['status'],'rolled-back')
    def test_journal(self):
        d=self.proposal();row,=handoff(self.v,self.scope)
        self.assertEqual(row['applied'],[]);self.assertEqual(row['status'],'review')
        apply_review(d,self.r,preview_merge(d,self.r))
        record,=journal(self.v,self.r)
        self.assertEqual([e['status'] for e in record['events']],['pending','review','applying','applied'])
        self.f.write_text('newer edit')
        row,=handoff(self.v,snapshot(self.r,['src/game.txt']))
        self.assertTrue(row['stale']);self.assertEqual(row['checks']['project_tests'],'not run')
    def test_log_isolation(self):
        d=self.proposal();self.assertEqual(handoff(self.v,snapshot(self.r,['private.txt'])),[])
        self.assertEqual(journal(self.v,self.r.parent/'other'),[])
        row,=handoff(self.v,self.scope)
        self.assertNotIn('thread-A',json.dumps(row));self.assertNotIn(str(self.r),json.dumps(row))
        self.f.write_text('concurrent change')
        with self.assertRaises(Conflict):preview_merge(d,self.r)
        record,=journal(self.v,self.r);self.assertEqual(record['status'],'conflict')
        self.assertIn('Resolve',record['next'])
from project_handoff import preview_merge,apply_review,Conflict,journal,handoff
