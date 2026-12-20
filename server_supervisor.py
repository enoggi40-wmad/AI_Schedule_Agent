"""Keep the app running: start Streamlit, write its output to a log file, and start it again if it stops.

The log stays on this computer (data/logs/ is not in Git): when it stopped, its exit code and the last
lines it printed. Nothing is shown in the app. Close this window (or Ctrl+C) to stop for good.
"""
from datetime import datetime
from pathlib import Path
import socket
import subprocess
import sys
import time

from config import DATA_DIR, PORT

ROOT = Path(__file__).resolve().parent
LOG = DATA_DIR / 'logs' / 'server.log'  # the other person's app (AI_SCHEDULE_INSTANCE) logs in its own folder
MAX_LOG = 5 * 1024 * 1024  # then the old log becomes server.log.1
COMMAND = [sys.executable, '-m', 'streamlit', 'run', 'app.py',
           '--server.address', '127.0.0.1', '--server.port', str(PORT), '--server.headless', 'true']
QUICK = 60  # a run shorter than this counts as a crash at start
WAITS = (5, 15, 60, 300)  # seconds before the next try after 1, 2, 3, 4+ quick crashes in a row


def note(line):
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    text = f'[{stamp}] {line}'
    print(text, flush=True)
    with LOG.open('a', encoding='utf-8') as log:
        log.write(text + '\n')


def rotate():
    if LOG.exists() and LOG.stat().st_size > MAX_LOG:
        LOG.replace(LOG.with_name('server.log.1'))


def run_once():
    """Run Streamlit until it stops; its output goes to the screen and the log. Returns its exit code."""
    with subprocess.Popen(COMMAND, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, text=True, encoding='utf-8', errors='replace') as app:
        with LOG.open('a', encoding='utf-8') as log:
            for line in app.stdout:
                print(line, end='', flush=True)
                log.write(line)
                log.flush()
        return app.wait()


def port_busy(port=PORT):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if port_busy():  # one server only: a second Start_Server.bat leaves the running one alone
        note('이미 서버가 켜져 있어서 새로 켜지 않음')
        return
    quick = 0
    while True:
        rotate()
        note('서버 시작')
        started = time.monotonic()
        try:
            code = run_once()
        except KeyboardInterrupt:
            note('서버 종료(사용자가 멈춤)')
            return
        except OSError as exc:
            code = f'시작 실패: {exc}'
        lasted = time.monotonic() - started
        quick = quick + 1 if lasted < QUICK else 0
        wait = WAITS[min(quick, len(WAITS)) - 1] if quick else WAITS[0]
        note(f'서버가 멈춤(종료 코드 {code}, {int(lasted)}초 동안 실행). {wait}초 뒤 다시 시작')
        try:
            time.sleep(wait)
        except KeyboardInterrupt:
            note('서버 종료(사용자가 멈춤)')
            return


if __name__ == '__main__':
    main()
