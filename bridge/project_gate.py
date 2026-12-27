"""Local approval coordinator; the agent receives only the reviewed payload."""
import sys, json, os, secrets, re, signal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import project_handoff as h

def emit(**frame):
    print(json.dumps(frame),flush=True)

def ask(action,resource):
    nonce=secrets.token_hex(16)
    emit(action=action,resource=resource,nonce=nonce)
    return sys.stdin.readline(128)==nonce+' once\n'

def fixture(model,payload):
    h.check(model=='gemini-4-hydrogen-medium')
    h.check(payload=={'file':'speed.txt','content':'speed=2\n','objective':'Set speed to 3'})
    return 'speed=3\n'

def safe(text):
    return all(c.isprintable() or c in '\n\t' for c in text)

SOURCE_TYPES=('py','js','mjs','cjs','jsx','ts','tsx','json','css','html','go','rs','swift','gd')
SOURCE_SUFFIXES=tuple('.'+kind for kind in (*SOURCE_TYPES,'md'))

def check_source(path, text):
    if path.endswith('.py'):
        compile(text,path,'exec',dont_inherit=True)
    elif path.endswith('.json'):
        json.loads(text,object_pairs_hook=unique_object,parse_constant=lambda _:h.check(False))

def run(root,vault,name,thread,model,objective,worker,approve,*,scoped=False,recent=(),workspace=False,plain=False):
    names=[name] if isinstance(name,str) else name
    multiple=len(names)>1
    code=workspace and any(not n.endswith('.md') for n in names)
    tested=code and isinstance(objective,str) and objective.lower().startswith('run tests;')
    if tested:
        h.check(all(re.fullmatch(r'[A-Za-z_]\w*\.py',n) for n in names))
        h.check(any(n.startswith('test_') for n in names))
    def branch():
        if scoped and not workspace:h.check(h.git(root,'branch','--show-current').strip()==b'agy-sprites')
    branch()
    scope=h.snapshot(root,names,plain=plain)
    if objective is None:
        rows=h.handoff(vault,scope)
        return '\n'.join(f"{r['source']} · {r['status']} · tests {r['checks']['project_tests']} · {r['next']}" for r in rows) or 'No project activity.'
    h.check(0<len(objective)<=500 and safe(objective))
    contents={path:h.read(root,path) for path in names}
    h.check(all(h.digest(raw)==scope['files'][path]['sha256'] and len(raw)<=2500 and safe(raw.decode())
                for path,raw in contents.items()))
    if multiple:
        h.check(sum(map(len,contents.values()))<=3000)
        payload=dict(files={path:raw.decode() for path,raw in contents.items()},objective=objective)
    else:
        name=names[0]
        payload=dict(file=name,content=contents[name].decode(),objective=objective)
    if scoped:
        h.check(isinstance(recent,(list,tuple)) and len(recent)<=4)
        for message in recent:
            h.check(isinstance(message,dict) and set(message)=={'role','text'})
            h.check(message['role'] in ('user','assistant') and isinstance(message['text'],str))
            h.check(0<len(message['text'])<=360 and safe(message['text']))
        payload['recent']=list(recent)
        if workspace:
            note = shared_note(vault, root)
            if note: payload['projectNote'] = note
        payload['log']=[dict(source=r['source'],status=r['status'],stale=r['stale'],
                              tests=r['checks']['project_tests'],next=r['next'],
                              **({'objective':r['objective']} if workspace else {}))
                         for r in h.handoff(vault,scope,include_objective=workspace)[-3:]]
    request=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    h.check(len(request.encode())<=10000)
    label='Google Antigravity' if scoped else 'Offline simulation'
    detail='Exact payload: current assignment, scoped files, log, and recent chat excerpts' if scoped else 'Only this assignment'
    if tested:
        detail='Also run selected unchanged test_*.py against staged Python in a deny-default local sandbox.\n'+detail
    location=f'{root} (OpenCode folder)' if plain else f'{root.name} @ {scope["base"]}'
    if not approve('delegate',f'{label} · {model} · {location}\n{detail}:\n{request}'):
        return 'Declined before launch.'
    branch()
    source=('antigravity-acp/' if scoped else 'offline/')+model
    verify=None
    if tested:
        from project_tests import run_tests
        verify=lambda work:run_tests(work,names)
    with h.stage(vault,scope,thread,objective,source=source,allow_answer=scoped,verify=verify) as work:
        result=worker(model,payload)
        if scoped:
            kind,sep,result=result.partition('\n')
            h.check(sep and result.strip() and safe(result))
            if kind=='ANSWER':return f'{result.strip()}\n\n{model} · {", ".join(names)} · read only'
            h.check(kind=='EDIT')
        if multiple:
            edits=json.loads(result,object_pairs_hook=unique_object)
            h.check(isinstance(edits,dict) and edits and edits.keys()<=contents.keys())
        else:
            edits={name:result if code or not scoped else result.rstrip()+'\n'}
        limit=2500 if scoped else 3500
        for path,edit in edits.items():
            h.check(isinstance(edit,str) and len(edit.encode())<=limit and safe(edit))
            h.check(workspace or not scoped or edit.startswith('# '))
            if code:
                h.check(not tested or not path.startswith('test_') or edit.encode()==contents[path])
                check_source(path,edit)
        h.check(any(contents[path]!=edit.encode() for path,edit in edits.items()))
        for path,edit in edits.items():
            (work/path).write_text(edit)
    checks='selected Python tests passed' if tested else 'tests not run'
    return review_changes(work.parent,root,approve,checks,branch)

