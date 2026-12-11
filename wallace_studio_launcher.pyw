"""Desktop entry point for the installed Wallace Studio web app."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
if getattr(sys, 'frozen', False):
    ROOT = Path(sys.executable).resolve().parent
RUNTIME = ROOT / 'wallace_runtime.json'
EDGE = (
    Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'),
    Path(r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'),
)

def pythonw():
    if not getattr(sys, 'frozen', False):
        return Path(sys.executable)
    candidates = (
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/Python/Python312/pythonw.exe',
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/Python/Python311/pythonw.exe',
    )
    found = next((path for path in candidates if path.is_file()), None)
    if found:
        return found
    command = shutil.which('pythonw')
    if command:
        return Path(command)
    raise RuntimeError('Python não foi encontrado. Abra Iniciar Wallace App.bat uma vez para conferir a instalação.')

def live_url():
    try:
        saved = json.loads(RUNTIME.read_text(encoding='utf-8'))
        port = int(saved['port'])
        token = str(saved['token'])
        if not (0 < port < 65536 and token):
            return None
        base = f'http://127.0.0.1:{port}'
        req = urllib.request.Request(base + '/api/state', headers={'Cookie': 'wallace_session=' + token})
        with urllib.request.urlopen(req, timeout=1.5) as response:
            if response.status == 200:
                return base + '/?launch=' + quote(token, safe='')
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None

def main():
    url = live_url()
    if url is None:
        backend = ROOT / 'desktop.py'
        if not backend.is_file():
            raise FileNotFoundError(f'Iniciador do Studio não encontrado: {backend}')
        subprocess.Popen(
            [str(pythonw()), '-X', 'utf8', str(backend), '--no-browser'],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        for _ in range(40):
            time.sleep(.5)
            url = live_url()
            if url:
                break
    if not url:
        raise RuntimeError('O Wallace Studio não iniciou em 20 segundos. Consulte wallace_web.log.')
    edge = next((exe for exe in EDGE if exe.is_file()), None)
    if edge:
        subprocess.Popen([str(edge), '--app=' + url], cwd=ROOT)
    else:
        webbrowser.open(url)

if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        from tkinter import Tk, messagebox
        window = Tk()
        window.withdraw()
        messagebox.showerror('Wallace Studio', str(error))
        window.destroy()
