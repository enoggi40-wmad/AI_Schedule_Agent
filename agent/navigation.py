"""Which day the 일정 screen should show, read from a chat sentence. Nothing in the database changes.

'오늘 날짜 홈으로 이동해', '내일 화면 보여줘', '12월 10일로 가줘' move the screen to that day; they are
never read as moving a schedule. '오늘 일정 보여줘' is a look-up: the chat answers in text and the app
offers to show that day on the screen too.
"""
import re
from datetime import date

from agent.actions import _user_evidence
from database.connection import korea_now

WEEKDAYS = '월화수목금토일'
_DATE_WORDS = re.compile(r'(?:이번|다음)\s*주\s*[월화수목금토일]요일|[월화수목금토일]요일|오늘|내일|모레|글피|어제|'
                         r'\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{1,2}-\d{1,2}|날짜')
_GO = re.compile(r'(?:으로|로)?\s*(?:이동|돌아가|넘어가|가)\s*(?:해|줘|자|줄래|주세요|기|봐)?\s*(?:줘|주세요)?[.!~]*')
_MOVE_ITEM = re.compile(r'옮|미뤄|미루|당겨|당기|늦춰|늦추|앞당|일정을|일정\s*좀')


def day_label(value):
    """'오늘', '내일', '어제' or '12월 10일(목)'."""
    value = date.fromisoformat(value) if isinstance(value, str) else value
    gap = (value - korea_now().date()).days
    return {0: '오늘', 1: '내일', -1: '어제'}.get(gap) or f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'


def full_label(value):
    """'오늘 12월 8일(화)', '내일 12월 9일(수)', '12월 10일(목)': always the real date, so a wrong day shows."""
    value = date.fromisoformat(value) if isinstance(value, str) else value
    full = f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'
    label = day_label(value)
    return full if label == full else f'{label} {full}'


def screen_title(value):
    """The 일정 screen's title: '오늘', '내일 · 12월 9일(수)', '12월 10일(목)'."""
    value = date.fromisoformat(value) if isinstance(value, str) else value
    full = f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'
    label = day_label(value)
    return '오늘' if label == '오늘' else full if label == full else f'{label} · {full}'


def with_ro(word):
    """'오늘로', '12월 10일(목)으로': 로 after a vowel or ㄹ, 으로 after other final consonants."""
    last = next((ch for ch in reversed(str(word)) if '가' <= ch <= '힣'), '')
    final = (ord(last) - 0xAC00) % 28 if last else 0
    return f"{word}{'으로' if final not in (0, 8) else '로'}"


def navigation_day(text):
    """The day a 'go to that day' sentence names (ISO), or None."""
    text = str(text or '').strip()
    if not text or _MOVE_ITEM.search(text):
        return None
    day = _user_evidence(text)['date_value']
    if not day:
        return None
    if re.search(r'화면|홈|페이지', text) and re.search(r'이동|가|돌아|넘어|보여|열어|바꿔', text):
        return day
    rest = _GO.sub(' ', _DATE_WORDS.sub(' ', text), count=1) if _GO.search(text) else text
    return day if not rest.strip() else None


def read_day(text):
    """The day a one-day look-up asks about ('오늘 일정 보여줘', '내일 뭐 있어?'), or None."""
    text = str(text or '')
    if not re.search(r'일정|할\s*일|스케줄|뭐\s*있|뭐\s*해', text):
        return None
    if not re.search(r'보여|알려|뭐|있어|확인|어때|\?', text):
        return None
    if re.search(r'옮|미뤄|미루|당겨|삭제|지워|추가|등록|바꿔|바꾸|수정|취소|완료|끝냈', text):
        return None
    return _user_evidence(text)['date_value'] or None

# Words a plain one-day look-up may contain besides the day itself. Anything else (a title, a time)
# leaves the sentence to the general path.
_LOOKUP_TOKEN = re.compile(
    r'(?:일정|할|일|스케줄|뭐|뭐가|뭐뭐|무엇|무엇이|전체|전부|모든|다|좀|그날|내)(?:은|는|이|가|을|를|도|에|에는|엔|만|들|좀)?|'
    r'에|에는|엔|은|는|의|보여\w*|알려\w*|확인\w*|있\w*|어때\w*|줘|주세요|줄래|해줘|해|있나요')


def day_lookup(text):
    """The day of a plain look-up such as '목요일 일정 보여줘' or '12월 10일에 뭐 있어?', or None.

    The chat answers these from the database in code, never from the language model.
    """
    day = read_day(text)
    if not day:
        return None
    rest = _DATE_WORDS.sub(' ', str(text))
    if any(not _LOOKUP_TOKEN.fullmatch(token) for token in re.findall(r'[가-힣A-Za-z0-9]+', rest)):
        return None
    return day
