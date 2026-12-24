"""One decorated diary page per date, for the beta (web API only). Call these with the device active.

A page never touches the schedule: the day's schedule is read each time, and every line of it is a sticker whose
place and look the page may keep ('event' items, by the line's id). Positions are fractions of
the page, so a page looks the same on every screen. Stickers and backgrounds come from two list files next to the
pictures (web/public/images/stickers and backgrounds), so new ones need no code. "dark" on a background: new text starts white.
"""
from datetime import date
import json
import re
import sqlite3

from agent.navigation import day_label
from agent.readers import AgentError, _date, _session_query
from config import ROOT
from database import device_scope
from database.connection import db, korea_now
from services.calendar import format_session_interval

IMAGES = ROOT / 'web' / 'public' / 'images'
MAX_DAYS = 62
MAX_DRAWN = 40_000  # numbers in all lines of a page, about 200 KB (web/lib/drawing.ts stops there too)
_ID = re.compile(r'[a-z0-9-]{1,40}')
_FILE = re.compile(r'[\w-]{1,80}\.(svg|png|webp|jpg)')
_lists = {}  # kind -> (modified, entries): the last list that could be read

SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS diary_pages (
     day TEXT PRIMARY KEY, background TEXT NOT NULL, content TEXT NOT NULL, version INTEGER NOT NULL,
     created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )''',
    # What was finished and which days have a diary, for the character that comes later. Nothing reads it yet.
    '''CREATE TABLE IF NOT EXISTS activity_log (
     kind TEXT NOT NULL, ref TEXT NOT NULL, day TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (kind, ref, day)
    )''',
    # Triggers, because a to-do is finished in several places (cards, the chat, 되돌리기).
    '''CREATE TRIGGER IF NOT EXISTS log_todo_done AFTER UPDATE OF progress ON todo
     WHEN NEW.progress='완료' AND COALESCE(OLD.progress,'')!='완료' BEGIN
     INSERT OR IGNORE INTO activity_log VALUES ('done', NEW.id, date('now','+9 hours'), datetime('now','+9 hours')); END''',
    '''CREATE TRIGGER IF NOT EXISTS log_todo_reopened AFTER UPDATE OF progress ON todo
     WHEN OLD.progress='완료' AND COALESCE(NEW.progress,'')!='완료' BEGIN
     DELETE FROM activity_log WHERE kind='done' AND ref=CAST(NEW.id AS TEXT)
     AND day=(SELECT MAX(day) FROM activity_log WHERE kind='done' AND ref=CAST(NEW.id AS TEXT)); END''',
)


class Conflict(Exception):
    """Another window saved this page after the sender last read it."""


def prepare(store):
    """Add the diary's tables to a device's DB. A DB that already has schedules is copied next to itself first."""
    connection = store.db
    names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if {'diary_pages', 'activity_log'} <= names or 'todo' not in names:
        return
    backup = store.folder / 'before-diary.db'
    if not backup.exists():
        unfinished = store.folder / 'before-diary.part'
        unfinished.unlink(missing_ok=True)
        copy = device_scope.connect(unfinished, create=True)
        try:
            connection.backup(copy)
        finally:
            copy.close()
        unfinished.replace(backup)
    connection.execute('BEGIN IMMEDIATE')
    try:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise


def _list(kind):
    path = IMAGES / kind / 'list.json'
    known = _lists.get(kind)
    try:
        modified = path.stat().st_mtime_ns
        if known and known[0] == modified:
            return known[1]
        entries = [{'id': e['id'], 'name': str(e['name'])[:40], 'file': e['file'], 'dark': bool(e.get('dark'))}
                   for e in json.loads(path.read_text(encoding='utf-8-sig'))
                   if _ID.fullmatch(e['id']) and _FILE.fullmatch(e['file']) and (path.parent / e['file']).is_file()]
    except (OSError, ValueError, KeyError, TypeError):
        entries = known[1] if known else []
        modified = known[0] if known else None
    if not entries:
        raise AgentError('스티커와 배경 목록을 읽지 못했어요.')
    if modified is not None:
        _lists[kind] = (modified, entries)
    return entries


def catalog():
    return {'stickers': _list('stickers'), 'backgrounds': _list('backgrounds')}


def _row(day):
    return db.execute('SELECT * FROM diary_pages WHERE day=?', (day,)).fetchone()


def _page(row):
    # Pages of the first evening (12-23) also have a 'schedule' box, which became one sticker per line.
    return {'background': row['background'], 'items': json.loads(row['content'])['items']}


def _schedule(day):
    """The day's schedule as lines to read; there is no way from here to change it."""
    rows = [row for row in _session_query(day, day, include_completed=True, include_overlaps=True) if not row['canceled']]
    lines = [{'id': f"s{row['id']}", 'when': format_session_interval(row), 'title': row['title'] or '', 'domain': row['domain'] or '',
              'done': row['progress'] == '완료'} for row in rows]
    shown = {row['todo_id'] for row in rows}
    lines += [{'id': f"t{row['id']}", 'when': '마감', 'title': row['title'] or '', 'domain': row['domain'] or '', 'done': row['progress'] == '완료'}
              for row in db.execute('SELECT * FROM todo WHERE canceled=0 AND deadline=? ORDER BY id', (day,))
              if row['id'] not in shown]
    return lines


def read(value):
    day = _date(value)
    row = _row(day)
    return {'date': day, 'title': day_label(date.fromisoformat(day)), 'version': row['version'] if row else 0,
            'page': _page(row) if row else None, 'schedule': _schedule(day)}


def _decorated(page):
    return bool(page['items']) or page['background'] != _list('backgrounds')[0]['id']


def marks(start, end):
    """The decorated days of a month, each with a sticker of its page to show in the calendar."""
    start, end = _date(start), _date(end)
    if not 0 <= (date.fromisoformat(end) - date.fromisoformat(start)).days < MAX_DAYS:
        raise AgentError(f'기간은 시작일부터 {MAX_DAYS}일 안으로 골라 주세요.')
    days = []
    for row in db.execute('SELECT * FROM diary_pages WHERE day BETWEEN ? AND ? ORDER BY day', (start, end)):
        page = _page(row)
        if _decorated(page):
            days.append({'day': row['day'], 'sticker': next((i['name'] for i in page['items'] if i['kind'] == 'sticker'), '')})
    return {'days': days}


def save(value, version, page):
    """Save the whole page. version: the one the sender last read (0 for a new page); an older one is refused."""
    day = _date(value)
    row = _row(day)
    old = _page(row) if row else None
    if row and page == old:
        return {'version': row['version']}  # the answer to an earlier try was lost
    if version != (row['version'] if row else 0):
        raise Conflict
    # A picture taken off the list may stay on the pages that already have it.
    used = {i['name'] for i in old['items'] if i['kind'] == 'sticker'} if old else set()
    if page['background'] not in {e['id'] for e in _list('backgrounds')} | ({old['background']} if old else set()):
        raise AgentError('없는 배경이에요. 다른 배경을 골라 주세요.')
    if not {i['name'] for i in page['items'] if i['kind'] == 'sticker'} <= {e['id'] for e in _list('stickers')} | used:
        raise AgentError('없는 스티커가 있어요. 그 스티커를 지우고 다시 해 주세요.')
    if len({i['id'] for i in page['items']}) != len(page['items']):
        raise AgentError('페이지를 저장하지 못했어요. 다시 열어 주세요.')
    lines = [line['p'] for i in page['items'] if i['kind'] == 'drawing' for line in i['strokes']]
    if any(len(line) % 2 for line in lines):
        raise AgentError('그림을 저장하지 못했어요. 다시 열어 주세요.')
    if sum(map(len, lines)) > MAX_DRAWN:
        raise AgentError('그림이 너무 많아요. 조금 지우고 다시 해 주세요.')
    now = korea_now().replace(tzinfo=None).isoformat(timespec='seconds')
    content = {'items': page['items']}
    if row and 'schedule' in (before := json.loads(row['content'])):
        content['schedule'] = before['schedule']  # not used any more, but nothing of an old page is thrown away
    with db:
        db.execute('''INSERT INTO diary_pages VALUES (?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET
            background=excluded.background, content=excluded.content, version=excluded.version, updated_at=excluded.updated_at''',
                   (day, page['background'], json.dumps(content, ensure_ascii=False), version + 1, now, now))
        if _decorated(page):
            db.execute("INSERT OR IGNORE INTO activity_log VALUES ('diary',?,?,?)", (day, day, now))
        else:
            db.execute("DELETE FROM activity_log WHERE kind='diary' AND ref=?", (day,))
    return {'version': version + 1}
