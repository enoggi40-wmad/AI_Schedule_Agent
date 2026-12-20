"""Reading repeat sentences without the model (4단계, 12-15).

'매일 저녁 7시 운동 20일까지', '월수금 9시 수업', '매주 화목 오후 2시 스터디', '주말마다 10시 등산',
'매일 아침 8시에 30분씩 영어 공부할래, 이번 주 금요일까지'.

read_repeat(text, today, now_clock) gives a draft for the repeat flow in agent/controller.py, or None
when the sentence is not a new repeat schedule (a question, an edit, a delete, an explicit date range).
"""
from calendar import monthrange
from datetime import date, timedelta
import re

from database.connection import WEEKDAY_NAMES


def user_evidence(text):
    from agent.actions import _user_evidence  # late: agent.actions imports this module
    return _user_evidence(text)

_NOT_CREATE = re.compile(r'삭제|지워|지울|없애|취소|바꿔|바꾸|변경|수정|옮겨|옮기|미뤄|당겨|늦춰|보여|알려|찾아|있어\?|'
                         r'뭐|언제|몇\s*(?:시|번|개)|\?|어때|어떻|추천')
_DAILY = re.compile(r'매일|날마다|하루마다|매일매일')
_WEEKEND = re.compile(r'주말(?:마다)?')
_WEEKDAYS_ALL = re.compile(r'평일(?:마다)?')
_SEPARATORS = re.compile(r'[·,/、\s]+')
_DAY_TOKEN = re.compile(r'(?:매주\s*)?((?:[월화수목금토일](?:요일)?[·,/、\s]*){1,7})(?:요일)?\s*(?:마다|에|만)?(?=\s|$|[,.])')
_END = re.compile(
    r'(?P<what>(?:(?:이번|다음)\s*주\s*)?[월화수목금토일]요일|(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|\d{1,2}일'
    r'|(?:이번\s*달|이달)\s*말|월말|다음\s*달\s*말)\s*까지'
    r'|(?P<weeks>\d{1,2}|한|두|세|네)\s*주\s*(?:동안|간)?'
    r'|(?P<days>\d{1,2})\s*일\s*(?:동안|간)')
_KOREAN_COUNT = {'한': 1, '두': 2, '세': 3, '네': 4}
_START = re.compile(r'((?:(?:이번|다음)\s*주\s*)?[월화수목금토일]요일|(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|오늘|내일|모레)\s*부터')
_CLOCK_WORDS = re.compile(r'(?:오전|오후|아침|저녁|밤|새벽|낮)?\s*\d{1,2}\s*시\s*(?:반|\d{1,2}\s*분)?(?:에|부터)?'
                          r'|\d{1,2}:\d{2}(?:에|부터)?|(?:오전|오후|아침|저녁|밤|새벽|낮)(?=\s)')
_LENGTH_WORDS = re.compile(r'\d+\s*시간\s*(?:반|\d+\s*분)?\s*(?:씩|동안)?|\d+\s*분\s*(?:씩|동안)?|한\s*시간\s*(?:반)?\s*(?:씩)?')
_VERBS = re.compile(r'\s*(?:을|를)?\s*(?:할래|할\s*거(?:야|예요)?|할게(?:요)?|하려고(?:\s*해)?|하고\s*싶어|해야\s*해|'
                    r'(?:추가|등록|넣어|잡아|만들어)\s*(?:해)?\s*(?:줘|주세요|줄래)?|해\s*(?:줘|주세요)|하기|해)\s*(?=$|[\s,.!])')
_FILLER = re.compile(r'(?<!\S)(?:일정|반복|매주|마다|씩|에|부터|까지|그리고|하는|하고|좀|이번\s*주|다음\s*주)(?!\S)')


def weekday_set(text):
    """[0, 2, 4] for '월수금', '월·수·금', '월요일 수요일', '매주 화목'; weekends / weekdays; None if none."""
    if _DAILY.search(text):
        return None
    if _WEEKEND.search(text):
        return [5, 6]
    if _WEEKDAYS_ALL.search(text):
        return [0, 1, 2, 3, 4]
    for match in _DAY_TOKEN.finditer(text):
        raw = match.group(0)
        letters = _SEPARATORS.sub('', match[1].replace('요일', ''))
        repeated = '매주' in raw or '마다' in raw or bool(re.search(r'매주\s*' + re.escape(match[1].strip()), text))
        # '수업', '목표' are words, and '수요일에' alone is one day: a run of day letters on its own
        # ('월수금', '화목') or a day with 매주/마다 ('매주 월요일', '토요일마다') is a weekly set.
        if '요일' in raw and not repeated:
            continue
        if (len(letters) >= 2 or repeated) and len(set(letters)) == len(letters):
            start = match.start(1)
            before = text[start - 1] if start else ' '
            if before.strip() and before not in '·,/、' and not raw.startswith('매주'):
                continue
            return sorted(WEEKDAY_NAMES.index(ch) for ch in letters)
    return None


