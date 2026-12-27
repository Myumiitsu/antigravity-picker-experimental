import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("picker_switch", REPO / "switch.py")
switch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(switch)


class SwitchLocationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "runtime"
        self.home = base / "home"
        self.root.mkdir()
        (self.home / "Documents/Astra").mkdir(parents=True)
        (self.home / "Documents/PokeType/.worktrees/agy-sprites").mkdir(parents=True)
        switch.root = self.root
        switch.home = self.home

    def settings(self, value):
        data = {} if value is None else {"check_locations": value}
        (self.root / "settings.json").write_text(json.dumps(data))

    def test_default_locations(self):
        self.settings(None)
        self.assertEqual(
            switch.check_locations(),
            (
                self.home,
                self.home / "Documents/Astra",
                self.home / "Documents/PokeType/.worktrees/agy-sprites",
                self.home / "Documents/PokeType",
            ),
        )

    def test_custom_locations_filter_missing(self):
        other = self.home / "elsewhere"
        other.mkdir()
        self.settings([str(self.home), str(other), str(self.home / "missing")])
        self.assertEqual(switch.check_locations(), (self.home, other))

    def test_invalid_locations(self):
        for bad in ([], "Documents/Astra", ["relative/path"], [str(self.home / "Documents/Astra")]):
            with self.subTest(bad=bad):
                self.settings(bad)
                with self.assertRaises(RuntimeError):
                    switch.check_locations()

    def test_note_rotates_large_log(self):
        log = self.root / "switch.log"
        log.write_text("x" * 1_100_000)
        with contextlib.redirect_stdout(io.StringIO()):
            switch.note("rotated")
        self.assertGreater((self.root / "switch.log.1").stat().st_size, 1_000_000)
        self.assertIn("rotated", log.read_text())
        self.assertLess(log.stat().st_size, 10_000)


if __name__ == "__main__":
    unittest.main()
