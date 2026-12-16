"""Free-time suggestions for a schedule that has no time yet (A단계, professor feedback #6).

Code finds every time here; the AI never invents one. A slot never overlaps a saved session,
ends before the TODO's deadline, sits between 09:00 and 22:00 (meals: in their own window),
and the nearest days come first. Suggestions are spread over different days and parts of the day.
"""
from datetime import date, datetime, timedelta
import re

from agent.navigation import WEEKDAYS, full_label
from database.connection import db, korea_now
from services.legacy import own_place, session_collision, session_valid, travel_minutes

DEFAULT_MINUTES = 60
DAY_START, DAY_END = 9 * 60, 22 * 60
STEP = 30
SEARCH_DAYS = 14
LIMIT = 3
MEALS = {'아침': (7 * 60, 9 * 60), '점심': (11 * 60 + 30, 13 * 60 + 30), '저녁': (18 * 60, 20 * 60)}

_MEAL = re.compile(r'(아침|점심|저녁)(?:\s*(?:밥|식사|약속|모임|회식)|[^.?!]{0,10}먹)|^\s*(아침|점심|저녁)\s*$|밥|식사')
ASK = re.compile(r'언제\s*(?:하면|가|쯤|할까|해야|하는\s*게|면)|언제\s*좋|좋은\s*시간|빈\s*시간|시간\s*(?:좀\s*)?추천|알아서\s*(?:잡|정해|넣)|아무\s*때나')
MODES = (
    ('later', re.compile(r'더\s*늦|늦은\s*시간|늦게')),
    ('earlier', re.compile(r'더\s*일찍|더\s*이른|이른\s*시간|일찍')),
    ('weekend', re.compile(r'주말')),
    ('other_day', re.compile(r'다른\s*날|다른\s*요일|다음\s*날로')),
    ('more', re.compile(r'다른\s*시간|다른\s*거|더\s*보여|또\s*없')),
)
_ORDINAL = re.compile(r'\s*(?:(\d)\s*번(?:째)?|(첫|두|세)\s*번째|(첫|둘|셋)째)\s*(?:거|걸로|으로|로|요)?\s*(?:할게|해줘|해|좋아)?[.!]?\s*')


def clock(minute):
    return f'{minute // 60:02d}:{minute % 60:02d}'


def _minute(value):
    hour, minute = map(int, value.split(':'))
    return hour * 60 + minute


def meal_of(text):
    """'저녁 약속 추가', '내일 저녁 언제 먹을까?' → '저녁'. A plain '저녁에 운동' is not a meal."""
    text = str(text or '')
    found = _MEAL.search(text)
    if not found:
        return None
    word = found.group(1) or found.group(2)
    if word:
        return word
    named = re.search(r'아침|점심|저녁', text)
    return named.group() if named else None


def follow_mode(text):
    for mode, pattern in MODES:
        if pattern.search(text):
            return mode
    return None


def asks_when(text):
    return bool(ASK.search(text))


def picked(text, slots):
    """The slot a reply chooses: its button label, '2번', '두 번째'."""
    text = text.strip()
    for slot in slots:
        if text in (slot['label'], slot['label'].replace('–', '~'), slot['label'].replace('–', ' ~ ')):
            return slot
    match = _ORDINAL.fullmatch(text)
    if match:
        number = int(match.group(1)) if match.group(1) else '첫두세'.index((match.group(2) or match.group(3))[0]) + 1
        if 1 <= number <= len(slots):
            return slots[number - 1]
    return None


def _band(minute):
    return 0 if minute < 12 * 60 else 1 if minute < 17 * 60 else 2


def _part(minute):
    return ('오전', '오후', '저녁')[_band(minute)]


def _days(day, mode, shown, deadline):
    today = korea_now().date()
    last = today + timedelta(days=SEARCH_DAYS - 1)
    if mode == 'weekend':
        last = today + timedelta(days=SEARCH_DAYS + 7)
    if deadline:
        try:
            last = min(last, date.fromisoformat(deadline))
        except ValueError:
            pass
    if day and mode not in ('weekend', 'other_day'):
        return [date.fromisoformat(day)]
    days = [today + timedelta(days=n) for n in range((last - today).days + 1)]
    if mode == 'weekend':
        days = [d for d in days if d.weekday() >= 5]
    if mode == 'other_day':
        used = {s['date'] for s in shown}
        days = [d for d in days if d.isoformat() not in used]
    return days


