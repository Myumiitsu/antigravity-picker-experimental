"""One supervised OpenCode service switch. Never puts credentials in config, arguments or logs."""
import os,sys,time,subprocess,json,tempfile,threading,http.client,socket,ipaddress,fcntl
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from opencode_version import VERSION, CORE_DIRECTORY, desktop_cli
os.umask(0o077)
root=Path(__file__).resolve().parent
home=Path.home()
cli_home=home
lab=root/'bridge'
bridge=lab/'cli-check'
cwd=root/CORE_DIRECTORY/'packages/cli'
env={k:os.environ[k] for k in ('USER','HOME','LOGNAME','PATH','LANG','TMPDIR','SHELL') if k in os.environ}
env['PATH']='/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'
def note(msg):
    print(msg,flush=True)
    log=root/'switch.log'
    try:
        if log.stat().st_size>1_000_000:log.replace(root/'switch.log.1')
    except FileNotFoundError:pass
    with log.open('a') as f: print(time.strftime('%F %T'),msg,file=f)
def require(ok,msg):
    if not ok:raise RuntimeError(msg)
def endpoint():
    settings=json.loads((root/'settings.json').read_text())
    address=ipaddress.IPv4Address(settings['host'])
    port=settings['port']
    require(str(address)=='127.0.0.1', 'Desktop requires the loopback service address')
    require(type(port) is int and 1024<=port<=65535,'Invalid port')
    return str(address),port
def check_locations():
    settings=json.loads((root/'settings.json').read_text())
    raw=settings.get('check_locations')
    if raw is None:
        astra=home/'Documents/Astra';battle=home/'Documents/PokeType/.worktrees/agy-sprites'
        paths=(home,astra,battle,battle.parent.parent)
    else:
        require(type(raw) is list and raw and all(type(x) is str and x and Path(x).is_absolute() for x in raw),
                'check_locations must be a nonempty list of absolute paths')
        paths=tuple(dict.fromkeys(Path(x) for x in raw))
        require(any(p.resolve()==home.resolve() for p in paths),'check_locations must include the home directory')
    return tuple(p for p in paths if p.is_dir())
def cmd(*args):
    return subprocess.check_output([desktop_cli(cli_home),*args],env=env,cwd=home,stderr=None if home!=Path.home() else subprocess.DEVNULL,timeout=20)
def api(route):return json.loads(cmd('api','get','/api/'+route))
def location_data(route,directory=None,**query):
    directory=(directory or home).resolve()
    query['location[directory]']=str(directory)
    result=api(route+'?'+urlencode(query))
    require(result.get('location',{}).get('directory')==str(directory),f'Unexpected response location for {directory}')
    return result['data']
def inventory(directory=None):
    return {(x['providerID'],x['id']):tuple(v['id'] for v in x.get('variants',[]))
            for x in location_data('model',directory,types='chat')}
def default(directory=None):
    d=location_data('model/default',directory)
    return d['providerID'],d['id']
def auth(host,port):
    c=http.client.HTTPConnection(host,port,timeout=2)
    try:
        c.request('GET','/api/model?types=chat')
        require(c.getresponse().status==401,'Missing authentication')
    finally:c.close()
def listener(host,port):
    result=subprocess.run(['/usr/sbin/lsof','-nP','-t',f'-iTCP@{host}:{port}','-sTCP:LISTEN'],
                          capture_output=True,timeout=5)
    require(result.returncode in (0,1) and not result.stderr,'Cannot verify service listener')
    return {int(pid) for pid in result.stdout.split()}

def desktop_pid():
    processes=subprocess.check_output(['/bin/ps','-U',str(os.getuid()),'-o','pid=,comm='],text=True,timeout=5)
    for row in processes.splitlines():
        pid,path=row.strip().split(None,1)
        if path=='/Applications/OpenCode.app/Contents/MacOS/OpenCode':
            return int(pid)

