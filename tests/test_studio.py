from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge/cli-check"))
import studio


CALL = {"name": "sprite", "arguments": {"path": "tile.png"}}
FAKE_ACP = """
import json, os, pathlib, subprocess, sys

def read():
    return json.loads(sys.stdin.readline())

def send(**message):
    print(json.dumps(dict(jsonrpc="2.0", **message)), flush=True)

def reply(result):
    send(id=request["id"], result=result)

session = "fake-session"
model = "gemini-4-hydrogen-medium"
request = read()
reply({"protocolVersion": 1})
request = read()
server = request["params"]["mcpServers"][0]
with subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE, text=True) as tool:
    tool.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\\n")
    tool.stdin.flush()
    assert json.loads(tool.stdout.readline())["result"]["tools"][0]["name"] == "sprite"
    reply({"sessionId": session, "models": {"availableModels": [{"modelId": model}]}})
    request = read()
    reply({})
    request = read()
    reply({"configOptions": [{"id": "model", "currentValue": "gemini-4-hydrogen"},
                             {"id": "thought_level", "currentValue": "medium"}]})
    request = read()
    pathlib.Path.cwd().with_suffix(".worker").write_text(str(os.getpid()))
    send(id=99, method="session/request_permission", params={
        "sessionId": session,
        "toolCall": {"title": "MCP Tool sprite", "rawInput": {
            "Arguments": {"path": "tile.png"}, "ServerName": "fixture", "ToolName": "sprite"}},
        "options": [{"kind": "allow_once", "optionId": "allow"},
                    {"kind": "reject_once", "optionId": "deny"}],
    })
    decision = sys.stdin.readline()
    if decision:
        assert json.loads(decision)["result"]["outcome"]["optionId"] == "deny"
        reply({"stopReason": "end_turn"})
    tool.stdin.close()
"""


class StudioTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.work = self.base / ("synthetic-" + "a" * 32)
        self.work.mkdir(mode=0o700)
        self.grant = studio.grant_path(self.work, self.base)
        self.events = []

    def test_deny_and_reject_altered_calls(self):
        render = Mock()
        self.assertTrue(studio.tool_response(CALL, self.grant, render, self.events.append)["isError"])
        self.grant.mkdir()
        for params in (
            {"name": "read_file", "arguments": {"path": "tile.png"}},
            {"name": "sprite", "arguments": {"path": "../tile.png"}},
            {"name": "sprite", "arguments": {"path": "tile.png", "source": "private.png"}},
        ):
            self.assertTrue(studio.tool_response(params, self.grant, render, self.events.append)["isError"])
        self.assertTrue(self.grant.is_dir())
        self.assertFalse(list(self.work.iterdir()))
        render.assert_not_called()

    def test_exactly_one_concurrent_call_returns_only_hash(self):
        self.grant.mkdir()
        render = Mock(return_value=studio.EXPECTED_DIGEST)
        params = dict(CALL, _meta={"progressToken": "example"})
        with ThreadPoolExecutor(max_workers=4) as executor:
            replies = list(executor.map(
                lambda _: studio.tool_response(params, self.grant, render, self.events.append), range(8),
            ))
        successes = [reply for reply in replies if not reply.get("isError")]
        self.assertEqual(successes, [{"content": [{"type": "text", "text": studio.EXPECTED_DIGEST}]}])
        render.assert_called_once_with()
        self.assertFalse(self.grant.exists())
        self.assertCountEqual(self.events, ["verified"] + ["no-grant"] * 7)

    def test_failed_render_consumes_grant_without_disclosing_diagnostics(self):
        self.grant.mkdir()
        render = Mock(side_effect=ValueError("private path or tool output"))
        result = studio.tool_response(CALL, self.grant, render, self.events.append)
        self.assertEqual(result["content"][0]["text"], "Synthetic tile verification failed")
        self.assertTrue(result["isError"])
        self.assertTrue(studio.tool_response(CALL, self.grant, render, self.events.append)["isError"])
        self.assertEqual(self.events, ["render-error-ValueError", "no-grant"])
        render.assert_called_once_with()

    def test_revoked_grant_and_other_workspace_are_denied(self):
        self.grant.mkdir()
        other = self.base / ("synthetic-" + "b" * 32)
        other.mkdir(mode=0o700)
        render = Mock()
        other_grant = studio.grant_path(other, self.base)
        self.assertTrue(studio.tool_response(CALL, other_grant, render, self.events.append)["isError"])
        self.grant.rmdir()
        self.assertTrue(studio.tool_response(CALL, self.grant, render, self.events.append)["isError"])
        render.assert_not_called()

    def test_link_is_not_a_workspace_or_grant(self):
        link = self.base / ("synthetic-" + "c" * 32)
        link.symlink_to(self.work)
        with self.assertRaises(ValueError):
            studio.grant_path(link, self.base)
        self.grant.symlink_to(self.work)
        render = Mock()
        self.assertTrue(studio.tool_response(CALL, self.grant, render, self.events.append)["isError"])
        render.assert_not_called()

    def test_stdio_advertises_one_tool_and_denies_without_grant(self):
        script = shutil.copyfile(studio.__file__, self.base / "studio.py")
        frames = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": CALL},
        ]
        process = subprocess.run(
            [sys.executable, "-I", script, str(self.work)], cwd=self.work,
            input="".join(json.dumps(dict(jsonrpc="2.0", **frame)) + "\n" for frame in frames),
            text=True, capture_output=True, check=True, timeout=5,
        )
        replies = [json.loads(line)["result"] for line in process.stdout.splitlines()]
        self.assertEqual(replies[0]["protocolVersion"], "2025-06-18")
        self.assertEqual([tool["name"] for tool in replies[1]["tools"]], ["sprite"])
        self.assertTrue(replies[2]["isError"])
        self.assertFalse(list(self.work.iterdir()))

    def test_bridge_denial_and_cancellation_before_grant(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel), tempfile.TemporaryDirectory() as root:
                base = Path(root).resolve()
                script = shutil.copyfile(Path(studio.__file__).with_name("live.py"), base / "live.py")
                shutil.copyfile(studio.__file__, base / "studio.py")
                fake = base / "agy"
                fake.write_text(f"#!{sys.executable}\n" + FAKE_ACP)
                fake.chmod(0o700)
                (base / "scratch").mkdir()
                run_id = "d" * 32
                work = base / f"synthetic-{run_id}"
                with subprocess.Popen(
                    [sys.executable, "-I", script, "gemini-4-hydrogen-medium", "--bridge",
                     run_id, "--phone-window", "--studio"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ) as process:
                    try:
                        self.assertTrue(select.select([process.stdout], [], [], 8)[0])
                        request_line = process.stdout.readline()
                        self.assertTrue(request_line, "Bridge ended before asking for permission")
                        self.assertEqual(json.loads(request_line)["request"], "fixture.sprite")
                        pid = int(work.with_suffix(".worker").read_text())
                        self.assertFalse(work.with_suffix(".grant").exists())
                        if cancel:
                            process.terminate()
                        result, errors = process.communicate(None if cancel else "reject\n", timeout=16)
                        if cancel:
                            self.assertNotEqual(process.returncode, 0)
                        else:
                            self.assertEqual(process.returncode, 0, errors)
                            self.assertTrue(json.loads(result)["denied"])
                        with self.assertRaises(ProcessLookupError):
                            os.kill(pid, 0)
                        self.assertFalse(work.with_suffix(".grant").exists())
                        self.assertFalse(list(work.iterdir()))
                        self.assertNotIn("tools/call", work.with_suffix(".methods").read_text())
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            process.wait(timeout=16)
