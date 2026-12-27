"""Run against an isolated built picker directory, never the daily service."""
import base64, json, socket, subprocess, tempfile, time, sys
import struct, threading, wave, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import switch as s

class DetourProvider(BaseHTTPRequestHandler):
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert self.path=='/v1/chat/completions' and request['model']=='detour'
        chunk=dict(id='detour-fixture-response',object='chat.completion.chunk',created=1,model='detour',
                   choices=[dict(index=0,delta=dict(content='detour-receipt-742'),finish_reason='stop')])
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        self.wfile.write(f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n'.encode())

def wait(check, description):
    for _ in range(60):
        result = check()
        if result: return result
        time.sleep(.2)
    raise RuntimeError(f'{description} timed out')

def text_pdf(padding=0):
    stream = b'BT /F1 12 Tf 10 50 Td (PDF receipt: avocet-411) Tj ET\n' + b'% padding\n' * padding
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 80] '
        b'/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Length %d >>\nstream\n%s\nendstream' % (len(stream), stream),
    ]
    pdf = bytearray(b'%PDF-1.4\n')
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b'%d 0 obj\n%s\nendobj\n' % (index, obj))
    xref = len(pdf)
    pdf.extend(b'xref\n0 6\n0000000000 65535 f \n')
    for offset in offsets:
        pdf.extend(b'%010d 00000 n \n' % offset)
    pdf.extend(b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % xref)
    return bytes(pdf)

