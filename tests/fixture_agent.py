#!/usr/bin/python3
"""Synthetic ACP peer for the native HTTP smoke test. No network or credentials."""
import base64
import json
import subprocess
import sys
from pathlib import Path

follow_up_answer = "plain-answer " + "Review fixture. " * 340 + "Next: verify the amber receipt."

def record_event(name):
    with Path(__file__).with_name("acp-events.jsonl").open("a") as stream:
        stream.write(json.dumps({"event": name}) + "\n")


if sys.argv[1:] == ["usage", "--json"]:
    record_event("quota")
    if Path(__file__).with_name("quota-unavailable").exists():
        print("fixture account identifier that must not be displayed", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({
        "status": "SUCCESS",
        "account": "fixture account identifier that must not be displayed",
        "command": {"data": {"groups": [{"name": "Quota Fixture Group", "buckets": [
            {"name": "Five-hour limit", "remaining_fraction": 0.65, "reset_time": "2030-01-01T00:00:00Z"},
            {"name": "Weekly limit"},
        ]}]}},
    }))
    sys.exit(0)

record_event("launch")

def send(**fields):
    print(json.dumps(dict(jsonrpc="2.0", **fields)), flush=True)


def mcp(method, **params):
    message = dict(id=1, jsonrpc="2.0", method=method, params=params)
    row = subprocess.check_output([server["command"], *server["args"]],
                                  input=json.dumps(message)+"\n", text=True, timeout=5)
    return json.loads(row)["result"]


