"""Stone Group. Opt-in Windows health check, no repository writes.
Python 3.11+. Install from a local console. No account or access to Sheets needed.
"""
import datetime as dt
import getpass
import json
import logging
import msvcrt
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time
import urllib.request as web
import urllib.parse as urls
import zipfile

HOME = Path.home()
CODEX = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
DATA = CODEX / "stone-monitor"
SYNC = HOME / "Documents/Codex/SkillSync"
DEPS = HOME / ".cache/codex-runtimes/codex-primary-runtime/dependencies"
START = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
LAUNCH = START / "Stone-Codex-Monitor.cmd"
SERVER = "https://script.google.com/macros/s/"
REPO = "https://github.com/nareksindoan/codex-sync.git"
FLAGS = sp.CREATE_NO_WINDOW

def run(argv, cwd, *, env=None, data=None, timeout=30):
    return sp.run(argv, cwd=cwd, input=data, capture_output=True, timeout=timeout,
                  creationflags=FLAGS, env=env, check=True).stdout

def local_sync():
    log = SYNC/"sync.log"
    if not log.is_file():
        return "Нет данных", 0, "Нет журнала"
    with log.open("rb") as f:
        f.seek(max(0,log.stat().st_size-131072))
        rows=f.read().decode("utf-8","replace").splitlines()
    last, state, note = 0, "Нет данных", "Нет журнала"
    for line in rows:
        try: stamp = int(dt.datetime.strptime(line[:19],"%Y-%m-%d %H:%M:%S").timestamp()*1000)
        except ValueError: continue
        if "Sync failed" in line or "Setup failed" in line:
            state,note="Ошибка","Сбой синхронизации"
        elif " tracked, " in line and "review:" in line:
            if "review: []" in line:
                last,state,note=stamp,"Работает","OK"
            else: state,note="Конфликт","Конфликт файлов"
    if state=="Работает":
        if not -300 <= time.time()-last/1000 <= 2100:
            return "Задержка",min(last,int(time.time()*1000)),"Устарел журнал"
        locked=False
        if (SYNC/"watch.lock").exists():
            with (SYNC/"watch.lock").open("r+b") as lock:
                try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                except OSError: locked=True
                else: msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
        if not locked: return "Задержка",last,"Нет процесса"
    return state,min(last,int(time.time()*1000)),note

def inventory():
    git=DEPS/"native/git/cmd/git.exe"
    if not git.exists(): git="git"
    env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GCM_INTERACTIVE="never")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        def fetch(*args):
            return run([git,"-c","credential.helper=","-c","http.sslBackend=openssl",
                        "-c","core.hooksPath=NUL",*args],temp,env=env,timeout=60)
        fetch("clone","-q","--no-checkout","--single-branch","--branch","main","--depth","1",REPO,".")
        rev=fetch("rev-parse","HEAD").decode().strip()[:12]
        fetch("archive","--format=zip","--output=snapshot.zip","HEAD","skills")
        count=total=0
        ok=True
        root=CODEX/"skills"
        with zipfile.ZipFile(Path(temp)/"snapshot.zip") as z:
            for item in z.infolist():
                parts=item.filename.split("/")
                if item.is_dir() or parts[0]!="skills" or len(parts)<3: continue
                if any(x.startswith(".") or x.lower() in ("state","node_modules","__pycache__") or ":" in x or "\\" in x for x in parts): continue
                file=root.joinpath(*parts[1:])
                exists=file.resolve().is_relative_to(root.resolve()) and file.is_file()
                if len(parts)==3 and parts[-1]=="SKILL.md":
                    total+=1
                    count+=int(exists and file.stat().st_size>0)
                if not exists or item.file_size>10000000 or file.stat().st_size!=item.file_size or file.read_bytes()!=z.read(item): ok=False
        if not total: raise ValueError("empty")
        return count,total,"Совпадает" if ok else "Расхождение",rev