def launch(host,port,folder):
    code='import {ServerProcess} from "./src/server-process";import {Effect} from "effect";await Effect.runPromise(ServerProcess.run({mode:"service"}))'
    options = dict(env)
    if folder == bridge:
        native_root = json.loads((root/'settings.json').read_text()).get('native_project_root')
        if native_root is not None:
            require(isinstance(native_root,str) and Path(native_root).is_absolute()
                    and Path(native_root).is_dir(), 'Invalid native project root')
            options['OPENCODE_AGY_NATIVE_PROJECT_ROOT'] = str(Path(native_root).resolve())
        options['PICKER_DIAG_LOG'] = str(root/'diagnostics.jsonl')
    p=subprocess.Popen([root/'bun','--no-env-file','--define',f'OPENCODE_VERSION="{VERSION}"','--define','OPENCODE_CHANNEL="latest"','-e',code],
        env=dict(options,OPENCODE_AGY_WORKSPACE=str(home),OPENCODE_AGY_ROOT=str(folder),
                 OPENCODE_AGY_PROJECT_GATE=str(lab/'project_gate.py')),
        cwd=cwd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    try:
        for i in range(150):
            require(p.poll() is None,'Candidate exited during startup')
            try:auth(host,port)
            except OSError:time.sleep(.1)
            else:
                require(listener(host,port)=={p.pid},'Another service owns the listener')
                if cmd('service','status').decode().strip()==f'http://{host}:{port}':
                    break
                time.sleep(.1)
        else:raise RuntimeError('Listener unavailable')
        require(api('info')['pid']==p.pid,'Candidate did not acquire registration')
        threading.Thread(target=p.wait,daemon=True).start()
        return p
    except BaseException:
        if p.poll() is None:p.terminate();p.wait(10)
        raise
def check_picker(rows,after):
    expected={}
    for r in rows:expected.setdefault(('antigravity-acp',r['family']),set()).add(r['effort'])
    require({k:set(v) for k,v in after.items() if k[0]=='antigravity-acp'}==expected,'New catalog mismatch')
def check_models(rows,before,directory=None):
    after=inventory(directory)
    original={k:v for k,v in after.items() if k[0]!='antigravity-acp'}
    if original!=before:
        scope=directory or home
        note(f'{scope.name}: missing {len(before.keys()-original.keys())}, added {len(original.keys()-before.keys())}, '
             f'changed variants {sum(before[k]!=original[k] for k in before.keys()&original.keys())}, '
             f'Antigravity {len(after)-len(original)}')
        raise RuntimeError(f'Original models changed at {scope.name}')
    check_picker(rows,after)
def verify_locations(rows,originals,defaults):
    failures=[]
    for directory in originals:
        try:
            check_models(rows,originals[directory],directory)
            require(default(directory)==defaults[directory],f'Default changed at {directory.name}')
        except RuntimeError as error:
            failures.append(str(error))
    if failures:
        raise RuntimeError('; '.join(failures))
def rehearsal():
    global home
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        home=Path(tmp)
        env.update(HOME=tmp,TMPDIR=tmp,XDG_STATE_HOME=tmp+'/state',XDG_DATA_HOME=tmp+'/data',XDG_CONFIG_HOME=tmp+'/config',XDG_CACHE_HOME=tmp+'/cache')
        with socket.socket() as s:
            s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        cmd('service','set','port',str(port))
        # Never read a signed-in home, actual catalog or conversation during rehearsal.
        rows=[dict(family=family,effort='medium',id=family+'-medium',
                   name=label+' (Medium) · via Antigravity')
              for family,label in [('gemini-4-neon','Gemini 4 Neon'),
                                   ('gemini-4-hydrogen','Gemini 4 Hydrogen'),
                                   ('gemini-4-carbon','Gemini 4 Carbon')]]
        (home/'selector.json').write_text(json.dumps(rows))
        p=launch('127.0.0.1',port,home)
        try:
            require(api('location')['directory']==tmp,'Wrong directory')
            time.sleep(2)
            (home/'Documents/Astra').mkdir(parents=True)
            check_picker(rows,inventory(home/'Documents/Astra'))
            battle=home/'Documents/PokeType/.worktrees/agy-sprites'
            battle.mkdir(parents=True)
            new=home/'New project with spaces'
            new.mkdir()
            for directory in (home,battle,battle.parent.parent,new):
                check_picker(rows,inventory(directory))
        finally:
            if p.poll() is None:
                try:cmd('service','stop')
                except Exception:
                    if p.poll() is None:p.terminate()
                    raise
            p.wait(15)
        note('Isolated service registration, picker, authentication and shutdown passed.')
def restore(previous=None, originals=None, defaults=None):
    cmd('service','start')
    auth(host,port_number)
    require(api('info')['version']==VERSION and not any(k[0]=='antigravity-acp' for k in inventory()),'Check original service')
    if previous:
        for _ in range(30):
            if set(api('info')['urls'])==set(previous['urls']):
                break
            time.sleep(1)
        else:
            raise RuntimeError('Stock service restarted, but its original routes did not all return')
        for directory, expected in originals.items():
            require(inventory(directory)==expected and default(directory)==defaults[directory],
                    'Stock service restarted, but an original model inventory or default differs')
    note(f'Original OpenCode {VERSION} restored.')
def activate(automatic=False):
    with (root/'startup.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return switch_idle(automatic)

def switch_idle(automatic):
    info=api('info')
    local=f'http://{host}:{port_number}'
    remote=[urlsplit(url) for url in info['urls'] if url!=local]
    require(info['version']==VERSION and local in info['urls'] and len(remote)==1
            and remote[0].scheme=='https' and remote[0].hostname,'Service endpoint changed')
    locations=check_locations()
    for delay in (0,1,2,4,8):
        time.sleep(delay)
        catalogs={directory:inventory(directory) for directory in locations}
        defaults={directory:default(directory) for directory in locations}
        # No model is forced as default. Each location's current default (what the
        # picker clients last resolved, via their persisted most-recently-used list)
        # is preserved across activation; we only require it to exist in inventory.
        if all(defaults[d] in m for d,m in catalogs.items()):
            break
    else:raise RuntimeError(f'Preflight catalog counts {[len(m) for m in catalogs.values()]}; defaults {list(defaults.values())}')
    before=catalogs[home]
    if automatic and any(k[0]=='antigravity-acp' for k in before):
        return
    if any(k[0]=='antigravity-acp' for k in before):
        require(info['pid']==int((root/'candidate.pid').read_text()),'Unknown candidate')
    originals={directory:{k:v for k,v in m.items() if k[0]!='antigravity-acp'} for directory,m in catalogs.items()}
    rows=json.loads((bridge/'selector.json').read_text())
    if not (bridge/'enable-claude').is_file():
        rows=[row for row in rows if not row['family'].startswith('claude-')]
    require(rows and len({(r['family'],r['effort']) for r in rows})==len(rows),'Invalid Antigravity catalog')
    if automatic and api('session/active')['data']:return
    note(f'Preflight passed (defaults {list(defaults.values())}). Waiting for current work to finish.')
    for i in range(90):
        if not api('session/active')['data']:break
        time.sleep(2)
    else:raise RuntimeError('Busy; no switch attempted')
    require(api('info')['pid']==info['pid'],'Service changed during preflight')
    desktop=desktop_pid()
    if desktop:
        require(not automatic,'Desktop is running')
        script=f'''ObjC.import("AppKit"); const app=$.NSRunningApplication.runningApplicationWithProcessIdentifier({desktop});
        if (ObjC.unwrap(app.bundleURL.path)!=="/Applications/OpenCode.app" || !app.terminate) throw Error("Quit declined")'''
        subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',script],check=True,timeout=10)
        for _ in range(60):
            if not desktop_pid():break
            time.sleep(.25)
        else:raise RuntimeError('Desktop did not quit; service left running')
    try:
        require(api('info')['pid']==info['pid'] and not api('session/active')['data'],'Service changed or busy')
        replace_service(info,rows,originals,defaults,automatic)
    finally:
        if desktop:subprocess.run(['/usr/bin/open','-a','OpenCode'],check=True)

def replace_service(info,rows,originals,defaults,automatic):
    p=None
    try:
        note('Switching service.')
        cmd('service','stop')
        for _ in range(100):
            owners=listener(host,port_number)
            if not owners:break
            require(owners=={info['pid']},'Another service acquired the port')
            time.sleep(.1)
        else:raise RuntimeError('Previous listener did not close')
        p=launch(host,port_number,bridge)
        for delay in (3,5,10,15):
            time.sleep(delay)
            try:
                verify_locations(rows,originals,defaults)
                break
            except RuntimeError:
                if delay==15:raise
        for i in range(30):
            now=api('info')
            require(now['pid']==p.pid,'Service changed')
            if set(now['urls'])==set(info['urls']):break
            time.sleep(1)
        else:raise RuntimeError('Phone routes changed')
        (root/'candidate.pid').write_text(str(p.pid))
        note('Activated. Original models, preserved defaults, authentication, loopback and tunnel registration verified.')
    except BaseException:
        if automatic:(root/'paused').touch()
        if p and p.poll() is None:
            try:cmd('service','stop');p.wait(12)
            except Exception:
                if p.poll() is None:p.terminate();p.wait(10)
        if not listener(host,port_number):restore(info,originals,defaults)
        else:note('Existing listener preserved. Check service registration.')
        raise
if __name__=='__main__':
    try:
        if sys.argv[1:] in (['activate'],['restore']):
            host,port_number=endpoint()
        if sys.argv[1:]==['rehearse']:rehearsal()
        elif sys.argv[1:]==['activate']:activate()
        elif sys.argv[1:]==['restore']:
            (root/'paused').touch()
            require(api('info')['pid']==int((root/'candidate.pid').read_text()),'Not the candidate')
            cmd('service','stop')
            restore()
        else:raise ValueError()
    except Exception as e:
        note(str(e) if type(e)==RuntimeError else 'Switch stopped: '+type(e).__name__)
        raise SystemExit(1)