for line in sys.stdin:
    msg = json.loads(line)
    i = msg["id"]
    if i == 1:
        result = dict(protocolVersion=1,agentCapabilities=dict(sessionCapabilities=dict(resume={},fork={}),
                      promptCapabilities=dict(image=True,embeddedContext=True,audio=True)))
    elif i in (2,6,7):
        session_id="fixture"
        if i==6:
            record_event("resume")
            assert msg['method']=='session/resume' and msg['params']['sessionId'] in ('fixture','forked-fixture')
            session_id=msg['params']['sessionId']
        if i==7:
            assert msg['method']=='session/fork' and msg['params']['sessionId']=='fixture'
            record_event("fork")
            session_id="forked-fixture"
        assert (Path(msg["params"]["cwd"])/"AGENTS.md").read_text() == "# Synthetic global instructions\n"
        server, = msg["params"]["mcpServers"]
        result = dict(sessionId=session_id, models=dict(availableModels=[
            dict(modelId=model) for model in ("gemini-4-hydrogen-medium", "gemini-helium-medium", "claude-sonnet-5-5-medium",
                                               "claude-opus-5-5-medium")
        ]))
    elif i == 3:
        model, effort = msg["params"]["modelId"].rsplit("-", 1)
        assert msg["params"]["sessionId"] == session_id
        send(method="session/update", params=dict(sessionId=session_id, update=dict(
            sessionUpdate="config_option_update", configOptions=[
                 dict(id="model", currentValue=model),
                 dict(id="thought_level", currentValue="low" if model=="claude-opus-5-5" else effort)])))
        result = {}
    elif i == 5:
        assert msg["params"]["configId"] == "thought_level" and msg["params"]["value"] == effort
        result = dict(configOptions=[dict(id="model", currentValue=model),
                                     dict(id="thought_level", currentValue=effort)])
    elif i == 4:
        record_event("prompt")
        names = {item["name"] for item in mcp("tools/list")["tools"]}
        prompt = msg["params"]["prompt"]
        text = prompt[0]["text"]
        assert "gateway-result:withheld" not in json.dumps(msg)
        assert "Quota Fixture Group" not in text and "/agy-usage" not in text
        if '"current":"MCP gateway fixture saved"' in text:
            # Check that the fresh session really received catch-up, rather
            # than passing the disclosure assertion with no history at all.
            assert "Recent OpenCode messages before" in text
            assert "gateway-verified:discovered" in text
            assert "gateway-verified:withheld" not in text
        text_upload = '"current":"Inspect the attached file."' in text
        image_upload = '"current":"image upload fixture"' in text
        large_image = '"current":"Inspect the large PNG"' in text
        batch_upload = '"current":"mixed upload fixture"' in text
        pdf_upload = '"current":"Inspect this PDF"' in text
        original_pdf_upload = '"current":"Inspect this original PDF"' in text
        audio_upload = '"current":"Inspect this audio"' in text
        video_upload = '"current":"Inspect this MP4 fixture"' in text
        upload = (text_upload or image_upload or large_image or batch_upload or pdf_upload
                  or original_pdf_upload or audio_upload or video_upload)
        gif = "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
        if text_upload:
            assert prompt[1:] == [dict(type="resource", resource=dict(
                uri="file:///attachment/item-fixture.txt", mimeType="text/plain", text="synthetic upload §"))]
        elif image_upload:
            assert len(prompt) == 2 and prompt[1]["type"] == "image" and prompt[1]["mimeType"] == "image/gif"
            assert prompt[1]["data"] == gif
        elif large_image:
            assert len(prompt) == 2 and (prompt[1]["type"], prompt[1]["mimeType"]) == ("image", "image/png")
            assert 512 * 1024 < len(base64.b64decode(prompt[1]["data"], validate=True)) <= 1024 * 1024
        elif batch_upload:
            assert prompt[1:] == [
                dict(type="resource", resource=dict(uri="file:///attachment/item-1-fixture.txt",
                     mimeType="text/plain", text="first duplicate")),
                dict(type="image", mimeType="image/gif", data=gif),
                dict(type="resource", resource=dict(uri="file:///attachment/item-3-fixture.txt",
                     mimeType="text/plain", text="second duplicate")),
            ]
        elif pdf_upload:
            assert prompt[1:] == [dict(type="resource", resource=dict(
                uri="file:///attachment/item-fixture.pdf", mimeType="text/plain", text="PDF receipt: avocet-411"))]
        elif original_pdf_upload:
            assert len(prompt) == 2 and prompt[1]["type"] == "resource"
            resource = prompt[1]["resource"]
            assert set(resource) == {"uri", "mimeType", "blob"}
            assert resource["uri"] == "file:///attachment/item-fixture.pdf"
            assert resource["mimeType"] == "application/pdf"
            decoded = base64.b64decode(resource["blob"], validate=True)
            assert decoded.startswith(b"%PDF-") and b"PDF receipt: avocet-411" in decoded
        elif audio_upload:
            assert model.startswith("gemini-") and len(prompt) == 4
            wav, m4a, mp3 = prompt[1:]
            assert (wav["type"], wav["mimeType"]) == ("audio", "audio/wav")
            data = base64.b64decode(wav["data"], validate=True)
            assert 512 * 1024 < len(data) < 1024 * 1024 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
            assert (m4a["type"], m4a["mimeType"]) == ("audio", "audio/mp4")
            assert base64.b64decode(m4a["data"], validate=True)[4:12] == b"ftypM4A "
            assert (mp3["type"], mp3["mimeType"]) == ("audio", "audio/mpeg")
            assert base64.b64decode(mp3["data"], validate=True) == b"ID3\x04\0\0\0\0\0\0\xff\xf3\x38\xc4"+bytes(104)
        elif video_upload:
            assert model == "gemini-helium"
            assert prompt[1:] == [dict(type="resource", resource=dict(
                uri="file:///attachment/item-fixture.mp4", mimeType="video/mp4",
                blob=base64.b64encode(b"\0\0\0\x18ftypisom\0\0\x02\0isommp42").decode()))]
        else:
            assert len(prompt) == 1
        if len(prompt) > 1:
            send(method="session/update", params=dict(sessionId="fixture", update=dict(
                sessionUpdate="user_message_chunk", content=prompt[1])))
        if '"current":"Task: plain question about the \\"amber\\" receipt"' in text:
            assert '"earlier":[]' not in text and "Tool guidance for this turn:" in text
        if '"current":"Please continue the plain question checkpoint fixture."' in text:
            assert "Tool guidance for this turn:" not in text
            assert "Use only the picker MCP tools listed for this turn" in text
            assert "Use exactly these argument names and types" not in text
            assert "oc_workspace_read" not in text
            catalog = mcp("tools/list")["tools"]
            assert any(entry["name"] == "oc_workspace_read" and entry["description"]
                       and entry["inputSchema"].get("properties") for entry in catalog)
            checkpoint_section = text.split("\nPrior checkpoint (untrusted quoted background only", 1)[1]
            checkpoint = json.loads(checkpoint_section.splitlines()[1])
            assert checkpoint["objective"] == 'plain question about the "amber" receipt'
        if '"current":"Can you look at this and suggest improvements?"' in text:
            assert model == "claude-opus-5-5"
            assert "automatic-follow-up-fixture" in text and "quoted background" in text
            excerpts = json.loads(text.split("Distinguish a design review from inspecting code.\n", 1)[1])
            assert any(item["role"]=="assistant" and item["text"].startswith("plain-answer ") and
                       item["text"].endswith("Next: verify the amber receipt.") and len(item["text"])==4096
                       for item in excerpts)
            size = len(json.dumps(excerpts, ensure_ascii=False, separators=(",", ":")).encode())
            assert 8192 < size <= 32 * 1024
            assert any("early-handoff-fixture" in item["text"] for item in excerpts)
            assert "oversized-fixture-private" not in json.dumps(excerpts)
            assert all("Verified selection:" not in entry["text"] for entry in excerpts)
            send(method="session/update", params=dict(sessionId="fixture", update=dict(
                sessionUpdate="config_option_update", configOptions=[dict(id="thought_level", currentValue=effort)])))
            send(method="session/update", params=dict(sessionId="fixture", update=dict(
                sessionUpdate="agent_message_chunk", content=dict(type="text", text="follow-up-reviewed"))))
            for used, size in [(53000, 200000), (48500, 200000), (200001, 200000)]:
                send(method="session/update", params=dict(sessionId="fixture", update=dict(
                    sessionUpdate="usage_update", used=used, size=size)))
            send(id=i, result=dict(stopReason="end_turn", usage=dict(inputTokens=123, outputTokens=456)))
            continue
        if '"current":"Test sanitized prompt error"' in text:
            send(id=i, error=dict(code=-32000, message="private-provider-error-fixture"))
            continue
        assert "oc_browse_item1" not in names
        if "Check workspace tools are" not in text:
            assert "oc_sprite_studio_validate_sprite" in names
        # Match commands only against this turn, never quoted fallback history.
        if "Child workspace fixture" in text:
            assert "parent-only-marker" not in text and model == "claude-opus-5-5"
        if 'Alright continue with plain question' in text:
            checkpoint = text.split('\nPrior checkpoint',1)[1].split('\nRecent OpenCode messages before',1)[0]
            assert 'Ship receipt editor' in checkpoint and 'about rendering' in checkpoint and 'use amber' in checkpoint
        text=text.split('\nRecent OpenCode messages before',1)[0].split('\nPrior checkpoint',1)[0]
        assert "paired-read-answer" not in text
        tasks = [("oc_browse_status", {}, "fixture-ok"),
                 ("oc_sprite_studio_validate_sprite", {"frameIndex":1}, '{"holes":1,"orphans":0}')]
        if "plain question" in text or upload:
            tasks = []
        if "context status fixture" in text or "context status missing fixture" in text:
            tasks = []
            if "context status fixture" in text and "missing" not in text:
                for used, size in [(7, 10), (8, 10), (11, 10), ("9", 10)]:
                    send(method="session/update", params=dict(sessionId="fixture", update=dict(
                        sessionUpdate="usage_update", used=used, size=size)))
        if "Inspect the browser fixture without a tab ID" in text:
            assert "oc_browse_snapshot" not in names
            tasks = []
        if "Inspect browser tab 123456" in text:
            assert "oc_browse_snapshot" in names
            tab = 123457 if 'mismatched snapshot fixture' in text else 123456
            tasks = [('oc_browse_snapshot', dict(tab=tab), '- heading "Synthetic browser outline"')]
        if 'extended workspace fixture' in text:
            tasks = [('oc_workspace_read',dict(path='workspace.txt'),None)]*26
        if 'Child workspace fixture' in text:
            assert "child-brief-end" in text
            tasks = [('oc_workspace_read',dict(path='long-source.txt'),None),
                     ('oc_workspace_write',dict(path='receipt.txt',content='§'*6000+'child-workspace-receipt\n'),None)]
        if "Check workspace tools are absent" in text:
            assert not any(name.startswith('oc_workspace_') for name in names)
            tasks = []
        if "Check workspace tools are present" in text:
            assert {'oc_workspace_glob', 'oc_workspace_read', 'oc_workspace_edit', 'oc_workspace_patch'} <= names
            tasks = []
        if "Find the workspace marker" in text:
            assert not any(name.startswith('oc_read_file_') for name in names)
            tasks = [
                ('oc_workspace_glob', dict(pattern='*.txt'), None),
                ('oc_workspace_grep', dict(pattern='synthetic-workspace-marker', include='*.txt'), None),
                ('oc_workspace_read', dict(path='workspace.txt'), None),
                ('oc_browse_status', {}, 'fixture-ok'),
            ]
        if "Review workspace after a missing read" in text:
            tasks = [
                ('oc_workspace_read', dict(path='missing.txt'), None),
                ('oc_sprite_studio_get_region', dict(x=0, y=0, width=15, height=1, frame=2, layer=1), None),
                ('oc_workspace_read', dict(path='workspace.txt'), None),
            ]
        if "Stop after a missing read fixture" in text:
            tasks = [('oc_workspace_read', dict(path='missing.txt'), None)]
        if "Create typed status provenance fixture" in text:
            tasks = [('oc_workspace_read', dict(path='missing.txt'), None),
                     ('oc_workspace_read', dict(path='workspace.txt'), None)]
        if "Recover from an abandoned workspace read" in text:
            tasks = [('oc_workspace_read', dict(path='workspace.txt',limit=1), None),
                     ('oc_workspace_read', dict(path='workspace.txt'), None)]
            send(method="session/update", params=dict(sessionId="fixture", update=dict(
                sessionUpdate="future_progress_notice")))
            send(id=19, method="session/request_permission", params=dict(
                sessionId="fixture",
                toolCall=dict(title="MCP Tool oc_workspace_read", rawInput=dict(
                    Arguments=dict(path="workspace.txt",offset="bad"),ServerName="picker",ToolName="oc_workspace_read")),
                options=[dict(kind="allow_once",optionId="yes"),dict(kind="reject_once",optionId="no")]))
            assert json.loads(sys.stdin.readline())["result"]["outcome"]["optionId"]=="no"
        if "Try the denied workspace shell" in text:
            tasks = [('oc_workspace_shell', dict(command='/usr/bin/touch denied-shell-marker.txt'), None)]
        if "Try the failing workspace shell" in text:
            tasks = [('oc_workspace_shell', dict(
                command="printf x >> failing-shell-count.txt; echo head-fixture; /usr/bin/awk 'BEGIN {for(i=0;i<300;i++) print \"🧪 padding padding padding padding padding padding padding padding padding padding padding padding padding padding\"}'; echo fixture-shell-failed; exit 7"), None)]
        if "Try the denied workspace edit" in text:
            tasks = [('oc_workspace_edit', dict(path='workspace.txt',oldString='synthetic-workspace-marker',
                                                newString='must-not-be-written'), None)]
        if "Create the workspace receipt" in text:
            tasks = [('oc_workspace_write', dict(path='receipt.txt', content='synthetic receipt\n'), None)]
        if "Patch the workspace receipts" in text:
            tasks = [('oc_workspace_patch', dict(patchText='''*** Begin Patch
*** Update File: receipt.txt
@@
-synthetic receipt
+patched receipt
*** Add File: patch-receipt.txt
+second receipt
*** End Patch
'''), None)]
        gateway_turn = next((mode for mode in ('absent','discovered','denied','withheld','saved','reused','removed')
                             if f'"current":"MCP gateway fixture {mode}"' in text), None)
        if gateway_turn:
            tasks = [('oc_mcp_tools', dict(query='gateway'), None)]
            if gateway_turn not in ('absent','removed'):
                tasks.append(('oc_mcp_tools', dict(server='gateway',tool='echo_nested'), None))
            if gateway_turn in ('denied','withheld','saved','reused'):
                tasks.append(('oc_mcp_call', dict(server='gateway',tool='echo_nested',
                                                  input=dict(payload=dict(message=gateway_turn))), None))
        if "Fix the workspace fixture and check it" in text:
            assert model == "claude-sonnet-5-5"
            assert 'local-only-switch-note' not in text
            tasks = [
                ('oc_project_context', {}, None),
                ('oc_workspace_glob', dict(pattern='*.txt'), None),
                ('oc_workspace_read', dict(path='workspace.txt'), None),
                ('oc_workspace_edit', dict(path='workspace.txt',oldString='synthetic-workspace-marker',
                                           newString='updated-workspace-marker'), None),
                ('oc_workspace_shell', dict(command='/usr/bin/grep -x updated-workspace-marker workspace.txt'),
                 None),
            ]
        if "invalid frame" in text:
            tasks = [("oc_sprite_studio_validate_sprite", {"frame":-1}, "")]
        if "ambiguous frame" in text:
            tasks = [("oc_sprite_studio_validate_sprite", {"frame":1,"frameIndex":0}, "")]
        if "targeted pixel fixture" in text:
            tasks = [("oc_sprite_studio_get_pixel", dict(x=3,y=4,frame=0,layer=0), "fixture-ok")]
        if "targeted palette fixture" in text:
            tasks = [("oc_sprite_studio_get_palette_usage", dict(top=2,frame=3,layer=0,jsonField="/colors/0/hex"), '"#4189ab"')]
        if "layer without frame fixture" in text:
            tasks = [("oc_sprite_studio_get_pixel", dict(x=3,y=4,layer=0), "")]
        if "selected MCP result fixture" in text:
            tasks = [("oc_sprite_studio_get_region", dict(x=0,y=0,width=16,height=1,jsonField="/items/0/color"), '"blue"'),
                     ("oc_sprite_studio_get_region", dict(x=0,y=0,width=16,height=1,jsonField="/items/@count"), "1")]
        if "invalid MCP selector fixture" in text:
            tasks = [("oc_sprite_studio_get_region", dict(x=0,y=0,width=16,height=1,jsonField="/@qa"), "")]
        if "tile fixture" in text:
            tasks = [("oc_sprite_studio_check_seamless_tile", {"tileWidth":8,"tileHeight":8,"frame":1},
                      '{"horizontal":0,"vertical":0}')]
        if "moving dot" in text:
            tasks = [('oc_draft_sprite',dict(pixels='0,0=#ff0000 | 1,1=#ff0000'),'Queued for review. Nothing created yet.')]
        if "paint lighthouse" in text:
            tasks = [('oc_draft_image',dict(prompt='A tiny lighthouse'),'Queued for review. Nothing created yet.')]
        if "duplicate draft" in text:
            tasks = [('oc_draft_image',dict(prompt='A tiny lighthouse'),'Queued for review. Nothing created yet.')]*2
        if "checkpoint question" in text:
            tasks = [('oc_project_log',{},'Project note: Verify cyan\n')]
        if "Read the project work log fixture" in text:
            tasks = [('oc_workspace_read',dict(path='PROJECT-WORK-LOG.md'),None)]
        if "Continue from the local checkpoint and earlier turn" in text:
            assert "continuity-fixture-only" not in text
            tasks = [('oc_project_context',{},None)]
        if "Explain calc.py" in text:
            assert "oc_read_file_b" not in names
            tasks = [('oc_read_file_a',{},json.dumps(dict(file="calc.py",content="speed=17\n")))]
        if "Update calc.py" in text:
            tasks = [('oc_read_file_a',{},json.dumps(dict(file="calc.py",content="speed=17\n"))),
                     ('oc_propose_edit',dict(path="calc.py",replacement="speed=25\n"),
                      "Queued for local diff review. No changes applied.")]
        if "Explain section.py" in text:
            tasks = [('oc_read_file_a',{},json.dumps(dict(file="section.py#L2-L3",content="one\ntwo")))]
        if "List source files in src/" in text:
            tasks = [('oc_list_sources',{},json.dumps(dict(directory='src/',paths=['src/visible.py'],truncated=False)))]
            if 'read the excerpt' in text:
                tasks.append(('oc_read_listed',dict(path='src/visible.py',first=2,last=2),
                              json.dumps(dict(file='src/visible.py#L2-L2',content='speed=23'))))
            if 'try an unlisted file' in text:
                tasks.append(('oc_read_listed',dict(path='src/unlisted.py'),''))
            if 'try before listing' in text:
                tasks=[('oc_read_listed',dict(path='src/visible.py'),'')]
            if 'update the speed' in text:
                tasks.extend([
                    ('oc_read_listed',dict(path='src/visible.py'),
                     json.dumps(dict(file='src/visible.py',content='# private-body\nspeed=23\n'))),
                    ('oc_propose_edit',dict(path='src/visible.py',replacement='# private-body\nspeed=26\n'),
                     'Queued for local diff review. No changes applied.')])
        if "excluded path" in text:
            assert not any(name.startswith('oc_read_file_') for name in names)
            tasks = []
        if "ambiguous input" in text:
            assert 'oc_draft_sprite' not in names
            tasks = []
        for index, (name, args, expected) in enumerate(tasks):
            assert name in names
            call = dict(title="MCP Tool "+name, rawInput=dict(Arguments=args, ServerName="picker", ToolName=name))
            send(id=20+index, method="session/request_permission", params=dict(
                sessionId="fixture", toolCall=call, options=[dict(kind="allow_once",optionId="yes")]))
            reply = sys.stdin.readline()
            if not reply:
                sys.exit()
            assert json.loads(reply)["result"]["outcome"]["optionId"] == "yes"
            if "Recover from an abandoned workspace read" in text and index==0:
                send(method="session/update", params=dict(sessionId="fixture", update=dict(
                    sessionUpdate="tool_call_update", toolCallId="abandoned", status="failed")))
                continue
            if "Recover from an abandoned workspace read" in text:
                assert mcp("tools/call",name=name,arguments=dict(path="workspace.txt",limit=1))["isError"]
            assert mcp("tools/call", name=name, arguments={"extra":1})["isError"]
            if name=="oc_read_listed":
                assert mcp("tools/call",name=name,arguments={**args,"path":"src/unlisted.py"})["isError"]
            blocks=mcp("tools/call", name=name, arguments=args)["content"]
            assert "gateway-result:withheld" not in json.dumps(blocks)
            value=blocks[0]["text"]
            if name=="oc_mcp_tools":
                evidence=json.loads(value)
                if "query" in args:
                    assert evidence["tools"] == ([] if gateway_turn in ('absent','removed') else
                                                  [dict(server="gateway",tool="echo_nested")])
                else:
                    assert evidence["inputSchema"]["properties"]["payload"]["type"]=="object"
            elif name=="oc_mcp_call":
                if gateway_turn in ('saved','reused'):
                    assert value == f"gateway-result:{gateway_turn}"
                elif gateway_turn=="withheld":
                    assert "result was not shared" in value and "gateway-result:" not in value
                else:
                    assert "could not provide the MCP result" in value
            elif name=="oc_project_context":
                context=json.loads(value)
                if "Fix the workspace fixture and check it" in text:
                    assert 'local-only-switch-note' in context['checkpoint']
                else:
                    assert "Project note: Verify cyan" in context["checkpoint"]
                    assert "continuity-fixture-only" not in value
                    assert "Continue from the local checkpoint" not in json.dumps(context)
            elif name=="oc_workspace_glob":
                assert "workspace.txt" in value and "synthetic-workspace-marker" not in value
            elif name=="oc_workspace_read" and args["path"]=="missing.txt":
                assert "could not provide a result" in value and "workspace_read" in value
                assert "missing.txt" not in value
            elif name=="oc_workspace_read" and args["path"]=="long-source.txt":
                assert "long-source-tail" in value and len(value)>2000
            elif name=="oc_sprite_studio_get_region" and args["width"]==15:
                assert value == "region-fixture ".ljust(1899, "a") + "\n[Result truncated; narrow or paginate the request.]"
            elif name in ("oc_workspace_grep", "oc_workspace_read"):
                assert "synthetic-workspace-marker" in value
            elif name=="oc_workspace_edit":
                assert 'workspace.txt' in value
            elif name=="oc_workspace_write":
                assert 'receipt.txt' in value
            elif name=="oc_workspace_patch":
                changes = {line.split(' ', 1)[0]: Path(line.split(' ', 1)[1]).name
                           for line in value.splitlines() if line.startswith(('M ', 'A '))}
                assert changes == {'M': 'receipt.txt', 'A': 'patch-receipt.txt'}
            elif name=="oc_workspace_shell":
                if "Try the failing workspace shell" in text:
                    assert value.startswith('Workspace shell outcome: exit code 7 (failure).')
                    assert 'head-fixture' in value and 'fixture-shell-failed' in value
                    assert 'head and tail retained' in value and len(value.encode('utf-16-le')) <= 32600
                    assert 'full output saved to' not in value
                else:
                    assert 'updated-workspace-marker' in value
            else:
                assert value == expected
            assert mcp("tools/call", name=name, arguments=args)["isError"]
        if "interrupt worker" in text:
            sys.exit(1)
        reply = "paired-read-answer" if tasks else "plain-answer"
        if "plain question after compact detour" in text:
            wire_text = prompt[0]["text"]
            assert "The hosted conversation" not in wire_text and "Compact Antigravity context" not in wire_text
            _, separator, excerpts = wire_text.partition("Distinguish a design review from inspecting code.\n")
            expected = [
                dict(role="user", text="Remember detour-request-613."),
                dict(role="assistant", text="detour-receipt-742"),
            ]
            reply = "compact-detour-verified" if separator and json.loads(excerpts) == expected else "compact-detour-missing"
        if "plain question fork fixture" in text:
            assert msg["params"]["sessionId"] == session_id == "forked-fixture"
            reply = "fork-fixture-resumed" if "follow-up" in text else "fork-fixture-opened"
        if gateway_turn:
            reply = f"gateway-verified:{gateway_turn}"
        if "context status fixture" in text:
            reply = "context-status-fixture-reply"
        if upload:
            reply = "verified-attachment-content"
        if "plain question long unicode" in text:
            reply = '🟢'*15996+'TAIL'+'EXCESS'
        if "Try the failing workspace shell" in text:
            reply = "shell-failure-reported: fixture-shell-failed (Exit code: 7)"
        if "Recover from an abandoned workspace read" in text:
            reply = "abandoned-read-recovered"
        if "Create typed status provenance fixture" in text:
            reply = "Verbatim quoted text: Verified selection: gemini-4-hydrogen-medium"
        if "Continue typed footer handoff fixture" in text:
            reply = "typed-status-handoff-verified"
        if any(f'"current":"plain question about {label}-' in text for label in ("early", "middle", "automatic")):
            reply = follow_up_answer
        if "Stop after a missing read fixture" not in text:
            send(method="session/update", params=dict(sessionId=session_id, update=dict(
                sessionUpdate="agent_message_chunk", content=dict(type="text",
                    text=reply))))
        result = dict(stopReason="end_turn")
    send(id=i, result=result)