def hooks():
    exe=shutil.which("codex")
    if not exe:
        options=list((Path(os.environ["LOCALAPPDATA"])/"OpenAI/Codex/bin").glob("*/codex.exe"))
        exe=max(options,key=lambda x:x.stat().st_mtime)
    def rpc(i,method,params):
        return json.dumps(dict(id=i,method=method,params=params))+"\n"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        # Never copy the user's credentials. Only the local hook registry is queried.
        env=dict(os.environ,CODEX_HOME=str(CODEX),CODEX_SQLITE_HOME=temp)
        req=rpc(1,"initialize",dict(clientInfo=dict(name="stone_monitor",version="1"),capabilities=dict(experimentalApi=True)))
        req+=rpc(2,"hooks/list",dict(cwds=[str(HOME)]))
        def query():
            from threading import Timer
            with sp.Popen([exe,"app-server","--log-dir",temp],cwd=temp,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=FLAGS) as proc:
                timer=Timer(18,proc.kill)
                timer.start()
                try:
                    for command in req.splitlines():
                        proc.stdin.write((command+"\n").encode())
                        proc.stdin.flush()
                        for line in proc.stdout:
                            if json.loads(line).get("id")==json.loads(command)["id"]:break
                        else:raise sp.CalledProcessError(1,"hooks")
                    return line
                finally:
                    timer.cancel()
                    if proc.poll() is None:proc.kill()
        try:
            out=query()
        except (sp.CalledProcessError,OSError):
            # When the profile is locked, validate only inline hook definitions in isolation.
            import tomllib
            config=CODEX/"config.toml"
            text=config.read_text(encoding="utf-8-sig")
            cfg=tomllib.loads(text)
            if cfg.get("features",{}).get("hooks") is False:return "0 из 3"
            if not cfg.get("hooks"):raise
            filtered="\n".join(chunk for chunk in re.split(r"(?m)(?=^\[)",text) if re.match(r"^\[{1,2}hooks\.",chunk))
            if tomllib.loads(filtered).get("hooks")!=cfg["hooks"]:raise
            clone=Path(temp)/"config.toml"
            clone.write_text(filtered.replace(json.dumps(str(config))[1:-1],json.dumps(str(clone))[1:-1]),encoding="utf8")
            env["CODEX_HOME"]=temp
            out=query()
        data=next(x for x in map(json.loads,out.splitlines()) if x.get("id")==2)["result"]["data"][0]
        if data.get("errors"):raise ValueError("hook query failed")
        enabled={x["eventName"] for x in data["hooks"] if x.get("enabled") and x.get("trustStatus") in ("trusted","managed") and "ponytail" in str(x.get("command","")).lower()}
        return str(len(enabled & {"sessionStart","userPromptSubmit","subagentStart"}))+" из 3"

