"""12-18: '오늘 거 다 내일로 미뤄줘' and '이번 주 뭐 미룰 수 있어?'.

request() reads the two days, plan() finds a free time on the new day for each schedule (the same start when
it is free) and returns the edits for one reschedule_plan proposal, which waits for 승인 as before.
"""
from datetime import date, datetime, timedelta
import re

from agent import short_answers as _short
from agent.readers import _session_query
from database.connection import korea_now

_DAY = r'(?:오늘|내일|모레|이번\s*주말|주말|다음\s*주\s*[월화수목금토일]요일|[월화수목금토일]요일|\d{1,2}\s*월\s*\d{1,2}\s*일)'
_BULK = re.compile(rf'^(?P<src>오늘|내일|모레|[월화수목금토일]요일|\d{{1,2}}\s*월\s*\d{{1,2}}\s*일)\s*(?:에\s*)?(?:있는\s*)?'
                   r'(?:거|것|일정|할\s*일|스케줄)?\s*(?:들)?\s*(?:은|는|을|를)?\s*(?:다|전부|모두|싹|싹\s*다|몽땅)\s*'
                   rf'(?P<dst>{_DAY})\s*(?:로|으로)\s*(?:다\s*)?(?:미뤄|옮겨|넘겨|미루|옮기)')
_ASK = re.compile(r'(?:뭐|뭘|어떤\s*거|어떤\s*일정|무엇)\s*(?:를|을)?\s*(?:좀\s*)?(?:미룰|미뤄도|빼도|뺄|옮겨도|옮길)')


def request(text):
    from agent.actions import _user_evidence
    match = _BULK.match(text.strip())
    if not match:
        return None
    src = _user_evidence(match['src'])['date_value']
    dst = _user_evidence(match['dst'])['date_value']
    if not src or not dst or src == dst:
        return None
    return src, dst


def plan(src, dst):
    """(edits, kept) — kept: schedules that stay (fixed, already started) as '‘제목’' strings."""
    now = korea_now().replace(tzinfo=None)
    rows, kept = [], []
    for row in sorted(_session_query(src, src), key=lambda r: r['start_time']):
        start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        if row['fixed'] or start <= now:
            kept.append(f"‘{row['title']}’")
            continue
        rows.append(row)
    if not rows:
        return [], kept
    moving = {r['id'] for r in rows}
    day = date.fromisoformat(dst)
    busy = []
    for r in _session_query(dst, dst):
        if r['id'] in moving:
            continue
        h, m = map(int, r['start_time'].split(':'))
        busy.append((h * 60 + m, h * 60 + m + int(r['minutes'] or 0)))
    edits = []
    for row in rows:
        h, m = map(int, row['start_time'].split(':'))
        length = int(row['minutes'] or 0)
        want = h * 60 + m
        free = lambda s: s + length <= 24 * 60 and all(s >= e or s + length <= b for b, e in busy)
        lo = 9 * 60 if day != korea_now().date() else max(9 * 60, -(-(now.hour * 60 + now.minute) // 30) * 30)
        start = want if free(want) and want >= lo else next(
            (s for s in range(max(lo, want - want % 30), 23 * 60, 30) if free(s)), None)
        if start is None:
            start = next((s for s in range(lo, want, 30) if free(s)), None)
        if start is None:
            raise ValueError(f"‘{row['title']}’을(를) 넣을 빈 시간이 {_short._short_day(day)}에 없어요.")
        busy.append((start, start + length))
        edits.append({'session_id': row['id'], 'time': _short._clock(start), 'date': dst})
    return edits, kept


def postpone_answer(text):
    """'이번 주 너무 바쁜데 뭐 미룰 수 있어?' → 1–3 schedules that are not fixed and whose 마감 is far or none."""
    if not _ASK.search(text):
        return None
    spans = _short._span_words(text)
    today = korea_now().date()
    start, end, name = spans if spans else (today, today + timedelta(days=6), '앞으로 일주일')
    now = korea_now().replace(tzinfo=None)
    picks = []
    rows = _session_query(max(start, today).isoformat(), end.isoformat())
    if not rows:
        return f'{name}에는 일정이 없어요.'
    for row in rows:
        when = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        if row['fixed'] or when <= now:
            continue
        from agent.readers import _todo
        todo = _todo(row['todo_id'])
        if str(todo['fixed']) in ('1', 'True'):
            continue
        deadline = date.fromisoformat(todo['deadline']) if todo['deadline'] else None
        room = (deadline - date.fromisoformat(row['work_date'])).days if deadline else 999
        if room < 2:
            continue  # the 마감 is right after it: not a good one to push back
        picks.append((-room, when, row))
    if not picks:
        return f'{name}에는 미뤄도 괜찮은 일정이 보이지 않아요. 고정됐거나 마감이 가까운 일정만 있어요.'
    picks.sort(key=lambda p: (p[0], p[1]))
    chosen = sorted(picks[:3], key=lambda p: p[1])
    names = ', '.join(f"‘{r['title']}’({_short._short_day(date.fromisoformat(r['work_date']))} {r['start_time']})"
                      for _, _, r in chosen)
    first = chosen[0][2]['title']
    return (f'미뤄도 괜찮아 보이는 건 {_short.copula(names)}. 마감이 멀거나 없어요. '
            f'옮기려면 ‘{first} 다음 주로 미뤄줘’처럼 말해 주세요.')
