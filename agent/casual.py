"""12-18: casual and short forms students type, rewritten into the words the rest of the code reads.

'낼 3시' → '내일 3시', '월욜' → '월요일', '담주' → '다음 주', '12월 말까지' → '12월 31일까지', '12시반' → '12시 반'.
Only whole words are changed ('보낼' stays as it is).
"""
from calendar import monthrange
import re

from database.connection import korea_now

_EDGE = r'(?<![가-힣])'
_WORDS = (
    (re.compile(_EDGE + r'낼\s*모레(?![가-힣])'), '모레'),
    (re.compile(_EDGE + r'낼(?=\s|$|은|도|에|부터|까지|[0-9])'), '내일'),
    (re.compile(_EDGE + r'([월화수목금토일])욜(?=\s|$|에|은|도|날|마다|부터|까지|[0-9])'), r'\1요일'),
    (re.compile(_EDGE + r'담주(?=\s|$|에|는|도|부터|까지|[0-9월화수목금토일])'), '다음 주 '),
    (re.compile(_EDGE + r'담달(?=\s|$|에|는|도|부터|까지)'), '다음 달'),
    (re.compile(_EDGE + r'이따(?:가)?(?=\s)'), '오늘'),
    (re.compile(r'(\d{1,2})\s*시반'), r'\1시 반'),
)
_MONTH_END = re.compile(r'(?:(\d{1,2})\s*월|(이번|이)\s*달|(다음)\s*달|(연))\s*(?:말|끝)(?=\s*(?:까지|에|$))')


def _month_end(match):
    today = korea_now().date()
    if match[1]:
        month = int(match[1])
        year = today.year + (1 if month < today.month else 0)
    elif match[2]:
        year, month = today.year, today.month
    elif match[3]:
        year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    else:
        year, month = today.year, 12
    if not 1 <= month <= 12:
        return match[0]
    return f'{month}월 {monthrange(year, month)[1]}일'


def normalize(text):
    text = str(text or '')
    for pattern, repl in _WORDS:
        text = pattern.sub(repl, text)
    text = _MONTH_END.sub(_month_end, text)
    return re.sub(r'[ \t]{2,}', ' ', text).strip()


_TITLE_TAIL = re.compile(
    r'\s*(?:(?:을|를)\s*)?(?:(?P<verb>해|내|써|가|봐|와|들어|읽어|만들어|끝내|제출해|준비해|연습해|공부해)야\s*'
    r'(?:돼|됨|함|해|하는데|되는데|지|겠다|겠어)?|(?:하고\s*)?싶(?:은데|어|다|음)(?:\s.*)?|할\s*거(?:야|임))[.!~]*$')
_NOUN = {'내': '내기', '써': '쓰기', '가': '가기', '봐': '보기', '와': '오기', '들어': '듣기', '읽어': '읽기',
         '만들어': '만들기', '끝내': '끝내기', '제출해': '제출', '준비해': '준비', '연습해': '연습', '공부해': '공부'}


def tidy_title(title):
    """12-18: '과제 내야돼' → '과제 내기', '보고서 써야 함' → '보고서 쓰기', '영어공부 싶은데' → '영어공부'."""
    title = str(title or '').strip()
    match = _TITLE_TAIL.search(title)
    if not match or not title[:match.start()].strip(' ,.'):
        return title
    head = title[:match.start()].strip(' ,.')
    noun = _NOUN.get(match['verb'] or '')
    if noun and noun in ('제출', '준비', '연습', '공부') and head.endswith(noun):
        noun = None
    return f'{head} {noun}' if noun else head


_THANKS = re.compile(r'(?:고마워|고마워요|감사|감사해|감사합니다|땡큐|thx|thanks|ㄱㅅ|ㄳ)[요!~.ㅎㅋ ]*', re.I)
_OK = re.compile(r'(?:ㅇㅇ|ㅇㅋ|오케이|ok|okay|알겠어|알았어|좋아|굿|넵|네)[요!~.ㅎㅋ ]*', re.I)
_HELLO = re.compile(r'(?:안녕|안녕하세요|하이|hi|hello)[요!~.ㅎㅋ ]*', re.I)
_WHAT = re.compile(r'(?:너|넌)?\s*(?:뭐|무엇|뭘)\s*(?:를|을)?\s*(?:할\s*수\s*있|해\s*줄\s*수\s*있|할\s*줄\s*알)\S*\s*[?？]?|'
                   r'(?:사용법|도움말|어떻게\s*(?:써|쓰는|사용))\S*\s*[?？]?')
WHAT_TEXT = ('일정을 말로 넣고, 옮기고, 지울 수 있어요. 예: ‘내일 3시에 면담 1시간’, ‘그거 4시로 미뤄줘’, '
             '‘오늘 남은 일정 알려줘’, ‘내일 2시간 공부할 시간 찾아줘’.')


def reply(text):
    """A short answer to thanks, 'ㅇㅇ', a greeting or '뭐 할 수 있어?', when nothing is waiting. None otherwise."""
    text = str(text or '').strip()
    if _THANKS.fullmatch(text):
        return '천만에요. 더 필요한 게 있으면 말해 주세요.'
    if _OK.fullmatch(text):
        return '네. 필요한 게 있으면 말해 주세요.'
    if _HELLO.fullmatch(text):
        return '안녕하세요. 일정을 말로 넣거나 물어보세요. 예: ‘내일 3시에 면담 1시간’'
    if _WHAT.fullmatch(text):
        return WHAT_TEXT
    return None