def review_changes(folder,root,approve,checks,before_apply):
    review=h.preview_merge(folder,root)
    diff=review['diff']
    h.check(diff and len(diff)<=6000 and safe(diff))
    if not approve('merge',f'{root.name} · {folder.name} · working files only · {checks}\n{diff}'):
        with h.review_lock(folder,root) as record:
            record['status']='rejected';h.save(folder,record)
        return 'Rejected; no changes applied.'
    before_apply()
    try:
        h.apply_review(folder,root,review)
    except h.Conflict:
        return 'Conflict; current edits preserved.'
    except ValueError:
        with h.review_lock(folder,root) as record:
            record['status']='conflict';h.save(folder,record)
        return 'Conflict; current edits preserved.'
    return f'Applied {", ".join(review["outputs"])}; {checks}.'

def unique_object(pairs):
    value=dict(pairs)
    h.check(len(value)==len(pairs))
    return value

def official(model,payload,tool=None):
    import io,runpy,contextlib,signal
    old=sys.stdin,sys.argv,signal.getsignal(signal.SIGTERM),sys.stdout,signal.getsignal(signal.SIGALRM)
    def invoke(name):
        # Permission frames and nonce replies belong to OpenCode, not ACP.
        request_stream = sys.stdin
        try:
            sys.stdin = old[0]
            with contextlib.redirect_stdout(old[3]):
                return tool(name)
        finally:
            sys.stdin = request_stream
    buf=io.StringIO()
    try:
        script=Path(__file__).parent/'cli-check/conversation.py'
        mode='--scoped-sprite' if 'sprite' in payload else '--scoped-documents' if 'files' in payload else '--scoped-document'
        sys.argv=[str(script),'--toolbox' if tool else mode]
        sys.stdin=io.StringIO(json.dumps(dict(model=model,text=json.dumps(payload,ensure_ascii=False,sort_keys=True))))
        with contextlib.redirect_stdout(buf):runpy.run_path(str(script),run_name='__main__',init_globals={'tool_callback':invoke if tool else None})
    finally:
        sys.stdin,sys.argv=old[:2];signal.signal(signal.SIGTERM,old[2])
        signal.signal(signal.SIGALRM,old[4])
    frames=list(map(json.loads,buf.getvalue().splitlines()))
    h.check(frames[-1]=={'done':model})
    return ''.join(row['chunk'] for row in frames[:-1])

def workspace_scope(home,data):
    directory=Path(data['directory'])
    h.check(directory.is_absolute() and directory.resolve()==directory and directory.is_dir())
    plain=not any(os.path.lexists(parent/'.git') for parent in (directory,*directory.parents))
    root=directory if plain else Path(h.git(directory,'rev-parse','--show-toplevel').decode().strip())
    h.check(root.is_absolute() and root.resolve()==root and directory.is_relative_to(root))
    vault=home/'Library/Application Support/Antigravity Picker/project-journal'
    h.check(not vault.is_relative_to(root) and vault.parent.is_dir() and vault.resolve()==vault)
    vault.mkdir(mode=0o700,exist_ok=True)
    h.check(vault.stat().st_uid==os.getuid() and not vault.stat().st_mode&0o077)
    return root,vault,plain

