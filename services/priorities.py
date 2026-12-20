"""4단계: the three things to do first today, with a reason a first-time user can read.

Each active TODO gets points that are simply added up (no multiplying):

  마감         지났음 +50 · 오늘 +40 · 내일 +30 · 2~6일 안 +15
  오늘 일정    지금 하는 시간 +25 · 아직 시작 전 +20 (2시간 안에 시작하면 +10 더)
  중요         앱의 '중요' 표시(고정, 또는 공부·진로 분류에 1시간 이상) +10
  진행 중      이미 시작한 할 일 +5
  남은 양      세부 할 일이 하나만 남음 +5

Order (stage 1, 12-15: follow the timetable): what is on now, then the best TODO with no time booked
today (to do in the free time before the next session), then the next session, then the rest by points.
The chat answer starts with one line about now and next: '지금은 비어 있어요. 다음 일정은 18:00
‘저녁’이에요. 그 전까지 ‘졸업 작품 평가 준비’를 하면 좋아요.'

Only TODOs with a deadline within the week or a session still ahead today count. A TODO due in 2~6 days
that has no session left today but is already booked on a later day before its deadline is left out:
the user planned it for then. Due today, tomorrow or overdue, it stays. Not booked at all, the reason
says so: '마감이 12월 13일(일)인데 아직 시간을 안 잡았어요'. Ties: earlier deadline,
then earlier start today, then the earlier registration. The same data always gives the same three.
Reading only: nothing here writes to the database.
"""
from datetime import date, datetime, timedelta

from database.connection import db, korea_now
from services.todo_details import checklist

WEEKDAYS = '월화수목금토일'
_IMPORTANT_DOMAINS = ('Class Study', 'Careers')


def _day_name(value, today):
    gap = (value - today).days
    return {0: '오늘', 1: '내일', 2: '모레'}.get(gap) or f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'


def _ago(minutes):
    if minutes < 60:
        return f'{minutes}분 뒤'
    hours, rest = divmod(minutes, 60)
    return f'{hours}시간 뒤' if not rest else f'{hours}시간 {rest}분 뒤'


def _important(todo, session):
    if str(todo['fixed']) in ('1', 'True') or (session and str(session['fixed']) in ('1', 'True')):
        return True
    minutes = session['minutes'] if session else todo['minutes']
    return todo['domain'] in _IMPORTANT_DOMAINS and int(minutes or 0) >= 60


def _until(end, now):
    return f"{end:%H:%M}" if end.date() == now.date() else f"내일 {end:%H:%M}"