def _end_date(match, start):
    if match['weeks']:
        weeks = _KOREAN_COUNT.get(match['weeks']) or int(match['weeks'])
        return start + timedelta(days=7 * weeks - 1)
    if match['days']:
        return start + timedelta(days=int(match['days']) - 1)
    what = re.sub(r'\s+', ' ', match['what'])
    if re.fullmatch(r'(?:이번 달|이번달|이달) 말|월말', what):
        return start.replace(day=monthrange(start.year, start.month)[1])
    if what.startswith('다음'):
        nxt = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
        return nxt.replace(day=monthrange(nxt.year, nxt.month)[1])
    bare = re.fullmatch(r'(\d{1,2})일', what)
    if bare:
        day = int(bare[1])
        year, month = start.year, start.month
        if day < start.day:
            month = month % 12 + 1
            year += month == 1
        if day > monthrange(year, month)[1]:
            return None
        return date(year, month, day)
    value = user_evidence(what)['date_value']
    if not value:
        return None
    last = date.fromisoformat(value)
    if last < start and not re.search(r'\d{4}년', what):
        try:
            last = last.replace(year=last.year + 1)  # '1월 5일까지' said in December
        except ValueError:
            return None
    return last


def _clock(text):
    """'09:00' for '9시' (7~11시 아침, 12시 낮, 1~6시 오후), the exact clock when 오전/오후 is said."""
    evidence = user_evidence(text)
    if evidence['time_value']:
        return evidence['time_value'], False
    hour = evidence['ambiguous_hour']
    if not hour:
        return '', False
    minute = re.search(r'\d{1,2}\s*시\s*(반|(\d{1,2})\s*분)', text)
    minutes = 30 if minute and minute[1] == '반' else int(minute[2]) if minute and minute[2] else 0
    hour = hour if 7 <= hour <= 12 else hour + 12
    return f'{hour:02d}:{minutes:02d}', True


def title_of(text):
    rest = _END.sub(' ', text)
    rest = _START.sub(' ', rest)
    rest = re.sub(r'매일매일|매일|날마다|하루마다|주말마다|주말|평일마다|평일', ' ', rest)
    rest = _DAY_TOKEN.sub(lambda m: ' ' if weekday_set(m.group(0)) else m.group(0), rest)
    rest = _LENGTH_WORDS.sub(' ', rest)
    rest = _CLOCK_WORDS.sub(' ', rest)
    rest = _VERBS.sub(' ', rest)
    rest = re.sub(r'[,.!~]', ' ', rest)
    for _ in range(2):
        rest = _FILLER.sub(' ', rest)
    rest = re.sub(r'\s+', ' ', rest).strip()
    rest = re.sub(r'(?:을|를)$', '', rest).strip()
    from agent.casual import tidy_title
    rest = tidy_title(rest)  # 12-18: '영어공부 싶은데 시간은 니가 정' → '영어공부'
    return rest if 1 <= len(rest) <= 40 else ''


def read_repeat(text, today, now_clock):
    """A repeat draft for the controller, or None. today: date; now_clock: 'HH:MM' (KST)."""
    if _NOT_CREATE.search(text):
        return None
    daily = bool(_DAILY.search(text))
    weekdays = None if daily else weekday_set(text)
    if not daily and weekdays is None:
        return None
    title = title_of(text)
    if not title:
        return None
    clock, assumed_half = _clock(text)
    evidence = user_evidence(text)
    start = today
    begins = _START.search(text)
    if begins:
        said = user_evidence(begins[1])['date_value']
        if said:
            start = date.fromisoformat(said)
    if not begins and clock and clock <= now_clock:
        start = today + timedelta(days=1)  # '매일 저녁 7시' said at 20:00 starts tomorrow
    draft = {'title': title, 'repeat_daily': True, 'start_date': start.isoformat(), 'auto_start': not begins,
             'repeat_phrase': True}
    if weekdays is not None:
        draft['weekdays'] = weekdays
    if clock:
        draft['time'] = clock
        if assumed_half:
            draft['assumed_clock'] = True
    if evidence['minutes_value']:
        draft['minutes'] = evidence['minutes_value']
    end = _END.search(text)
    if end:
        last = _end_date(end, start)
        if last is None or last < start:
            return None
        draft['end_date'] = last.isoformat()
    return draft


def end_from_answer(text, start):
    """'이번 달 말까지', '4주 동안', '12월 31일까지', '20일까지', '금요일까지' -> 'YYYY-MM-DD' (None if unclear)."""
    start_day = date.fromisoformat(start)
    match = _END.search(text)
    if not match:
        said = user_evidence(text)['date_value']
        last = date.fromisoformat(said) if said else None
        if last and last < start_day and not re.search(r'\d{4}년', text):
            last = last.replace(year=last.year + 1)
    else:
        last = _end_date(match, start_day)
    return last.isoformat() if last and last >= start_day else None


def clock_of(text):
    """('09:00', assumed) for a time answer; ('', False) when the text names no clock."""
    return _clock(text)


def end_choices(start):
    """Buttons for '언제까지 할까요?': this month's end (if a week away or more), 4 weeks, 8 weeks."""
    start = date.fromisoformat(start)
    month_end = start.replace(day=monthrange(start.year, start.month)[1])
    choices = []
    if (month_end - start).days >= 6:
        choices.append('이번 달 말까지')
    choices += ['4주 동안', '8주 동안']
    return choices


def weekday_label(weekdays):
    """'매일', '매주 월·수·금', '주말마다', '평일마다'."""
    if not weekdays or len(weekdays) == 7:
        return '매일'
    if weekdays == [5, 6]:
        return '주말마다'
    if weekdays == [0, 1, 2, 3, 4]:
        return '평일마다'
    return '매주 ' + '·'.join(WEEKDAY_NAMES[n] for n in weekdays)