def _windows(meal, minutes):
    """Start minutes to try, best first, and whether each is inside the preferred window."""
    if meal:
        start, end = MEALS[meal]
        inside = list(range(start, max(start, end - minutes) + 1, STEP))
        outside = sorted((m for m in range(6 * 60, 23 * 60 - minutes + 1, STEP) if m not in inside),
                         key=lambda m: min(abs(m - start), abs(m - end)))
        return [(m, True) for m in inside], [(m, False) for m in outside[:8]]
    meals = [(s, e) for s, e in MEALS.values()]
    clear = lambda m: all(m + minutes <= s or m >= e for s, e in meals)  # noqa: E731
    starts = list(range(DAY_START, DAY_END - minutes + 1, STEP))
    return [(m, True) for m in starts if clear(m)], [(m, False) for m in starts if not clear(m)]


def _neighbors(when, todo_id=None, place=''):
    """[(start, end, title, before, after)] of the sessions on one day, in minutes from 00:00 (B단계).

    before / after (UI 8단계): saved travel minutes from that session to `place` and from `place` to it.
    """
    rows = db.execute('SELECT s.start_time, s.minutes, s.location, t.title, t.location AS todo_location '
                      'FROM work_sessions s JOIN todo t ON t.id=s.todo_id '
                      "WHERE s.work_date=? AND COALESCE(t.canceled,0)=0 AND (? IS NULL OR s.todo_id != ?) "
                      'ORDER BY s.start_time', (when, todo_id, todo_id)).fetchall()
    found = []
    for row in rows:
        try:
            start = _minute(row['start_time'])
        except (TypeError, ValueError):
            continue
        there = row['location'] or row['todo_location'] or ''
        found.append((start, start + int(row['minutes'] or 0), row['title'],
                      travel_minutes(there, place) or 0, travel_minutes(place, there) or 0))
    return found


def neighbor_note(start, minutes, neighbors):
    """'‘수학 공부’ 끝나고 바로예요' / '‘저녁’ 전에 끝나요' when the slot touches a saved session;
    '‘운동’ 끝나고 이동 30분 뒤예요' when the travel time sits between them (UI 8단계)."""
    for s, e, title, came, _go in neighbors:
        if e + came == start:
            return f'‘{title}’ 끝나고 이동 {came}분 뒤예요' if came else f'‘{title}’ 끝나고 바로예요'
    for s, e, title, _came, go in neighbors:
        if start + minutes + go == s:
            return f'이동 {go}분 두고 ‘{title}’ 전에 끝나요' if go else f'‘{title}’ 전에 끝나요'
    return ''


