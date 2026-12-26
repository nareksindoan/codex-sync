import os,sys,subprocess,shutil
from pathlib import Path
src=Path(__file__).resolve().parent
folder=Path.home()/'Documents/Codex/SkillSync'
startup=Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/Startup/Codex-Skill-Sync.cmd'
folder.mkdir(parents=True,exist_ok=True)
target=folder/'sync.py'
marker=folder/'owner'
if startup.exists() and 'Codex/SkillSync' not in startup.read_text(): sys.exit('Startup file already in use')
shutil.copyfile(src/'sync.py',target)
owner='--owner' in sys.argv
if owner: marker.touch()
elif marker.exists():sys.exit('Owner mode already enabled')
cmd=[sys.executable,str(target)]
if owner:cmd.append('--owner')
subprocess.run(cmd,check=True)
pythonw=Path(sys.executable).with_name('pythonw.exe')
assert pythonw.is_file()
startup.write_text(r"""@echo off
rem Codex/SkillSync
set "PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%PY%" set "PY=pythonw.exe"
start "" "%PY%" "%USERPROFILE%\Documents\Codex\SkillSync\sync.py" --watch
""",encoding='ascii')
print('Enabled at login:', startup)
if '--stage' not in sys.argv:
    if owner:
        result=subprocess.run(cmd+['--login'])
        if result.returncode: print('GitHub sign-in needed for uploads. Retry Owner.cmd.')
    subprocess.Popen([str(pythonw),str(target),'--watch'],creationflags=subprocess.CREATE_NO_WINDOW)
