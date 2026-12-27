import json, pathlib, runpy, unittest

folder=pathlib.Path(__file__).resolve().parents[1]/'bridge/cli-check'
parse=runpy.run_path(str(folder/'catalog.py'))['parse']

class Catalog(unittest.TestCase):
    def test_helium_replaces_hydrogen_and_keeps_gemini_models_with_short_labels(self):
        hydrogen = 'gemini-4-hydrogen-medium\tGemini Hydrogen (Medium)'
        neon = 'gemini-4-neon-low\tGemini Neon (Low)'
        carbon = 'gemini-4-carbon-high\tGemini Carbon (High)'
        helium = 'gemini-helium-medium\tGemini Helium (Medium)'
        rows = parse('\n'.join([hydrogen, neon, carbon, helium]))
        self.assertEqual(list(rows), ['gemini-4-neon-low', 'gemini-4-carbon-high', 'gemini-helium-medium'])
        self.assertEqual(rows['gemini-4-neon-low']['name'], 'Gemini 4 Neon (Low) · via Antigravity')
        self.assertIn('gemini-4-hydrogen-medium', parse(hydrogen))
        self.assertIn('gemini-4-hydrogen-medium', parse(hydrogen + '\n' + helium.replace('Medium', 'High')))

    def test_replacement(self):
        rows=list(parse('gemini-4-neon-medium\tGemini 4 Neon (Medium)\nclaude-opus-5-5-low\tClaude Opus 5.5 (Low)').values())
        lines=[r['id']+'\t'+r['name'].removesuffix(' · via Antigravity') for r in rows]
        self.assertEqual(list(parse('\n'.join(lines)).values()),rows)
        self.assertEqual(list(parse(lines[0]+'\nother\tUnknown')), [rows[0]['id']])

    def test_fail_closed(self):
        line='gemini-4-neon-medium\tGemini 4 Neon (Medium)'
        for bad in ('',line+'\n'+line,line.replace('Neon','Hydrogen'),
                    line.replace('Medium','High'),'claude-opus-5-5-xhigh\tClaude Opus 5.6 (XHigh)'):
            with self.assertRaises(ValueError): parse(bad)

    def test_invalid_or_duplicate_id_does_not_hide_other_models(self):
        valid='claude-opus-5-5-low\tClaude Opus 5.5 (Low)'
        candidate='gemini-4-neon-medium\tGemini 4 Neon (Medium)'
        invalid=candidate.replace('Gemini 4 Neon','Gemini 4 Hydrogen')
        for bad in ([invalid], [candidate, candidate], [candidate, invalid], [invalid, candidate]):
            with self.subTest(rows=bad):
                self.assertEqual(parse('\n'.join([*bad,valid])),parse(valid))

    def test_refresh_once_per_desktop_launch(self):
        import tempfile
        launch=runpy.run_path(str(folder/'catalog.py'))['refresh_for_launch']
        refresh=launch.__globals__['refresh']
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            (base/'agy').touch()
            path=base/'selector.json'
            lines=iter(['gemini-5-new-medium\tGemini 5 New (Medium)',
                         'gemini-5-new-medium\tGemini 5 New (High)\n'
                         'claude-opus-6-1-xhigh\tClaude Opus 6.1 (XHigh)',
                         'claude-opus-6-1-xhigh\tClaude Opus 6.1 (High)'])
            refresh.__globals__.update(base=base,discover=lambda:parse(next(lines)))
            launch('42 first-start')
            self.assertIsNone(launch('42 first-start'))
            launch('42 later-start')  # A reused PID still identifies a new launch.
            self.assertFalse((base/'selector.stale').exists())
            self.assertEqual([row['id'] for row in json.loads(path.read_text())],['claude-opus-6-1-xhigh'])
            with self.assertRaises(ValueError): launch('43 third-start')
            self.assertTrue((base/'selector.stale').exists())
            self.assertEqual([row['id'] for row in json.loads(path.read_text())],['claude-opus-6-1-xhigh'])
            self.assertIsNone(launch('44 fourth-start'))
            refresh.__globals__['discover']=lambda:parse('gemini-5-new-medium\tGemini 5 New (Medium)')
            refresh()
            self.assertFalse((base/'selector.stale').exists())
