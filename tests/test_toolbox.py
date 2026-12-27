import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import project_gate as gate
from test_studio import studio
import toolbox


AGENT = """#!/usr/bin/python3
import json,subprocess,sys
def send(**msg):
    print(json.dumps(dict(jsonrpc='2.0',**msg)),flush=True)
for line in sys.stdin:
    m=json.loads(line)
    i=m['id']
    if i==1: result=dict(protocolVersion=1)
    if i==2:
        server,=m['params']['mcpServers']
        result=dict(sessionId='s',models=dict(availableModels=[dict(modelId='gemini-4-hydrogen-medium')]))
    if i==3:
        send(method='session/update',params=dict(sessionId='s',update=dict(sessionUpdate='config_option_update',
            configOptions=[dict(id='model',currentValue='gemini-4-hydrogen'),dict(id='thought_level',currentValue='medium')])))
        result={}
    if i==4:
        assert 'secret.png' not in line
        draft='propose_pixels' in line
        args={'pixels':'0,0=#ff0000 | 1,1=#0000ff'} if draft else {'scope':'selection'}
        name='propose_pixels' if draft else 'inspect_first'
        if 'endpoint fixture' in line: name='compare_ends'
        call=dict(title='MCP Tool '+name,rawInput=dict(Arguments=args,ServerName='picker',ToolName=name))
        send(id=9,method='session/request_permission',params=dict(sessionId='s',toolCall=call,
            options=[dict(kind='allow_once',optionId='once')]))
        reply=sys.stdin.readline()
        if not reply: break
        assert json.loads(reply)['result']['outcome']['optionId']=='once'
        req=json.dumps(dict(id=1,method='tools/call',params=dict(name=name,arguments=args)))+'\\n'
        rows=subprocess.check_output([server['command'],*server['args']],text=True,input=req*2).splitlines()
        data=json.loads(json.loads(rows[0])['result']['content'][0]['text'])
        if name=='compare_ends':
            assert data['first']==data['last']
            data=data['last']
        assert json.loads(rows[1])['result']['isError']
        send(method='session/update',params=dict(sessionId='s',update=dict(sessionUpdate='agent_message_chunk',
            content=dict(type='text',text=str(data['status'] if draft else data['transparentPixels'])))))
        result=dict(stopReason='end_turn')
    send(id=i,result=result)
"""