def note_file(vault, root):
    key = h.digest(os.fsencode(root) + b'\0' + h.directory_base(root).encode())
    return vault / (key + '.note')


def shared_note(vault, root):
    path = note_file(vault, root)
    if not os.path.lexists(path):
        return ''
    return h.read_bytes(vault, path.name, 2048).decode()


def read_selection(home,data):
    selection=data['file']
    if selection.endswith('/'):
        return list_sources(home,data,selection)
    name,sep,lines=selection.partition('#')
    if sep:
        match=re.fullmatch(r'L([1-9][0-9]{0,5})(?:-L([1-9][0-9]{0,5}))?',lines)
        h.check(match)
        first,last=int(match[1]),int(match[2] or match[1])
        h.check(0<=last-first<100)
    h.check(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_./-]{0,160}\.(?:md|'+'|'.join(SOURCE_TYPES)+')',name))
    h.check(all(part and not part.startswith('.') for part in name.split('/')))
    root,_,plain=workspace_scope(home,data)
    limit=512*1024 if sep else h.LIMIT
    captured={}
    h.snapshot(root,[name],plain=plain,limit=limit,capture=captured)
    text=captured[name].decode()
    if sep:
        rows=text.replace('\r\n','\n').split('\n')
        if rows[-1]=='': rows.pop()
        h.check(last<=len(rows))
        text='\n'.join(rows[first-1:last])
    h.check(safe(text))
    result=json.dumps(dict(file=selection,content=text),ensure_ascii=False)
    h.check(len(result.encode())<=2000)
    return result

