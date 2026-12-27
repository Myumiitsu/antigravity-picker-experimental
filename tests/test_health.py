import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location("health", Path(__file__).resolve().parent.parent / "health.py")
health = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(health)


class HealthTest(unittest.TestCase):
    def test_compare_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, runtime = Path(tmp) / "repo", Path(tmp) / "runtime"
            for base, files in ((repo, {"a.py": "same", "b.py": "repo"}), (runtime, {"a.py": "same", "b.py": "runtime"})):
                base.mkdir(parents=True)
                for name, text in files.items():
                    (base / name).write_text(text)
            (repo / "c.py").write_text("repo only")
            result = health.compare_files(repo, runtime, ("a.py", "b.py", "c.py"))
            self.assertEqual(result, {"a.py": "match", "b.py": "differ", "c.py": "missing-runtime"})

    def test_ts_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp)
            good = core / "good.ts"
            good.write_text("patched")
            digest = hashlib.sha256(b"patched").hexdigest()
            matched, mismatches, _ = health.ts_status({"good.ts": digest, "gone.ts": digest}, core)
            self.assertEqual(matched, 1)
            self.assertEqual(mismatches, ["gone.ts (missing)"])

    def test_summarize_info_never_exposes_urls(self):
        info = {"version": "2.4.4", "pid": 42, "urls": ["http://127.0.0.1:9999", "https://tunnel.invalid"]}
        summary = health.summarize_info(info, "127.0.0.1", 9999)
        self.assertEqual(summary["url_count"], 2)
        self.assertTrue(summary["loopback_registered"])
        self.assertNotIn("tunnel.invalid", str(summary))

    def test_count_models(self):
        rows = [
            {"providerID": "antigravity-acp"}, {"providerID": "other-provider"},
            {"providerID": "splash-local"}, {"providerID": "opencode"},
        ]
        self.assertEqual(health.count_models(rows),
                         {"total": 4, "antigravity": 1, "splash_local": True})

    def test_parse_lstart_and_endpoint_validation(self):
        self.assertGreater(health.parse_lstart("Tue Dec 15 01:02:03 2026"), 0)
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime / "settings.json").write_text(json.dumps({"host": "0.0.0.0", "port": 1234}))
            with self.assertRaises(ValueError):
                health.load_endpoint(runtime)

    def test_load_locations_defaults_and_custom(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            home = runtime / "home"
            other = runtime / "other"
            settings = runtime / "settings.json"
            settings.write_text(json.dumps({}))
            self.assertEqual(
                health.load_locations(runtime, home),
                [home, home / "Documents/Astra", home / "Documents/PokeType/.worktrees/agy-sprites",
                 home / "Documents/PokeType"])
            settings.write_text(json.dumps({"check_locations": [str(home), str(other), str(other)]}))
            self.assertEqual(health.load_locations(runtime, home), [home, other])
            for bad in ([], "Documents/Astra", ["relative/path"], [str(other)]):
                with self.subTest(bad=bad):
                    settings.write_text(json.dumps({"check_locations": bad}))
                    with self.assertRaises(ValueError):
                        health.load_locations(runtime, home)


if __name__ == "__main__":
    unittest.main()
