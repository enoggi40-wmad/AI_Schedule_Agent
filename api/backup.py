"""Copies of every user's database, at each server start and once a day while it runs.

They go to a folder outside the project (AI_Schedule_Backups in the user's folder), one folder per time, and are
checked before they count. Same computer, so they do not help when the computer itself is lost.

python -m api.backup                      copy now
python -m api.backup list                 the copies there are
python -m api.backup restore 이름          put one back (stop the beta first); what was there is kept beside it
"""
from contextlib import closing
from datetime import datetime, timedelta
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import threading

import api  # noqa: F401
from api import access, devices
from database import device_scope

TARGET = Path(os.environ.get('TODO_AGENT_BACKUPS') or Path.home() / 'AI_Schedule_Backups')
KEEP_DAYS = 14
_NAME = re.compile(r'\d{4}-\d\d-\d\d_\d{6}')
log = logging.getLogger('uvicorn.error')


def copy(source, target):
    """A whole copy even while the server writes (SQLite's own backup), read back and checked."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(device_scope.connect(source)) as old, closing(device_scope.connect(target, create=True)) as new:
        old.backup(new)
        found = new.execute('PRAGMA integrity_check').fetchone()[0]
    if found != 'ok':
        raise OSError(f'backup is damaged: {found[:80]}')


def run(target=None, now=None):
    """One backup. It gets its real name only when every copy is good; old ones go only after that."""
    target, now = target or TARGET, now or datetime.now()
    target.mkdir(parents=True, exist_ok=True)
    done = target / now.strftime('%Y-%m-%d_%H%M%S')
    part = target / (done.name + '.part')
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir()
    access.open_invites()  # makes access.db if this is the first start: without it nobody could use a copy
    sources = [folder / 'todo.db' for folder in devices.folders()] + [devices.ROOT / 'access.db']
    for source in sources:
        if source.is_file():
            copy(source, part / source.relative_to(devices.ROOT))
    part.rename(done)
    for old in names(target):
        if datetime.strptime(old[:10], '%Y-%m-%d').date() < now.date() - timedelta(days=KEEP_DAYS):
            shutil.rmtree(target / old, ignore_errors=True)
    return done


def names(target=None):
    target = target or TARGET
    return sorted(d.name for d in target.iterdir() if d.is_dir() and _NAME.fullmatch(d.name)) if target.is_dir() else []


def restore(name, target=None):
    """Put a backup in the place of the current data. The current data is moved aside, never deleted."""
    source = (target or TARGET) / name
    if not _NAME.fullmatch(name) or not source.is_dir():
        raise LookupError(name)
    fresh = devices.ROOT.with_name(devices.ROOT.name + '.restoring')
    shutil.rmtree(fresh, ignore_errors=True)
    for file in source.rglob('*.db'):
        copy(file, fresh / file.relative_to(source))
    aside = devices.ROOT.with_name(f'{devices.ROOT.name}-before-restore-{datetime.now():%Y%m%d%H%M%S}')
    if devices.ROOT.exists():
        devices.ROOT.rename(aside)
    fresh.rename(devices.ROOT)
    return aside


def _daily(stop):
    last = None
    while True:
        today = datetime.now().date()
        if today != last:
            try:
                run()
                last = today
                log.info('backup done')
            except Exception as exc:  # noqa: BLE001 - tried again in an hour; the app itself must go on
                log.error('backup failed: %s', type(exc).__name__)
        if stop.wait(3600):
            return


def start():
    stop = threading.Event()
    threading.Thread(target=_daily, args=(stop,), daemon=True, name='backup').start()
    return stop


def main(args):
    match args:
        case []:
            print('저장했어요:', run())
        case ['list']:
            print('\n'.join(names()) or '아직 백업이 없어요.')
        case ['restore', name]:
            with socket.socket() as probe:
                if probe.connect_ex(('127.0.0.1', int(os.environ.get('TODO_AGENT_API_PORT', '8600')))) == 0:
                    print('베타가 켜져 있어요. 창 두 개를 닫고 다시 해 주세요.')
                    return 1
            try:
                print('되돌렸어요. 바로 전 데이터는 여기에 있어요:', restore(name))
            except LookupError:
                print('그 이름의 백업이 없어요. list로 이름을 확인해 주세요.')
                return 1
        case _:
            print(__doc__)
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