def list_sources(home,data,selection):
    folder=selection[:-1]
    h.check(len(folder)<=160 and re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*',folder))
    root,_,plain=workspace_scope(home,data)
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd=os.open(root,flags)
    candidates=[]
    try:
        for part in folder.split('/'):
            child=os.open(part,flags,dir_fd=fd)
            os.close(fd)
            fd=child
            try:
                os.stat('.git',dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                h.check(False)
        with os.scandir(fd) as entries:
            for count,entry in enumerate(entries,1):
                h.check(count<=512)
                if (len(selection)+len(entry.name)<=161
                        and re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*',entry.name)
                        and entry.name.endswith(SOURCE_SUFFIXES)
                        and entry.is_file(follow_symlinks=False)):
                    candidates.append(folder+'/'+entry.name)
    finally:
        os.close(fd)
    if not plain and candidates:
        index=h.git(root,'--literal-pathspecs','ls-files','--stage','-z','--',*candidates)
        tracked=set()
        for entry in index.split(b'\0'):
            match=re.fullmatch(rb'100(?:644|755) [0-9a-f]+ 0\t(.+)',entry)
            if match:
                tracked.add(match[1])
        candidates=[name for name in candidates if name.encode() in tracked]
    paths=[]
    for name in sorted(candidates):
        if len(paths)==24 or len(json.dumps(paths+[name]))>1750:
            break
        paths.append(name)
    return json.dumps(dict(directory=selection,paths=paths,truncated=len(paths)<len(candidates)))

def apply_proposal(home,data,approve):
    name=data['file']
    h.check(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_./-]{0,160}\.(?:md|'+'|'.join(SOURCE_TYPES)+')',name))
    h.check(all(part and not part.startswith('.') for part in name.split('/')))
    expected,edit=data['expected'],data['replacement']
    objective=data['objective']
    h.check(isinstance(edit,str) and 0<len(edit.encode())<=2000 and safe(edit))
    h.check(0<len(objective)<=500 and safe(objective))
    check_source(name,edit)
    root,vault,plain=workspace_scope(home,data)
    scope=h.snapshot(root,[name],plain=plain)
    if scope['files'][name]['sha256']!=expected:
        return 'File changed since the reviewed read. No changes applied.'
    h.check(h.digest(edit.encode())!=expected)
    with h.stage(vault,scope,data['thread'],objective,source='antigravity-acp/'+data['model']) as work:
        (work/name).write_text(edit)
    return review_changes(work.parent,root,approve,'tests not run',lambda:None)

def workspace_request(home,data,worker,approve):
    try:
        root,vault,plain=workspace_scope(home,data)
    except (ValueError,FileNotFoundError):
        return 'Project handoff needs a local workspace with accessible private storage. No Google call.'
    if data['objective'] is None:
        if 'note' in data:
            import tempfile
            note = data['note'].strip()
            h.check(0 < len(note) <= 360 and safe(note))
            with tempfile.NamedTemporaryFile(dir=vault, delete=False) as out:
                out.write(note.encode() if note != '--clear' else b'')
                out.flush()
                os.fsync(out.fileno())
            os.replace(out.name, note_file(vault, root))
            return 'Project note cleared.' if note == '--clear' else 'Project note saved locally.'
        note = shared_note(vault, root)
        rows=h.journal(vault,root)[-3:]
        return ('Project note: ' + note + '\n' if note else '') + '\n'.join(f"{r['source']} · {r['status']} · tests {r['checks']['project_tests']} · {r['objective'][:240]} · {r['next']}" for r in rows) or 'No project activity.'
    names=data['file'].split(',')
    names=[name.strip() for name in names]
    h.check(1<=len(names)<=3)
    for name in names:
        h.check(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_./ -]{0,160}\.(?:md|'+'|'.join(SOURCE_TYPES)+')',name))
        h.check(all(part and not part.startswith('.') for part in name.split('/')))
    try:
        return run(root,vault,names,data['thread'],data['model'],data['objective'],worker,approve,
                   scoped=True,recent=data.get('recent',[]),workspace=True,plain=plain)
    except (SyntaxError,json.JSONDecodeError):
        return 'Invalid proposed source or response. No changes applied.'
    except RuntimeError as error:
        if str(error)!='Selected tests blocked':raise
        return 'Selected tests failed or could not run safely. No changes applied.'

def sprite_request(data,worker,approve,call_studio):
    from sprite_inspect import inspect
    objective=data['objective']
    h.check(isinstance(objective,str) and 0<len(objective)<=500 and safe(objective))
    if data.get('files') or data.get('attachments'):
        return 'Attach files to ordinary Antigravity messages only. No Google call.'
    measurement = {
        'how many transparent pixels?': lambda result: f"Transparent pixels: {result['transparentPixels']}",
        'what are the width and height?': lambda result: f"Dimensions: {result['width']} × {result['height']}",
    }.get(objective.strip().casefold())
    single_png = isinstance(data.get('file'),str) and ',' not in data['file']
    summary=inspect(Path(data['directory']),data['file'],approve,call_studio)
    if summary is None:
        return 'Sprite inspection declined. No Google call.'
    if measurement and single_png:
        return measurement(summary)
    payload=dict(sprite=summary,objective=objective)
    preview=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    if not approve('delegate',f'Google Antigravity · {data["model"]}\nExact upload (no PNG or asset path):\n{preview}'):
        return 'Upload declined. No Google call.'
    return worker(data['model'],payload)

class ToolDeclined(Exception):
    """Only fixed, locally generated approval messages may reach the UI."""


def tool_request(data, worker, approve, call_studio):
    from sprite_inspect import inspect
    from toolbox import catalog
    paths = [n.strip() for n in data['file'].split(',')]
    names = catalog(len(paths))
    h.check(all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_. /-]{0,159}\.png', n, re.I)
                and '..' not in Path(n).parts for n in paths))
    objective = data['objective']
    h.check(0 < len(objective) <= 500 and safe(objective))
    if re.match(r'(?i)^draft pixels\b', objective):
        from sprite_inspect import draw, frame
        match = re.fullmatch(r'(?i)draft pixels;\s*(.+)',objective)
        h.check(len(paths)==1 and match and match[1].strip())
        root = Path(data['directory'])
        _, width, height, digest = frame(root,paths[0])
        payload = dict(mode='draft',width=width,height=height,objective=match[1])
        preview = json.dumps(payload,ensure_ascii=False,sort_keys=True)
        if not approve('delegate',f'Google Antigravity · {data["model"]} · propose pixels only. '
                       f'No image or history. Separate approval before writing candidates.\n{preview}'):
            return 'Pixel proposal declined. No Google call.'
        proposals = []
        def propose(spec):
            h.check(not proposals)
            proposals.append(spec)
            return '{"status":"pending local review; no files written"}'
        worker(data['model'],payload,propose)
        h.check(len(proposals)==1 and frame(root,paths[0])[3]==digest)
        def review(action, description):
            return approve(action, description.replace('No Google call.', 'Google proposed these edits. Results stay local.'))
        return draw(root,paths[0],proposals[0],review,call_studio,expected=digest)
    payload = dict(objective=objective, frames=len(paths))
    preview = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    if not approve('delegate', f'Google Antigravity · {data["model"]} · choose one of {names}\n'
                   f'This starts a Google turn. Local measurement and result upload need separate approvals.\n'
                   f'No history or PNG upload. Exact user data:\n{preview}'):
        return 'Tool selection declined. No Google call.'
    used = []
    released = []
    def invoke(name):
        h.check(not used and name in names)
        used.append(name)
        root = Path(data['directory'])
        if name == 'compare_ends':
            from sprite_inspect import frame, directory_base
            workspace = directory_base(root)
            ends = [paths[0], paths[-1]]
            snapshots = [frame(root, path) for path in ends]
            preview = '\n'.join(f'{root/path} · {item[3]}' for path, item in zip(ends, snapshots))
            if not approve('sprite', 'Sprite Studio · inspect first and last locally (two reads). '
                           'Only counts and dimensions can be shared after review.\n' + preview):
                raise ToolDeclined('Local inspection declined. Sprite Studio did not run.')
            summary = {}
            for label, path, item in zip(('first', 'last'), ends, snapshots):
                summary[label] = inspect(root, path, approve, call_studio,
                                         reviewed=(workspace, path, item[3]))
        else:
            scope = {'inspect_first': paths[0], 'inspect_last': paths[-1], 'check_motion': data['file']}[name]
            summary = inspect(root, scope, approve, call_studio)
        if summary is None:
            raise ToolDeclined('Local inspection declined. Sprite Studio did not run.')
        result = json.dumps(summary, sort_keys=True)
        if not approve('delegate', f'Google Antigravity · {name} · exact tool result:\n{result}'):
            raise ToolDeclined('Result upload declined. Sprite Studio ran locally.')
        released.append(name)
        return result
    try:
        answer = worker(data['model'], payload, invoke)
    except ToolDeclined as decline:
        return f'{decline} The question and frame count were sent to Google. No measurements sent.'
    h.check(len(used) == 1 and used == released)
    return f'Sprite Studio · {used[0]}\n{answer}'