def find_slots(minutes=None, *, deadline='', deadline_time='', day='', meal=None, mode=None,
               shown=(), location='', todo_id=None, limit=LIMIT):
    """Up to three free slots as dicts: date, time, minutes, label, reason."""
    minutes = int(minutes or DEFAULT_MINUTES)
    location = own_place(location, todo_id)  # UI 8단계: travel time to and from the slot's neighbours
    shown = list(shown or ())
    first = {}
    for s in shown:
        first.setdefault(s['date'], _minute(s['time']))
    reference = lambda when: first.get(when, _minute(shown[0]['time'])) if shown else None  # noqa: E731
    seen = {(s['date'], s['time']) for s in shown}
    preferred, fallback = _windows(meal, minutes)

    def free(d, minute):
        when = d.isoformat()
        if (when, clock(minute)) in seen:
            return False
        # '더 늦게' / '더 일찍': at least an hour from what that day (or the first line) showed.
        if mode == 'later' and shown and minute < reference(when) + 60:
            return False
        if mode == 'earlier' and shown and minute > reference(when) - 60:
            return False
        if not session_valid(when, clock(minute), minutes, deadline, deadline_time)[0]:
            return False
        return not session_collision(when, clock(minute), minutes, location, todo_id)[0]

    days = _days(day, mode, shown, deadline)
    by_day = []
    near = {}
    for d in days:
        good = [m for m, _ in preferred if free(d, m)]
        near[d] = _neighbors(d.isoformat(), todo_id, location)
        if mode not in ('later', 'earlier'):
            # B단계: a time right before or after a saved session (and its travel time) comes first that day.
            touching = ({e + came for _s, e, _t, came, _g in near[d]}
                        | {s - minutes - go for s, _e, _t, _c, go in near[d]})
            good = [m for m in good if m in touching] + [m for m in good if m not in touching]
        if not good and meal:
            good = [m for m, _ in fallback if free(d, m)][:1]
            if good:
                by_day.append((d, good, False))
            continue
        if good:
            by_day.append((d, good, True))
    if not by_day and not meal:
        # Every non-meal hour is taken: meal hours are better than nothing.
        for d in days:
            good = [m for m, _ in fallback if free(d, m)]
            if good:
                by_day.append((d, good, True))
    picks = []
    bands = set()
    for d, starts, inside in by_day:  # one per day, nearest days first, varying the part of the day
        choice = next((m for m in starts if _band(m) not in bands), starts[0])
        picks.append((d, choice, inside))
        bands.add(_band(choice))
        if len(picks) == limit:
            break
    if len(picks) < limit:  # few free days (or one asked-for day): more times, 2 hours apart (meals: 1)
        for d, starts, inside in by_day:
            for m in starts:
                if len(picks) == limit:
                    break
                if all(p[0] != d or abs(p[1] - m) >= (60 if meal else 120) for p in picks):
                    picks.append((d, m, inside))
    picks.sort(key=lambda p: (p[0], p[1]))
    last_day = days[-1] if days and deadline else None
    slots = []
    for index, (d, m, inside) in enumerate(picks):
        when = d.isoformat()
        reason = _reason(index, d, m, inside, meal, mode, deadline)
        note = neighbor_note(m, minutes, near.get(d, ()))
        if note and not meal and mode not in ('later', 'earlier', 'weekend') and not (deadline and index == 0):
            reason = note
        elif not meal and mode is None and last_day == d and index == len(picks) - 1 and index:
            due = date.fromisoformat(deadline)
            reason = f'마감({due.month}월 {due.day}일) 전 마지막 빈 날이에요'
        slots.append({'date': when, 'time': clock(m), 'minutes': minutes,
                      'label': f'{full_label(when)} {clock(m)}–{clock(m + minutes)}',
                      'reason': reason})
    return slots


def _reason(index, d, minute, inside, meal, mode, deadline):
    if meal and not inside:
        return f'{meal} 시간대가 차 있어서 {clock(minute)}은 어때요?'
    if meal:
        start, end = MEALS[meal]
        return f'{meal} 시간대({clock(start)}~{clock(end)}) 안이에요'
    if index == 0 and mode is None:
        if deadline:
            due = date.fromisoformat(deadline)
            return f'마감({due.month}월 {due.day}일) 전 가장 빠른 빈 시간이에요'
        return '가장 빠른 빈 시간이에요'
    words = {'later': '더 늦은', 'earlier': '더 이른', 'weekend': '주말의'}
    if mode in words:
        return f'{words[mode]} 빈 시간이에요'
    return f'{WEEKDAYS[d.weekday()]}요일 {_part(minute)}에 비어 있어요'


def question(slots, *, minutes_given, meal=None, day=''):
    """The chat text shown with the buttons."""
    if not slots:
        where = f'{full_label(day)}에는 ' if day else '앞으로 2주 안에는 '
        return (where + '겹치지 않는 빈 시간을 못 찾았어요. 날짜와 시작 시각을 알려 주세요. '
                '예: 금요일 오후 3시')
    head = '이 중에 언제가 좋을까요?'
    if not minutes_given:
        head += ' (1시간 기준)'
    # UI 5단계: the times are the buttons under this text; the text says why the first one.
    reason = slots[0]['reason']
    note = reason if reason.endswith('?') else f'첫 번째는 {reason}.'
    tail = "다른 때가 좋으면 '목요일 오후 3시'나 '더 늦게', '주말로'처럼 말해 주세요."
    return f'{head} {note}\n\n{tail}'
