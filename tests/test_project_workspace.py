import json
import tempfile
import unittest
from pathlib import Path

import project_gate as gate
import project_handoff as handoff


class WorkspaceHandoff(unittest.TestCase):
    def test_edit_proposal_requires_unchanged_approved_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            (home/'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            root=home/'workspace'
            root.mkdir()
            file=root/'source.py'
            file.write_text('speed=23\n')
            data=dict(directory=str(root),file=file.name,expected=handoff.digest(b'speed=17\n'),
                      replacement='speed=25\n',objective='Update speed',thread='test',
                      model='gemini-4-hydrogen-medium')
            def unexpected(*_):
                self.fail('A stale file must not reach merge approval')
            self.assertIn('File changed',gate.apply_proposal(home,data,unexpected))
            self.assertEqual(file.read_text(),'speed=23\n')

    def test_list_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            (home/'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            root=home/'demo'
            folder=root/'src'
            folder.mkdir(parents=True)
            for name in ('main.py','untracked.py','.secret.py','note.txt'):
                (folder/name).write_text('content not shared')
            (folder/'link.py').symlink_to(folder/'main.py')
            (folder/'nested').mkdir()
            (folder/'nested/deep.py').touch()
            (root/'outside').symlink_to(folder,target_is_directory=True)

            def listing(selection):
                return json.loads(gate.read_selection(home,dict(directory=str(root),file=selection)))

            self.assertEqual(listing('src/')['paths'],['src/main.py','src/untracked.py'])
            for invalid in ('outside/','../','src/../','/tmp/'):
                with self.assertRaises((ValueError,OSError)):
                    listing(invalid)
            handoff.git(root,'init','-q')
            handoff.git(root,'add','src/main.py','src/link.py')
            self.assertEqual(listing('src/'),dict(directory='src/',paths=['src/main.py'],truncated=False))

    def test_selected_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            (home/'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            root=home/'demo'
            root.mkdir()
            (root/'selected.py').write_text('x=1\n')
            (root/'link.py').symlink_to(root/'selected.py')
            (root/'large.py').write_text('x'*2000)
            def read(name):
                return gate.read_selection(home,dict(directory=str(root),file=name))
            self.assertEqual(json.loads(read('selected.py')),dict(file='selected.py',content='x=1\n'))
            (root/'section.py').write_bytes(b'private\n'*900+b'one\r\ntwo\nprivate\n')
            self.assertEqual(json.loads(read('section.py#L901-L902'))['content'],'one\ntwo')
            self.assertEqual(json.loads(read('section.py#L902'))['content'],'two')
            for suffix in ('#L0','#L904','#L2-L1','#L1-L101','#L2-','#L901#L902',''):
                with self.assertRaises(ValueError):
                    read('section.py'+suffix)
            for name in ('../selected.py','.private.py','link.py','large.py','selected.py,other.py'):
                with self.assertRaises((ValueError,OSError)):
                    read(name)

    def test_checked_python_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / 'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            root = home / 'demo'
            root.mkdir()
            code = root / 'calc.py'
            code.write_text('value=1\n')
            tests = root / 'test_calc.py'
            tests.write_text('import unittest,calc\nclass Case(unittest.TestCase):\n'
                             ' def test_value(self):self.assertEqual(calc.value,3)\n')
            data = dict(directory=str(root),file='calc.py, test_calc.py',thread='fixture',
                        model='gemini-4-hydrogen-medium',objective='Run tests; fix value')
            def apply(text):
                return gate.workspace_request(home,data,lambda *_:'EDIT\n'+json.dumps({'calc.py':text}),
                                              lambda *_:True)
            self.assertIn('failed',apply('value=2\n'))
            self.assertIn('failed',apply('value=3\nopen("/etc/hosts").read()\n'))
            self.assertIn('Invalid',apply('value=\n'))
            self.assertEqual(code.read_text(),'value=1\n')
            self.assertIn('tests passed',apply('value=3\n'))
            self.assertEqual(code.read_text(),'value=3\n')
            self.assertIn('tests passed',gate.workspace_request(home,dict(data,objective=None),None,None))

    def test_review_multiple_files_together(self):
        for tracked in (False, True):
            with self.subTest(tracked=tracked), tempfile.TemporaryDirectory() as directory:
                home = Path(directory).resolve()
                (home / 'Library/Application Support/Antigravity Picker').mkdir(parents=True)
                root = home / 'project'
                root.mkdir()
                (root / 'Plan.md').write_text('# Plan 2\n')
                (root / 'Tests.md').write_text('# Test 2\n')
                if tracked:
                    handoff.git(root, 'init', '-q')
                    handoff.git(root, 'add', '--', '.')
                    handoff.git(root, '-c', 'user.name=Fixture', '-c',
                                'user.email=fixture@example.invalid', 'commit', '-qm', 'baseline')
                request = dict(directory=str(root), file='Plan.md, Tests.md', thread='fixture',
                               model='gemini-4-hydrogen-medium', objective='Raise both to 3.')
                replacements = {'Plan.md': '# Plan 3\n', 'Tests.md': '# Test 3\n'}

                def worker(_model, payload):
                    self.assertEqual(payload['files'], {'Plan.md': '# Plan 2\n', 'Tests.md': '# Test 2\n'})
                    return 'EDIT\n' + json.dumps(replacements)

                def run(accept):
                    actions = []

                    def approve(action, resource):
                        actions.append(action)
                        if action == 'merge':
                            self.assertIn('+# Plan 3', resource)
                            self.assertIn('+# Test 3', resource)
                            return accept
                        return True

                    result = gate.workspace_request(home, request, worker, approve)
                    self.assertEqual(actions, ['delegate', 'merge'])
                    return result

                self.assertEqual(run(False), 'Rejected; no changes applied.')
                self.assertEqual((root / 'Plan.md').read_text(), '# Plan 2\n')
                self.assertEqual((root / 'Tests.md').read_text(), '# Test 2\n')
                with self.assertRaises(ValueError):
                    gate.workspace_request(home, request, lambda *_: 'EDIT\n{"Other.md":"Unexpected"}',
                                           lambda action, _: action == 'delegate')
                self.assertEqual(run(True), 'Applied Plan.md, Tests.md; tests not run.')
                for path, content in replacements.items():
                    self.assertEqual((root / path).read_text(), content)

    def test_opencode_folder_without_git(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            (home / 'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            root = home / 'Plain project'
            root.mkdir()
            plan = root / 'Plan.md'
            plan.write_text('# Plan\n\nKeep this.\n\nSpeed 2.\n')
            (root / 'Linked.md').symlink_to(plan)
            request = dict(directory=str(root), file=plan.name, thread='fixture',
                           model='gemini-4-hydrogen-medium', objective='Raise speed.', recent=[])

            def approve(action, resource):
                if action == 'delegate':
                    self.assertIn(str(root), resource)
                else:
                    self.assertEqual(action, 'merge')
                    self.assertIn('+Speed 3.', resource)
                return True

            def worker(model, payload):
                plan.write_text('# Plan\n\nLocal update.\n\nSpeed 2.\n')
                return 'EDIT\n# Plan\n\nKeep this.\n\nSpeed 3.\n'

            self.assertEqual(gate.workspace_request(home, request, worker, approve),
                             'Applied Plan.md; tests not run.')
            self.assertEqual(plan.read_text(), '# Plan\n\nLocal update.\n\nSpeed 3.\n')
            self.assertFalse((root / '.git').exists())

            def blocked(*args):
                self.fail('Unexpected launch or approval')

            self.assertIn('applied', gate.workspace_request(home, dict(request, objective=None),
                                                            blocked, blocked))
            with self.assertRaises(OSError):
                gate.workspace_request(home, dict(request, file='Linked.md'), blocked, blocked)

    def test_existing_and_new_project(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            (home / 'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            name = 'docs/Next step.md'
            for project in ('Existing project', 'Next project'):
                root = home / project
                (root / 'docs').mkdir(parents=True)
                handoff.git(root, 'init', '-q')
                (root / name).write_text('# Speed 2\n')
                (root / 'Other.md').write_text('# Private\n')
                handoff.git(root, 'add', '--', '.')
                handoff.git(root, '-c', 'user.name=Fixture', '-c',
                            'user.email=fixture@example.invalid', 'commit', '-qm', 'baseline')
            root = home / 'Existing project'
            request = dict(directory=str(root / 'docs'), file=name, thread='fixture',
                           model='gemini-4-hydrogen-medium', objective='Set speed to 3.',
                           recent=[dict(role='user', text='Keep the speed consistent.')])

            def run(allow_edit):
                def approve(action, resource):
                    if action == 'delegate':
                        payload = json.loads(resource.split('\n', 2)[2])
                        self.assertEqual(payload['recent'], request['recent'])
                        self.assertEqual(payload['content'], '# Speed 2\n')
                        self.assertNotIn('Private', str(payload))
                        return True
                    self.assertEqual(action, 'merge')
                    self.assertIn('-# Speed 2\n+# Speed 3', resource)
                    return allow_edit

                def worker(model, payload):
                    self.assertEqual(payload['log'][0]['status'] if payload['log'] else None,
                                     'rejected' if allow_edit else None)
                    if allow_edit:
                        self.assertEqual(payload['log'][0]['objective'], request['objective'])
                    return 'EDIT\n# Speed 3\n'

                return gate.workspace_request(home, request, worker, approve)

            self.assertEqual(run(False), 'Rejected; no changes applied.')
            self.assertEqual((root / name).read_text(), '# Speed 2\n')
            self.assertEqual(run(True), f'Applied {name}; tests not run.')
            self.assertEqual((root / name).read_text(), '# Speed 3\n')

            def blocked(*args):
                self.fail('Unexpected launch or approval')

            def status(project):
                return gate.workspace_request(home, dict(request, objective=None, directory=str(project)),
                                              blocked, blocked)

            self.assertIn('applied', status(root))
            self.assertEqual(status(home / 'Next project'), 'No project activity.')
            for invalid in ('../Other.md', '/Other.md', 'private.key', 'docs/Not tracked.md'):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    gate.workspace_request(home, dict(request, file=invalid), blocked, blocked)

class ProjectNotes(unittest.TestCase):
    def test_note_scoped_and_previewed(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / 'Library/Application Support/Antigravity Picker').mkdir(parents=True)
            for name in ('one', 'two'):
                (home / name).mkdir()
            def local(name, **kw):
                return gate.workspace_request(home, dict(directory=str(home/name), objective=None, **kw), self.fail, self.fail)
            local('one', note='Next step: review')
            self.assertNotIn('review', local('two'))
            self.assertIn('review', local('one'))
            (home/'one'/'work.md').write_text('# work\n')
            request = dict(directory=str(home/'one'), file='work.md', thread='demo',
                           model='gemini-4-hydrogen-medium', objective='Check status')
            previews = []
            gate.workspace_request(home, request, self.fail, lambda action, text: previews.append(text))
            self.assertIn('"projectNote": "Next step: review"', previews[0])
            local('one', note='--clear')
            self.assertNotIn('review', local('one'))