def score_todo(todo, sessions, now, later_days=(), state=None):
    """(points, reasons, sort key) for one TODO; points 0 means it is not urgent today.

    state, a dict, receives 'session' (the session on now or next today, or None) and 'start'/'end'.

    later_days: ISO dates after today on which the TODO is already booked.
    """
    today = now.date()
    points, reasons = 0, []  # reasons: (points, text)
    urgent = False
    deadline = None
    if todo['deadline']:
        try:
            deadline = date.fromisoformat(todo['deadline'])
        except ValueError:
            deadline = None
    if deadline:
        gap = (deadline - today).days
        if gap < 0:
            reasons.append((50, f'마감이 지났어요 ({deadline.month}월 {deadline.day}일)'))
        elif gap <= 6:
            value = 40 if gap == 0 else 30 if gap == 1 else 15
            reasons.append((value, f'마감이 {_day_name(deadline, today)}이에요'))
        urgent = gap <= 6
    start_key = '99:99'
    session = None
    for row in sorted(sessions, key=lambda s: s['start_time']):
        start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        end = start + timedelta(minutes=int(row['minutes'] or 0))
        if start <= now < end:
            reasons.append((25, f"지금 할 시간이에요 (~{_until(end, now)})"))
        elif now < start and row['work_date'] == today.isoformat():
            wait = int((start - now).total_seconds() // 60)
            soon = wait <= 120
            reasons.append((20 + (10 if soon else 0),
                            f"오늘 {row['start_time']}에 잡혀 있어요" + (f' ({_ago(wait)})' if soon else '')))
        else:
            continue
        session, start_key, urgent = row, row['start_time'], True
        if state is not None:
            state.update(session=dict(row), start=start, end=end)
        break
    if not urgent:
        return 0, [], None
    if session is None and deadline:
        gap = (deadline - today).days
        booked = any(day <= deadline.isoformat() for day in later_days)
        if gap >= 2 and booked:
            return 0, [], None  # Booked for a later day before the deadline: not today's job.
        if not booked:
            when = (f'마감이 지났는데({deadline.month}월 {deadline.day}일)' if gap < 0
                    else f'마감이 {_day_name(deadline, today)}인데')
            reasons[0] = (reasons[0][0], when + ' 아직 시간을 안 잡았어요')
    if _important(todo, session):
        reasons.append((10, '중요한 일이에요'))
    if todo['progress'] == '진행 중':
        reasons.append((5, '이미 시작한 일이에요'))
    try:
        items = checklist(todo)
    except ValueError:
        items = []
    left = [item for item in items if item.get('progress') != '완료']
    if len(items) > 1 and len(left) == 1:
        reasons.append((5, f'세부 할 일 {len(items)}개 중 1개 남았어요'))
    points = sum(value for value, _ in reasons)
    reasons.sort(key=lambda pair: -pair[0])
    key = (-points, todo['deadline'] or '9999-12-31', start_key, todo['id'])
    return points, [text for _, text in reasons], key


def top_three(now=None, *, limit=3):
    """The TODOs to do first today, highest points first: [{'todo', 'points', 'reasons'}]."""
    now = (now or korea_now()).replace(tzinfo=None)
    today = now.date().isoformat()
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    todos = db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료'").fetchall()
    sessions, later = {}, {}
    # Yesterday's rows too: a session from 23:00 to 01:00 is still on after midnight.
    for row in db.execute('SELECT * FROM work_sessions WHERE work_date IN (?,?) ORDER BY work_date',
                          (yesterday, today)).fetchall():
        sessions.setdefault(row['todo_id'], []).append(row)
    for row in db.execute('SELECT todo_id, work_date FROM work_sessions WHERE work_date>?', (today,)).fetchall():
        later.setdefault(row['todo_id'], []).append(row['work_date'])
    ranked = []
    for todo in todos:
        state = {'session': None}
        points, reasons, key = score_todo(todo, sessions.get(todo['id'], []), now, later.get(todo['id'], ()), state)
        if points:
            ranked.append((key, {'todo': dict(todo), 'points': points, 'reasons': reasons, **state}))
    ranked.sort(key=lambda pair: pair[0])
    items = [item for _, item in ranked]
    on_now = [item for item in items if item['session'] and item['start'] <= now]
    ahead = sorted((item for item in items if item['session'] and item['start'] > now), key=lambda i: i['start'])
    free = [item for item in items if not item['session']]
    # Now, then one job for the free time, then the next session, then the rest by points.
    first = on_now + free[:1] + ahead[:1]
    return (first + [item for item in items if item not in first])[:limit]


def now_line(now=None, items=None):
    """'지금은 비어 있어요. 다음 일정은 18:00 ‘저녁’이에요 (3시간 뒤). 그 전까지 ‘…’를 하면 좋아요.'"""
    now = (now or korea_now()).replace(tzinfo=None)
    every = top_three(now, limit=1000)
    items = every[:3] if items is None else items
    on_now = [item for item in every if item['session'] and item['start'] <= now]
    ahead = sorted((item for item in every if item['session'] and item['start'] > now), key=lambda i: i['start'])
    free = next((item for item in items if not item['session']), None)
    if on_now:
        item = on_now[0]
        return f"지금은 ‘{item['todo']['title']}’ 할 시간이에요 (~{_until(item['end'], now)})."
    line = '지금은 비어 있어요.'
    if ahead:
        item = ahead[0]
        wait = int((item['start'] - now).total_seconds() // 60)
        line += f" 다음 일정은 {item['start']:%H:%M} ‘{item['todo']['title']}’이에요 ({_ago(wait)})."
        if free:
            line += f" 그 전까지 ‘{free['todo']['title']}’{_object(free['todo']['title'])} 하면 좋아요."
    else:
        line += ' 오늘 남은 일정은 없어요.'
        if free:
            line += f" 지금 ‘{free['todo']['title']}’{_object(free['todo']['title'])} 하면 좋아요."
    return line


def _object(word):
    code = ord(str(word or ' ').rstrip()[-1:] or ' ') - 0xAC00
    return '을' if 0 <= code < 11172 and code % 28 else '를'


def had_sessions_today(now=None):
    today = (now or korea_now()).date().isoformat()
    return bool(db.execute('SELECT 1 FROM work_sessions s JOIN todo t ON t.id=s.todo_id '
                           'WHERE s.work_date=? AND t.canceled=0 LIMIT 1', (today,)).fetchone())


def empty_message(now=None):
    if had_sessions_today(now):
        return '오늘 남은 일정이 없고 급한 마감도 없어요. 오늘 할 일은 다 했어요.'
    return '오늘 먼저 할 일이 없어요. 오늘 잡힌 일정도, 이번 주 마감도 없어요.'


def recommend_text(now=None):
    """The chat answer: the same three as the 일정 screen, one line each."""
    items = top_three(now)
    if not items:
        return empty_message(now)
    # UI 5단계: two or three sentences; the reasons are on the 일정 screen's 먼저 할 일 card.
    first = items[0]
    title = first['todo']['title']
    head = now_line(now, items)
    if len(items) == 1:
        text = f"먼저 할 일은 ‘{title}’{'이에요' if _object(title) == '을' else '예요'}."
        if first['reasons'] and f'‘{title}’' not in head:  # not twice: '지금은 ‘DB공부’ 할 시간이에요' said it
            # 12-18: the model's line when the 일정 screen already has it (the chat never waits for the model).
            from services.priority_reasons import reasons
            line = reasons(items, (now or korea_now()).date().isoformat(), ask=False)[0]
            text += ' ' + line.rstrip('.') + '.'
    else:
        names = ', '.join('‘' + item['todo']['title'] + '’' for item in items)
        text = f'먼저 할 일은 {names} 순서예요.'
    return head + ' ' + text
