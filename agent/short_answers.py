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
