"""Agent replies in the words a first-time user knows: no TODO/회차 ID numbers, no '회차'.

The agent keeps IDs internally (tests and the CLI rely on them); the app shows this cleaned text.
"""
import re

DOMAIN_LABELS = {'Class Study': '공부', 'Careers': '진로·일', 'Relationship': '사람·관계', 'Lifestyle': '생활'}
FIELD_LABELS = {'title': '제목', 'content': '내용', 'domain': '분류', 'deadline': '마감일', 'deadline_time': '마감 시각',
                'location': '장소', 'project': '프로젝트', 'minutes': '소요 시간', 'energy': '에너지', 'progress': '진행 상태'}


def domain_label(domain):
    """'Careers' -> '진로·일'; unknown values are shown as they are."""
    return DOMAIN_LABELS.get(domain, domain or '')


_RULES = [
    (re.compile(r'회차\s*ID\s*\d+\s*만'), '이 일정만'),
    (re.compile(r'\b(' + '|'.join(FIELD_LABELS) + r'): '), lambda m: FIELD_LABELS[m[1]] + ': '),
    (re.compile('|'.join(re.escape(name) for name in DOMAIN_LABELS)), lambda m: DOMAIN_LABELS[m[0]]),
    # "(회차 12)", "(TODO ID:4)", "(회차 ID:13)"
    (re.compile(r'\s*\((?:TODO\s*ID|회차\s*ID|회차|ID)\s*[:：#]?\s*\d+\)', re.I), ''),
    # "(2026-12-08 07:00, 회차 ID:13)" -> "(2026-12-08 07:00)"
    (re.compile(r'\s*[,·]\s*(?:TODO\s*ID|회차\s*ID|회차|ID)\s*[:：#]?\s*\d+(?=\))', re.I), ''),
    # "'제목' 회차 13번: ", "- 회차 ID:13 · ", "회차 ID 13만 이동"
    (re.compile(r'(?:수행\s*)?회차\s*(?:ID\s*[:：#]?\s*\d+|\d+\s*번)\s*[:：·]?\s*', re.I), ''),
    # "기존 TODO 4번에" -> "기존 할 일에", "TODO 4번 수정" -> "할 일 수정", "TODO 4번 '보고서'" -> "'보고서'"
    (re.compile(r'TODO\s*(?:ID\s*[:：#]?\s*)?\d+\s*번?(?=에)', re.I), '할 일'),
    (re.compile(r'TODO\s*(?:ID\s*[:：#]?\s*)?\d+\s*번?\s*(?=수정)', re.I), '할 일 '),
    (re.compile(r'TODO\s*(?:ID\s*[:：#]?\s*)?\d+\s*번?\s*(?=[\'‘"]|의|$)', re.I), ''),
    # Questions that offer an ID as an answer
    (re.compile(r'(제목|날짜)(?:이나|나|\s*또는)\s*(?:회차|TODO)?\s*ID(?:를|로)?', re.I), r'\1을'),
    (re.compile(r',\s*(?:제목|날짜)?(?:이나|나|\s*또는)?\s*(?:회차|TODO)\s*ID'), ''),
    (re.compile(r'목록 번호,\s*'), '목록 번호나 '),
    (re.compile(r'\s*(?:회차|TODO)\s*ID'), ''),
    (re.compile(r'수행\s*회차'), '일정'),
    (re.compile(r'회차'), '일정'),
    (re.compile(r'Quest Log'), '오늘 화면'),
    (re.compile(r'(?:왼쪽\s*)?(?:🗓️\s*)?캘린더 탭'), '스케쥴러의 캘린더'),
    (re.compile(r'\bTODO\b'), '할 일'),
    (re.compile(r'날짜을'), '날짜를'),
    (re.compile(r'일정는'), '일정은'),
    (re.compile(r'일정를'), '일정을'),
    (re.compile(r'일정가'), '일정이'),
    (re.compile(r'일정와'), '일정과'),
    (re.compile(r'일정로(?!부터)'), '일정으로'),
    (re.compile(r'\s*\(수행 시간 겹침\)'), ''),
    (re.compile(r'승인할 변경 제안이 없어\.?'), '지금 저장할 변경 내용이 없어요. 무엇을 바꿀지 다시 말해 주세요.'),
    (re.compile(r'[ \t]{2,}'), ' '),
]


_LIST_DATE = re.compile(r'\((\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2})\)')


def _list_date(match):
    """'(2026-12-08 14:00)' in a list of choices -> '(오늘 14:00)', '(12월 10일 14:00)'."""
    from datetime import date
    from database.connection import korea_now
    day = date(int(match[1]), int(match[2]), int(match[3]))
    gap = (day - korea_now().date()).days
    label = {0: '오늘', 1: '내일', -1: '어제'}.get(gap) or f'{day.month}월 {day.day}일'
    return f'({label} {match[4]})'


def plain(text):
    """Remove internal ID numbers and jargon from a reply shown to the user."""
    text = str(text or '')
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    text = re.sub(r'목록 번호(?=나|를|로)', '번호', text)
    return _LIST_DATE.sub(_list_date, text)
