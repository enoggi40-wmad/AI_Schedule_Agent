"""UI 5단계: chat answers in one or two sentences, with a button to the screen instead of a numbered list.

Everything here only reads rows the caller already fetched (or the database, for the read-only
look-ups at the bottom). Nothing is written.
"""
from datetime import date, datetime, timedelta
import re

from agent.navigation import WEEKDAYS, day_label, full_label
from database.connection import db, korea_now
from services.calendar import format_session_interval


def _final(word):
    """The last Hangul syllable has a final consonant (')' and quotes look at the word inside)."""
    for ch in reversed(str(word)):
        if '가' <= ch <= '힣':
            return (ord(ch) - 0xAC00) % 28 != 0
        if ch.isdigit():
            return ch in '0136789'
        if ch.isalpha():
            return False
    return False


def copula(word):
    """'운동이에요', '졸업 작품 제작이에요', '산책이에요', '보고서예요'."""
    return f"{word}{'이에요' if _final(word) else '예요'}"


def _item(row):
    return f"{format_session_interval(row)} {row['title']}"


def _short_day(value):
    value = date.fromisoformat(value) if isinstance(value, str) else value
    return f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'


def day_sentence(day, left, done=()):
    """Up to three: all of them in one sentence. More: '일정은 5개예요. 07:00~07:30 운동부터 … 제작까지예요.'"""
    label = full_label(day)
    left, done = list(left), list(done)
    if not left and not done:
        return f'{label}에는 일정이 없어요.'
    if not left:
        return f'{label} 일정은 다 끝냈어요.'
    if len(left) == 1:
        text = f'{label}에는 {_item(left[0])} 하나예요.'
    elif len(left) <= 3:
        names = ', '.join(_item(r) for r in left[:-1])
        text = f'{label} 일정은 {len(left)}개예요. {names}, {copula(_item(left[-1]))}.'
    else:
        text = (f'{label} 일정은 {len(left)}개예요. '
                f'{_item(left[0])}부터 {_item(left[-1])}까지예요.')
    if done:
        text += f' 끝낸 일정도 {len(done)}개 있어요.'
    return text


def range_sentence(start, end, rows, *, name=None):
    """'이번 주(12월 14일~20일) 일정은 6개예요. 가장 가까운 건 오늘 14:00 교수님 면담이에요.'"""
    rows = list(rows)
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    span = f'{s.month}월 {s.day}일~{e.day}일' if s.month == e.month else f'{_short_day(s)}~{_short_day(e)}'
    head = f'{name}({span})' if name else span
    if not rows:
        return f'{head}에는 일정이 없어요.'
    now = korea_now().replace(tzinfo=None)
    def ends(r):
        return datetime.fromisoformat(f"{r['work_date']}T{r['start_time']}") + timedelta(minutes=int(r['minutes'] or 0))
    ahead = [r for r in rows if ends(r) > now] or rows  # one going on now counts as the nearest
    first = ahead[0]
    text = f'{head} 일정은 {len(rows)}개예요. '
    text += f"가장 가까운 건 {day_label(first['work_date'])} {copula(_item(first))}."
    titles = [r['title'] for r in rows]
    common = max(set(titles), key=titles.count)
    if titles.count(common) > 1 and len(set(titles)) > 1:
        text += f' ‘{common}’ 일정이 {titles.count(common)}번으로 가장 많아요.'
    elif len(set(titles)) == 1 and len(rows) > 1:
        text += f' 모두 ‘{common}’ 일정이에요.'
    return text


def todo_list_sentence(rows):
    """'할 일이 5개 있어요. ‘졸업 작품 제작’, ‘교수님 면담’ 등이에요.'"""
    rows = list(rows)
    if not rows:
        return '등록된 할 일이 없어요.'
    names = [f"‘{r['title']}’" for r in rows]
    if len(rows) <= 3:
        return f"할 일이 {len(rows)}개 있어요. {', '.join(names)}{'이에요' if _final(rows[-1]['title']) else '예요'}."
    return f"할 일이 {len(rows)}개 있어요. {', '.join(names[:2])} 등이에요."


# ---- read-only look-ups that the language model used to answer (and got wrong) ----

_WEEK = re.compile(r'^(이번|다음|지난|저번)\s*주(?:에|의)?\s*(?:일정|스케줄|뭐\s*있|할\s*일)')