with tempfile.TemporaryDirectory(dir=s.root,prefix='workflow-home-') as folder:
    s.home=home=Path(folder)
    s.env.update(HOME=folder,TMPDIR=folder,XDG_STATE_HOME=folder+'/state',XDG_DATA_HOME=folder+'/data',XDG_CONFIG_HOME=folder+'/config',XDG_CACHE_HOME=folder+'/cache')
    (home/'Library/Application Support/Antigravity Picker').mkdir(parents=True)
    native_root=home/'projects'
    native_root.mkdir()
    project=home/'legacy-project'
    project.mkdir()
    workspace=native_root/'project'
    workspace.mkdir()
    s.env['OPENCODE_AGY_NATIVE_PROJECT_ROOT']=str(native_root)
    log=home/'diagnostics.jsonl'
    s.env['PICKER_DIAG_LOG']=str(log)
    rows=[dict(family=family,effort='medium',id=family+'-medium',
               name=label+' (Medium) · via Antigravity')
          for family,label in [('gemini-4-neon','Gemini 4 Neon'),
                               ('gemini-4-hydrogen','Gemini 4 Hydrogen'),
                               ('gemini-4-carbon','Gemini 4 Carbon'),
                               ('gemini-helium','Gemini Helium'),
                               ('claude-sonnet-5-5','Claude Sonnet 5.5'),
                               ('claude-opus-5-5','Claude Opus 5.5')]]
    (home/'selector.json').write_text(json.dumps(rows))
    (home/'conversation.py').write_text("""import sys,json,pathlib
request=json.loads(sys.stdin.readline())
pathlib.Path('sent').write_text(json.dumps(request))
print(json.dumps({'chunk':'interpreted-fixture'}))
print(json.dumps({'done':request['model']}))
""")
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
    s.cmd('service','set','port',str(port))
    def api(method,route,body=None):
        args=['api',method,'/api/'+route]
        if body is not None:args+=['--data',json.dumps(body)]
        return json.loads(s.cmd(*args) or b"null")
    model=dict(providerID='antigravity-acp',id='gemini-4-hydrogen',variant='medium')
    def create(title,directory=project,choice=model,**fields):
        return api('post','session',dict(title=title,model=choice,location=dict(directory=str(directory)),**fields))['data']['id']
    (project/'opencode.json').write_text(json.dumps({'mcp':{'servers':{server:{'type':'local','command':['/usr/bin/python3',str(Path(__file__).resolve().with_name('fixture_mcp.py')),server]} for server in ('browse','sprite-studio')}}}))
    config=json.loads((project/'opencode.json').read_text())
    config['permissions']=[dict(action=action, resource='*', effect='ask') for action in ('edit','shell')]
    config['mcp']['servers']['imagegen']={'type':'local','command':['/usr/bin/python3',str(Path(__file__).resolve().with_name('fixture_mcp.py')),'imagegen']}
    detour=ThreadingHTTPServer(('127.0.0.1',0),DetourProvider)
    config['providers']={'detour-fixture':{
        'name':'Detour fixture','activation':'enabled',
        'package':'@opencode/ai/providers/openai-compatible',
        'settings':{'baseURL':f'http://127.0.0.1:{detour.server_port}/v1','apiKey':'fixture'},
        'models':{'detour':{'name':'Detour'}},
    }}
    (project/'opencode.json').write_text(json.dumps(config))
    gateway_config_permissions=config['permissions']+[
        dict(action='*',resource='Google Antigravity · *',effect='allow'),
        dict(action='gateway_echo_nested',resource='*',effect='ask'),
    ]
    (project/'opencode.json').write_text(json.dumps({**config,'permissions':gateway_config_permissions}))
    (workspace/'opencode.json').write_text(json.dumps(config))
    s.lab=Path(__file__).resolve().parents[1]/'bridge'
    proc=None
    threading.Thread(target=detour.serve_forever,daemon=True).start()
    try:
        proc=s.launch('127.0.0.1',port,home)
        assert ('antigravity-acp','claude-opus-5-5') not in s.inventory(project)
        (home/'enable-claude').touch()
        wait(lambda: ('antigravity-acp','claude-opus-5-5') in s.inventory(project),
             'Claude appears after explicit opt-in')
        sid=create('Workflow fixture')
        def prompt(text):
            shown=text if len(text)<=200 else text[:200]+f'… [{len(text)} characters]'
            print('prompt:',shown,flush=True)
            api('post',f'session/{sid}/prompt',dict(text=text))
        def messages():return api('get',f'session/{sid}/message')['data']
        def latest(needle):
            try:
                return wait(lambda: needle in json.dumps(messages()),needle)
            except RuntimeError:
                print(json.dumps(messages())[-6000:],flush=True);raise
        def reply(permission,decision):
            route=f'session/{sid}/permission'
            try:
                req=wait(lambda: next((r for r in api('get',route)['data'] if permission in json.dumps(r)),None),permission)
            except RuntimeError:
                print(json.dumps(messages()[-2:])[-4000:],flush=True);raise
            print(permission,decision,flush=True)
            api('post',f'{route}/{req["id"]}/reply',dict(decision=decision));return req
        prompt('Local tools browse.status');latest('Local inventory:');latest('+ browse.status')
        prompt('Local tool browse.status');reply('antigravity.tool','reject');latest('Local tool declined')
        assert not (home/'calls').exists()
        prompt('Local tool browse.status');reply('antigravity.tool','once');latest('fixture-ok')
        prompt('Local tool browse.unknown');latest('Tool unavailable')
        prompt('Local tools page 2 browse');latest('Page 2/2')
        prompt('Local tools +');latest('+ sprite-studio.get_region x y width height [frame] [layer]')
        prompt('Local tool browse.tabs close');latest('Usage: Local tool browse.tabs')
        prompt('Local tool sprite-studio.get_region 1 2 17 3');latest('Invalid width')
        prompt('Local tool sprite-studio.get_region 1 2 4 3')
        req=reply('antigravity.tool','once');latest('region-ok')
        args=dict(x=1,y=2,width=4,height=3)
        assert json.dumps(args,separators=(',',':')) in str(req)
        calls=[json.loads(line) for line in (home/'calls').read_text().splitlines()]
        assert calls == [['status',{}],['get_region',args]]
        prompt('Ask tool browse.status');latest('then use Ask tool')
        question='Ask tool browse.status: Is it connected?'
        prompt(question);reply('antigravity.tool','reject')
        wait(lambda:json.dumps(messages()).count('Local tool declined')>=2,'read rejected')
        assert len((home/'calls').read_text().splitlines())==2
        prompt(question);reply('antigravity.tool','once')
        preview=reply('antigravity.delegate','reject');latest('Sharing declined')
        assert 'fixture-ok' in str(preview) and not (home/'sent').exists()
        prompt('Ask tool sprite-studio.get_region 1 2 16 3: Describe')
        reply('antigravity.tool','once');latest('cannot be shared safely')
        assert not (home/'sent').exists()
        prompt(question);reply('antigravity.tool','once')
        preview=reply('antigravity.delegate','once');latest('interpreted-fixture')
        sent=json.loads((home/'sent').read_text())
        assert sent['history']==[] and sent['model']=='gemini-4-hydrogen-medium'
        def strings(value):
            if isinstance(value,str): yield value
            elif isinstance(value,(list,dict)):
                for child in value.values() if isinstance(value,dict) else value:
                    yield from strings(child)
        assert any(v.endswith(sent['text']) for v in strings(preview)), preview
        assert 'region-ok' not in sent['text']
        assert 'fixture-ok' in sent['text'] and 'Is it connected?' in sent['text']
        (home/'sent').unlink()
        prompt('Ask tool sprite-studio.get_region 1 2 16 3 /toString: Explain')
        reply('antigravity.tool','once');latest('JSON field unavailable')
        assert not (home/'sent').exists()
        prompt('Ask tool sprite-studio.get_region 1 2 16 3 /items/0/color: Explain')
        local=reply('antigravity.tool','once')
        assert '/items/0/color' in str(local)
        preview=reply('antigravity.delegate','once')
        wait(lambda: (home/'sent').exists(),'filtered request')
        sent=json.loads((home/'sent').read_text())
        assert 'blue' in sent['text'] and 'excluded' not in sent['text']
        assert any(v.endswith(sent['text']) for v in strings(preview))
        wait(lambda:json.dumps(messages()).count('interpreted-fixture')>=2,'filtered answer')
        (home/'sent').unlink()
        prompt('Local tool sprite-studio.check_seamless_tile 0 32');latest('Invalid tile_width')
        prompt('Local tool sprite-studio.check_seamless_tile 16 32')
        reply('antigravity.tool','once');latest('seam-fixture')
        assert json.loads((home/'calls').read_text().splitlines()[-1]) == [
            'check_seamless_tile',dict(tile_width=16,tile_height=32,fix_seams=False,dry_run=True)]
        prompt('Ask tool sprite-studio.validate_sprite 0 /holes/@count: How many?')
        reply('antigravity.tool','once')
        preview=reply('antigravity.delegate','once')
        wait(lambda: (home/'sent').exists(),'count request')
        text=json.loads((home/'sent').read_text())['text']
        assert 'private-coordinate' not in text and any(v.endswith(text) for v in strings(preview))
        assert json.loads(text[text.index('{'):])['result']=='17'
        assert json.loads((home/'calls').read_text().splitlines()[-1]) == [
            'validate_sprite',dict(frame=0,all_layers=True,check_holes=True,check_orphans=True)]
        wait(lambda:json.dumps(messages()).count('interpreted-fixture')>=3,'count answer')
        (home/'sent').unlink()
        prompt('Ask tool sprite-studio.validate_sprite 0 /@qa: Check')
        reply('antigravity.tool','once');latest('Unrecognized QA report')
        assert not (home/'sent').exists()
        for width, count in [(8,0),(4,1)]:
            prompt(f'Local tool sprite-studio.check_seamless_tile {width} 8 /@qa')
            reply('antigravity.tool','once')
            wait(lambda: any(f'{{"horizontal":{count},"vertical":0}}' in v for v in strings(messages())), 'seam counts')
        prompt('Ask tool sprite-studio.validate_sprite 1 /@qa: Check')
        reply('antigravity.tool','once')
        preview=reply('antigravity.delegate','once')
        wait(lambda: (home/'sent').exists(),'QA request')
        text=json.loads((home/'sent').read_text())['text']
        assert 'center' not in text and '(2, 2)' not in text and any(v.endswith(text) for v in strings(preview))
        assert json.loads(json.loads(text[text.index('{'):])['result'])==dict(holes=1,orphans=0)
        wait(lambda:json.dumps(messages()).count('interpreted-fixture')>=4,'QA answer')
        source=Path(__file__).resolve().parents[1]/'bridge/cli-check'
        for script in ('conversation.py','toolbox.py','diagnostics.py'):
            (home/script).write_bytes((source/script).read_bytes())
        conversation=home/'conversation.py'
        source_text=conversation.read_text()
        request_line='request=json.loads(sys.stdin.readline(4*1024*1024 if usage_enabled else 196608))'
        capture="\n    if request.get('text') == 'Continue typed footer handoff fixture': pathlib.Path(__file__).with_name('handoff-capture.json').write_text(json.dumps(request, ensure_ascii=False))"
        assert request_line in source_text
        conversation.write_text(source_text.replace(request_line, request_line+capture, 1))
        (home/'pdf-text').symlink_to(s.root/'bridge/cli-check/pdf-text')
        (home/'scratch').mkdir()
        (home/'agy').write_bytes(Path(__file__).with_name('fixture_agent.py').read_bytes())
        (home/'global-instructions.md').write_text('# Synthetic global instructions\n')
        (home/'agy').chmod(0o700)
        sid=create('Context status',agent='build')
        prompt('context status fixture')
        latest('context-status-fixture-reply')
        def context_status():
            return json.loads(s.cmd('api','session.contextStatus','--param',f'sessionID={sid}'))['data']
        observed=context_status()
        if observed.get('status')!='last-reported':
            info=api('get',f'session/{sid}')['data']
            raise AssertionError(json.dumps({'status':observed,'model':info.get('model'),
                                             'agent':info.get('agent'),'projectID':info.get('projectID'),
                                             'workspaceID':info.get('location',{}).get('workspaceID')}))
        def wait_for_fresh_status(previous):
            return wait(lambda: (value if (value:=context_status()).get('status')=='last-reported'
                                 and value['observedAt']>previous else None), 'fresh ACP context status')
        assert (observed['used'],observed['size'],observed['percent'],observed['source'])==(8,10,80,'acp')
        assert isinstance(observed['observedAt'],int) and observed['ageMs']>=0
        def acp_counts():
            events=[json.loads(row)['event'] for row in (home/'acp-events.jsonl').read_text().splitlines()]
            return (events.count('launch'),events.count('prompt'))

        before_quota=acp_counts()
        api('post',f'session/{sid}/command',dict(name='agy-usage',text=''))
        latest('Quota Fixture Group')
        quota_transcript=json.dumps(messages())
        assert '65% remaining' in quota_transcript and '2030-01-01T00:00:00.000Z' in quota_transcript
        assert 'remaining quota not reported' in quota_transcript
        assert 'fixture account identifier' not in quota_transcript
        (home/'quota-unavailable').touch()
        prompt('/agy-usage')
        latest('Antigravity quota is unavailable')
        (home/'quota-unavailable').unlink()
        assert 'fixture account identifier' not in json.dumps(messages())
        assert acp_counts()==before_quota and context_status()['observedAt']==observed['observedAt']
        quota_events=home/'acp-events.jsonl'
        events=lambda: [json.loads(row)['event'] for row in quota_events.read_text().splitlines()]
        assert events().count('quota')==2

        # Use the real inbox/runner, with only the upstream ACP peer replaced.
        previous_sid=sid
        sid=create('Antigravity inbox fixture')
        inbox_baseline=acp_counts()
        api('post',f'session/{sid}/synthetic',
            dict(text='inbox notice only',delivery='steer'))
        wait(lambda:any(m.get('text')=='inbox notice only' for m in messages()),'synthetic delivery')
        assert acp_counts()==inbox_baseline
        for kind,text in (
            ('synthetic','inbox notice before prompts'),
            ('prompt','plain question inbox first'),
            ('prompt','plain question inbox second'),
            ('synthetic','inbox notice after prompts'),
        ):
            api('post',f'session/{sid}/{kind}',dict(text=text,delivery='steer',resume=False))
        assert len(api('get',f'session/{sid}/inbox')['data'])==4
        assert acp_counts()==inbox_baseline
        api('post',f'session/{sid}/synthetic',
            dict(text='inbox notice wakes drain',delivery='steer'))
        expected=[
            'inbox notice only','inbox notice before prompts','plain question inbox first',
            'plain question inbox second','inbox notice after prompts','inbox notice wakes drain',
        ]
        wait(lambda:sum('plain-answer' in json.dumps(m) for m in messages())==2,'two ACP inbox replies')
        wait(lambda:not api('get',f'session/{sid}/inbox')['data'],'empty ACP inbox')
        # The message-list endpoint returns newest first.
        actual=[m['text'] for m in reversed(messages()) if m.get('text') in expected]
        assert actual==expected, actual
        assert acp_counts()==tuple(count+2 for count in inbox_baseline)
        sid=previous_sid

        workflow_sid=sid
        sid=create('Antigravity native fork parent')
        parent_sid=sid
        prompt('plain question seed for fork')
        wait(lambda: any(m.get('type')=='idle' for m in messages()),'settled fork parent')
        latest('plain-answer')
        sid=api('post',f'session/{parent_sid}/fork',{})['data']['id']
        stale_sid=api('post',f'session/{parent_sid}/fork',{})['data']['id']
        fork_count=events().count('fork')
        prompt('plain question fork fixture open')
        latest('fork-fixture-opened')
        assert events().count('fork')==fork_count+1
        resume_count=events().count('resume')
        prompt('plain question fork fixture follow-up')
        latest('fork-fixture-resumed')
        assert events().count('fork')==fork_count+1 and events().count('resume')==resume_count+1
        sid=parent_sid
        old_ids={m['id'] for m in messages()}
        prompt('plain question advance the fork parent')
        wait(lambda: any(m.get('type')=='idle' and m['id'] not in old_ids for m in messages()),
             'settled advanced fork parent')
        before_stale=events()
        sid=stale_sid
        prompt('plain question from a stale fork')
        latest('opening the exact Antigravity fork')
        assert events().count('fork')==before_stale.count('fork')
        assert events().count('prompt')==before_stale.count('prompt')
        sid=workflow_sid

        before_reads=(acp_counts(),messages(),
                      sorted((path.parent.name,path.read_bytes()) for path in home.glob('.session-*/binding.json')))
        repeated=[context_status() for _ in range(10)]
        assert all((item['used'],item['size'],item['percent'],item['observedAt'])==
                   (observed['used'],observed['size'],observed['percent'],observed['observedAt'])
                   for item in repeated)
        after_reads=(acp_counts(),messages(),
                     sorted((path.parent.name,path.read_bytes()) for path in home.glob('.session-*/binding.json')))
        assert after_reads==before_reads, 'context status reads changed ACP, transcript, or binding state'
        before_local=(acp_counts(),sorted((path.parent.name,path.read_bytes())
                                          for path in home.glob('.session-*/binding.json')))
        prompt('Local tools inventory')
        latest('Local inventory:')
        after_local=(acp_counts(),sorted((path.parent.name,path.read_bytes())
                                         for path in home.glob('.session-*/binding.json')))
        assert after_local==before_local, 'local-only turn changed ACP counts or resume binding'
        assert context_status()['status']=='last-reported' and context_status()['used']==8
        resumes=events().count('resume')
        prompt('plain question after checking quota')
        latest('plain-answer')
        assert events().count('resume')==resumes+1
        away=dict(providerID='antigravity-acp',id='gemini-4-neon',variant='medium')
        api('post',f'session/{sid}/model',dict(model=away))
        assert context_status()=={'status':'unavailable'}, 'model switch did not invalidate context status'
        api('post',f'session/{sid}/model',dict(model=model))
        assert context_status()=={'status':'unavailable'}, 'switching back revived old context status'
        previous_observation=observed['observedAt']
        prompt('context status fixture')
        latest('context-status-fixture-reply')
        after_model_switch=wait_for_fresh_status(previous_observation)
        api('post',f'session/{sid}/move',dict(directory=str(workspace)))
        assert context_status()=={'status':'unavailable'}, 'location move did not invalidate context status'
        api('post',f'session/{sid}/move',dict(directory=str(project)))
        assert context_status()=={'status':'unavailable'}, 'moving back revived old context status'
        previous_observation=after_model_switch['observedAt']
        prompt('context status fixture')
        latest('context-status-fixture-reply')
        after_location_switch=wait_for_fresh_status(previous_observation)
        before_compact=acp_counts()
        prompt('Please compress the chat.')
        local_compaction=wait(lambda: next((phrase for phrase in
                                 ('No local Antigravity handoff was shortened','Compacted the local Antigravity handoff')
                                 if phrase in json.dumps(messages())),None), 'local handoff compaction')
        assert 'The hosted conversation' in json.dumps(messages())
        assert acp_counts()==before_compact, 'local compaction launched an ACP worker'
        if local_compaction.startswith('Compacted'):
            assert context_status()=={'status':'unavailable'}, 'actual local compaction retained context status'
        else:
            assert context_status()['status']=='last-reported', 'no-op local compaction cleared context status'
        resumes=events().count('resume')
        old_ids={m['id'] for m in messages()}
        prompt('plain question after local compaction')
        wait(lambda: any(m['id'] not in old_ids and m.get('finish')=='stop' and
                         'plain-answer' in json.dumps(m) for m in messages()),
             'completed reply after local compaction')
        assert events().count('resume')==resumes+1, 'local compaction replaced the hosted resume anchor'
        api('post',f'session/{sid}/model',dict(model=dict(providerID='detour-fixture',id='detour')))
        prompt('Remember detour-request-613.')
        wait(lambda: any(m.get('finish')=='stop' and 'detour-receipt-742' in json.dumps(m)
                         for m in messages()), 'completed native provider detour')
        api('post',f'session/{sid}/model',dict(model=model))
        previous_ids={m['id'] for m in messages()}
        prompt('Compact Antigravity context')
        wait(lambda: any(m['id'] not in previous_ids and m.get('finish')=='stop' and
                         'The hosted conversation' in json.dumps(m) for m in messages()),
             'completed local compaction after detour')
        resumes=events().count('resume')
        prompt('plain question after compact detour')
        result=wait(lambda: next((part['text'] for m in messages() for part in m.get('content',[])
                                 if part.get('type')=='text' and part['text'].startswith('compact-detour-')),None),
                    'cross-provider catch-up after local compaction')
        assert result=='compact-detour-verified', result
        assert events().count('resume')==resumes+1
        sid=create('Context status missing',agent='build')
        prompt('context status missing fixture')
        latest('plain-answer')
        assert context_status()=={'status':'unavailable'}, 'status leaked across sessions or retained missing usage'
        sid=create('Context status failed prompt',agent='build')
        prompt('context status fixture')
        latest('context-status-fixture-reply')
        assert context_status()['status']=='last-reported'
        prompt('Test sanitized prompt error')
        latest('Antigravity stopped while running the request because')
        assert context_status()=={'status':'unavailable'}, 'failed prompt retained an earlier context observation'
        sid=create('Ordinary chat bridge')
        before=(home/'calls').read_bytes()
        prompt('Check the browser and frame one')
        reply('antigravity.tool','reject');latest('Tool request declined')
        assert (home/'calls').read_bytes()==before
        pixel_sid=sid
        for kind,mime,data in (
            ('text','text/plain',base64.b64encode('synthetic upload §'.encode()).decode()),
            ('image','image/gif','R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'),
        ):
            sid=create(f'{kind} upload permission fixture')
            route=f'session/{sid}/prompt'
            name='fixture.txt' if kind=='text' else 'fixture.gif'
            body=dict(text='image upload fixture' if kind=='image' else '',
                      files=[dict(uri=f'data:{mime};base64,{data}',name=name)])
            api('post',route,body)
            assert name in str(reply('antigravity.delegate','reject'))
            latest('Attachment sharing declined. No Google call.')
            assert not any(entry.get('type')=='assistant' and 'verified-attachment-content' in json.dumps(entry)
                           for entry in messages())
            sid=create(f'{kind} upload acceptance fixture')
            route=f'session/{sid}/prompt'
            api('post',route,body)
            assert name in str(reply('antigravity.delegate','once'))
            latest('verified-attachment-content')
        sid=create('Mixed upload acceptance fixture')
        batch=[dict(uri='data:text/plain;base64,'+base64.b64encode(b'first duplicate').decode(),
                    name='fixture.txt'),
               dict(uri='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
                    name='fixture.gif'),
               dict(uri='data:text/plain;base64,'+base64.b64encode(b'second duplicate').decode(),
                    name='fixture.txt')]
        api('post',f'session/{sid}/prompt',dict(text='mixed upload fixture',files=batch))
        preview=reply('antigravity.delegate','once')
        assert any('fixture.gif' in value and value.count('fixture.txt') == 2 for value in strings(preview))
        assert 'first duplicate' not in str(preview) and 'second duplicate' not in str(preview)
        latest('verified-attachment-content')
        sid=create('Too many uploads fixture')
        api('post',f'session/{sid}/prompt',dict(text='Check all five',files=batch+batch[:2]))
        latest('Attach up to four files')
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Mixed upload sharing declined fixture')
        api('post',f'session/{sid}/prompt',dict(text='mixed upload fixture',files=batch))
        reply('antigravity.delegate','reject')
        latest('Attachment sharing declined. No Google call.')
        sid=create('PDF upload fixture')
        pdf=base64.b64encode(text_pdf()).decode()
        api('post',f'session/{sid}/prompt',dict(text='Inspect this PDF',
             files=[dict(uri=f'data:application/pdf;base64,{pdf}',name='fixture.pdf')]))
        preview=reply('antigravity.delegate','once')
        assert 'extracted text only' in str(preview) and 'avocet-411' not in str(preview)
        latest('verified-attachment-content')
        original_file = dict(uri=f'data:application/pdf;base64,{pdf}',name='fixture.pdf')
        sid=create('Original PDF sharing declined fixture')
        api('post',f'session/{sid}/prompt',dict(
            text='Share original PDF: Inspect this original PDF',files=[original_file]))
        preview=reply('antigravity.delegate','reject')
        assert 'full original PDF, including metadata' in str(preview) and 'avocet-411' not in str(preview)
        latest('Attachment sharing declined. No Google call.')
        sid=create('Original PDF sharing approved fixture')
        api('post',f'session/{sid}/prompt',dict(
            text='Share original PDF: Inspect this original PDF',files=[original_file]))
        preview=reply('antigravity.delegate','once')
        assert 'full original PDF, including metadata' in str(preview)
        latest('verified-attachment-content')
        sid=create('Large PDF upload fixture')
        large_pdf=home/'large'/'fixture.pdf'
        large_pdf.parent.mkdir()
        large_pdf.write_bytes(text_pdf(padding=110000))
        assert 1024*1024 < large_pdf.stat().st_size < 2*1024*1024
        large_file=dict(uri=large_pdf.as_uri(),name=large_pdf.name)
        api('post',f'session/{sid}/prompt',dict(
            text='Share original PDF: Inspect this original PDF',files=[large_file]))
        latest('original PDFs count in full')
        assert not api('get',f'session/{sid}/permission')['data']
        api('post',f'session/{sid}/prompt',dict(text='Inspect this PDF',files=[large_file]))
        preview=reply('antigravity.delegate','once')
        assert 'extracted text only' in str(preview) and 'avocet-411' not in str(preview)
        latest('verified-attachment-content')
        sid=create('Over-budget PDF batch fixture')
        api('post',f'session/{sid}/prompt',dict(text='Inspect this PDF',files=[large_file,large_file]))
        latest('Source attachments can total up to 2 MiB')
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Scanned PDF upload fixture')
        original=home/'original.pdf'
        original.write_bytes(text_pdf())
        scanned=home/'scanned.pdf'
        subprocess.run(['/usr/bin/xcrun','swift',str(Path(__file__).with_name('rasterize_pdf.swift')),
                        str(original),str(scanned)],check=True,timeout=60)
        pdf=base64.b64encode(scanned.read_bytes()).decode()
        api('post',f'session/{sid}/prompt',dict(text='Inspect this PDF',
             files=[dict(uri=f'data:application/pdf;base64,{pdf}',name='fixture.pdf')]))
        preview=reply('antigravity.delegate','once')
        assert 'extracted text only' in str(preview) and 'avocet-411' not in str(preview)
        latest('verified-attachment-content')
        sid=create('Invalid PDF upload fixture')
        pdf=base64.b64encode(b'%PDF-1.7\n%%EOF\n').decode()
        api('post',f'session/{sid}/prompt',dict(text='Inspect this PDF',
             files=[dict(uri=f'data:application/pdf;base64,{pdf}',name='fixture.pdf')]))
        reply('antigravity.delegate','once')
        latest('extracting PDF text locally')
        assert not api('get',f'session/{sid}/permission')['data']
        wav, m4a = home/'fixture.wav', home/'fixture.m4a'
        with wave.open(str(wav),'wb') as recording:
            recording.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            recording.writeframes(b'\x00\x00' * (30 * 16000))
        subprocess.run(['/usr/bin/afconvert','-f','m4af','-d','aac@16000',str(wav),str(m4a)],
                       check=True,timeout=15)
        mp3=home/'fixture.mp3'
        # Empty ID3v2.4 tag followed by a synthetic MPEG-2 Layer III frame.
        mp3.write_bytes(b'ID3\x04\0\0\0\0\0\0\xff\xf3\x38\xc4'+bytes(104))
        audio = [dict(uri=path.as_uri(),name=path.name) for path in (wav,m4a,mp3)]
        sid=create('Audio upload fixture')
        api('post',f'session/{sid}/prompt',dict(text='Inspect this audio',files=audio))
        preview=reply('antigravity.delegate','once')
        assert all(label in str(preview) for label in
                   ('fixture.wav','audio/wav','fixture.m4a','audio/mp4','fixture.mp3','audio/mpeg'))
        assert str(home) not in str(preview)
        latest('verified-attachment-content')
        sid=create('Audio sharing budget fixture')
        api('post',f'session/{sid}/prompt',dict(text='Inspect this audio',files=audio[:1]*2))
        latest('The sharing budget is 1 MiB')
        assert not api('get',f'session/{sid}/permission')['data']
        claude=dict(providerID='antigravity-acp',id='claude-opus-5-5',variant='medium')
        sid=create('Unsupported audio model fixture',choice=claude)
        api('post',f'session/{sid}/prompt',dict(text='Inspect this audio',files=audio))
        latest('Select an Antigravity Gemini model to upload WAV, M4A, or MP3 audio')
        assert not api('get',f'session/{sid}/permission')['data']
        mp4=base64.b64encode(b'\0\0\0\x18ftypisom\0\0\x02\0isommp42').decode()
        video=dict(uri=f'data:video/mp4;base64,{mp4}',name='fixture.mp4')
        sid=create('Unsupported video model fixture')
        api('post',f'session/{sid}/prompt',dict(text='Inspect this MP4 fixture',files=[video]))
        latest('Select Antigravity Gemini Helium Medium to upload MP4 video')
        assert not api('get',f'session/{sid}/permission')['data']
        helium=dict(providerID='antigravity-acp',id='gemini-helium',variant='medium')
        sid=create('Helium video upload fixture',choice=helium)
        before=acp_counts()
        api('post',f'session/{sid}/prompt',dict(text='Inspect this MP4 fixture',files=[video]))
        preview=reply('antigravity.delegate','reject')
        assert 'full original video, including any audio and metadata' in str(preview)
        latest('No Google call')
        assert acp_counts()==before
        api('post',f'session/{sid}/prompt',dict(text='Inspect this MP4 fixture',files=[video]))
        reply('antigravity.delegate','once')
        latest('verified-attachment-content')
        assert acp_counts()==(before[0]+1,before[1]+1)
        width,height=654,400
        def png_chunk(kind,data):
            return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
        # Alpha keeps OpenCode's image normalizer from converting it to JPEG.
        pixels=(b'\0'+b'\xf0\0\0\xe0'*width)*height
        png=home/'large.png'
        png.write_bytes(b'\x89PNG\r\n\x1a\n'
                        +png_chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,6,0,0,0))
                        +png_chunk(b'IDAT',zlib.compress(pixels,level=0))+png_chunk(b'IEND',b''))
        sid=create('Large image upload fixture')
        api('post',f'session/{sid}/prompt',dict(text='Inspect the large PNG',
            files=[dict(uri=png.as_uri(),name=png.name)]))
        reply('antigravity.delegate','once')
        latest('verified-attachment-content')
        sid=create('Claude image limit fixture',choice=claude)
        api('post',f'session/{sid}/prompt',dict(text='Inspect the large PNG',
            files=[dict(uri=png.as_uri(),name=png.name)]))
        latest('media up to 512 KiB')
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Targeted pixel permission fixture')
        prompt('targeted pixel fixture')
        pixel=dict(x=3,y=4,frame=0,layer=0)
        req=reply('antigravity.tool','once')
        assert json.dumps(pixel,separators=(',',':')) in str(req)
        preview=reply('antigravity.delegate','once')
        assert 'fixture-ok' in str(preview)
        latest('1 approved read(s)')
        calls=(home/'calls').read_bytes()
        assert [json.loads(line) for line in calls.splitlines()].count(['get_pixel',pixel])==1
        prompt('layer without frame fixture')
        latest('Tool request declined')
        assert not api('get',f'session/{sid}/permission')['data']
        assert (home/'calls').read_bytes()==calls
        sid=create('Targeted palette permission fixture')
        prompt('targeted palette fixture')
        palette=dict(top=2,frame=3,layer=0)
        req=reply('antigravity.tool','once')
        assert json.dumps(palette,separators=(',',':')) in str(req)
        preview=reply('antigravity.delegate','once')
        assert any(value.endswith('\n'+json.dumps('"#4189ab"')) for value in strings(preview))
        latest('1 approved read(s)')
        after=(home/'calls').read_bytes()
        assert [json.loads(line) for line in after[len(calls):].splitlines()]==[['get_palette_usage',palette]]
        calls=after
        sid=create('Selected MCP result')
        prompt('selected MCP result fixture')
        region=dict(x=0,y=0,width=16,height=1)
        for selector, expected in [('/items/0/color','"blue"'),('/items/@count','1')]:
            assert selector in str(reply('antigravity.tool','once'))
            preview=reply('antigravity.delegate','once')
            assert any(value.endswith('\n'+json.dumps(expected)) for value in strings(preview))
            assert 'excluded' not in str(preview)
        latest('2 approved read(s)')
        calls_after=(home/'calls').read_bytes()
        assert [json.loads(line) for line in calls_after[len(calls):].splitlines()]==[['get_region',region]]*2
        sid=create('Invalid MCP selector')
        prompt('invalid MCP selector fixture')
        latest('stopped while processing a tool request')
        assert (home/'calls').read_bytes()==calls_after
        sid=pixel_sid
        prompt('Check the browser and frame one')
        reply('antigravity.tool','once');reply('antigravity.delegate','reject')
        wait(lambda:json.dumps(messages()).count('Tool request declined')>=2,'sharing refusal')
        before=(home/'calls').read_bytes()
        prompt('invalid frame')
        wait(lambda:json.dumps(messages()).count('Tool request declined')>=3,'invalid arguments')
        prompt('ambiguous frame')
        wait(lambda:json.dumps(messages()).count('Tool request declined')>=4,'ambiguous arguments')
        assert (home/'calls').read_bytes()==before
        prompt('Check the browser and frame one')
        for name, value in [('browse.status','fixture-ok'),('validate_sprite','orphans')]:
            assert name in str(reply('antigravity.tool','once'))
            preview=reply('antigravity.delegate','once')
            assert value in str(preview) and 'center' not in str(preview)
        latest('2 approved read(s)')
        prompt('plain question');latest('plain-answer')
        previous_sid=sid
        sid=create('Picker follow-up after model switch')
        for marker in ('early-handoff-fixture','middle-handoff-fixture','automatic-follow-up-fixture'):
            seen={entry['id'] for entry in messages()}
            prompt(f'plain question about {marker}')
            wait(lambda:any(entry['id'] not in seen and entry.get('finish')=='stop'
                            and 'plain-answer' in json.dumps(entry) for entry in messages()),marker)
        prompt('oversized-fixture-private '.ljust(32769,'x'))
        latest('Message exceeds 32768 characters')
        opus=dict(providerID='antigravity-acp',id='claude-opus-5-5',variant='default')
        api('post',f'session/{sid}/model',dict(model=opus))
        prompt('Can you look at this and suggest improvements?')
        latest('follow-up-reviewed')
        latest('Verified selection: claude-opus-5-5-medium')
        latest('Antigravity context: 48,500 / 200,000 tokens (24.3%)')
        assert 'Local OpenCode thread' not in json.dumps(messages())
        assert not api('get',f'session/{sid}/permission')['data']
        prompt('Test sanitized prompt error')
        latest('Antigravity agent returned an error')
        assert 'private-provider-error-fixture' not in json.dumps(messages())
        sid=previous_sid
        prompt('tile fixture')
        reply('antigravity.tool','once');reply('antigravity.delegate','once')
        latest('1 approved read(s)')
        assert json.loads((home/'calls').read_text().splitlines()[-1]) == [
            'check_seamless_tile',dict(tile_width=8,tile_height=8,frame=1,fix_seams=False,dry_run=True)]
        prompt('Create a moving dot')
        assert 'preview.apng' in str(reply('antigravity.sprite','reject'))
        latest('Sprite creation declined')
        prompt('paint lighthouse')
        assert 'A tiny lighthouse' in str(reply('antigravity.image','reject'))
        latest('Image generation declined')
        prompt('duplicate draft')
        wait(lambda:json.dumps(messages()).count('Tool request declined')>=5,'second proposal blocked')
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Interrupted creative draft')
        route=f'session/{sid}/permission'
        prompt('Create a moving dot and interrupt worker')
        latest('Antigravity stopped while running the request.')
        assert not api('get',route)['data'] and not list(project.glob('sprite-*'))
        prompt('Create a moving dot')
        pending=wait(lambda:api('get',route)['data'],'draft approval')
        assert len(pending)==1 and 'antigravity.sprite' in str(pending)
        stale=pending[0]['id']
        api('post',f'session/{sid}/interrupt',dict(resume=False))
        wait(lambda:not api('get',route)['data'],'cancelled approval removed')
        wait(lambda:any('"status": "interrupted"' in f.read_text() for f in (home/'.transfers').glob('*/*/HANDOFF.md')), 'interrupted checkpoint')
        prompt('paint lighthouse')
        fresh=wait(lambda:api('get',route)['data'],'fresh approval')
        assert len(fresh)==1 and fresh[0]['id']!=stale and 'antigravity.image' in str(fresh)
        import subprocess
        try:
            api('post',f'{route}/{stale}/reply',dict(decision='once'))
        except subprocess.CalledProcessError:
            pass
        else:
            raise AssertionError('Interrupted approval was accepted')
        assert api('get',route)['data'][0]['id']==fresh[0]['id']
        reply('antigravity.image','reject')
        latest('Image generation declined')
        prompt('plain question')
        latest('plain-answer')
        assert not api('get',route)['data']
        assert not list(project.glob('sprite-*')) and not list(project.glob('*.png'))
        sid=create('Shared checkpoint')
        prompt('Project note: Verify cyan')
        latest('Project note saved locally')
        sid=create('Checkpoint read')
        prompt('checkpoint question')
        latest('1 approved read(s)')
        assert not api('get',f'session/{sid}/permission')['data']
        (workspace/'PROJECT-WORK-LOG.md').write_text('synthetic-workspace-marker\n')
        sid=create('Native project log',directory=workspace)
        prompt('Read the project work log fixture')
        latest('1 approved read(s)')
        assert not api('get',f'session/{sid}/permission')['data']
        import runpy
        blank=runpy.run_path(str(source/'studio.py'))['BLANK']
        (project/'assets').mkdir()
        original=project/'assets/idle.png'
        original.write_bytes(blank)
        sid=create('Reviewed sprite copy')
        prompt('Add a moving dot to assets/idle.png')
        assert 'assets/idle.png' in str(reply('antigravity.sprite','reject'))
        latest('Sprite creation declined')
        assert original.read_bytes()==blank and not list(project.glob('sprite-*'))
        if '--studio' in sys.argv[2:]:
            import hashlib
            prompt('Add a moving dot to assets/idle.png')
            reply('antigravity.sprite','once')
            latest('preview.apng')
            outputs=list(project.glob('sprite-*/*'))
            assert len(outputs)==3 and original.read_bytes()==blank
            for output in outputs:
                latest(hashlib.sha256(output.read_bytes()).hexdigest())
        for path in ('../outside.png','a.png or b.png'):
            sid=create('Invalid source')
            prompt('ambiguous input '+path)
            latest('plain-answer')
        (project/'calc.py').write_text('speed=17\n')
        (project/'other.py').write_text('unrelated-marker')
        for decision in ('reject','once'):
            sid=create('Read selected source')
            prompt('Explain calc.py')
            assert 'calc.py' in str(reply('antigravity.tool','once'))
            preview=str(reply('antigravity.delegate',decision))
            assert 'speed=17' in preview and 'unrelated-marker' not in preview
            latest('Tool request declined' if decision=='reject' else '1 approved read(s)')
        assert (project/'calc.py').read_text()=='speed=17\n'
        for decision in ('reject','once'):
            sid=create('Read and edit')
            prompt('Update calc.py to use speed 25')
            reply('antigravity.tool','once')
            reply('antigravity.delegate','once')
            assert (project/'calc.py').read_text()=='speed=17\n'
            preview=str(reply('antigravity.merge',decision))
            assert 'speed=17' in preview and 'speed=25' in preview
            latest('Applied calc.py' if decision=='once' else 'Rejected; no changes applied.')
            assert (project/'calc.py').read_text()==('speed=25\n' if decision=='once' else 'speed=17\n')
        (project/'section.py').write_text('private-marker\none\ntwo\n'+'private-marker\n'*500)
        sid=create('Read selected lines')
        prompt('Explain section.py#L2-L3')
        assert 'section.py#L2-L3' in str(reply('antigravity.tool','once'))
        preview=str(reply('antigravity.delegate','once'))
        assert 'one' in preview and 'two' in preview and 'private-marker' not in preview
        latest('1 approved read(s)')
        sid=create('Natural line selection')
        prompt('Explain section.py lines 2 through 3')
        assert 'section.py#L2-L3' in str(reply('antigravity.tool','once'))
        assert 'private-marker' not in str(reply('antigravity.delegate','once'))
        latest('1 approved read(s)')
        (project/'src').mkdir()
        (project/'src/visible.py').write_text('# private-body\nspeed=23\n')
        (project/'src/.hidden.py').touch()
        for decision in ('reject','once'):
            sid=create('List source names')
            prompt('List source files in src/')
            assert 'src/' in str(reply('antigravity.tool','once'))
            preview=str(reply('antigravity.delegate',decision))
            assert 'src/visible.py' in preview and 'private-body' not in preview and '.hidden.py' not in preview
            latest('Tool request declined' if decision=='reject' else '1 approved read(s)')
        for goal,decision in [('read the excerpt','once'),('read the excerpt','reject'),
                              ('try an unlisted file','once'),('try before listing','once')]:
            sid=create('Chained source discovery')
            prompt(f'List source files in src/ and {goal}')
            if goal!='try before listing':
                reply('antigravity.tool','once')
                reply('antigravity.delegate','once')
            if goal=='read the excerpt':
                assert 'src/visible.py#L2-L2' in str(reply('antigravity.tool','once'))
                preview=str(reply('antigravity.delegate',decision))
                assert 'speed=23' in preview and 'private-body' not in preview
            latest('2 approved read(s)' if goal=='read the excerpt' and decision=='once' else 'Tool request declined')
        sid=create('Find, read and edit')
        prompt('List source files in src/ and update the speed to 26')
        for _ in range(2):
            reply('antigravity.tool','once')
            reply('antigravity.delegate','once')
        assert 'speed=26' in str(reply('antigravity.merge','once'))
        latest('Applied src/visible.py')
        assert (project/'src/visible.py').read_text()=='# private-body\nspeed=26\n'
        sid=create('Continue after approved edit')
        prompt('What changed?')
        wait(lambda: any('applied · tests not run · List source files in src/ and update the speed to 26' in text
                         for text in strings(messages())), 'applied edit in fresh thread journal')
        sid=create('Direct continuity')
        prompt('Project note: Verify cyan continuity-fixture-only')
        latest('Project note saved locally')
        prompt('Project note: Verify cyan')
        wait(lambda:json.dumps(messages()).count('Project note saved locally')==2,'local checkpoint saved twice')
        prompt('Continue from the local checkpoint and earlier turn')
        latest('1 approved read(s)')
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Local-only turn preserves ACP resume')
        prompt('plain question')
        latest('plain-answer')
        latest('new session')
        prior_resume_count=sum(json.loads(row)['event']=='session_resumed' for row in log.read_text().splitlines())
        prior_created_count=sum(json.loads(row)['event']=='session_created' for row in log.read_text().splitlines())
        prompt('Local tools inventory')
        latest('Local inventory:')
        local=next(m for m in messages() if m.get('type')=='assistant')
        assert local.get('metadata',{}).get('antigravityPicker',{}).get('delivery')=='local'
        prompt('plain question')
        latest('plain-answer')
        latest('resumed session')
        events=list(map(json.loads,log.read_text().splitlines()))
        assert sum(row['event']=='session_resumed' for row in events)>prior_resume_count
        saved=sid
        sid=create('ACP checkpoint framing and resumed tool catalog',directory=workspace)
        prompt('Task: plain question about the "amber" receipt')
        latest('new session')
        prompt('Please continue the plain question checkpoint fixture.')
        latest('resumed session')
        sid=saved
        prompt('Project note: Verify conservative-reset-fixture')
        latest('Project note saved locally')
        ambiguous=next(m for m in messages() if m.get('type')=='assistant')
        assert ambiguous.get('metadata',{}).get('antigravityPicker',{}).get('delivery')!='local'
        prompt('plain question')
        latest('plain-answer')
        wait(lambda:sum(json.loads(row)['event']=='session_created' for row in log.read_text().splitlines())>prior_created_count,
             'ambiguous local route keeps fresh-session boundary')
        prior_created_count=sum(json.loads(row)['event']=='session_created' for row in log.read_text().splitlines())
        prompt('plain question interrupt worker')
        latest('Antigravity stopped while running the request.')
        prompt('plain question')
        latest('plain-answer')
        wait(lambda:sum(json.loads(row)['event']=='session_created' for row in log.read_text().splitlines())>prior_created_count,
             'interrupted remote request starts a fresh session')
        sid=create('Ambiguous selection')
        prompt('excluded path section.py and calc.py lines 2-3')
        latest('plain-answer')
        sid=create('Excluded file')
        prompt('excluded path ../other.py .hidden.py /tmp/other.py section.py#L0 section.py#L2-')
        latest('plain-answer')
        (workspace/'workspace.txt').write_text('synthetic-workspace-marker\n')
        sid=create('Extended workspace tool use',directory=workspace)
        prompt('extended workspace fixture')
        latest('26 approved read(s)')
        prompt('plain question '.ljust(32768,'🟢'))
        latest('resumed session')
        latest('plain-answer')
        events=list(map(json.loads,log.read_text().splitlines()))
        assert [row for row in events if row['event']=='turn_start'][-1]['text_chars']==32768
        parent=sid
        prompt('plain question parent-only-marker')
        latest('plain-answer')
        (workspace/'long-source.txt').write_text(('synthetic source row\n'*240)+'long-source-tail\n')
        sid=create('Opus workspace child',directory=workspace,
                   choice=dict(model,id='claude-opus-5-5'),parentID=parent)
        prompt('Child workspace fixture '+('extended brief '*70)+'child-brief-end')
        assert 'receipt.txt' in str(reply('edit','once'))
        latest('2 approved tool result(s)')
        assert (workspace/'receipt.txt').read_text()=='§'*6000+'child-workspace-receipt\n'
        assert not api('get',f'session/{parent}/permission')['data']
        (workspace/'receipt.txt').unlink()
        sid=create('Native compaction with Antigravity selected',directory=workspace)
        prompt('plain question about keeping the original transcript')
        latest('plain-answer')
        api('post',f'session/{sid}/compact',{})
        result=wait(lambda:next((m for m in messages() if m.get('type')=='compaction'
                                  and m.get('status') in ('completed','failed')),None),'native compaction result')
        assert result['status']=='failed' and result['error']['type']=='provider.no-route'
        assert 'Select a model that supports OpenCode compaction' in result['error']['message']
        latest('plain question about keeping the original transcript')
        sid=create('Unicode reply boundary',directory=workspace)
        prompt('plain question long unicode')
        latest('Verified selection:')
        output=json.dumps(messages(),ensure_ascii=False)
        assert '🟢'*15996+'TAIL' in output and 'EXCESS' not in output
        assert output.count('[Antigravity reply truncated by the bridge.]')==1
        sid=create('Separate task and detour',directory=workspace)
        for question in ('Overall goal: Ship receipt editor\nTask: plain question about rendering',
                         'Actually, use amber for the plain question',
                         'Quick question: plain question about pixels?', 'Alright continue with plain question'):
            prompt(question)
            latest('plain-answer')
        latest('resumed session')
        sid=create('Native workspace reads',directory=workspace)
        prompt('Find the workspace marker')
        latest('4 approved read(s)')
        latest('new session')
        prompt('plain question')
        latest('resumed session')
        assert any(json.loads(row)['event']=='session_resumed' for row in log.read_text().splitlines())
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Recover after an unavailable read',directory=workspace)
        prompt('Review workspace after a missing read')
        latest('OpenCode tools without results: workspace_read:')
        latest('2 approved read(s)')
        sid=create('Typed status provenance persistence and handoff',directory=workspace)
        prompt('Create typed status provenance fixture')
        latest('Verbatim quoted text: Verified selection: gemini-4-hydrogen-medium')
        latest('OpenCode tools without results: workspace_read:')
        turn=next(m for m in messages() if m.get('type')=='assistant'
                  and 'Verbatim quoted text: Verified selection:' in json.dumps(m))
        parts=turn.get('content',[])
        tagged=[p for p in parts if p.get('provenance')=='generated_status']
        assert len(tagged)==1 and 'Antigravity context:' in tagged[0]['text']
        assert tagged[0].get('automaticMemoryExcluded') is False
        assert any(p.get('type')=='text' and p.get('provenance')!='generated_status'
                   and 'OpenCode tools without results:' in p.get('text','') for p in parts)
        assert any(p.get('type')=='text' and p.get('provenance')!='generated_status'
                   and p.get('text')=='Verbatim quoted text: Verified selection: gemini-4-hydrogen-medium'
                   for p in parts)
        assert all(p.get('text') for p in parts if p.get('type')=='text')
        evidence_index=next(i for i,p in enumerate(parts)
            if p.get('type')=='text' and p.get('provenance')!='generated_status'
            and 'OpenCode tools without results:' in p.get('text',''))
        assert parts.index(tagged[0]) < evidence_index
        api('post',f'session/{sid}/model',dict(model=dict(
            providerID='antigravity-acp',id='claude-sonnet-5-5',variant='medium')))
        prompt('Continue typed footer handoff fixture')
        latest('typed-status-handoff-verified')
        handed_off=json.loads((home/'handoff-capture.json').read_text())
        fallback=handed_off['binding']['fallback']
        handoff_text=json.dumps(fallback,ensure_ascii=False)
        assert 'Verbatim quoted text: Verified selection: gemini-4-hydrogen-medium' in handoff_text
        assert 'OpenCode tools without results:' in handoff_text
        assert 'Antigravity context:' not in handoff_text
        assert '· 1 approved read(s)' not in handoff_text
        region = dict(x=0, y=0, width=15, height=1, frame=2, layer=1)
        calls = [json.loads(line) for line in (home/'calls').read_text().splitlines()]
        assert calls.count(['get_region', region]) == 1
        prompt('Local tool sprite-studio.get_region 1 2 4 3 2 1')
        region = dict(x=1, y=2, width=4, height=3, frame=2, layer=1)
        latest('region-ok')
        calls = [json.loads(line) for line in (home/'calls').read_text().splitlines()]
        assert calls.count(['get_region', region]) == 1
        assert not api('get',f'session/{sid}/permission')['data']
        recovery_sid=sid
        sid=create('Browser snapshot in a native workspace',directory=workspace)
        calls=(home/'calls').read_bytes()
        prompt('Inspect the browser fixture without a tab ID')
        latest('plain-answer')
        assert (home/'calls').read_bytes()==calls
        prompt('Inspect browser tab 123456: mismatched snapshot fixture')
        latest('Antigravity stopped while running the request.')
        assert (home/'calls').read_bytes()==calls
        failed_turn=next(m for m in messages() if m.get('type')=='assistant'
                         and 'Antigravity stopped while running the request.' in json.dumps(m))
        assert all(p.get('provenance')!='generated_status' for p in failed_turn.get('content',[]))
        prompt('Inspect browser tab 123456: describe the outline')
        args=dict(tab=123456,frames=False,maxItems=20,mode='aria')
        request=reply('antigravity.tool','once')
        assert json.dumps(args,separators=(',',':')) in str(request)
        preview=reply('antigravity.delegate','once')
        assert 'Synthetic browser outline' in str(preview)
        latest('paired-read-answer')
        assert [json.loads(line) for line in (home/'calls').read_bytes()[len(calls):].splitlines()]==[['snapshot',args]]
        sid=recovery_sid
        prompt('Stop after a missing read fixture')
        latest('Antigravity returned no answer after these tool failures: workspace_read:')
        prompt('Recover from an abandoned workspace read')
        latest('abandoned-read-recovered')
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Native workspace edit denial',directory=workspace)
        prompt('Try the denied workspace edit')
        reply('edit','reject')
        latest('Tool request declined')
        assert not api('get',f'session/{sid}/permission')['data']
        assert (workspace/'workspace.txt').read_text()=='synthetic-workspace-marker\n'
        sid=create('Native workspace edit and check',directory=workspace)
        prompt('Project note: local-only-switch-note')
        latest('Project note saved locally')
        claude=dict(providerID='antigravity-acp',id='claude-sonnet-5-5',variant='medium')
        api('post',f'session/{sid}/model',dict(model=claude))
        prompt('Fix the workspace fixture and check it')
        assert (workspace/'workspace.txt').read_text()=='synthetic-workspace-marker\n'
        assert 'workspace.txt' in str(reply('edit','once'))
        assert 'grep -x updated-workspace-marker workspace.txt' in str(reply('shell','once'))
        latest('5 approved tool result(s)')
        assert (workspace/'workspace.txt').read_text()=='updated-workspace-marker\n'
        receipt_turn=next(m for m in messages() if m.get('type')=='assistant'
                          and '5 approved tool result(s)' in json.dumps(m))
        receipt_parts=receipt_turn.get('content',[])
        status_index=next(i for i,p in enumerate(receipt_parts)
                         if p.get('provenance')=='generated_status')
        assert receipt_parts[status_index]['text'].startswith('\n\n')
        assert all(p.get('text') for p in receipt_parts if p.get('type')=='text')
        after_status=[p for p in receipt_parts[status_index+1:] if p.get('type')=='text']
        assert all(p['text'].startswith('\n') for p in after_status)
        assert not api('get',f'session/{sid}/permission')['data']
        prompt('Create the workspace receipt')
        receipt = workspace/'receipt.txt'
        assert not receipt.exists()
        assert 'receipt.txt' in str(reply('edit','once'))
        latest('1 approved tool result(s)')
        assert receipt.read_text() == 'synthetic receipt\n'
        assert not api('get',f'session/{sid}/permission')['data']
        patch_receipt = workspace/'patch-receipt.txt'
        prompt('Patch the workspace receipts')
        assert 'patch-receipt.txt' in str(reply('edit','reject'))
        latest('workspace_patch: OpenCode permission denied or declined')
        assert receipt.read_text() == 'synthetic receipt\n' and not patch_receipt.exists()
        prompt('Patch the workspace receipts')
        assert 'patch-receipt.txt' in str(reply('edit','once'))
        latest('1 approved tool result(s)')
        assert receipt.read_text() == 'patched receipt\n'
        assert patch_receipt.read_text() == 'second receipt\n'
        assert not api('get',f'session/{sid}/permission')['data']
        sid=create('Native workspace shell denial',directory=workspace)
        prompt('Try the denied workspace shell')
        reply('shell','reject')
        latest('workspace_shell: OpenCode permission denied or declined')
        assert not api('get',f'session/{sid}/permission')['data']
        assert not (workspace/'denied-shell-marker.txt').exists()
        assert (workspace/'workspace.txt').read_text()=='updated-workspace-marker\n'
        sid=create('Native workspace shell failure',directory=workspace)
        prompt('Try the failing workspace shell')
        assert 'failing-shell-count.txt' in str(reply('shell','once'))
        latest('shell-failure-reported: fixture-shell-failed (Exit code: 7)')
        latest('1 approved tool result(s)')
        assert (workspace/'failing-shell-count.txt').read_text()=='x'
        assert not api('get',f'session/{sid}/permission')['data']
        api('post',f'session/{sid}/model',dict(model=model))
        prompt('Read the project work log fixture')
        latest('1 approved read(s)')
        sid=create('Outside native project root',directory=home)
        prompt('Check workspace tools are absent')
        latest('plain-answer')
        sid=create('At native project root',directory=native_root)
        prompt('Check workspace tools are absent')
        latest('plain-answer')
        new_project=native_root/'new project'
        new_project.mkdir()
        sid=create('New project under the native root',directory=new_project)
        prompt('Check workspace tools are present')
        latest('plain-answer')
        sid=create('Dynamic MCP discovery and sharing outside a native workspace')
        prompt('MCP gateway fixture absent')
        latest('gateway-verified:absent')
        location=urlencode({'location[directory]':str(project)})
        gateway_config={
            'type':'local','command':['/usr/bin/python3',str(Path(__file__).with_name('fixture_mcp.py').resolve()),'gateway'],
        }
        gateway_route='experimental/mcp/gateway'
        api('put',f'{gateway_route}?{location}',dict(config=gateway_config))
        prompt('MCP gateway fixture discovered')
        latest('gateway-verified:discovered')
        def gateway_calls():
            return [args for name,args in map(json.loads,(home/'calls').read_text().splitlines())
                    if name=='echo_nested']
        def gateway_activity(status):
            return next((part['state'] for message in messages() for part in message.get('content',[])
                         if part.get('type')=='tool' and part.get('name')=='antigravity.gateway_echo_nested'
                         and part['state']['status']==status),None)
        prompt('MCP gateway fixture denied')
        assert wait(lambda:gateway_activity('running'),'MCP activity during approval')['input']=={}
        reply('gateway_echo_nested','reject')
        latest('gateway-verified:denied')
        assert gateway_activity('error')['input']=={}
        assert not gateway_calls()
        for mode,decision in [('withheld','reject'),('saved','always'),('reused',None)]:
            resumes=sum(json.loads(row)['event']=='session_resumed' for row in log.read_text().splitlines())
            prompt(f'MCP gateway fixture {mode}')
            assert mode in str(reply('gateway_echo_nested','once'))
            if decision:
                assert f'gateway-result:{mode}' in str(reply('antigravity.mcp.share',decision))
            latest(f'gateway-verified:{mode}')
            assert not api('get',f'session/{sid}/permission')['data']
            if mode in ('saved','reused'):
                assert sum(json.loads(row)['event']=='session_resumed' for row in log.read_text().splitlines()) == resumes + (mode=='reused')
        assert gateway_calls()==[dict(payload=dict(message=mode)) for mode in ('withheld','saved','reused')]
        receipt=wait(lambda:gateway_activity('completed'),'MCP activity receipt')
        assert receipt['input']=={} and receipt['content']==[dict(type='text',text='Bridge tool request finished.')]
        assert 'gateway-result:withheld' not in json.dumps(messages())
        api('delete',f'{gateway_route}?{location}')
        prompt('MCP gateway fixture removed')
        latest('gateway-verified:removed')
        sid=create('New project under the native root after MCP fixture',directory=new_project)
        (home/'enable-claude').unlink()
        wait(lambda: ('antigravity-acp','claude-opus-5-5') not in s.inventory(project),
             'Claude disappears after revoking opt-in')
        replacement=home/'selector.new'
        replacement.write_text(json.dumps([dict(family='gemini-5-new',effort='low',
            id='gemini-5-new-low',name='Gemini 5 New (Low) · via Antigravity')]))
        replacement.replace(home/'selector.json')
        wait(lambda: {key for key in s.inventory(project) if key[0]=='antigravity-acp'}
             == {('antigravity-acp','gemini-5-new')}, 'added and removed picker choices without restart')
        prompt('Check workspace tools are present')
        latest('Antigravity stopped while checking the catalog')
        records=[json.loads(line) for line in log.read_text().splitlines()]
        assert any(r['event']=='turn_end' and r.get('stop')=='end_turn' for r in records)
        assert any(r['event']=='turn_failure' and r.get('phase')=='catalog' for r in records)
        assert all(sentinel not in log.read_text() for sentinel in
                   (str(home), 'Check workspace tools are present', 'plain-answer'))
    finally:
        detour.shutdown()
        detour.server_close()
        if proc is not None and proc.poll() is None:proc.terminate();proc.wait(15)
