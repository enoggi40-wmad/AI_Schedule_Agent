"""12-18: two schedules in one sentence ('내일 9시에 운동하고 10시에 영어공부 1시간씩 넣어줘').

split() returns the sentence as two ordinary requests that share the day, the length ('…씩') and the verb,
or None. The controller runs them one after the other, and one [되돌리기] takes back both.
"""
import re

_CLOCK = r'(?:오전|오후|저녁|아침|밤)?\s*\d{1,2}\s*(?:시|:\d{2})'
_DAY = re.compile(r'^(?P<day>(?:오늘|내일|모레|다음\s*주\s*)?(?:[월화수목금토일]요일)?|\d{1,2}\s*월\s*\d{1,2}\s*일)\s*(?:에|에는)?\s*')
_JOIN = re.compile(r'(?:(?:넣|추가하|등록하|잡)고|하고|그리고|이랑|랑|,)\s*(?=(?:[^,]*?)' + _CLOCK + ')')
_EACH = re.compile(r'\s*((?:\d+|한|두|세)\s*시간(?:\s*반)?|\d+\s*분)\s*씩')
_LENGTH = re.compile(r'(?:\d+|한|두|세)\s*시간|\d+\s*분|부터|까지|~')
_VERB = re.compile(r'(?:추가|등록|넣어|잡아|만들어)\s*(?:해\s*)?(?:줘|주세요|줄래)?[.!]?$')


def split(text):
    text = text.strip()
    if len(re.findall(_CLOCK, text)) < 2 or re.search(r'부터|까지|~|매주|매일|마다', text):
        return None
    parts = _JOIN.split(text, maxsplit=1)
    if len(parts) != 2 or not re.search(_CLOCK, parts[0]) or not re.search(_CLOCK, parts[1]):
        return None
    first, second = parts[0].strip(), parts[1].strip()
    day = _DAY.match(first)
    day_word = (day['day'] or '').strip() if day else ''
    each = _EACH.search(second) or _EACH.search(first)
    length = each.group(1) if each else ''
    first, second = _EACH.sub('', first).strip(), _EACH.sub(' ', second).strip()
    verb = _VERB.search(second)
    verb_text = verb.group(0) if verb else '추가해줘'
    if not verb:
        return None
    second_body = second[:verb.start()].strip()
    if day_word and not _DAY.match(second_body)['day']:
        second_body = f'{day_word} {second_body}'
    half = re.search(r'(오후|저녁|밤)\s*\d', first)
    if half and not re.search(r'(?:오전|오후|저녁|아침|밤)\s*\d{1,2}\s*시', second_body):
        second_body = re.sub(r'(\d{1,2}\s*시)', half[1] + r' \1', second_body, count=1)  # '오후 2시 …, 5시' → 오후 5시
    if length and not _LENGTH.search(second_body):
        second_body += f' {length}'
    if length and not _LENGTH.search(first):
        first += f' {length}'
    first = re.sub(r'\s+', ' ', f'{first} {verb_text}')
    second = re.sub(r'\s+', ' ', f'{second_body} {verb_text}')
    return [first, second]


def merge(first, second):
    """One undo record for both saves (agent/undo.py records)."""
    if not first:
        return second
    if not second:
        return first
    changes = {table: {kind: dict(diff.get(kind, {})) for kind in ('added', 'removed', 'changed')}
               for table, diff in first['changes'].items()}
    for table, diff in second['changes'].items():
        into = changes.setdefault(table, {'added': {}, 'removed': {}, 'changed': {}})
        for kind in ('added', 'removed', 'changed'):
            into[kind].update(diff.get(kind, {}))
    titles = '’, ‘'.join(t for t in (first.get('title'), second.get('title')) if t)
    return {**first, 'changes': changes, 'title': titles}
