"""Plan deadline changes against confirmed sessions without writing to SQLite."""
from datetime import datetime, time, timedelta

from agent.readers import AgentError
from database.connection import WEEKDAY_NAMES, db, korea_now
from services.legacy import recurring_blocks, session_rows


def _start(row):
    return datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")


def overdue_sessions(todo, changes):
    deadline = changes.get('deadline', todo['deadline'])
    if not deadline:
        return None, []
    clock = changes.get('deadline_time', todo['deadline_time']) or '23:59'
    cutoff = datetime.fromisoformat(f'{deadline}T{clock}')
    return cutoff, [s for s in session_rows(todo['id'])
                    if _start(s) + timedelta(minutes=s['minutes']) > cutoff]


def _free_start(day, preferred, duration, earliest, latest_end, blocks, location, travel, pack_latest):
    """Choose the nearest start to the original clock in a free interval on this day."""
    midnight = datetime.combine(day, time())
    # Keep the original clock available for early/late sessions. Other proposals
    # use the same daytime window as the existing automatic scheduler.
    lo = max(earliest, min(preferred, midnight + timedelta(hours=9)))
    hi = min(latest_end, max(preferred + duration, midnight + timedelta(hours=23)))
    options = []

    def consider(left, right):
        if right - left >= duration:
            options.append(right - duration if pack_latest else max(left, min(preferred, right - duration)))

    busy = []
    for start, end, other_location in blocks:
        if start.date() == day and location and other_location and location != other_location:
            start -= travel.get((location, other_location), timedelta())
            end += travel.get((other_location, location), timedelta())
        if start < hi and end > lo:
            busy.append((start, end))
    for start, end in sorted(busy):
        consider(lo, min(start, hi))
        lo = max(lo, end)
    consider(lo, hi)
    if not options:
        return None
    return max(options) if pack_latest else min(options, key=lambda t: (abs(t - preferred), t))


def _candidate_days(preferred, earliest, latest):
    if latest < earliest:
        return
    yield preferred
    day = latest
    while day >= earliest:
        if day != preferred:
            yield day
        day -= timedelta(days=1)


def plan_deadline(todo, changes):
    cutoff, late = overdue_sessions(todo, changes)
    if not late:
        return []
    if todo['progress'] == '완료':
        raise AgentError('이미 완료한 TODO의 수행 기록은 자동으로 옮길 수 없어. 마감일을 다시 확인해 줘.')
    now = korea_now().replace(tzinfo=None)
    earliest = now.replace(second=0, microsecond=0)
    if earliest < now:
        earliest += timedelta(minutes=1)
    for s in late:
        if s['fixed'] or str(todo['fixed']) in ('1', 'True'):
            raise AgentError(f"고정된 회차 ID:{s['id']} ({s['work_date']} {s['start_time']})가 "
                             '새 마감 뒤에 끝나. 이 회차가 끝난 뒤의 마감일을 선택해 줘.')
        if _start(s) <= now:
            raise AgentError(f"이미 시작한 회차 ID:{s['id']}는 옮길 수 없어. 마감일을 다시 확인해 줘.")
    ids = {s['id'] for s in late}
    rows = db.execute("""SELECT s.*, t.location AS todo_location FROM work_sessions s JOIN todo t ON t.id=s.todo_id
        WHERE t.canceled=0 AND t.progress!='완료' AND s.work_date<=?
        AND (s.work_date>=? OR s.minutes>1440)""",
                      (cutoff.date().isoformat(), (now.date() - timedelta(days=1)).isoformat()))
    # UI 8단계: a session without its own place is at its TODO's 기본 장소.
    blocks = [(_start(s), _start(s) + timedelta(minutes=s['minutes']), s['location'] or s['todo_location'] or '')
              for s in rows if s['id'] not in ids]
    repeats = db.execute("""SELECT * FROM todo t WHERE canceled=0 AND progress!='완료'
        AND periodicity IN ('매일','매주') AND start_time!=''
        AND NOT EXISTS (SELECT 1 FROM work_sessions s WHERE s.todo_id=t.id)""").fetchall()
    travel = {(r['origin'], r['destination']): timedelta(minutes=r['minutes'])
              for r in db.execute('SELECT * FROM travel_times')}
    for pack_latest in (False, True):
        moves = _place_sessions(todo, late, cutoff, earliest, blocks.copy(), repeats, travel, pack_latest)
        if moves:
            return moves
    raise AgentError('새 마감 전에 모든 수행 회차를 배치할 빈 시간을 찾지 못했어. '
                     '마감을 늦추거나 다른 회차의 시간을 조정해 줘.')


def _place_sessions(todo, late, cutoff, earliest, blocks, repeats, travel, pack_latest):
    place = lambda s: s['location'] or todo['location'] or ''  # noqa: E731
    shift = max(0, (_start(late[-1]).date() - cutoff.date()).days)
    moves = []
    latest_end = cutoff
    for s in reversed(late):
        original = _start(s)
        duration = timedelta(minutes=s['minutes'])
        if duration <= timedelta():
            raise AgentError(f"회차 ID:{s['id']}의 소요 시간을 먼저 확인해 줘.")
        preferred_day = min(latest_end.date(), max(earliest.date(), original.date() - timedelta(days=shift)))
        if pack_latest:
            preferred_day = latest_end.date()
        for day in _candidate_days(preferred_day, earliest.date(), latest_end.date()):
            if todo['work_pattern'] != '특정 요일' or WEEKDAY_NAMES[day.weekday()] in (todo['pattern_weekdays'] or ''):
                virtual = []
                for d in (day - timedelta(days=1), day, day + timedelta(days=1)):
                    midnight = datetime.combine(d, time())
                    virtual.extend((midnight + timedelta(minutes=b['start']), midnight + timedelta(minutes=b['end']),
                                    b['location']) for b in recurring_blocks(d, repeats, todo['id']))
                start = _free_start(day, datetime.combine(day, original.time()), duration,
                                    earliest, latest_end, blocks + virtual, place(s), travel, pack_latest)
                if start is not None:
                    blocks.append((start, start + duration, place(s)))
                    moves.append({'session_id': s['id'], 'date': start.date().isoformat(),
                                  'time': start.strftime('%H:%M')})
                    latest_end = start
                    break
        else:
            return []
    return list(reversed(moves))