class Toolbox(unittest.TestCase):
    def test_endpoint_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for filename in ('a.png', 'z.png'):
                (root/filename).write_bytes(studio.BLANK)
            data = dict(directory=str(root), model='fixture', objective='Compare ends',
                        file='a.png, absent.png, z.png')
            for tool in ('compare_ends', 'inspect_last'):
                self.assertNotIn(tool, toolbox.catalog(1))
                calls, approvals = [], []
                def measure(folder, name, args):
                    calls.append(name)
                    return dict(width=2,height=2,opaquePixels=0,partialAlphaPixels=0,transparentPixels=4,
                                paletteSize=1,sha256=hashlib.sha256(studio.BLANK).hexdigest())
                def ask(action, resource):
                    approvals.append(action)
                    self.assertEqual('z.png' in resource, action == 'sprite')
                    self.assertEqual('a.png' in resource, action == 'sprite' and tool == 'compare_ends')
                    return True
                def worker(model, payload, invoke):
                    result = json.loads(invoke(tool))
                    if tool == 'compare_ends':
                        self.assertEqual(result['first'], result['last'])
                    return 'verified'
                gate.tool_request(data, worker, ask, measure)
                self.assertEqual(approvals, ['delegate', 'sprite', 'delegate'])
                self.assertEqual(calls, ['sprite_inspect'] * (2 if tool == 'compare_ends' else 1))
    def test_turn_and_each_denial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cli = root/'cli-check'
            cli.mkdir()
            (cli/'scratch').mkdir()
            for file in ['conversation.py', 'toolbox.py']:
                shutil.copy(Path(gate.__file__).parent/'cli-check'/file, cli)
            (cli/'agy').write_text(AGENT)
            (cli/'selector.json').write_text('[{"id":"gemini-4-hydrogen-medium"}]')
            (cli/'agy').chmod(0o700)
            (root/'secret.png').write_bytes(studio.BLANK)
            data = dict(model='gemini-4-hydrogen-medium', directory=str(root),
                        file='secret.png', objective='How many transparent pixels?')
            def measure(*args):
                measurements.append(True)
                return dict(width=2,height=2,opaquePixels=0,partialAlphaPixels=0,transparentPixels=4,
                            paletteSize=1,sha256=hashlib.sha256(studio.BLANK).hexdigest())
            for deny in range(4):
                seen = []
                measurements = []
                def ask(action, resource):
                    self.assertEqual('secret.png' in resource, action=='sprite')
                    seen.append(action)
                    return len(seen)-1 != deny
                with patch.object(gate,'__file__',str(root/'project_gate.py')):
                    def run():
                        return gate.tool_request(data,gate.official,ask,measure)
                    if deny in (1,2):
                        receipt = run()
                        self.assertIn('did not run' if deny==1 else 'ran locally',receipt)
                        self.assertIn('question and frame count were sent to Google',receipt)
                        self.assertIn('No measurements sent.',receipt)
                        self.assertNotIn('secret.png',receipt)
                    elif deny==0:
                        self.assertIn('No Google call',run())
                    else:
                        self.assertEqual(run(),'Sprite Studio · inspect_first\n4')
                self.assertEqual(seen,['delegate','sprite','delegate'][:deny+1])
                self.assertEqual(len(measurements),int(deny>=2))
                self.assertFalse(list(cli.glob('chat-*')))
            (root/'end.png').write_bytes(studio.BLANK)
            data.update(file='secret.png, end.png', objective='endpoint fixture')
            seen, measurements = [], []
            with patch.object(gate,'__file__',str(root/'project_gate.py')):
                self.assertEqual(run(),'Sprite Studio · compare_ends\n4')
            self.assertEqual(len(measurements),2)
            self.assertEqual(seen,['delegate','sprite','delegate'])
            data.update(file='secret.png',objective='Draft pixels; two dots')
            seen=[]
            deny=1
            with patch.object(gate,'__file__',str(root/'project_gate.py')):
                self.assertIn('declined',run())
            self.assertEqual(seen,['delegate','sprite'])
            self.assertFalse(list(root.glob('sprite-*')))

    def test_draft_binding(self):
        args=dict(pixels='0,0=#ff0000')
        name='propose_pixels'
        self.assertNotIn(name,toolbox.catalog(8))
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/toolbox.grant_name(name,args)).write_text('pending')
            def consume(params):
                return toolbox.consume(folder,[name],dict(name=name,arguments=params))
            self.assertTrue(consume(dict(pixels='1,1=#000000'))['isError'])
            self.assertTrue(consume(dict(args,path='other'))['isError'])
            self.assertFalse(list(folder.glob('*.consumed')))
            self.assertEqual(consume(args)['content'][0]['text'],'pending')
            self.assertTrue(consume(args)['isError'])
            self.assertFalse(list(folder.glob('*.consumed')))

    def test_mcp_grants_bind_exact_nested_input(self):
        name = 'oc_mcp_call'
        args = dict(server='fixture', tool='echo', input={'message': ['one', 'two']})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/toolbox.grant_name(name, args)).write_text('approved')
            def consume(params):
                return toolbox.consume(folder, [name], dict(name=name, arguments=params))
            for invalid in (dict(args, tool='other'), dict(args, input={'message': ['two', 'one']}),
                            dict(args, input={'message': float('nan')}), dict(args, input={'message': 'x'*32768})):
                self.assertTrue(consume(invalid)['isError'])
            self.assertEqual(consume(args)['content'][0]['text'], 'approved')
            self.assertTrue(consume(args)['isError'])

    def test_no_scope_expansion(self):
        wrong = dict(Arguments={'scope':'all','anchor':'bottom-center'},
                     ServerName='picker',ToolName='check_motion')
        with self.assertRaises(ValueError):
            toolbox.select(dict(title='MCP Tool check_motion',rawInput=wrong),toolbox.catalog(2))
        self.assertNotIn('check_motion', toolbox.catalog(1))
        self.assertIn('check_motion', toolbox.catalog(2))
        with tempfile.TemporaryDirectory() as tmp:
            grant = Path(tmp)/'inspect_first'
            grant.write_text('approved')
            for args in ({'scope':'selection','path':'other'}, {'scope':'all'}):
                self.assertTrue(toolbox.consume(Path(tmp),toolbox.catalog(1),
                                               dict(name=grant.name,arguments=args))['isError'])
            self.assertTrue(grant.exists())
