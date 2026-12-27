import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import startup


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = Mock(host="127.0.0.1", port_number=49374,bridge=self.root)
        context = patch.multiple(startup, root=self.root, pause=self.root / "paused",
                                 service=self.service, ready=Mock(), time=Mock())
        context.start()
        self.addCleanup(context.stop)

    def test_stopped_service_starts_directly(self):
        (self.root / "selector.json").write_text("[]")
        self.service.cmd.side_effect = [b"stopped\n",b"127.0.0.1",b"49374",b"http://127.0.0.1:49374"]
        self.service.launch.return_value.pid=123
        self.service.inventory.return_value={("opencode","free"):(), ("antigravity-acp","gemini-helium"):("medium",)}
        self.service.default.return_value=("opencode","free")
        startup.recover()
        self.service.launch.assert_called_once_with("127.0.0.1",49374,self.root)
        self.service.activate.assert_not_called()
        self.assertEqual((self.root/"candidate.pid").read_text(),"123")

    def test_recovery_waits_for_catalog(self):
        (self.root / "selector.json").write_text("[]")
        ready_status = b"http://127.0.0.1:49374"
        self.service.cmd.side_effect = [b"stopped", b"127.0.0.1", b"49374", ready_status, ready_status]
        self.service.launch.return_value.pid = 123
        self.service.inventory.return_value = {("opencode", "free"): ()}
        self.service.default.return_value = ("opencode", "free")
        self.service.check_picker.side_effect = [RuntimeError("not ready"), None]
        startup.recover()
        self.assertEqual(self.service.check_picker.call_count, 2)
        self.service.note.assert_called_once()

    def test_busy_and_changed_endpoint_are_left_alone(self):
        self.service.cmd.side_effect = [b"http://192.168.1.2:49374", b"http://127.0.0.1:49374"]
        self.service.api.return_value = {"data": ["busy"]}
        startup.recover()
        startup.recover()
        self.service.api.assert_not_called()
        self.service.launch.assert_not_called()
        self.service.activate.assert_not_called()

    def test_paused_never_starts(self):
        startup.pause.touch()
        startup.recover()
        self.service.cmd.assert_not_called()