def week_range(text):
    """'이번 주 일정 알려줘' → ('2026-12-14', '2026-12-20', '이번 주')."""
    match = _WEEK.search(text.strip())
    if not match:
        return None
    today = korea_now().date()
    monday = today - timedelta(days=today.weekday())
    shift = {'이번': 0, '다음': 7, '지난': -7, '저번': -7}[match.group(1)]
    start = monday + timedelta(days=shift)
    name = {'이번': '이번 주', '다음': '다음 주', '지난': '지난주', '저번': '지난주'}[match.group(1)]
    return start.isoformat(), (start + timedelta(days=6)).isoformat(), name


_DEADLINE = re.compile(r'^[\'"‘“]?(.+?)[\'"’”]?\s*(?:의\s*)?마감(?:일|\s*날짜)?(?:은|이|는)?\s*'
                       r'(?:언제(?:야|예요|에요|인가요|지)?|며칠(?:이야)?|알려\s*줘)\s*[?.!]?$')


def deadline_answer(text):
    """'보고서 제출 마감 언제야?' from the database, or None when the sentence is not that question."""
    match = _DEADLINE.match(text.strip())
    if not match:
        return None
    word = match.group(1).strip()
    rows = db.execute("SELECT * FROM todo WHERE canceled=0 AND replace(title,' ','') LIKE ?",
                      ('%' + word.replace(' ', '') + '%',)).fetchall()
    if not rows:
        return f'‘{word}’ 할 일을 찾지 못했어요.'
    if len(rows) > 1:
        rows = [r for r in rows if r['deadline']] or rows[:1]
    row = rows[0]
    if not row['deadline']:
        return f"‘{row['title']}’에는 마감이 없어요."
    due = date.fromisoformat(row['deadline'][:10])
    gap = (due - korea_now().date()).days
    when = '오늘' if gap == 0 else f'{gap}일 남았어요' if gap > 0 else f'{-gap}일 지났어요'
    clock = f" {row['deadline_time']}" if 'deadline_time' in row.keys() and row['deadline_time'] else ''
    if gap == 0:
        return f"‘{row['title']}’ 마감은 오늘{clock}이에요."
    return f"‘{row['title']}’ 마감은 {_short_day(due)}{clock}이에요. {when}."


_PART_READ = re.compile(r'^(오늘|내일|모레)?\s*(아침|오전|점심|오후|저녁|밤)(?:에|에는)?\s*'
                        r'(?:(?:잡힌|있는)\s*)?(?:일정|스케줄|뭐\s*있)')


def part_answer(text):
    """'오늘 오전 일정 보여줘' → '오늘 오전에는 일정이 없어요. 다음은 14:00~15:00 교수님 면담이에요.'"""
    match = _PART_READ.match(text.strip())
    if not match or re.search(r'옮|미뤄|삭제|지워|등록|추가|바꿔|넣어|수정|취소|완료', text):
        return None
    from agent.readers import _session_query
    day = korea_now().date() + timedelta(days={'오늘': 0, None: 0, '내일': 1, '모레': 2}[match.group(1)])
    part = match.group(2)
    lo, hi = _PARTS[part]
    rows = [r for r in _session_query(day.isoformat(), day.isoformat()) if not r['canceled']]
    def minute(r):
        h, m = map(int, r['start_time'].split(':'))
        return h * 60 + m
    inside = [r for r in rows if lo <= minute(r) < hi]
    where = f'{day_label(day)} {part}'
    if not inside:
        later = [r for r in rows if minute(r) >= hi]
        tail = f' 다음은 {copula(_item(later[0]))}.' if later else ''
        return f'{where}에는 일정이 없어요.{tail}'
    if len(inside) == 1:
        return f'{where}에는 {_item(inside[0])} 하나예요.'
    return f'{where} 일정은 {len(inside)}개예요. {_item(inside[0])}부터 {_item(inside[-1])}까지예요.'


_PARTS = {'아침': (6 * 60, 9 * 60), '오전': (9 * 60, 12 * 60), '점심': (12 * 60, 13 * 60 + 30),
          '오후': (12 * 60, 18 * 60), '저녁': (18 * 60, 22 * 60), '밤': (20 * 60, 24 * 60)}
_FREE = re.compile(r'^(오늘|내일|모레)?\s*(아침|오전|점심|오후|저녁|밤)?(?:에|에는)?\s*'
                   r'(?:비는|빈|남는|여유)\s*시간\s*(?:있어|있나|있을까|있니|알려\s*줘|언제야?)?\s*[?.!]?$')


