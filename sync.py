"""Codex Sync for Windows. The updater itself stays local."""
import sys, os, re, json, shutil, hashlib, subprocess, tempfile, time, logging, msvcrt
from pathlib import Path as P

URL='https://github.com/nareksindoan/codex-sync.git'
home=P(os.environ.get('CODEX_HOME') or P.home()/'.codex')/'skills'
base=P(__file__).resolve().parent
deps=P.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies'
git=str(deps/'native/git/cmd/git.exe')
if not P(git).exists(): git=shutil.which('git') or 'git'
def command(folder,*args,interactive=False):
    env=os.environ.copy()
    if not interactive: env.update(GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='never')
    p=subprocess.run([git,'-c','http.sslBackend=openssl','-c','core.autocrlf=false','-c','core.hooksPath=NUL','-c','user.name=Codex Sync','-c','user.email=codex-sync@users.noreply.github.com',*args],cwd=folder,env=env,capture_output=True,timeout=240 if interactive else 90,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode: raise RuntimeError(p.stderr.decode('utf8','replace')[-600:])
    return p.stdout

def digest(data): return hashlib.sha256(data).hexdigest()
def save(f,data):
    f.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as t: t.write(data)
    os.replace(t.name,f)
def safe(data):
    return not re.search(rb'(?i)github_pat_|gh[pousr]_[a-z0-9]{20}|sk-[a-z0-9_-]{20}|-----BEGIN [^-]*PRIVATE KEY|[a-z]:[\\/]users[\\/]|(?:password|secret|token|api_key)\s*[:=]\s*["\x27]?[a-z0-9._/-]{10,}|[\w.+-]+@[\w.-]+\.[a-z]{2,}',data)

def sync(owner=False,auth=False):
    home.mkdir(exist_ok=True,parents=True)
    state=base/'versions.json'
    known=json.loads(state.read_text()) if state.exists() else {}
    uploads={}
    problems=[]
    with tempfile.TemporaryDirectory(dir=base,ignore_cleanup_errors=True) as tmp:
        root=P(tmp)
        command(root,'clone','-q','--single-branch','--branch','main','--depth','1',URL,'.')
        if auth: command(root,'push','--dry-run','origin','HEAD:main',interactive=True)
        for src in sorted((root/'skills').rglob('*')):
            if not src.is_file(): continue
            rel=src.relative_to(root/'skills')
            key=rel.as_posix()
            if len(rel.parts)<2 or any(x.startswith('.') or x.lower() in ('state','node_modules','__pycache__') for x in rel.parts): continue
            dst=home/rel
            if not dst.resolve().is_relative_to(home.resolve()) or any(x.is_symlink() or getattr(x,'is_junction',lambda:False)() for x in [dst,*dst.parents] if x!=home and home in x.parents): raise ValueError(key)
            remote=src.read_bytes()
            new=digest(remote)
            old=known.get(key)
            local=dst.read_bytes() if dst.is_file() else None
            cur=digest(local) if local is not None else None
            if cur==new: known[key]=new
            elif cur==old:
                if local is not None: save(base/'backup'/cur/rel,local)
                if (dst.read_bytes() if dst.exists() else None)!=local: raise RuntimeError('Changed while syncing '+key)
                save(dst,remote)
                known[key]=new
            elif owner and old==new and local is not None and safe(local) and len(local)<5000000 and src.suffix.lower() not in ('.png','.jpg','.zip','.exe'):
                src.write_bytes(local)
                command(root,'add','--','skills/'+key)
                uploads[key]=cur
            else:
                save(base/'conflicts'/new/rel,remote)
                problems.append(key)
        save(state,json.dumps(known,indent=2).encode())
        if uploads:
            command(root,'commit','-qm','Update shared Codex skills')
            command(root,'push','origin','HEAD:main',interactive=auth)
            known.update(uploads)
            save(state,json.dumps(known,indent=2).encode())
        report=f'{len(known)} tracked, {len(uploads)} pushed, review: {problems}'
        logging.info(report)
        return report

if __name__=='__main__':
    logging.basicConfig(filename=base/'sync.log',level=logging.INFO,format='%(asctime)s %(message)s')
    if '--watch' in sys.argv:
        lock=open(base/'watch.lock','a+b')
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        while True:
            try: sync((base/'owner').exists())
            except Exception: logging.exception('Sync failed')
            time.sleep(900)
    else:
        try: print(sync('--owner' in sys.argv,'--login' in sys.argv))
        except Exception as e:
            logging.exception('Setup failed')
            sys.exit(str(e))
