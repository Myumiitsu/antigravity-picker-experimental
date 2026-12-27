"""Local preview only. Never launch a worker or apply a patch here."""
import time, difflib, shutil
import os, stat, hashlib, json, re, subprocess, tempfile, fcntl, uuid
from pathlib import Path
from contextlib import contextmanager

LIMIT=65536

def directory_base(root):
    directory=root.stat()
    return f'directory:{directory.st_dev}:{directory.st_ino}'

def check(ok):
    if not ok: raise ValueError('Invalid or changed project scope')

def git(root,*args,ok=(0,)):
    p=subprocess.run(['/usr/bin/git','--no-pager','-c','core.fsmonitor=false',*args],cwd=root,
        env={'PATH':'/usr/bin:/bin','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1'},
        stdin=subprocess.DEVNULL,capture_output=True,timeout=10)
    check(p.returncode in ok)
    return p.stdout

def digest(data): return hashlib.sha256(data).hexdigest()

def read_bytes(root,name,limit):
    check(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_. -]*(/[A-Za-z0-9_][A-Za-z0-9_. -]*)*',name) and len(name)<=240)
    fd=os.open(root,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        parts=name.split('/')
        for i,part in enumerate(parts):
            child=os.open(part,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|(os.O_DIRECTORY if i<len(parts)-1 else 0),dir_fd=fd)
            os.close(fd);fd=child
        st=os.fstat(fd)
        check(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_size<=limit)
        with os.fdopen(fd, 'rb', closefd=False) as source:
            data=source.read(limit+1)
        end=os.fstat(fd)
        check(len(data)==st.st_size==end.st_size and end.st_nlink==1 and
              (st.st_mtime_ns,st.st_ctime_ns)==(end.st_mtime_ns,end.st_ctime_ns))
        return data
    finally:os.close(fd)

def read(root,name,*,limit=LIMIT):
    data=read_bytes(root,name,limit)
    check(b'\0' not in data)
    data.decode('utf8')
    return data

def snapshot(root,names,*,plain=False,limit=LIMIT,capture=None):
    check(root.is_absolute() and root.resolve()==root and 1<=len(names)<=12 and len(set(n.lower() for n in names))==len(names))
    if plain:
        check(not any(os.path.lexists(directory/'.git') for directory in (root,*root.parents)))
        head=directory_base(root)
    else:
        check(Path(git(root,'rev-parse','--show-toplevel').decode().strip())==root)
        head=git(root,'rev-parse','--verify','HEAD^{commit}').decode().strip()
    files={}
    for name in names:
        data=read(root,name,limit=limit)
        index=None
        if plain:
            check(not any(os.path.lexists(root/parent/'.git') for parent in Path(name).parents))
        else:
            entry=git(root,'ls-files','--stage','--',name)
            check(re.fullmatch(rb'100(?:644|755) [0-9a-f]+ 0\t'+re.escape(name.encode())+b'\n',entry))
            index=digest(entry)
        files[name]={'sha256':digest(data),'index':index}
        if capture is not None:
            capture[name]=data
    return dict(root=str(root),base=head,files=files)

def refresh(scope):
    return snapshot(Path(scope['root']),list(scope['files']),plain=scope['base'].startswith('directory:'))

NEXT={
    'answered':'No file change requested. Continue from the current file.',
    'rejected':'No changes applied. A new proposal needs fresh review.',
    'pending':'Wait for the current run; do not redispatch.',
    'blocked':'Inspect the failed assignment before retrying.',
    'review':'Review the proposed diff; nothing applied yet.',
    'conflict':'Resolve overlapping edits and review again.',
    'applying':'Check the in-progress write before continuing.',
    'recovery-needed':'Inspect rollback files before further edits.',
    'rolled-back':'Fix the failed write and prepare a fresh review.',
    'applied':'Run project checks on the combined working files.',
}

def project_dir(vault,root):
    return vault/('project-'+digest(os.fsencode(root)))

def journal(vault,root):
    # One authoritative record per run; the log is a view, never a second mutable copy.
    directory=project_dir(vault,root)
    if not directory.exists():return []
    check(directory.resolve()==directory)
    rows=[]
    for task in directory.iterdir():
        if not re.fullmatch('[0-9a-f]{32}',task.name):continue
        check(task.resolve()==task)
        if not (task/'task.json').exists():continue
        r=json.loads(read(task,'task.json'))
        check(r['scope']['root']==str(root) and r['run']==task.name)
        base=r['scope']['base']
        if base.startswith('directory:') and base!=directory_base(root):continue
        rows.append(r)
    return sorted(rows,key=lambda r:r['events'][-1]['at'])

def handoff(vault,approved,*,include_objective=False):
    root=Path(approved['root']); names=set(approved['files'])
    check(refresh(approved)==approved)
    rows=[]
    for r in journal(vault,root):
        # Exclude even the objective if it belongs to a broader scope.
        if not set(r['scope']['files'])<=names:continue
        status=r['status']; actual=r.get('review',{}).get('outputs',{}) if status=='applied' else {}
        stale=r['scope']['base']!=approved['base'] or any(approved['files'][n]['sha256']!=h for n,h in actual.items())
        rows.append(dict(run=r['run'],source=r['source'],status=status,proposed=r.get('changed',[]),
                          applied=list(actual),checks=r['checks'],stale=stale,
                          next='Recheck current files before continuing.' if stale else NEXT[status]))
        if include_objective:
            rows[-1]['objective']=r['objective'][:240]
    return rows[-8:]

def save(directory,record):
    record.setdefault('events',[]).append(dict(at=time.time_ns(),status=record['status']))
    record['next']=NEXT[record['status']]
    with tempfile.NamedTemporaryFile(dir=directory,delete=False) as f:
        f.write(json.dumps(record,sort_keys=True).encode()); f.flush();os.fsync(f.fileno())
    os.replace(f.name,directory/'task.json')

@contextmanager
def stage(vault,approved,thread,objective,*,source="local/fixture",verify=None,allow_answer=False):
    root=Path(approved['root']); names=list(approved['files'])
    check(vault.resolve()==vault and vault.is_dir() and vault.stat().st_uid==os.getuid() and not vault.stat().st_mode&0o077 and not vault.is_relative_to(root))
    check(re.fullmatch(r'[a-zA-Z0-9_-]{1,48}/[a-zA-Z0-9_.-]{1,80}(#[a-z0-9_-]{1,20})?',source))
    check(0<len(objective)<=500 and 0<len(thread)<=200)
    with (vault/(digest(os.fsencode(root))+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        check(refresh(approved)==approved)
        previous=journal(vault,root)
        check(not any(t['status'] in ('pending','applying','recovery-needed') for t in previous))
        directory=project_dir(vault,root);directory.mkdir(mode=0o700,exist_ok=True)
        run=uuid.uuid4().hex; folder=directory/run;folder.mkdir(mode=0o700)
        before=folder/'before';work=folder/'candidate'
        for side in [before,work]:side.mkdir(mode=0o700)
        for name in names:
            data=read(root,name);check(digest(data)==approved['files'][name]['sha256'])
            for side in [before,work]:
                (side/name).parent.mkdir(parents=True,exist_ok=True)
                (side/name).write_bytes(data)
        record=dict(version=2,run=run,source=source,checks={"project_tests":"not run","scope":"pending"},thread=digest(thread.encode()),objective=objective,scope=approved,status='pending')
        save(folder,record)
        try:
            yield work
            current=refresh(approved)
            check(current['base']==approved['base'] and all(current['files'][n]['index']==approved['files'][n]['index'] for n in names))
            expected=set(names)|{str(d) for n in names for d in Path(n).parents if str(d)!='.'}
            check(not work.is_symlink() and {str(p.relative_to(work)) for p in work.rglob('*')}==expected)
            changed=[]
            for name in names:
                check(digest(read(before,name))==approved['files'][name]['sha256'])
                if read(before,name)!=read(work,name):changed.append(name)
            if not changed and allow_answer:
                record.update(status='answered',changed=[])
                record['checks']['scope']='passed'
                for side in (before,work):shutil.rmtree(side)
                return
            check(changed)
            if verify is not None:
                validated={n:digest(read(work,n)) for n in names}
                record['checks']['project_tests']='failed'
                verify(work)
                check(validated=={n:digest(read(work,n)) for n in names})
                record['checks']['project_tests']='passed'
                record['checks']['tested_outputs']=validated
            patch=git(folder,'diff','--no-index','--no-ext-diff','--no-textconv','--','before','candidate',ok=(1,))
            (folder/'review.patch').write_bytes(patch)
            record['checks']['scope']='passed'
            record.update(status='review' ,changed=changed,patch=digest(patch),outputs={n:digest(read(work,n)) for n in names})
        except BaseException:
            record['checks']['scope']='not verified'
            record.update(status='blocked');raise
        finally:save(folder,record)

# Review and apply are separate local actions. The worker never receives the vault.


class Conflict(ValueError): pass

@contextmanager
def review_lock(folder,root):
    check(folder.resolve()==folder and re.fullmatch('[0-9a-f]{32}',folder.name))
    check(folder.parent==project_dir(folder.parent.parent,root))
    with (folder.parent.parent/(digest(os.fsencode(root))+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        record=json.loads(read(folder,'task.json'))
        check(record['run']==folder.name and record['scope']['root']==str(root) and record['status'] in ('review','conflict'))
        try:yield record
        except Conflict:
            if record['status']!='conflict':
                record['status']='conflict';save(folder,record)
            raise

def plan(folder,root,r):
    scope=r['scope']; current=refresh(scope)
    check(scope['base']==current['base'])
    changes={};diff=[];modes={}
    for name,expected in scope['files'].items():
        check(current['files'][name]['index']==expected['index'])
        old=read(folder,'before/'+name);new=read(folder,'candidate/'+name);local=read(root,name)
        check(digest(old)==expected['sha256'] and digest(new)==r['outputs'][name])
        check(digest(local)==current['files'][name]['sha256'])
        if old==new or local==new:continue
        merged=new
        if local!=old:
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                d=Path(tmp)
                for label,data in [('local',local),('base',old),('worker',new)]: (d/label).write_bytes(data)
                try:merged=git(d,'merge-file','-p','local','base','worker')
                except ValueError:raise Conflict('Needs manual review: '+name) from None
        check(len(merged)<=LIMIT)
        if merged==local:continue
        modes[name]=stat.S_IMODE((root/name).lstat().st_mode)
        check(modes[name] in (0o600,0o644,0o700,0o755))
        changes[name]=(local,merged)
        diff.extend(difflib.unified_diff(local.decode().splitlines(True),merged.decode().splitlines(True),fromfile='current/'+name,tofile='proposed/'+name))
    review=dict(run=r['run'],current=current,modes=modes,outputs={k:digest(v[1]) for k,v in changes.items()},diff=''.join(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n' for line in diff))
    return review,changes

def preview_merge(folder,root):
    with review_lock(folder,root) as r:return plan(folder,root,r)[0]

def replace_text(root,name,expected,target,mode):
    parent=(root/name).parent
    check(parent.resolve()==parent)
    with tempfile.NamedTemporaryFile(dir=parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(target);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
            check(read(root,name)==expected and stat.S_IMODE((root/name).lstat().st_mode)==mode)
            os.replace(tmp,root/name)
        finally:tmp.unlink(missing_ok=True)

def apply_review(folder,root,approved):
    with review_lock(folder,root) as r:
        review,changes=plan(folder,root,r)
        check(approved==review)
        if 'tested_outputs' in r['checks']:
            combined={n:entry['sha256'] for n,entry in review['current']['files'].items()}
            combined.update(review['outputs'])
            check(r['checks']['tested_outputs']==combined)
        rollback=folder/'rollback';rollback.mkdir(mode=0o700)
        for name,(data,_) in changes.items():
            path=rollback/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
        r.update(status='applying',review={k:v for k,v in review.items() if k!='diff'});save(folder,r)
        done=[]
        try:
            for name,(local,target) in changes.items():
                replace_text(root,name,local,target,review['modes'][name]);done.append(name)
            check(all(read(root,n)==changes[n][1] for n in done))
        except BaseException:
            r['status']='recovery-needed';save(folder,r)
            for name in reversed(done):
                local,target=changes[name];replace_text(root,name,target,local,review['modes'][name])
            r['status']='rolled-back';save(folder,r);raise
        r['checks']['writeback']='passed'
        r['status']='applied';save(folder,r)
        for n in ('before','candidate','rollback'):shutil.rmtree(folder/n)
        (folder/'review.patch').unlink()
        return list(changes)
