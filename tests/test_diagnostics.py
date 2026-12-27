import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_spec = importlib.util.spec_from_file_location(
    "diagnostics", Path(__file__).resolve().parent.parent / "bridge/cli-check/diagnostics.py")
diagnostics = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(diagnostics)


class DiagnosticsTest(unittest.TestCase):
    def test_unset_env_is_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "diag.jsonl"
            with mock.patch.dict(os.environ, {}, clear=True):
                diagnostics.diag("turn_start", model="gemini-4-neon-medium")
            self.assertFalse(target.exists())

    def test_sanitizes_fields_and_writes_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "diag.jsonl"
            env = {"PICKER_DIAG_LOG": str(target)}
            with mock.patch.dict(os.environ, env, clear=True):
                diagnostics.diag("selection_confirmed", model="gemini-4-neon-medium", text_chars=42,
                                 nested={"secret": "x"}, items=[1], bad="has\nnewline",
                                 long="a" * 200)
            record = json.loads(target.read_text())
            self.assertEqual(record["event"], "selection_confirmed")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(record["model"], "gemini-4-neon-medium")
            self.assertEqual(record["text_chars"], 42)
            self.assertNotIn("nested", record)
            self.assertNotIn("items", record)
            self.assertNotIn("bad", record)
            self.assertNotIn("long", record)
            self.assertNotIn("secret", target.read_text())

    def test_rejects_untrusted_strings_and_unknown_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "diag.jsonl"
            with mock.patch.dict(os.environ, {"PICKER_DIAG_LOG": str(target)}, clear=True):
                diagnostics.diag("private text")
                diagnostics.diag("unknown_notice", kind="private", tool="/Users/private",
                                 model="private", error="private", phase="private",
                                 prompt="private text", secret=12, calls=True, tolerated=False)
            record = json.loads(target.read_text())
            self.assertEqual(set(record), {"t", "event", "tolerated"})
            self.assertIs(record["tolerated"], False)

    def test_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "diag.jsonl"
            env = {"PICKER_DIAG_LOG": str(target), "PICKER_DIAG_MAX_BYTES": "120"}
            with mock.patch.dict(os.environ, env, clear=True):
                for _ in range(6):
                    diagnostics.diag("turn_end", mode="shared-chat", calls=1)
            self.assertTrue(Path(str(target) + ".1").exists())
            self.assertTrue(target.exists())

    def test_resume_reason_allows_only_known_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "diag.jsonl"
            with mock.patch.dict(os.environ, {"PICKER_DIAG_LOG": str(target)}, clear=True):
                diagnostics.diag("resume_unavailable", reason="anchor_mismatch", anchor="private")
                diagnostics.diag("resume_unavailable", reason="private")
            known, unknown = map(json.loads, target.read_text().splitlines())
            self.assertEqual(known["reason"], "anchor_mismatch")
            self.assertNotIn("anchor", known)
            self.assertNotIn("reason", unknown)

    def test_turn_failure_reason_allows_only_known_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "diag.jsonl"
            with mock.patch.dict(os.environ, {"PICKER_DIAG_LOG": str(target)}, clear=True):
                diagnostics.diag("turn_failure", mode="shared-chat", phase="prepare",
                                 error="ValueError", reason="rpc_limit", calls=2)
                diagnostics.diag("turn_failure", reason="private", error="private text")
            known, unknown = map(json.loads, target.read_text().splitlines())
            self.assertEqual(known["reason"], "rpc_limit")
            self.assertEqual(known["phase"], "prepare")
            self.assertEqual(known["calls"], 2)
            self.assertNotIn("reason", unknown)
            self.assertNotIn("error", unknown)

    def test_switch_enables_diag_only_for_real_launches(self):
        source = (Path(__file__).resolve().parent.parent / "switch.py").read_text()
        self.assertIn("PICKER_DIAG_LOG", source)
        launch = source.split("def launch(")[1].split("\ndef ")[0]
        self.assertIn("if folder == bridge:", launch)
        self.assertLess(launch.index("if folder == bridge:"), launch.index("PICKER_DIAG_LOG"))


if __name__ == "__main__":
    unittest.main()
