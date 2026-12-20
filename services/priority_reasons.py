"""2단계(12-18): one short, plain reason per '먼저 할 일', written by the local model from the code's facts.

The code still picks and orders the three (services/priorities.py). The model only rewords the facts the
code found (deadline, today's session, '중요', started, subtasks left, place) into one line of at most
MAX characters. It never sees anything else, and its line is thrown away when it carries a number, a
time or a day the facts do not have, names another to-do, or is too long: then the code's own first
reason is shown. Lines are kept per day and data, so the model runs once per change, not on every screen.

The model call waits at most WAIT seconds; a slower answer still lands in the cache for the next screen.
Tests and temporary databases do not call the model unless TODO_AGENT_AI_REASONS=1.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request

from database.connection import MODEL, OLLAMA_URL

MAX = 25
WAIT = 5.0
_CACHE = {}
_RUNNING = {}
_LOCK = threading.Lock()
_TOKEN = re.compile(r'\d+|오늘|내일|모레|어제|지났|[월화수목금토일]요일')


def enabled():
    """On for the real app; off in tests and for a temporary database unless asked for."""
    flag = os.environ.get('TODO_AGENT_AI_REASONS')
    if flag in ('0', '1'):
        return flag == '1'
    return 'TODO_AGENT_DB_PATH' not in os.environ


def facts(item):
    """What the model may use for one item: the code's reasons, without the countdown, plus the place."""
    lines = [re.sub(r'\s*\((?:\d+시간\s*)?(?:\d+분\s*)?뒤\)', '', text) for text in item['reasons']]
    place = (item['todo'].get('location') or '').strip()
    if place:
        code = ord(place[-1]) - 0xAC00
        lines.append(f"장소는 {place}{'이에요' if 0 <= code < 11172 and code % 28 else '예요'}")
    return lines


def code_reason(item):
    """The code's own line, shortened: '마감이 오늘이에요'."""
    text = facts(item)[0] if item['reasons'] else '오늘 하면 좋아요'
    return text if len(text) <= MAX else text[:MAX - 1] + '…'


def _key(items, today):
    return (today, tuple((item['todo']['id'], item['todo']['title'], tuple(facts(item))) for item in items))


def checked(line, item, others):
    """The model's line, or None when it says anything the facts do not."""
    if not isinstance(line, str):
        return None
    line = ' '.join(line.split()).strip(' "\'').replace(' / ', ', ').replace('/', ', ')
    if not line or len(line) > MAX:
        return None
    known = ' '.join(facts(item)) + ' ' + item['todo']['title']
    if any(token not in known for token in _TOKEN.findall(line)):
        return None  # a number, a time or a day the code did not give
    if any(other and other in line for other in others):
        return None  # talks about another to-do
    return line


def _prompt(items):
    rows = '\n'.join(f"{n}. ‘{item['todo']['title']}’: " + ' / '.join(facts(item))
                     for n, item in enumerate(items, 1))
    system = ('일정 앱이 오늘 먼저 할 일을 골랐다. 각 할 일마다 왜 먼저 하면 좋은지 한 줄로 쓴다.\n'
              '- 주어진 사실 중 가장 중요한 것 한두 개를 자연스럽게 묶는다. 없는 시간, 날짜, 숫자, 사실을 만들지 않는다.\n'
              f'- 한 줄은 {MAX}자 이내, 쉬운 존댓말(…예요/…해요), 할 일 이름은 쓰지 않는다.\n'
              '- 예: "마감이 오늘이에요 / 중요한 일이에요" → "오늘 마감인 중요한 일이에요"\n'
              '- 예: "지금 할 시간이에요 (~15:00) / 이미 시작한 일이에요" → "15:00까지 이어서 하면 돼요"\n'
              '- 예: "마감이 내일인데 아직 시간을 안 잡았어요" → "내일 마감인데 아직 시간을 안 잡았어요"\n'
              '- JSON 객체만 출력한다. 키는 목록 번호, 값은 그 번호의 한 줄. 예: {"1": "…", "2": "…"}')
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': rows}]


def ask_model(messages):
    """One answer from Ollama. Tests replace this."""
    payload = {'model': MODEL, 'stream': False, 'think': False, 'format': 'json',
               'options': {'temperature': 0}, 'messages': messages}
    request = urllib.request.Request(OLLAMA_URL, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.load(response)
    return json.loads(result['message']['content'])


def _write(items, key):
    try:
        answer = ask_model(_prompt(items))
        lines = [answer.get(str(n)) for n in range(1, len(items) + 1)] if isinstance(answer, dict) else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError):
        lines = None
    titles = [item['todo']['title'] for item in items]
    result = []
    for n, item in enumerate(items):
        line = lines[n] if isinstance(lines, list) and n < len(lines) else None
        others = [title for title in titles if title != item['todo']['title']]
        result.append(checked(line, item, others) or code_reason(item))
    with _LOCK:
        _CACHE[key] = result
        _RUNNING.pop(key, None)


def reasons(items, today, *, wait=WAIT, ask=True):
    """One line per item. ask=False: only what is already known (the chat answer never waits)."""
    if not items:
        return []
    key = _key(items, today)
    with _LOCK:
        if key in _CACHE:
            return list(_CACHE[key])
        worker = _RUNNING.get(key)
        if worker is None and ask and enabled():
            worker = threading.Thread(target=_write, args=(items, key), daemon=True)
            _RUNNING[key] = worker
            worker.start()
    if worker is not None and wait:
        worker.join(wait)
        with _LOCK:
            if key in _CACHE:
                return list(_CACHE[key])
    return [code_reason(item) for item in items]
