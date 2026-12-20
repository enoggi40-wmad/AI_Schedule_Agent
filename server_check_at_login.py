"""Run at Windows login: if the app server is off, ask '켤까요?' in a small window and start it on 예.

Nothing happens when the server is already on. Run with pythonw.exe so no console window appears.
12-18: the junior's app (Start_Hubae_Server.bat) is checked too; one window lists every server that is off.
"""
import ctypes
from datetime import datetime
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
LOG = ROOT / 'data' / 'logs' / 'server.log'  # this computer only (not in Git)
YES, YES_NO, QUESTION, TOPMOST = 6, 0x04, 0x20, 0x40000
# (name in the window and log, port, start file)
APPS = (('우진님 앱', 8506, 'Start_Server.bat'),
        ('후배 앱', 8507, 'Start_Hubae_Server.bat'))


def server_on(port=8506):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def note(line):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as log:
        log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 로그인 확인: {line}\n")


def start(file):
    """Its own minimized window, like starting the .bat by hand (close that window to stop)."""
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7  # SW_SHOWMINNOACTIVE
    subprocess.Popen(['cmd', '/c', str(ROOT / file)], cwd=ROOT, startupinfo=info,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


def main():
    if '--now' not in sys.argv:
        time.sleep(20)  # let Windows finish starting (and a server that is already starting come up)
    off = [app for app in APPS if not server_on(app[1])]
    if not off:
        note('서버 켜져 있음 (' + ', '.join(name for name, _, _ in APPS) + ')')
        return
    names = ', '.join(name for name, _, _ in off)
    answer = ctypes.windll.user32.MessageBoxW(
        None, f'꺼져 있는 서버를 켤까요?\n\n꺼져 있음: {names}', 'AI 일정 관리', YES_NO | QUESTION | TOPMOST)
    note(f'서버 꺼져 있음({names}) → ' + ('켜기' if answer == YES else '켜지 않음'))
    if answer == YES:
        for _, _, file in off:
            start(file)


if __name__ == '__main__':
    main()