def stop(*_):
    raise SystemExit(1)

if __name__=='__main__':
    os.umask(0o077)
    signal.signal(signal.SIGTERM,stop)
    home=Path.home()
    data=json.loads(sys.stdin.readline(8192))
    if sys.argv[1:]==['--read-selection']:
        emit(done=read_selection(home,data))
        sys.exit()
    if sys.argv[1:]==['--apply-proposal']:
        try:
            emit(done=apply_proposal(home,data,ask))
        except (ValueError,OSError,SyntaxError):
            emit(done='Invalid or unavailable project edit. No changes applied.')
        sys.exit()
    if sys.argv[1:]==['--workspace']:
        emit(done=workspace_request(home,data,official,ask))
        sys.exit()
    if sys.argv[1:]==['--image']:
        import image_tool
        try:
            emit(done=image_tool.request(Path(data['directory']), data['objective'], ask))
        except Exception:
            emit(done='Image MCP stopped. Check subscription, quota and output before retrying. No automatic retry.')
        sys.exit()
    if sys.argv[1:]==['--sprite']:
        sys.path.insert(0,str(Path(__file__).resolve().parent/'cli-check'))
        from studio import call_studio
        if data.get('tools') is True:
            try:
                emit(done=tool_request(data,official,ask,call_studio))
            except Exception:
                emit(done='Tool request stopped. No verified answer. No automatic retry.')
        elif data.get('draw') is True:
            from sprite_inspect import draw
            emit(done=draw(Path(data['directory']),data['file'],data['objective'],ask,call_studio))
        else:
            emit(done=sprite_request(data,official,ask,call_studio))
        sys.exit()
    if sys.argv[1:]==['--battle-doc']:
        base=home/'Documents/PokeType/.worktrees'
        emit(done=run(base/'agy-sprites',base/'agy-review-private','Sprites/generated/BATTLE-ART.md',
                      data['thread'],data['model'],data['objective'],official,ask,scoped=True,recent=data.get('recent',[])))
        sys.exit()
    h.check(data['objective'] in (None,'Set speed to 3'))
    emit(done=run(home/'synthetic-game',home/'journal','speed.txt',data['thread'],data['model'],data['objective'],fixture,ask))
