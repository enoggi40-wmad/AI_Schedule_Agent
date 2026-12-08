"""Edit the boundaries of a saved daily TODO while preserving individual occurrences.

Sessions that already started stay as records: a new period applies only to sessions still ahead.
Messages name days ('12월 1일(화) 20:00'), never session IDs.
"""
from datetime import date, datetime, timedelta

from agent.readers import AgentError, _date, _int, _time
from database.connection import db, korea_now
from services.legacy import session_collision, session_rows, session_valid

WEEKDAYS = '월화수목금토일'


def is_daily(todo):
    return todo['work_pattern'] == '매일' or todo['periodicity'] == '매일'


def day_text(value):
    """'12월 1일(화)'."""
    value = date.fromisoformat(value) if isinstance(value, str) else value
    return f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'


def session_text(row):
    """'12월 1일(화) 20:00'."""
    return f"{day_text(row['work_date'])} {row['start_time']}"


def plan_range(todo, rows, start, end):
    """What a new period changes: removed (future sessions outside it), kept (started ones), added."""
    if not is_daily(todo) or todo['progress'] == '완료':
        raise AgentError('매일 반복하는 할 일 중 아직 끝나지 않은 것만 기간을 바꿀 수 있어요.')
    start, end = date.fromisoformat(_date(start)), date.fromisoformat(_date(end))
    if end < start or (end - start).days >= 60:
        raise AgentError('반복 종료일은 시작일과 같거나 뒤로, 기간은 60일 안으로 골라 주세요.')
    try:
        begins = [datetime.fromisoformat(f"{r['work_date']}T{r['start_time']}") for r in rows]
    except (ValueError, TypeError) as exc:
        raise AgentError('저장된 일정의 날짜나 시작 시각이 올바르지 않아요. 수행 일정에서 먼저 확인해 주세요.') from exc
    old_days = [value.date() for value in begins]
    lower, upper = (min(old_days), max(old_days)) if rows else (None, None)
    now = korea_now().replace(tzinfo=None)
    removed, kept = [], []
    for row, begins_at in zip(rows, begins):
        if start <= begins_at.date() <= end:
            continue
        if begins_at <= now:
            kept.append(row)  # Already started or over: a record, not something to delete.
        elif row['fixed'] or str(todo['fixed']) in ('1', 'True'):
            raise AgentError(f'{session_text(row)} 일정은 고정돼 있어서 기간에서 뺄 수 없어요. '
                             '수행 일정에서 고정을 먼저 풀어 주세요.')
        else:
            removed.append(row)
    excluded = {r['id'] for r in removed}
    added = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        if rows and lower <= day <= upper and (day in old_days or day not in (start, end)):
            continue  # Preserve skipped days and previously customized occurrences.
        template = (rows[0] if day < lower else rows[-1]) if rows else {}
        clock = _time(todo['start_time'] or template.get('start_time'))
        minutes = _int(todo['daily_minutes'] or todo['minutes'] or template.get('minutes'), '소요 시간', 1, 1440)
        location = todo['location'] or ''
        ok, reason = session_valid(str(day), clock, minutes, todo['deadline'], todo['deadline_time'])
        if not ok:
            raise AgentError(f'{day_text(day)} 일정을 만들 수 없어요: {reason}')
        conflict, reason = session_collision(str(day), clock, minutes, location, todo['id'], exclude_session_ids=excluded)
        if conflict:
            raise AgentError(f"{day_text(day)} {clock}에 ‘{conflict['title']}’ 일정과 겹쳐요 ({reason}).")
        added.append((str(day), clock, minutes, location, int(str(todo['fixed']) in ('1', 'True'))))
    if not removed and not added:
        raise AgentError('바뀌는 일정이 없어요. 이미 지난 일정은 기록으로 그대로 남아요.' if kept
                         else '바뀌는 일정이 없어요.')
    return {'removed': removed, 'added': added, 'kept': kept}


def apply_range(todo, args):
    rows = [dict(r) for r in session_rows(todo['id'])]
    if rows != args['before'] or plan_range(todo, rows, args['start'], args['end']) != args['plan']:
        raise AgentError('화면을 연 뒤 일정이 바뀌었어요. 다시 열어서 확인해 주세요.')
    plan = args['plan']
    for row in plan['removed']:
        if db.execute('DELETE FROM work_sessions WHERE todo_id=? AND id=?', (todo['id'], row['id'])).rowcount != 1:
            raise AgentError('뺄 일정이 그사이 바뀌었어요. 다시 열어서 확인해 주세요.')
    removed_ids = {row['id'] for row in plan['removed']}
    expected_ids = {row['id'] for row in rows} - removed_ids
    for values in plan['added']:
        cur = db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                         (todo['id'], *values))
        saved = db.execute('SELECT work_date,start_time,minutes,location,fixed FROM work_sessions WHERE todo_id=? AND id=?',
                           (todo['id'], cur.lastrowid)).fetchone()
        if cur.rowcount != 1 or not saved or tuple(saved) != tuple(values):
            raise AgentError('일정을 저장하지 못해 변경을 되돌렸어요.')
        expected_ids.add(cur.lastrowid)
    if {row['id'] for row in session_rows(todo['id'])} != expected_ids:
        raise AgentError('일정 구성이 예상과 달라서 변경을 되돌렸어요.')