def free_time_answer(text):
    """'오늘 저녁에 비는 시간 있어?' → '오늘 저녁(18:00~22:00)에는 18:30~20:00이 비어 있어요.'"""
    match = _FREE.match(text.strip())
    if not match:
        return None
    today = korea_now().date()
    day = today + timedelta(days={'오늘': 0, None: 0, '내일': 1, '모레': 2}[match.group(1)])
    part = match.group(2)
    lo, hi = _PARTS.get(part, (9 * 60, 22 * 60))
    if day == today:
        now = korea_now()
        lo = max(lo, -(-(now.hour * 60 + now.minute) // 30) * 30)  # from the next half hour
    busy = []
    from agent.readers import _session_query
    for r in _session_query(day.isoformat(), day.isoformat(), include_completed=True):
        if r['canceled']:
            continue
        h, m = map(int, r['start_time'].split(':'))
        busy.append((h * 60 + m, h * 60 + m + int(r['minutes'] or 0)))
    gaps, cursor = [], lo
    for s, e in sorted(busy):
        if s > cursor:
            gaps.append((cursor, min(s, hi)))
        cursor = max(cursor, e)
    if cursor < hi:
        gaps.append((cursor, hi))
    gaps = [(s, e) for s, e in gaps if e - s >= 30 and s < hi]
    clock = lambda m: f'{m // 60:02d}:{m % 60:02d}'  # noqa: E731
    where = day_label(day) + (f' {part}' if part else '')
    if lo >= hi:
        return f'{where} 시간은 이미 지났어요.'
    if not gaps:
        return f'{where}에는 30분 넘게 비는 시간이 없어요.'
    spans = [f'{clock(s)}~{clock(e)}' for s, e in gaps[:3]]
    tail = f' 외 {len(gaps) - 3}곳' if len(gaps) > 3 else ''
    return f"{where}에는 {', '.join(spans)}{tail}이 비어 있어요."


# ---- 12-18: questions the language model used to answer with no result or made-up numbers ----

_CHANGE = re.compile(r'옮|미뤄|미루|삭제|지워|등록|추가|바꿔|넣어|수정|취소|완료|늘려|줄여')
_NUMBER = {'한': 1, '두': 2, '세': 3, '네': 4, '다섯': 5, '여섯': 6}
_CATEGORY = (('공부', 'Class Study'), ('진로', 'Careers'), ('일', 'Careers'), ('알바', 'Careers'),
             ('약속', 'Relationship'), ('친구', 'Relationship'), ('운동', 'Lifestyle'), ('생활', 'Lifestyle'))


def _span_words(text):
    """'오늘', '이번 주', '다음주', '이번 달' → (start, end, name) or None."""
    today = korea_now().date()
    monday = today - timedelta(days=today.weekday())
    compact = re.sub(r'\s+', '', text)
    for word, start, end, name in (
            ('오늘', today, today, '오늘'), ('내일', today + timedelta(1), today + timedelta(1), '내일'),
            ('낼', today + timedelta(1), today + timedelta(1), '내일'),
            ('모레', today + timedelta(2), today + timedelta(2), '모레'),
            ('다음주', monday + timedelta(7), monday + timedelta(13), '다음 주'),
            ('담주', monday + timedelta(7), monday + timedelta(13), '다음 주'),
            ('지난주', monday - timedelta(7), monday - timedelta(1), '지난주'),
            ('저번주', monday - timedelta(7), monday - timedelta(1), '지난주'),
            ('이번주', monday, monday + timedelta(6), '이번 주')):
        if word in compact:
            return start, end, name
    if '이번달' in compact:
        first = today.replace(day=1)
        last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        return first, last, '이번 달'
    return None


def _span_label(start, end, name):
    if start == end:
        return day_label(start)
    s, e = start, end
    span = f'{s.month}월 {s.day}일~{e.day}일' if s.month == e.month else f'{_short_day(s)}~{_short_day(e)}'
    return f'{name}({span})'


def _hours(minutes):
    h, m = divmod(int(minutes), 60)
    return f'{h}시간 {m}분' if h and m else f'{h}시간' if h else f'{m}분'


_DEADLINES = re.compile(r'마감\s*(?:이|인|일|날)?\s*(?:뭐|남은|남았|있|어떤|몇)|남은\s*마감|마감\s*(?:목록|알려|보여)')


def deadlines_answer(text):
    """'이번주 마감 뭐 남았어?' → '이번 주(12월 14일~20일) 남은 마감은 2개예요. ‘과제’ 12월 18일(금), …'"""
    if not _DEADLINES.search(text) or _CHANGE.search(text):
        return None
    span = _span_words(text)
    today = korea_now().date()
    start, end, name = span or (today, today + timedelta(days=6), '앞으로 일주일')
    start = max(start, today)
    rows = db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료' "
                      "AND deadline!='' AND substr(deadline,1,10) BETWEEN ? AND ? ORDER BY deadline, id",
                      (start.isoformat(), end.isoformat())).fetchall()
    late = db.execute("SELECT count(*) FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료' "
                      "AND deadline!='' AND substr(deadline,1,10) < ?", (today.isoformat(),)).fetchone()[0]
    head = name if span is None else _span_label(*(span[:2]), span[2])
    tail = f' 마감이 지난 할 일도 {late}개 있어요.' if late else ''
    if not rows:
        return f'{head}에 남은 마감은 없어요.{tail}'
    items = [f"‘{r['title']}’ {_short_day(r['deadline'][:10])}" for r in rows[:3]]
    more = f' 외 {len(rows) - 3}개' if len(rows) > 3 else ''
    return f"{head} 남은 마감은 {len(rows)}개예요. {', '.join(items)}{more}.{tail}"


_TOTAL = re.compile(r'몇\s*시간|총\s*얼마|얼마나\s*(?:돼|되|해|했|하)|시간\s*(?:합계|총)')


def total_time_answer(text):
    """'이번주에 공부 시간 총 몇 시간이야?' → summed from the sessions, never guessed."""
    if not _TOTAL.search(text) or _CHANGE.search(text) or re.search(r'걸려|걸릴|할\s*시간\s*(?:찾|있)', text):
        return None
    span = _span_words(text)
    word, domain = next(((w, d) for w, d in _CATEGORY if re.search(w + r'(?!정)', text)), (None, None))
    if span is None and word is None:
        return None
    today = korea_now().date()
    start, end, name = span or (today - timedelta(days=today.weekday()),
                                today - timedelta(days=today.weekday()) + timedelta(6), '이번 주')
    from agent.readers import _session_query
    rows = [r for r in _session_query(start.isoformat(), end.isoformat(), include_completed=True)
            if not r['canceled'] and (domain is None or r['domain'] == domain)]
    label = {'Class Study': '공부', 'Careers': '진로·일', 'Relationship': '사람·관계', 'Lifestyle': '생활'}.get(domain)
    what = f'{label} 일정' if label else '일정'
    head = _span_label(start, end, name)
    if not rows:
        return f'{head} {what}은 없어요.'
    total = sum(int(r['minutes'] or 0) for r in rows)
    now = korea_now().replace(tzinfo=None)
    passed = sum(int(r['minutes'] or 0) for r in rows
                 if datetime.fromisoformat(f"{r['work_date']}T{r['start_time']}")
                 + timedelta(minutes=int(r['minutes'] or 0)) <= now)
    text_ = f'{head} {what}은 {len(rows)}개, 모두 {_hours(total)}이에요.'
    if 0 < passed < total:
        text_ += f' 그중 {_hours(passed)}은 이미 지났어요.'
    return text_


_SLOT = re.compile(r'(?P<amount>\d+|한|두|세|네|다섯|여섯)\s*시간\s*(?P<half>반)?\s*(?:정도|쯤)?|(?P<minutes>\d+)\s*분')
_SLOT_ASK = re.compile(r'(?:할|있을|낼|쓸|비는|빈)\s*(?:시간|때)\s*(?:좀\s*)?(?:찾아|있|언제|알려|추천|어때)|'
                       r'언제\s*(?:하면|할까|가능)')


def free_gaps(day, lo=9 * 60, hi=22 * 60):
    """[(start, end), …] in minutes of the free time on that day between lo and hi (from the next half hour today)."""
    from agent.readers import _session_query
    if day == korea_now().date():
        now = korea_now()
        lo = max(lo, -(-(now.hour * 60 + now.minute) // 30) * 30)
    busy = []
    for r in _session_query(day.isoformat(), day.isoformat(), include_completed=True):
        if r['canceled']:
            continue
        h, m = map(int, r['start_time'].split(':'))
        busy.append((h * 60 + m, h * 60 + m + int(r['minutes'] or 0)))
    gaps, cursor = [], lo
    for s, e in sorted(busy):
        if s > cursor:
            gaps.append((cursor, min(s, hi)))
        cursor = max(cursor, e)
    if cursor < hi:
        gaps.append((cursor, hi))
    return [(s, e) for s, e in gaps if e > s]


def _clock(m):
    return f'{m // 60:02d}:{m % 60:02d}'


def slot_answer(text):
    """'내일 2시간 정도 공부할 시간 찾아줘' → '내일 2시간 할 수 있는 때는 09:00~11:00, 16:00~18:00이에요. …'"""
    amount = _SLOT.search(text)
    if not amount or not _SLOT_ASK.search(text) or _CHANGE.search(text):
        return None
    if amount['minutes']:
        need = int(amount['minutes'])
    else:
        hours = int(amount['amount']) if amount['amount'].isdigit() else _NUMBER[amount['amount']]
        need = hours * 60 + (30 if amount['half'] else 0)
    if not 10 <= need <= 12 * 60:
        return None
    span = _span_words(text)
    today = korea_now().date()
    days = [span[0] + timedelta(days=i) for i in range((span[1] - span[0]).days + 1)] if span else [today, today + timedelta(1)]
    found = []
    for day in days:
        if day < today:
            continue
        for s, e in free_gaps(day):
            start = s
            while start + need <= e and len(found) < 3:  # a long free stretch: morning, afternoon, evening
                found.append((day, start))
                start = max(start + need, -(-(start + 4 * 60) // 60) * 60)
        if len(found) >= 3:
            break
    word = re.search(r'([가-힣A-Za-z]+)\s*(?:할|낼|쓸)\s*(?:시간|때)', text)
    what = word.group(1) if word and word.group(1) not in {'정도', '쯤', '반', '시간'} else '일정'
    if not found:
        where = _span_label(*span) if span else '오늘과 내일'
        return f'{where}에는 {_hours(need)} 비는 때가 없어요. 다른 날을 말해 주세요.'
    shown = found[:3]
    if len({d for d, _ in shown}) == 1:
        spans = [f'{day_label(shown[0][0])} ' + ', '.join(f'{_clock(s)}~{_clock(s + need)}' for _, s in shown)]
    else:
        spans = [f'{day_label(d)} {_clock(s)}~{_clock(s + need)}' for d, s in shown]
    first_day, first_start = found[0]
    example = f"‘{day_label(first_day)} {first_start // 60}시{' ' + str(first_start % 60) + '분' if first_start % 60 else ''}에 {what} {_hours(need)} 추가해줘’"
    return f"{_hours(need)} 할 수 있는 때는 {', '.join(spans)}이에요. 넣으려면 {example}처럼 말해 주세요."


_LEFT = re.compile(r'남은\s*(?:일정|스케줄|할\s*일)|(?:일정|스케줄)\s*(?:몇\s*개|얼마나)\s*남')


def remaining_answer(text):
    """'오늘 남은 일정 몇 개야' → '오늘 남은 일정은 1개예요. 13:00~23:00 공부(지금 하는 중).'"""
    if not _LEFT.search(text) or _CHANGE.search(text):
        return None
    span = _span_words(text)
    today = korea_now().date()
    if span and span[0] != today:
        return None
    from agent.readers import _session_query
    now = korea_now().replace(tzinfo=None)
    rows = []
    for r in _session_query(today.isoformat(), today.isoformat()):
        start = datetime.fromisoformat(f"{r['work_date']}T{r['start_time']}")
        if start + timedelta(minutes=int(r['minutes'] or 0)) > now:
            rows.append((r, start <= now))
    if not rows:
        return '오늘 남은 일정은 없어요.'
    items = [_item(r) + (' (지금 하는 중)' if on else '') for r, on in rows[:3]]
    more = f' 외 {len(rows) - 3}개' if len(rows) > 3 else ''
    return f"오늘 남은 일정은 {len(rows)}개예요. {', '.join(items)}{more}."


_TRAVEL = re.compile(r'이동\s*(?:시간|거리)?\s*(?:은|이)?\s*(?:괜찮|충분|돼|되|문제|어때|빠듯|모자|부족)')


def travel_answer(text):
    """12-18: '이동 시간 괜찮아?' → the pairs of schedules whose gap is shorter than the travel time (today by default)."""
    if not _TRAVEL.search(text) or _CHANGE.search(text):
        return None
    from agent.readers import _session_query
    from services.legacy import own_place
    from services.overlaps import travel_gaps, travel_note
    spans = _span_words(text)
    start, end, name = spans if spans else (korea_now().date(), korea_now().date(), '오늘')
    rows = [dict(r) for r in _session_query(start.isoformat(), end.isoformat())]
    by_day = {}
    for row in rows:
        by_day.setdefault(row['work_date'], []).append(row)
    notes, later = [], []
    for day in sorted(by_day):
        for _first, second, origin, destination, need, gap in travel_gaps(
                by_day[day], lambda s: own_place(s.get('location'), s['todo_id'], s['id'])):
            prefix = '' if start == end else f'{_short_day(day)} '
            notes.append(prefix + travel_note(origin, destination, need, gap, second['title']))
            later.append(second['title'])
    if not notes:
        return f'{_span_label(start, end, name)} 일정은 이동 시간이 괜찮아요.'
    return ' '.join(notes[:3]) + f' 시간을 옮기려면 ‘{later[0]} 30분 늦춰줘’처럼 말해 주세요.'
