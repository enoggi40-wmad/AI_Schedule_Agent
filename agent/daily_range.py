"""Edit the boundaries of a saved daily TODO while preserving individual occurrences."""
from datetime import date, datetime, timedelta

from agent.readers import AgentError, _date, _int, _time
from database.connection import db, korea_now
from services.legacy import session_collision, session_rows, session_valid


def is_daily(todo):
    return todo['work_pattern'] == '매일' or todo['periodicity'] == '매일'


def plan_range(todo, rows, start, end):
    if not is_daily(todo) or todo['progress'] == '완료':
        raise AgentError('진행 중인 매일 반복 TODO의 기간을 선택해 줘.')
    start, end = date.fromisoformat(_date(start)), date.fromisoformat(_date(end))
    if end < start or (end - start).days >= 60:
        raise AgentError('반복 종료일은 시작일 이후 또는 같은 날로, 기간은 최대 60일로 골라 줘.')
    try:
        begins = [datetime.fromisoformat(f"{r['work_date']}T{r['start_time']}") for r in rows]
    except (ValueError, TypeError) as exc:
        raise AgentError('기존 회차의 날짜와 시작 시각을 먼저 확인해 줘.') from exc
    old_days = [value.date() for value in begins]
    lower, upper = (min(old_days), max(old_days)) if rows else (None, None)
    removed = [r for r, day in zip(rows, old_days) if not start <= day <= end]
    now = korea_now().replace(tzinfo=None)
    for row, begins_at in zip(rows, begins):
        if not start <= begins_at.date() <= end and (
                row['fixed'] or str(todo['fixed']) in ('1', 'True') or begins_at <= now):
            raise AgentError(f"이미 시작했거나 고정된 회차 ID {row['id']}를 기간에서 제외할 수 없어.")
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
            raise AgentError(f'{day} · {reason}')
        conflict, reason = session_collision(str(day), clock, minutes, location, todo['id'], exclude_session_ids=excluded)
        if conflict:
            raise AgentError(f"{day} · {conflict['title']} 일정과 겹쳐 ({reason}).")
        added.append((str(day), clock, minutes, location, int(str(todo['fixed']) in ('1', 'True'))))
    if not removed and not added:
        raise AgentError('바뀐 반복 회차가 없어.')
    return {'removed': removed, 'added': added}


def apply_range(todo, args):
    rows = [dict(r) for r in session_rows(todo['id'])]
    if rows != args['before'] or plan_range(todo, rows, args['start'], args['end']) != args['plan']:
        raise AgentError('화면을 연 뒤 반복 회차가 바뀌었어. 최신 목록을 다시 확인해 줘.')
    plan = args['plan']
    for row in plan['removed']:
        if db.execute('DELETE FROM work_sessions WHERE todo_id=? AND id=?', (todo['id'], row['id'])).rowcount != 1:
            raise AgentError('제외할 회차가 바뀌었어.')
    removed_ids = {row['id'] for row in plan['removed']}
    expected_ids = {row['id'] for row in rows} - removed_ids
    for values in plan['added']:
        cur = db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                         (todo['id'], *values))
        saved = db.execute('SELECT work_date,start_time,minutes,location,fixed FROM work_sessions WHERE todo_id=? AND id=?',
                           (todo['id'], cur.lastrowid)).fetchone()
        if cur.rowcount != 1 or not saved or tuple(saved) != tuple(values):
            raise AgentError('반복 회차를 저장하지 못해 변경을 되돌렸어.')
        expected_ids.add(cur.lastrowid)
    if {row['id'] for row in session_rows(todo['id'])} != expected_ids:
        raise AgentError('반복 회차 구성이 달라서 변경을 되돌렸어.')