def browser():
    node=DEPS/"node/bin/node.exe"
    if not node.exists(): node="node"
    modules=[DEPS/"node/node_modules/playwright-core"]
    modules+=list((Path(os.environ["LOCALAPPDATA"])/"npm-cache/_npx").glob("*/node_modules/playwright-core"))
    core=next((x for x in modules if (x/"package.json").is_file()),None)
    if core is None: return "Нет теста"
    binaries=[Path(os.environ.get(k,"."))/path for path in ["Google/Chrome/Application/chrome.exe","Microsoft/Edge/Application/msedge.exe"] for k in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA")]
    exe=next((x for x in binaries if x.is_absolute() and x.is_file()),None)
    if not exe:return "Нет теста"
    code="""const {chromium}=require(process.argv[1]);
    (async()=>{const b=await chromium.launch({executablePath:process.argv[2],headless:true,timeout:12000});
    try{const p=await b.newPage();await p.setContent('<button onclick="this.textContent=123">Test</button>');
    await p.getByRole('button',{name:'Test'}).click({timeout:4000});
    await p.getByText('123').waitFor({timeout:4000});console.log('PASS')}
    finally{await b.close()}})().catch(()=>process.exitCode=1)"""
    return "Клик OK" if b"PASS" in run([node,"-e",code,core,exe],DEPS) else "Сбой"

def probe(fn,fallback):
    try:return fn()
    except Exception as exc:
        logging.warning("%s: %s",fn.__name__,type(exc).__name__)
        return fallback

def report(checks):
    state,last,note=probe(local_sync,("Нет данных",0,"Нет журнала"))
    count,total,files,rev=probe(inventory,(0,0,"Нет связи","unknown"))
    st=START/"Codex-Skill-Sync.cmd"
    cmd=st.read_text(errors="ignore").lower() if st.exists() else ""
    start="Есть" if "sync.py" in cmd and "--watch" in cmd else "Нет"
    play,hook=checks
    if note=="OK":
        if files=="Нет связи":note="Нет связи с GitHub"
        elif files!="Совпадает":note="Расхождение файлов"
        elif start!="Есть":note="Проверьте автозапуск"
        elif play!="Клик OK" or hook!="3 из 3":note="Проверить компоненты"
    return dict(sync=state,last=last,count=count,total=total,files=files,rev=rev,start=start,
                mode="Owner" if (SYNC/"owner").is_file() else "Team",note=note,play=play,hooks=hook)

def checks():
    return probe(browser,"Сбой"),probe(hooks,"Нет теста")

def connection(text):
    endpoint,slot,key=text.strip().split("|")
    if not re.fullmatch(r"https://script\.google\.com/macros/s/[a-zA-Z0-9_-]{20,250}/exec",endpoint): raise ValueError()
    if not re.fullmatch(r"SG(0[0-9]{2}|100)",slot) or slot=="SG000" or not re.fullmatch("K[a-f0-9]{32}",key): raise ValueError()
    return endpoint,slot,key

class GoogleOnly(web.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        parsed=urls.urlparse(newurl)
        if parsed.scheme!="https" or parsed.hostname!="script.googleusercontent.com" or code not in (302,303):
            raise ValueError("Unexpected response")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def send(ticket,data):
    endpoint,slot,key=connection(ticket)
    req=web.Request(endpoint,data=json.dumps(dict(id=slot,key=key,**data)).encode(),headers={"Content-Type":"application/json"})
    with web.build_opener(GoogleOnly()).open(req,timeout=35) as res:
        accepted=json.loads(res.read(1024)).get("ok") is True
    if not accepted: raise PermissionError("Rejected")
    logging.info("Accepted %s: %s",slot,json.dumps(data,ensure_ascii=False))

def setup():
    print("""Мониторинг Stone Group • Windows
Раз в 15 минут в закрытую таблицу администратора будут передаваться номер ПК,
время приёма и последней успешной синхронизации, режим Team/Owner, состояние
процесса и автозапуска, число общих навыков, ревизия GitHub, результат сверки
и тестов Playwright и Ponytail. Проверки браузера и хуков повторяются раз в сутки.
Программа сверяет общие файлы на ПК, читает журнал синхронизации и проверяет
регистрацию хуков. Содержимое файлов, имя пользователя и полные журналы не передаются.
Код подключения хранится в вашем профиле Windows. Не публикуйте его.
Для отключения запустите Disconnect.cmd. Отказ не отключает Codex Sync.""")
    if input("Согласны подключить мониторинг? Введите ДА или YES: ").strip().upper() not in ("ДА","YES"):return
    if not sys.stdin.isatty():raise RuntimeError("Interactive console required")
    ticket=getpass.getpass("Вставьте персональную строку из таблицы и нажмите Enter (ввод скрыт): ").strip()
    connection(ticket)
    print("Проверяю состояние ПК и отправляю первый отчёт...")
    data=report(checks())
    send(ticket,data)
    install(ticket)
    print("Отчёт принят. Мониторинг подключён.",data["sync"],data["count"],"/",data["total"])

def install(ticket):
    connection(ticket)
    DATA.mkdir(parents=True,exist_ok=True)
    pythonw=Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():raise FileNotFoundError("pythonw")
    dest=DATA/"monitor.py"
    if Path(__file__).resolve()!=dest.resolve():shutil.copyfile(__file__,dest)
    if LAUNCH.exists() and "StoneMonitor" not in LAUNCH.read_text(encoding="ascii"):raise FileExistsError()
    if CODEX.resolve()!=(HOME/".codex").resolve() and not os.getenv("CODEX_HOME"):raise ValueError()
    (DATA/"connection.txt").write_text(ticket,encoding="ascii")
    LAUNCH.write_text(r"""@echo off
rem StoneMonitor
setlocal
if not defined CODEX_HOME set "CODEX_HOME=%USERPROFILE%\.codex"
set "PYW=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"
start "" "%PYW%" "%CODEX_HOME%\stone-monitor\monitor.py" --watch
""",encoding="ascii")
    sp.Popen([str(pythonw),str(dest),"--watch"],cwd=DATA,creationflags=FLAGS)

def disconnect():
    if LAUNCH.is_file() and "StoneMonitor" in LAUNCH.read_text(encoding="ascii"):LAUNCH.unlink()
    (DATA/"connection.txt").unlink(missing_ok=True)
    print("Мониторинг отключён. Локальный ключ удалён. Синхронизация сохранена.")

def watch():
    from logging.handlers import RotatingFileHandler
    logging.basicConfig(handlers=[RotatingFileHandler(DATA/"monitor.log",maxBytes=250000,backupCount=1,encoding="utf8")],level=logging.INFO,format="%(asctime)s %(message)s")
    lock=open(DATA/"agent.lock","a+b")
    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:return
    file=DATA/"connection.txt"
    next_test=0
    while file.exists() and LAUNCH.exists():
        start=time.monotonic()
        try:
            if start>=next_test:
                tests=checks()
                next_test=start+86400
            data=report(tests)
            if not file.exists() or not LAUNCH.exists():return
            send(file.read_text(encoding="ascii"),data)
        except Exception as exc: logging.warning("No confirmation: %s",type(exc).__name__)
        while time.monotonic()<start+900:
            if not file.exists() or not LAUNCH.exists():return
            time.sleep(5)

if __name__=="__main__":
    try:
        if "--watch" in sys.argv:watch()
        elif "--disconnect" in sys.argv:disconnect()
        elif "--check" in sys.argv:print(json.dumps(report(checks()),ensure_ascii=False))
        else:setup()
    except Exception as err:
        print("Подключение не подтверждено. Проверьте код, доступ к сети и права Windows.",type(err).__name__)
        sys.exit(1)
