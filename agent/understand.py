"""Stage 2: the model reads the sentence once, the code does the rest.

The model gets today's and the coming two weeks' schedule as a short numbered list and fills in
ONE structured answer: what kind of change, which items, and the new date, time or length. It never
touches the database. The code checks every value against the sentence (a value the user did not
say is dropped), finds the item, checks overlaps and free time, and stages the usual proposal that
the user approves. Anything this layer does not understand goes back to the older tool-calling path.
"""
import json
import os
import re
import urllib.error
from datetime import date, datetime, timedelta

from agent.model_call import post
from database.connection import MODEL, db, korea_now
from services.legacy import session_collision, session_valid
from agent.readers import AgentError, _session, _session_query, _todo
from agent.actions import (_BARE_REQUEST, _clean_todo_changes, _need_info, _registration_domain, _stage, _stage_reschedule_plan,
                           _stage_scoped_sessions, _stage_session_fields, _stage_simple_todo, _stage_todo_edit,
                           _user_evidence, stage_single_creation, suggest_for_draft)
from agent.turn_state import clear_work
from database.connection import DOMAINS
from services.plain_text import DOMAIN_LABELS, domain_label
from services.todo_details import checklist, checklist_changes, progress_label, split_items

KINDS = ('create', 'move', 'resize', 'delete', 'complete', 'deadline', 'edit', 'other')
FIELDS = ('domain', 'title', 'location', 'note', 'subtasks')
WEEKDAYS = '월화수목금토일'
SCHEMA = {
    'type': 'object',
    'properties': {
        'kind': {'type': 'string', 'enum': list(KINDS)},
        'targets': {'type': 'array', 'items': {'type': 'string'}},
        'title': {'type': 'string'},
        'date': {'type': 'string'},
        'time': {'type': 'string'},
        'minutes': {'type': 'integer'},
        'add_minutes': {'type': 'integer'},
        'shift_minutes': {'type': 'integer'},
        'deadline': {'type': 'string'},
        'shift_days': {'type': 'integer'},
        'field': {'type': 'string', 'enum': list(FIELDS)},
        'value': {'type': 'string'},
    },
    'required': ['kind', 'targets'],
}
# The web app's chat also tells small talk, questions and impossible requests apart (agent/talk.py).
TALK_KINDS = ('ask', 'chat', 'cant')
MOODS = ('tired', 'sad', 'angry', 'worried', 'bored', 'lonely', 'happy', 'celebrate', 'love', 'cheer', 'hungry', 'sleepy', 'sick',
         'hello', 'bye', 'sorry', 'praise', 'about_you', 'other')
TALK_SCHEMA = {**SCHEMA, 'properties': {**SCHEMA['properties'], 'kind': {'type': 'string', 'enum': [*KINDS, *TALK_KINDS]},
                                        'mood': {'type': 'string', 'enum': list(MOODS)}}}
ACTION_KINDS = {'move', 'resize', 'delete', 'complete', 'deadline'}
_REPEAT = re.compile(r'매일|매주|날마다|마다|반복')
_CLOCK = re.compile(r'(?:(?:오전|오후|아침|저녁|밤|낮|새벽)\s*)?\d{1,2}\s*시(?!간)(?:\s*\d{1,2}\s*분|\s*반)?|\d{1,2}:\d{2}|정오|자정')
_SAYS_TIME = re.compile(_CLOCK.pattern + r'|같은\s*시간|그\s*시간')
_SAYS_DATE = re.compile(r'오늘|내일|모레|글피|어제|이번\s*주|다음\s*주|담주|[월화수목금토일]요일|\d{1,2}\s*월|\d{1,2}\s*일|\d{4}-\d')
_SAYS_LENGTH = re.compile(r'\d+\s*(?:시간|분)|시간\s*반|(?:한|두|세|네|다섯)\s*시간|반\s*시간|30분|\d+\s*h', re.I)
_SAYS_DAYS = re.compile(r'\d+\s*일|하루|이틀|사흘|나흘|일주일|\d+\s*주|한\s*주|[월화수목금토일]요일|내일|모레')
_MOVE_CUE = re.compile(r'옮|미뤄|미루|당겨|당기|바꿔|바꾸|변경|대신|말고|늦춰|늦추|일찍|늦게|로\s*하|으로\s*해|조정')
_TITLE_END = re.compile(r'\s*(?:을|를)?\s*(?:만들어야|해야|하려고|할\s*거야|할게|할래|있어|있음|있다|예정|잡혔어|'
                        r'추가해\s*줘|추가하고|추가|등록해\s*줘|등록하고|등록|잡아\s*줘|해야\s*해|하고\s*싶어)(?:\s.*)?$')
_GENERIC_TITLE = re.compile(r'(?:새\s*)?(?:일정|할\s*일|스케줄|약속|계획|뭐)?\s*(?:하나|한\s*개|좀|몇\s*개)?')
_ALL = re.compile(r'전부|전체|모두|모든|다\s*(?:지워|삭제|취소|미뤄|옮겨|당겨)')


def enabled():
    return os.environ.get('TODO_AGENT_UNDERSTAND', '1') != '0'


# ---------------------------------------------------------------- what the model sees

def when_label(day, clock=None):
    """'오늘 14:00', '내일', '12월 15일(화) 11:00' — the words a person uses, no IDs."""
    value = date.fromisoformat(day) if isinstance(day, str) else day
    gap = (value - korea_now().date()).days
    name = {-1: '어제', 0: '오늘', 1: '내일', 2: '모레'}.get(gap) or f'{value.month}월 {value.day}일({WEEKDAYS[value.weekday()]})'
    return f'{name} {clock}' if clock else name


def _end(row):
    end = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}") + timedelta(minutes=row['minutes'])
    return end.strftime('%H:%M')


def build_view(ctx):
    """Numbered sessions (s1..) and TODOs (t1..) the model may point at."""
    today = korea_now().date()
    sessions = list(_session_query((today - timedelta(days=1)).isoformat(),
                                   (today + timedelta(days=14)).isoformat()))[:40]
    todos = db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료' "
                       "ORDER BY id DESC LIMIT 30").fetchall()
    s_map = {f's{i}': row for i, row in enumerate(sessions, 1)}
    t_map = {f't{i}': row for i, row in enumerate(todos, 1)}
    lines = ['[일정]'] + [
        f"{ref} · {row['work_date']}({WEEKDAYS[date.fromisoformat(row['work_date']).weekday()]}) "
        f"{row['start_time']}–{_end(row)} {row['title']} ({row['minutes']}분)" for ref, row in s_map.items()]
    lines += ['[할 일]'] + [
        f"{ref} · {row['title']}" + (f" · 마감 {row['deadline']}" if row['deadline'] else '')
        + f" · {row['progress'] or '미진행'}" for ref, row in t_map.items()]
    return '\n'.join(lines), s_map, t_map


def _calendar_lines():
    today = korea_now().date()
    monday = today - timedelta(days=today.weekday())
    weeks = []
    for label, start in (('이번 주', monday), ('다음 주', monday + timedelta(days=7))):
        days = ', '.join(f"{WEEKDAYS[i]} {(start + timedelta(days=i)).isoformat()}" for i in range(7))
        weeks.append(f'{label}: {days}')
    return '\n'.join(weeks)


_RULES = """kind:
- create: 새 일정·할 일 등록 ("~할 거야", "~있어", "~해야 해", "추가해줘")
- move: 기존 일정의 날짜나 시작 시각 변경 ("옮겨", "미뤄", "바꾸재", "대신 ~에 할게", "말고 ~에")
- resize: 기존 일정의 길이 변경 ("2시간 반만 할래", "150분으로 줄여", "30분 더", "1시간 하자")
- delete: 일정 삭제·취소 ("지워", "취소해", "빼줘")
- complete: 할 일을 끝냄 ("끝냈어", "다 했어", "완료")
- deadline: 할 일의 마감 변경 ("마감 이틀 미뤄", "마감 금요일로")
- edit: 할 일의 분류·제목·장소·노트·세부 할 일 바꾸기 ("분류 공부로 바꿔", "제목을 ~로 바꿔", "장소 도서관으로", "메모에 ~ 적어줘", "세부 할 일에 ~ 추가")
- other: 조회, 질문, 추천, 인사, 그 밖의 것

targets: 목록의 번호(s1, t2 …). move/resize/delete는 s번호, complete/deadline/edit은 t번호(날짜를 말하면 그날의 s번호). 해당하는 것을 모두 넣고, 모르면 [].
edit: field는 domain(분류)·title(제목)·location(장소)·note(노트·메모)·subtasks(세부 할 일) 중 하나. value는 사용자가 말한 새 값 그대로, 말하지 않았으면 넣지 않는다.
date/time: 사용자가 말한 "새" 날짜(YYYY-MM-DD)·시각(HH:MM, 24시간). 말하지 않았으면 넣지 않는다. 오후 3시=15:00, 저녁 6시=18:00, 밤 9시=21:00.
"같은 시간"이면 time을 넣지 않는다(코드가 기존 시각을 쓴다).
minutes: 새 전체 길이(분). 2시간 반=150, 1시간=60. add_minutes: "30분 더"=30, "30분 줄여"=-30.
shift_minutes: 모두 "1시간씩 뒤로"=60, "30분 당겨"=-30. shift_days: 마감 "이틀 미뤄"=2.
create: title은 할 일 이름만(날짜·시각·길이 빼고). deadline은 "~까지"의 날짜. minutes는 말한 길이만.
없는 값은 지어내지 않는다."""
_RULES_PROMPT = """일정 앱의 문장 해석기다. 사용자 문장을 읽고 JSON 하나만 답한다. 대화하지 않는다.
지금: {now:%Y-%m-%d %H:%M} ({weekday}요일), 오늘 {now:%Y-%m-%d}, 내일 {tomorrow:%Y-%m-%d}, 모레 {after:%Y-%m-%d}
{calendar}

""" + _RULES + """

{view}"""
_TALK_RULES = "일정 앱의 문장 해석기다. 사용자 문장을 읽고 JSON 하나만 답한다.\n\n" + _RULES.replace(
    '- other: 조회, 질문, 추천, 인사, 그 밖의 것', """- ask: 자기 일정·할 일에 대한 질문 ("내일 바빠?", "면담 다음에 뭐 있어?")
- chat: 인사, 기분, 잡담, 앱에 대한 말. mood를 고른다: tired(힘듦·지침) sad(슬픔·망함·속상) angry(짜증·화) worried(걱정·긴장·불안) bored(심심) lonely(외로움) happy(기분 좋음) celebrate(생일·합격·축하할 일) love(좋아해·보고싶어) cheer(응원·위로·칭찬해 달라) hungry(배고픔) sleepy(졸림) sick(아픔) hello(만남 인사) bye(작별·잘자) sorry(미안) praise(앱 칭찬) about_you(앱의 취향·마음을 물음) other
- cant: 일정 앱이 할 수 없는 부탁이나 질문 ("날씨 어때?", "음악 틀어줘", "문자 보내줘", "맛집 찾아줘", "번역해줘")""")


def _prompt(text, ctx, view):
    now = korea_now()
    recent = [m for m in ctx.messages if m.get('role') in ('user', 'assistant') and m.get('content')][-4:]
    history = '\n'.join(f"{'사용자' if m['role'] == 'user' else '앱'}: {str(m['content'])[:160]}" for m in recent)
    if ctx.talk:
        # The rules come first and never change, so Ollama keeps them read between questions.
        system = _TALK_RULES + f"""

지금: {now:%Y-%m-%d %H:%M} ({WEEKDAYS[now.weekday()]}요일), 오늘 {now:%Y-%m-%d}, 내일 {(now + timedelta(days=1)):%Y-%m-%d}, 모레 {(now + timedelta(days=2)):%Y-%m-%d}
{_calendar_lines()}

{view}"""
    else:
        system = _RULES_PROMPT.format(now=now, weekday=WEEKDAYS[now.weekday()], tomorrow=now + timedelta(days=1),
                                      after=now + timedelta(days=2), calendar=_calendar_lines(), view=view)
    user = (f'최근 대화:\n{history}\n\n' if history else '') + f'문장: {text}'
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def ask_model(messages, schema=SCHEMA):
    """One structured answer from Ollama. Tests replace this function."""
    result = post({'model': MODEL, 'stream': False, 'think': False, 'format': schema,
                   'options': {'temperature': 0, 'num_predict': 400}, 'messages': messages}, 90)
    return json.loads(result['message']['content'])


def understand(text, ctx):
    """The model's reading of the sentence, or None when the model is unavailable."""
    view, s_map, t_map = build_view(ctx)
    try:
        parsed = ask_model(_prompt(text, ctx, view), TALK_SCHEMA) if ctx.talk else ask_model(_prompt(text, ctx, view))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(parsed, dict) or parsed.get('kind') not in (*KINDS, *TALK_KINDS):
        return None
    parsed['targets'] = [str(t).strip().lower() for t in parsed.get('targets') or [] if str(t).strip()]
    return _checked(parsed, text), s_map, t_map


# ---------------------------------------------------------------- the code's checks

def _valid_date(value):
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        return ''
    today = korea_now().date()
    return day.isoformat() if today - timedelta(days=1) <= day <= today + timedelta(days=366) else ''


def _valid_time(value):
    match = re.fullmatch(r'(\d{1,2}):(\d{2})', str(value or '').strip())
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        return ''
    return f'{int(match[1]):02d}:{match[2]}'


def _number(value, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high and number != 0 else None


def _checked(p, text):
    """Keep only values the sentence actually says; the code's own reading wins when it is certain."""
    evidence = _user_evidence(text)
    instead = re.search(r'말고\s*(.+)', text)
    to_day = _user_evidence(instead[1])['date_value'] if instead else ''
    if to_day and p.get('kind') not in ('delete', 'complete', 'deadline', 'create'):
        p['kind'] = 'move'  # '운동 내일 말고 모레로 해줘': a move to the day after 말고
    shift = re.search(r'일찍|늦게|당겨|당기|앞당|미뤄|미루|늦춰|늦추', text)
    if (shift and evidence['minutes_value'] and p.get('kind') in ('resize', 'move')
            and not re.search(r'늘려|줄여|동안|더\s|만\s*(?:할|하|해)|(?:분|시간|반)\s*(?:으로|로)', text)):
        p['kind'] = 'move'  # '30분 당겨줘', '30분 늦춰줘': the start moves, the length stays
    p['date'] = _valid_date(p.get('date')) if _SAYS_DATE.search(text) else ''
    if to_day and p['kind'] == 'move':
        p['date'] = to_day
    p['deadline'] = _valid_date(p.get('deadline')) if _SAYS_DATE.search(text) else ''
    p['time'] = _valid_time(p.get('time')) if _SAYS_TIME.search(text) else ''
    if len(_CLOCK.findall(text)) == 1 and evidence['time_value']:
        p['time'] = evidence['time_value']  # one clock time in the sentence: the parser is exact
    if (evidence['ambiguous_hour'] and p['time'] and 1 <= int(p['time'][:2]) <= 6
            and not re.search(r'오전|새벽|아침', text)):
        p['time'] = f"{int(p['time'][:2]) + 12:02d}{p['time'][2:]}"  # 12-18: '내일 3시 면담' is 15:00, as elsewhere
    length = _SAYS_LENGTH.search(text)
    p['minutes'] = _number(p.get('minutes'), 5, 1440) if length else None
    p['add_minutes'] = _number(p.get('add_minutes'), -1440, 1440) if length else None
    p['shift_minutes'] = _number(p.get('shift_minutes'), -1440, 1440) if length else None
    p['shift_days'] = _day_shift(text) or (_number(p.get('shift_days'), -366, 366) if _SAYS_DAYS.search(text) else None)
    if p['kind'] in ('resize', 'create') and evidence['minutes_value']:
        # The code's duration parser is exact ('1시간 30분' = 90). '1시간으로 늘려', '2시간만' give the new length;
        # '30분 더', '30분 줄여' change it by that much.
        absolute = re.search(r'(?:분|시간|반)\s*(?:으로|로|만|동안)', text)
        up, down = re.search(r'더|추가로|늘려', text), re.search(r'줄여|빼|덜|단축', text)
        if p['kind'] == 'resize' and not absolute and (up or down):
            p['minutes'], p['add_minutes'] = None, evidence['minutes_value'] * (-1 if down else 1)
        elif not re.search(r'일찍|늦게', text):
            p['minutes'], p['add_minutes'] = evidence['minutes_value'], None
    span = time_span(text)
    if span and p['kind'] == 'resize':
        p['kind'] = 'move'  # 12-20: '9시부터 12시야' gives both ends, so the length is not asked again
    if span and p['kind'] in ('create', 'move'):
        # '오후 3시 ~ 5시반', '3시부터 5시 반까지', '15:00-17:30': the start and the length both come from the code.
        p['time'], p['minutes'] = span
        if p['kind'] == 'move':
            p['span_minutes'], p['shift_minutes'] = span[1], None
    if p['kind'] == 'move' and not p['shift_minutes'] and not p.get('span_minutes') and evidence['minutes_value']:
        later, earlier = re.search(r'늦게|뒤로|미뤄|늦춰|늦추', text), re.search(r'일찍|앞당|당겨|당기|앞으로', text)
        if bool(later) != bool(earlier):
            p['shift_minutes'] = evidence['minutes_value'] * (1 if later else -1)
    if p['shift_minutes'] and not _CLOCK.search(text):
        p['time'] = ''  # '30분 일찍': the shift is the change, not a clock time the model worked out
    p['title'] = clean_title(p.get('title'))
    p['field'] = p.get('field') if p.get('field') in FIELDS else ''
    p['value'] = str(p.get('value') or '').strip()[:200]
    return p


_SPAN = re.compile(r'(' + _CLOCK.pattern + r')\s*(?:부터|에서|~|∼|～|-)\s*(' + _CLOCK.pattern + r')\s*(?:까지)?')


def _clock_reading(part):
    """(minute of the day, sure about 오전/오후) for '오후 5시 30분', '5시반', '17:30'."""
    evidence = _user_evidence(part)
    if evidence['time_value']:
        hour, minute = map(int, evidence['time_value'].split(':'))
        return hour * 60 + minute, True
    if evidence['ambiguous_hour']:
        return (evidence['ambiguous_hour'] % 12) * 60 + int(_minute(part)), False
    return None, False


_FIX_TAIL = (r'(?:짜리)?\s*(?:이야|야|이에요|예요|에요|이요|요|임|으로|로)?\s*(?:(?:바꿔|변경해|수정해|해|늘려|줄여)\s*(?:줘|주세요)?|'
             r'할게|할\s*거야|할거야|하자|할래)?\s*[.!]*')
_FIX_HEAD = r'(?:아니(?:야|요)?\s*[,，]?\s*)?(?:(?:그거|시간은?)\s*)?(?:(?:오늘|내일|모레|글피)\s*)?'
_FIX_SPAN = re.compile(_FIX_HEAD + _SPAN.pattern + _FIX_TAIL)
_FIX_END = re.compile(_FIX_HEAD + r'(' + _CLOCK.pattern + r')\s*까지' + _FIX_TAIL)
_FIX_LENGTH = re.compile(_FIX_HEAD + r'(?:\d+\s*시간(?:\s*(?:\d+\s*분|반))?|\d+\s*분|(?:한|두|세|네|다섯)\s*시간(?:\s*반)?)' + _FIX_TAIL)


def time_fix(text, row):
    """12-20: '내일 9시부터 12시야', '12시까지야', '3시간짜리야' right after a schedule was saved.

    The new date, start and length of that schedule, or None when the sentence says anything else."""
    evidence = _user_evidence(text)
    start = int(row['start_time'][:2]) * 60 + int(row['start_time'][3:])
    said_half = re.search(r'오전|오후|아침|저녁|밤|낮|새벽|정오|자정', text)
    new = {'date': evidence['date_value'] or row['work_date'], 'time': row['start_time'], 'minutes': row['minutes']}
    if _FIX_SPAN.fullmatch(text):
        span = time_span(text)
        if not span:
            return None
        new['time'], new['minutes'] = span
        if not said_half and (int(span[0][:2]) * 60 + int(span[0][3:])) % 720 == start % 720:
            new['time'] = row['start_time']  # the same hour as now: the same half of the day
    elif match := _FIX_END.fullmatch(text):
        end, sure = _clock_reading(match[1])
        if end is None:
            return None
        while end <= start and end < 1440:
            end += 1440 if sure else 720
        new['minutes'] = end - start
    elif _FIX_LENGTH.fullmatch(text) and evidence['minutes_value']:
        new['minutes'] = evidence['minutes_value']
    else:
        return None
    return new if 5 <= new['minutes'] <= 1440 else None


def time_span(text):
    """'오후 3시 ~ 오후 5시 30분', '3시부터 5시 반까지', '15:00-17:30' -> ('15:00', 150); None otherwise.

    A bare hour is read as the afternoon for 1~7시, and the end always comes after the start."""
    match = _SPAN.search(text)
    if not match:
        return None
    start, start_sure = _clock_reading(match[1])
    end, end_sure = _clock_reading(match[2])
    if start is None or end is None:
        return None
    if not start_sure:
        if end_sure:
            start = max((m for m in (start, start + 720) if m < end), default=start)
        elif start < 8 * 60:
            start += 720
    for _ in range(2):  # '10시~1시' ends the next day at 01:00
        if not end_sure and end <= start:
            end += 720
    minutes = end - start
    if not 0 < minutes <= 1440 or start >= 1440:
        return None
    return f'{start // 60:02d}:{start % 60:02d}', minutes


_DAY_WORDS = {'하루': 1, '이틀': 2, '사흘': 3, '나흘': 4, '닷새': 5, '일주일': 7, '한 주': 7, '한주': 7}


def _day_shift(text):
    """'이틀 미뤄줘' = +2, '3일 당겨줘' = -3; None unless the sentence says both how far and which way."""
    later, earlier = re.search(r'미뤄|미루|늦춰|늦추|연장|뒤로', text), re.search(r'당겨|당기|앞당|앞으로', text)
    if bool(later) == bool(earlier):
        return None
    days = next((n for word, n in _DAY_WORDS.items() if word in text), None)
    match = re.search(r'(\d{1,3})\s*(일|주)(?!\s*(?:까지|에|요일))', text)
    if days is None and match:
        days = int(match[1]) * (7 if match[2] == '주' else 1)
    return (days if later else -days) if days else None


def clean_title(title):
    """'발표 자료 만들어야 해' -> '발표 자료'."""
    from agent.casual import tidy_title
    return tidy_title(re.sub(r'\s+', ' ', _TITLE_END.sub('', str(title or '').strip())).strip(' .,!?~'))[:100]


def guess_title(text):
    """The words left after dates, times and lengths are taken out: '금요일까지 발표 자료 만들어야 해' -> '발표 자료'."""
    rest = _CLOCK.sub(' ', text)
    rest = _SAYS_LENGTH.sub(' ', rest)
    rest = re.sub(r'(?:이번|다음)\s*주|오늘|내일|모레|글피|[월화수목금토일]요일|\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{2}-\d{2}', ' ', rest)
    rest = re.sub(r'(?<=\s)(?:까지|부터|에서|에는|에|동안|씩)(?=\s|$)|^(?:까지|부터|에)\s', ' ', ' ' + rest + ' ')
    rest = re.sub(r'(까지|부터)(?=\s)', ' ', rest)
    return clean_title(rest)


def _squash(text):
    return re.sub(r'\s+', '', str(text or ''))


def _named_todos(text, t_map):
    """TODOs whose title is written in the sentence (spaces ignored), longest names first."""
    plain = _squash(text)
    found = [row for row in t_map.values() if len(_squash(row['title'])) >= 2 and _squash(row['title']) in plain]
    found.sort(key=lambda row: -len(row['title']))
    # '보고서' inside '보고서 제출' drops out; two TODOs with the same title both stay.
    return [row for row in found if not any(_squash(row['title']) in _squash(other['title'])
                                            and _squash(row['title']) != _squash(other['title']) for other in found)]


def _mentioned(title, text, ctx):
    """The user named this item: a word of its title ('면담'), its short form ('졸작'), or it was just discussed."""
    plain = _squash(text)
    words = [word for word in str(title).split() if len(word) >= 2]
    if _squash(title) in plain or any(word in plain for word in words):
        return True
    if len(words) >= 2 and words[0][0] + words[1][0] in plain:
        return True
    recent = ' '.join(str(m.get('content') or '') for m in ctx.messages[-6:] if m.get('role') in ('user', 'assistant'))
    return _squash(title) in _squash(recent)


def _targets(p, s_map, t_map, text, ctx):
    sessions = [s_map[ref] for ref in p['targets'] if ref in s_map]
    todos = [t_map[ref] for ref in p['targets'] if ref in t_map]
    named = _named_todos(text, t_map)
    if named:
        # The title written in the sentence decides which TODO; the model may only narrow it down.
        ids = {row['id'] for row in named}
        sessions = [row for row in sessions if row['todo_id'] in ids]
        todos = [row for row in todos if row['id'] in ids] or named
    elif not _ALL.search(text):
        # Never act on something the user did not name (e.g. '발표 자료' must not become '보고서 제출').
        sessions = [row for row in sessions if _mentioned(row['title'], text, ctx)]
        todos = [row for row in todos if _mentioned(row['title'], text, ctx)]
    return sessions, todos


def _sessions_of(todos, s_map, *, upcoming=True):
    today = korea_now().date().isoformat()
    ids = {row['id'] for row in todos}
    return [row for row in s_map.values() if row['todo_id'] in ids and (not upcoming or row['work_date'] >= today)]


def free_slots(day, minutes, todo_id, exclude_id=None, *, near=None, deadline=None, deadline_time=None, count=3):
    """Up to three start times on that day that are in the future and overlap nothing."""
    now = korea_now().replace(tzinfo=None)
    starts = list(range(8 * 60, 22 * 60 + 1, 30))
    if near:
        hour, minute = map(int, near.split(':'))
        anchor = hour * 60 + minute
        starts.sort(key=lambda m: (m < anchor, abs(m - anchor), m))  # later times first: things get postponed
    found = []
    for start in starts:
        clock = f'{start // 60:02d}:{start % 60:02d}'
        if datetime.fromisoformat(f'{day}T{clock}') <= now or clock == near:
            continue
        ok, _ = session_valid(day, clock, minutes, deadline, deadline_time)
        conflict, _ = session_collision(day, clock, minutes, None, todo_id, exclude_session_id=exclude_id)
        if ok and not conflict:
            found.append(clock)
        if len(found) == count:
            break
    return sorted(found)


def _slots_text(day, row, *, near=None):
    slots = free_slots(day, row['minutes'], row['todo_id'], row['id'], near=near,
                       deadline=row['deadline'], deadline_time=row['deadline_time'])
    return f" {when_label(day)} 비어 있는 시간: {', '.join(slots)}." if slots else ''


def _item(row):
    return f"‘{row['title']}’({when_label(row['work_date'], row['start_time'])})"


def _eun(word):
    """은/는 after a Korean word: '팀 회의는', '빨래는', '치과 예약은'."""
    code = ord(str(word or ' ')[-1]) - 0xAC00
    return '은' if 0 <= code < 11172 and code % 28 else '는'


_QUESTION = re.compile(r'\?\s*$|언제야|언제지|몇\s*시야|뭐야|있어\?|알려\s*줘')


# ---------------------------------------------------------------- turning the reading into a proposal

def _say(ctx, status, message, **extra):
    print('AI > ' + message)
    ctx.messages.append({'role': 'assistant', 'content': message})
    key = 'question' if status == 'needs_information' else 'message'
    return {'status': status, key: message, 'message': message, **extra}


def _staged(ctx):
    summary = ctx.pending['summary']
    ctx.messages.append({'role': 'assistant', 'content': '변경 제안: ' + summary})
    return {'status': 'awaiting_user_approval', 'summary': summary, 'pending': summary}


def _choose(ctx, kind, rows, p, question):
    ctx.understand_draft = {'kind': kind, 'choices': [row['id'] for row in rows], 'p': p}
    lines = '\n'.join(f"{i}. {_item(row)}" for i, row in enumerate(rows[:8], 1))
    return _say(ctx, 'needs_information', f'{question}\n\n{lines}')


def _move(ctx, row, p):
    row = _session(row['id'])
    new_date = p.get('date') or row['work_date']
    new_time = p.get('time') or row['start_time']
    if p.get('shift_minutes'):
        if datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}") <= korea_now().replace(tzinfo=None):
            # '면담 30분 일찍 시작하재' after the meeting began: say so instead of an odd 'cannot move to 13:30'.
            return _say(ctx, 'needs_information',
                        f"{_item(row)} 일정은 이미 시작했거나 지난 일정이라 앞뒤로 옮길 수 없어요. "
                        '다른 날로 옮기려면 날짜와 시간을 말해 주세요. 예: 내일 오후 2시로 옮겨줘')
        start = datetime.fromisoformat(f'{new_date}T{new_time}') + timedelta(minutes=p['shift_minutes'])
        new_date, new_time = start.strftime('%Y-%m-%d'), start.strftime('%H:%M')
    minutes = p.get('span_minutes') or row['minutes']
    if (new_date, new_time, minutes) == (row['work_date'], row['start_time'], row['minutes']):
        ctx.understand_draft = {'kind': 'move', 'sid': row['id'], 'date': p.get('date')}
        return _say(ctx, 'needs_information',
                    f"{_item(row)} 일정을 언제로 옮길까요?{_slots_text(row['work_date'], row, near=row['start_time'])}"
                    ' 예: 내일 오후 3시')
    try:
        _stage_session_fields(ctx, row, {'work_date': new_date, 'start_time': new_time, 'minutes': minutes})
    except AgentError as exc:
        ctx.understand_draft = {'kind': 'move', 'sid': row['id'], 'date': new_date}
        reason = str(exc).replace('일정 충돌: ', '')
        return _say(ctx, 'needs_information',
                    f"{when_label(new_date, new_time)}에는 옮길 수 없어요 ({reason}).{_slots_text(new_date, row, near=new_time)}"
                    ' 다른 시간을 말해 주세요.')
    return _staged(ctx)


def _resize(ctx, row, p):
    row = _session(row['id'])
    minutes = p.get('minutes') or (row['minutes'] + p['add_minutes'] if p.get('add_minutes') else None)
    if not minutes or minutes == row['minutes'] or not 5 <= minutes <= 1440:
        ctx.understand_draft = {'kind': 'resize', 'sid': row['id']}
        return _say(ctx, 'needs_information',
                    f"{_item(row)} 일정을 몇 분 동안 할까요? 지금은 {row['minutes']}분이에요. 예: 2시간 반")
    try:
        _stage_session_fields(ctx, row, {'minutes': minutes})
    except AgentError as exc:
        ctx.understand_draft = {'kind': 'resize', 'sid': row['id']}
        return _say(ctx, 'needs_information',
                    f"{minutes}분으로는 바꿀 수 없어요 ({str(exc).replace('일정 충돌: ', '')}). 다른 길이를 말해 주세요.")
    return _staged(ctx)


def _delete(ctx, rows):
    days = sorted({row['work_date'] for row in rows})
    result = _stage_scoped_sessions({'start': days[0], 'end': days[-1], 'ids': sorted(row['id'] for row in rows)}, ctx)
    return _staged(ctx) if result.get('status') == 'awaiting_user_approval' else None


def _said(title, text):
    """A title the model wrote must come from the sentence, not from the schedule list."""
    return any(word in _squash(text) for word in str(title).split() if len(word) >= 2)


def _create(ctx, p, text):
    if not _said(p['title'], text):
        p['title'] = guess_title(text)
    at = text.rfind(p['title']) if ctx.talk and p['title'] else -1
    if at >= 0:  # '… 과제 내야돼' read as '과제': keep what is to be done with it ('과제 내기')
        from agent.casual import tidy_title
        whole = tidy_title(text[at:])
        if re.fullmatch(re.escape(p['title']) + r'\s*(?:을|를)?\s*\S+기', whole):
            p['title'] = whole
    if _GENERIC_TITLE.fullmatch(p['title']) or _BARE_REQUEST.fullmatch(text):
        p['title'] = ''
    if _REPEAT.search(text):
        return None
    if not p['title']:
        fields = {'title': '', 'scheduled_request': True, 'date': p['date'], 'time': p['time']}
        return _ask_create(ctx, fields, '어떤 일정을 등록할까요? 예: 내일 오후 3시에 공부 1시간')
    if p['date'] and not p['time'] and re.search(r'까지', text) and p['deadline'] in ('', p['date']):
        p['deadline'], p['date'] = p['date'], ''  # '금요일까지 ~해야 해' is a deadline, not a start
    title, day, clock, minutes = p['title'], p['date'], p['time'], p['minutes']
    if not minutes and day and clock:
        minutes = p['minutes'] = _user_evidence(text)['minutes_value']
    fields = {'title': title, 'scheduled_request': True, 'date': day, 'time': clock}
    if minutes:
        fields['minutes'] = minutes
    from services.places import named_place
    place = named_place(text)  # UI 8단계: '학교에서 스터디' with 학교 on the map: travel time counts
    if place:
        fields['location'] = place
    if p['deadline'] and not day:
        args = {'title': title, 'content': '', 'domain': _registration_domain(title, None),
                'deadline': p['deadline'], 'deadline_time': '', 'date': '', 'time': '', 'minutes': 0,
                'location': place, 'project': '', 'fixed': False}
        stage_single_creation(args, ctx)
        return _staged(ctx) if ctx.pending else None
    if not clock and not (day and _user_evidence(text)['ambiguous_hour']):
        # A6: no time yet → code suggests free slots (on the named day, if any) instead of asking.
        if p['deadline']:
            fields['deadline'] = p['deadline']
        result = suggest_for_draft(ctx, fields, day=day or '')
        ctx.messages.append({'role': 'assistant', 'content': result['question']})
        return result
    if not day:
        return _ask_create(ctx, fields, f"‘{title}’{_eun(title)} 어느 날 할까요?")
    if not clock:
        return _ask_create(ctx, fields, f"‘{title}’{_eun(title)} {when_label(day)} 몇 시에 시작할까요?")
    if not minutes:
        return _ask_create(ctx, fields, f"‘{title}’{_eun(title)} 얼마나 걸릴 예정이에요? 예: 1시간, 30분")
    ok, reason = session_valid(day, clock, minutes, None, None)
    if not ok:
        fields.pop('time')
        return _ask_create(ctx, fields, f'{reason} 다른 시작 시간을 알려 주세요.')
    args = {'title': title, 'content': '', 'domain': _registration_domain(title, None), 'deadline': '',
            'deadline_time': '', 'date': day, 'time': clock, 'minutes': minutes, 'location': place,
            'project': '', 'fixed': False}
    result = stage_single_creation(args, ctx)
    if result.get('status') == 'needs_information':
        ctx.messages.append({'role': 'assistant', 'content': result.get('question', '')})
        return result
    return _staged(ctx)


def _ask_create(ctx, fields, question):
    result = _need_info(ctx, 'create_todo', fields, question)
    ctx.messages.append({'role': 'assistant', 'content': question})
    return result


# ---------------------------------------------------------------- a TODO's own fields: 분류, 제목, 장소, 노트, 세부 할 일

_FIELD_CUES = (('domain', re.compile(r'분류|카테고리|종류|영역')),
               ('subtasks', re.compile(r'세부\s*(?:할\s*일|항목|작업)|체크\s*리스트')),
               ('note', re.compile(r'노트|메모')),
               ('title', re.compile(r'제목|이름')),
               ('location', re.compile(r'장소|위치')))
FIELD_WORDS = {'domain': '분류', 'title': '제목', 'location': '장소', 'note': '노트', 'subtasks': '세부 할 일'}
_DOMAIN_WORDS = (('Class Study', r'공부|수업|학교|강의|과제|시험|스터디|학업'),
                 ('Careers', r'진로·일|진로|취업|커리어|회사|업무|알바|직장|일'),
                 ('Relationship', r'사람·관계|사람|관계|친구|가족|모임'),
                 ('Lifestyle', r'생활|운동|건강|취미|일상|집안일'))
_DOMAIN_CHOICES = '공부 / 진로·일 / 사람·관계 / 생활'
_CHANGE_VERB = re.compile(r'바꾸|바꿔|바꿀|변경|수정|고쳐|고치|추가|적어|넣어|써\s*줘|기록')
_ANSWER_END = re.compile(r'\s*(?:(?:으로|로)\s*)?(?:바꿔\s*(?:줘|주세요)?|변경해\s*(?:줘|주세요)?|해\s*(?:줘|주세요)?|할래|할게|하자|'
                         r'이요|요|이야|야)?[.!]?\s*$')


def field_cue(text):
    """The field the sentence names ('분류', '제목' …); '' when it names none or several."""
    found = [name for name, cue in _FIELD_CUES if cue.search(text)]
    return found[0] if len(found) == 1 else ''


def _without_titles(text, todos):
    for row in todos:
        for name in {str(row['title']), _squash(row['title'])}:
            if len(name) >= 2:
                text = text.replace(name, ' ')
    return text


def domain_value(text, *, answer=False):
    """'공부로 바꿔줘', '분류를 진로로' or the answer '공부' -> the stored domain name; '' when not said."""
    folded = text.casefold()
    for name in DOMAINS:
        if name.casefold() in folded:
            return name
    for name, words in _DOMAIN_WORDS:
        if answer and any(re.fullmatch(rf'\s*(?:{words})\s*[.!]?\s*', said) for said in (text, _ANSWER_END.sub('', text))):
            return name
        if re.search(rf'(?:^|\s|분류(?:를|을|은|는|도)?)\s*(?:{words})\s*(?:으로|로)(?=\s|$|바|변|해|수)', text):
            return name
    return ''


def _ieyo(word):
    code = ord(str(word or ' ')[-1]) - 0xAC00
    return '이에요' if 0 <= code < 11172 and code % 28 else '예요'


def text_value(field, text):
    """The new value written in a sentence ('장소 도서관으로 바꿔줘' -> '도서관'); '' when not written."""
    if field == 'domain':
        return domain_value(text)
    if field == 'note':
        match = (re.search(r'(?:노트|메모)\s*[:：]\s*(?P<value>.+)$', text, re.S)
                 or re.search(r'(?:노트|메모)(?:에|를|을|는)?\s*(?P<value>.+?)\s*(?:이?라고)\s*(?:적어|써|저장|기록|남겨|해)', text))
    elif field == 'subtasks':
        cue = r'(?:세부\s*(?:할\s*일|항목|작업)|체크\s*리스트)'
        match = (re.search(rf'{cue}\s*[:：]\s*(?P<value>.+)$', text, re.S)
                 or re.search(rf'{cue}(?:에|로|으로|는)?\s*(?P<value>.+?)(?:을|를)?\s*(?:추가|넣어|넣)', text))
    else:
        cue = dict(_FIELD_CUES)[field].pattern
        match = re.search(rf'(?:{cue})(?:을|를|은|는|도)?\s*[‘\'"“]?(?P<value>.+?)[’\'"”]?\s*(?:으로|로|에서)\s*'
                          r'(?:바꿔|바꾸|변경|수정|고쳐|해|할래|하자)', text)
    return match['value'].strip(' .,‘’\'"“”') if match else ''


def answer_value(field, text):
    """The whole reply is the value: '공부', '도서관으로', '자료 조사, 초안 작성'."""
    if field == 'domain':
        return domain_value(text, answer=True)
    if field in ('title', 'location'):
        value = re.sub(r'\s*(?:으로|로|에서)\s*(?:바꿔\s*(?:줘|주세요)?|해\s*(?:줘|주세요)?|할래|하자)?[.!]?\s*$', '', text.strip())
        return value.strip(' .‘’\'"“”')
    if field == 'note':
        return re.sub(r'^\s*(?:노트|메모)\s*[:：]\s*', '', text).strip()
    return text.strip()


def _todo_label(todo):
    """‘데이터 베이스 공부’(내일 13:00): the title and its next session, so same-name TODOs stay apart."""
    row = db.execute('SELECT work_date, start_time FROM work_sessions WHERE todo_id=? AND work_date>=? '
                     'ORDER BY work_date, start_time LIMIT 1', (todo['id'], korea_now().date().isoformat())).fetchone()
    return f"‘{todo['title']}’" + (f"({when_label(row['work_date'], row['start_time'])})" if row else '')


def _ask_value(ctx, todo, field, prefix=''):
    ctx.understand_draft = {'kind': 'edit', 'tid': todo['id'], 'field': field}
    label = _todo_label(todo)
    if field == 'domain':
        now = domain_label(todo['domain']) or '없음'
        question = f"{label}의 분류를 무엇으로 바꿀까요? 지금은 {now}{_ieyo(now)}. ({_DOMAIN_CHOICES})"
    elif field == 'title':
        question = f"{label}의 새 제목을 알려 주세요."
    elif field == 'location':
        question = f"{label}의 장소를 어디로 바꿀까요? 예: 도서관"
    elif field == 'note':
        question = f"{label} 노트에 무엇을 적을까요?"
    else:
        question = f"{label}에 추가할 세부 할 일을 알려 주세요. 예: 자료 조사, 초안 작성"
    return _say(ctx, 'needs_information', prefix + question)


def _stage_edit(ctx, todo, field, value):
    """Stage one field change of a TODO for approval, or ask again when the value cannot be used."""
    todo = _todo(todo['id'])
    label, word = _todo_label(todo), FIELD_WORDS[field]
    ctx.last_todo_ids, ctx.selected_todo_id = [todo['id']], todo['id']
    if not value:
        return _ask_value(ctx, todo, field)
    if field in ('domain', 'title', 'location'):
        old = todo[field] or ''
        shown = domain_label if field == 'domain' else (lambda v: v)
        if value == old:
            return _ask_value(ctx, todo, field, f"{word}는 이미 {shown(value)}{_ieyo(shown(value))}. ")
        changes = _clean_todo_changes(todo, {field: value})
        summary = f"{label} · {word} {shown(old) or '없음'} → {shown(value)}"
        _stage_todo_edit('update_todo', todo, changes, ctx, summary=summary)
        return _staged(ctx)
    if field == 'note':
        summary = f"{label} · 노트\n{value}"
        _stage('update_todo_details', {'todo_id': todo['id'], 'changes': {'notes': value}}, ctx,
               snapshots={'todo': dict(todo)}, summary=summary)
        return _staged(ctx)
    try:
        items = checklist(todo)
    except ValueError:
        return _say(ctx, 'needs_information', f"{label}의 세부 할 일은 할 일 목록 화면에서 고쳐 주세요.")
    names = split_items(value)
    titles = [item['title'] for item in items]
    if not names or len(set(names)) != len(names) or any(name in titles for name in names):
        return _ask_value(ctx, todo, field, '이미 있거나 겹치는 이름이 있어요. ')
    items.extend({'title': name, 'progress': '미진행'} for name in names)
    summary = f"{label} · 세부 할 일 추가: {', '.join(names)} ({progress_label(items)})"
    _stage('update_todo_details', {'todo_id': todo['id'], 'changes': checklist_changes(todo, items)}, ctx,
           snapshots={'todo': dict(todo)}, summary=summary)
    return _staged(ctx)


def _edit(ctx, p, s_map, t_map, text):
    field = p['field']
    named = _named_todos(text, t_map)
    if not named:
        sessions, todos = _targets(p, s_map, t_map, text, ctx)
        named = todos or [_todo(tid) for tid in dict.fromkeys(row['todo_id'] for row in sessions)]
    day = _user_evidence(text)['date_value']
    if len(named) > 1 and day:
        on_day = {row['todo_id'] for row in s_map.values() if row['work_date'] == day}
        named = [row for row in named if row['id'] in on_day] or named
    if not named:
        return None
    value = text_value(field, _without_titles(text, named)) or (
        p['value'] if field != 'domain' and p['value'] and _said(p['value'], text) else '')
    if len(named) > 1:
        rows = _sessions_of(named, s_map)
        if not rows:
            return None
        p['value'] = value
        word = FIELD_WORDS[field]
        return _choose(ctx, 'edit', rows, p, f'어떤 일정의 {word}{"를" if _ieyo(word) == "예요" else "을"} 바꿀까요?')
    return _stage_edit(ctx, named[0], field, value)


def act(p, s_map, t_map, text, ctx, *, creating=False):
    """Stage the change the reading describes, or ask one specific question. None: not handled here.

    `creating`: the rules already read the sentence as a new registration ('내일 6시에 운동 1시간 할 거야'),
    so a reading as a change to the existing '운동' is not trusted."""
    kind = p['kind']
    cue = field_cue(text)
    # '내일 데이터 베이스 공부 분류도 바꾸고 싶어' names a field and no new time: it edits the TODO, whatever
    # the model called it.
    if (cue and kind not in ('create', 'delete', 'complete') and _CHANGE_VERB.search(text)
            and not (_CLOCK.search(text) or _SAYS_LENGTH.search(text)) and not re.search(r'뭐야|뭐지|뭔지|알려\s*줘|보여', text)):
        kind = p['kind'] = 'edit'
    if kind == 'edit':
        p['field'] = cue or p['field']
        return _edit(ctx, p, s_map, t_map, text) if p['field'] else None
    if ctx.talk and kind in ACTION_KINDS | {'edit', 'create'} and not creating:
        from agent import talk
        if talk.feels(text) and talk.no_change(text):
            kind = p['kind'] = 'chat'  # '졸려' is not a change, whatever the model called it
    elif ctx.talk and kind in (*TALK_KINDS, 'other'):
        from agent import talk
        if talk.tells_plan(text):
            kind, p['title'] = 'create', guess_title(text)
            p['kind'] = kind
            p['date'] = p['date'] or _user_evidence(text)['date_value']
    if kind in TALK_KINDS or (kind == 'other' and ctx.talk):
        if creating or re.search(r'(?:추가|등록|넣어|잡아|옮겨|미뤄|바꿔|지워|삭제)\s*(?:해\s*)?(?:줘|주세요|줄래)', text):
            return None  # a change was asked for, whatever the model called it
        from agent import talk
        return talk.answer('ask' if kind == 'other' else kind, p, text, ctx)
    if kind == 'other':
        return None
    sessions, todos = _targets(p, s_map, t_map, text, ctx)
    if ctx.talk and kind == 'delete' and _ALL.search(text) and p['date'] and not _named_todos(text, t_map):
        sessions = [row for row in s_map.values() if row['work_date'] == p['date']] or sessions  # '내일 일정 다 지워': all of that day
    # '내일 6시에 운동 1시간 할 거야': a new time with a length and no word of moving is a new plan.
    new_plan = kind == 'move' and not _MOVE_CUE.search(text) and _user_evidence(text)['minutes_value']
    if kind != 'create' and (creating or new_plan or not (sessions or todos or _ALL.search(text))) and (p['date'] or p['time'] or p['deadline']):
        # Nothing the user named matches: this is something new, not a change to another item.
        named = _named_todos(text, t_map)
        p['title'] = p['title'] or (named[0]['title'] if named else '') or guess_title(text)
        kind = p['kind'] = 'create'
        if p['deadline'] == '' and p['date'] and re.search(r'까지', text) and not p['time']:
            p['deadline'], p['date'] = p['date'], ''
    if kind == 'create':
        return _create(ctx, p, text)
    if kind in ('move', 'resize', 'delete'):
        if not sessions and todos:
            sessions = _sessions_of(todos, s_map)
        evidence = _user_evidence(text)
        if kind in ('move', 'resize') and sessions and not evidence['date_value']:
            # The model may point at a session that already happened ('어제 14:00'); with no date said,
            # the change is about the same TODO's sessions still ahead.
            now = korea_now().replace(tzinfo=None)
            begun = lambda row: datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}") <= now  # noqa: E731
            if all(begun(row) for row in sessions):
                ids = {row['todo_id'] for row in sessions}
                sessions = [row for row in s_map.values() if row['todo_id'] in ids and not begun(row)] or sessions
        if kind == 'delete' and evidence['date_value'] and len(sessions) > 1:
            sessions = [row for row in sessions if row['work_date'] == evidence['date_value']] or sessions
        if (kind != 'delete' and evidence['date_value'] and len(sessions) > 1 and not p['time']
                and not p.get('shift_minutes') and len(_SAYS_DATE.findall(text)) == 1):
            # '내일 공부 일정 바꾸고 싶어' with no new time: the date says which one, not where to.
            sessions = [row for row in sessions if row['work_date'] == evidence['date_value']] or sessions
        if not sessions:
            if todos:
                return _say(ctx, 'needs_information',
                            f"‘{todos[0]['title']}’에는 앞으로 잡힌 일정이 없어요. 날짜와 시간을 정해서 새로 등록할까요?")
            upcoming = _sessions_of(list(t_map.values()), s_map)[:6]
            if not upcoming:
                return None
            verb = {'move': '옮길', 'resize': '길이를 바꿀', 'delete': '지울'}[kind]
            return _choose(ctx, kind, upcoming, p, f'어떤 일정을 {verb}까요?')
        if kind == 'delete':
            named = _named_todos(text, t_map) if ctx.talk else []
            if len(named) > 1 and not evidence['date_value']:  # '운동이랑 치과 지워줘': both, when each has one time ahead
                ahead = _sessions_of(named, s_map)
                if len(ahead) == len({row['todo_id'] for row in ahead}) == len(named):
                    return _delete(ctx, ahead)
            if len(sessions) > 1 and not _ALL.search(text):
                return _choose(ctx, kind, sessions, p, '어떤 일정을 지울까요?')
            return _delete(ctx, sessions)
        if kind == 'move' and len(sessions) > 1 and p.get('shift_minutes') and _ALL.search(text):
            now = korea_now().replace(tzinfo=None)
            started = [row for row in sessions if datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}") <= now]
            sessions = [row for row in sessions if row not in started] or sessions  # what already began stays
            edits = []
            for row in sessions:
                start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}") + timedelta(minutes=p['shift_minutes'])
                if start.date().isoformat() != row['work_date']:
                    return _say(ctx, 'needs_information',
                                f"{_item(row)}이 다음 날로 넘어가요. 하나씩 옮길 시간을 알려 주세요.")
                edits.append({'session_id': row['id'], 'time': start.strftime('%H:%M')})
            try:
                _stage_reschedule_plan({'edits': edits}, ctx)
            except AgentError as exc:
                return _say(ctx, 'needs_information', f'한꺼번에 옮길 수 없어요 ({exc}). 하나씩 말해 주세요.')
            return _staged(ctx)
        if len(sessions) > 1 and not evidence['date_value']:
            # A change is about what is still ahead: '어제 14:00' is not offered unless a date names it.
            now = korea_now().replace(tzinfo=None)
            ahead = [row for row in sessions if datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}") > now]
            sessions = ahead or sessions
        if len(sessions) > 1:
            today = korea_now().date().isoformat()
            soon = [row for row in sessions if row['work_date'] == today] or sessions
            if len({row['todo_id'] for row in sessions}) == 1 and len(soon) == 1:
                sessions = soon
            else:
                verb = '옮길' if kind == 'move' else '길이를 바꿀'
                return _choose(ctx, kind, sessions, p, f'어떤 일정을 {verb}까요?')
        return _move(ctx, sessions[0], p) if kind == 'move' else _resize(ctx, sessions[0], p)
    # complete / deadline work on the TODO itself.
    if not todos and sessions:
        todos = [_todo(tid) for tid in dict.fromkeys(row['todo_id'] for row in sessions)]
    if len(todos) != 1:
        return None
    if kind == 'deadline' and not (p['deadline'] or p['date'] or p.get('shift_days')) and _QUESTION.search(text):
        return None  # '마감 언제야?' asks; the reading path answers it
    todo = _todo(todos[0]['id'])
    ctx.last_todo_ids, ctx.selected_todo_id = [todo['id']], todo['id']
    if kind == 'complete':
        _stage_simple_todo('complete_todo', {'todo_id': todo['id']}, ctx, verified_selection=True)
        return _staged(ctx)
    new = p['deadline'] or (p['date'] if not p.get('shift_days') else '')
    if not new and p.get('shift_days'):
        if not todo['deadline']:
            return _say(ctx, 'needs_information', f"‘{todo['title']}’에는 마감일이 없어요. 언제까지로 정할까요?")
        new = (date.fromisoformat(todo['deadline']) + timedelta(days=p['shift_days'])).isoformat()
    if not new or new == todo['deadline']:
        return _say(ctx, 'needs_information', f"‘{todo['title']}’ 마감을 언제로 바꿀까요? 예: 이번 주 금요일")
    _stage_todo_edit('update_todo', todo, _clean_todo_changes(todo, {'deadline': new}), ctx)
    return _staged(ctx)


def understand_turn(text, ctx, *, creating=False):
    """Read, check and stage; None hands the sentence to the older tool-calling path."""
    reading = understand(text, ctx)
    if reading is None:
        return None
    p, s_map, t_map = reading
    try:
        return act(p, s_map, t_map, text, ctx, creating=creating)
    except AgentError as exc:
        return _say(ctx, 'needs_information', f'{exc}')


# ---------------------------------------------------------------- the user's answer to our question

_ORDINAL = re.compile(r'\s*(\d{1,2})\s*(?:번째|번)?\s*(?:일정|거|것)?\s*(?:이요|요|이야|야)?[.!]?\s*')


def continue_draft(text, ctx):
    """Answer to a question this layer asked. None: the answer was about something else."""
    draft, ctx.understand_draft = ctx.understand_draft, None
    if not draft:
        return None
    if re.fullmatch(r'\s*(?:취소|아니|아니요|그만|됐어|안\s*할래)[.!]?\s*', text):
        return _say(ctx, 'cancelled', '알겠어요. 아무것도 바꾸지 않았어요.')
    if draft.get('choices') is not None:
        picked = _ORDINAL.fullmatch(text)
        rows = [_session(sid) for sid in draft['choices']]
        chosen = None
        if picked and 1 <= int(picked[1]) <= len(rows):
            chosen = rows[int(picked[1]) - 1]
        else:
            named = [row for row in rows if _squash(row['title']) in _squash(text)]
            chosen = named[0] if len(named) == 1 else None
        cue = field_cue(text)
        if chosen is None and cue and draft['kind'] != 'edit':
            # '일정 말고 분류' while choosing: the same list, for the other field.
            ctx.messages.append({'role': 'user', 'content': text})
            word = FIELD_WORDS[cue]
            return _choose(ctx, 'edit', rows, {'field': cue, 'value': ''},
                           f'어떤 일정의 {word}{"를" if _ieyo(word) == "예요" else "을"} 바꿀까요?')
        if chosen is None:
            return None
        ctx.messages.append({'role': 'user', 'content': text})
        p = draft['p']
        if draft['kind'] == 'edit':
            return _stage_edit(ctx, _todo(chosen['todo_id']), p['field'], p.get('value') or '')
        return {'move': _move, 'resize': _resize}.get(draft['kind'], lambda c, r, _: _delete(c, [r]))(ctx, chosen, p)
    cue = field_cue(text)
    if draft['kind'] == 'edit':
        todo = _todo(draft['tid'])
        field = cue or draft['field']
        value = text_value(field, _without_titles(text, [todo])) if cue else answer_value(field, text)
        if not cue and (not value or (field != 'domain' and (_SAYS_DATE.search(text) or _CLOCK.search(text)
                                                             or re.search(r'보여|알려|삭제|지워|취소|\?', text)))):
            return None  # a new request, not the value we asked for
        ctx.messages.append({'role': 'user', 'content': text})
        return _stage_edit(ctx, todo, field, value)
    if cue and draft.get('sid'):
        # '일정 말고 분류': the same item, another field.
        todo = _todo(_session(draft['sid'])['todo_id'])
        ctx.messages.append({'role': 'user', 'content': text})
        return _stage_edit(ctx, todo, cue, text_value(cue, _without_titles(text, [todo])))
    row = _session(draft['sid'])
    evidence = _user_evidence(text)
    if draft['kind'] == 'resize':
        if not evidence['minutes_value']:
            return None
        ctx.messages.append({'role': 'user', 'content': text})
        return _resize(ctx, row, {'minutes': evidence['minutes_value']})
    span = time_span(text)
    if span:
        ctx.messages.append({'role': 'user', 'content': text})
        return _move(ctx, row, {'date': evidence['date_value'] or draft.get('date') or '', 'time': span[0],
                                'span_minutes': span[1]})
    clock = evidence['time_value']
    if not clock and evidence['ambiguous_hour']:
        hour = evidence['ambiguous_hour']
        clock = f'{hour + 12 if hour < 8 else hour:02d}:{_minute(text)}'
    if not clock:
        clock = _valid_time(text.strip())
    if not clock and not evidence['date_value']:
        return None
    ctx.messages.append({'role': 'user', 'content': text})
    return _move(ctx, row, {'date': evidence['date_value'] or draft.get('date') or '', 'time': clock or ''})


def _minute(text):
    match = re.search(r'(\d{1,2})\s*분|시\s*반', text)
    return '30' if match and not match[1] else f'{int(match[1]):02d}' if match else '00'


def names_something(text):
    """The sentence names an existing item (or says 'all'), so a reading can pick the target itself."""
    if _ALL.search(text):
        return True
    rows = db.execute("SELECT title FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료'").fetchall()
    plain = _squash(text)
    for row in rows:
        words = [word for word in str(row['title']).split() if len(word) >= 2]
        if (_squash(row['title']) in plain or any(word in plain for word in words)
                or len(words) >= 2 and words[0][0] + words[1][0] in plain):
            return True
    return False


def retry_after_rule_question(text, ctx):
    """The rules asked a question about a change; let the model read the sentence once more."""
    reading = understand(text, ctx)
    if reading is None or reading[0]['kind'] not in ACTION_KINDS:
        return None
    p, s_map, t_map = reading
    if p['kind'] == 'delete' and not (re.search(r'일정|약속|시간', text) or _SAYS_DATE.search(text)):
        return None  # '데이터베이스 수업 삭제해줘': the whole TODO or one session? The rules ask that.
    sessions, todos = _targets(p, s_map, t_map, text, ctx)
    if not sessions and not todos:
        return None
    clear_work(ctx)
    try:
        return act(p, s_map, t_map, text, ctx)
    except AgentError as exc:
        return _say(ctx, 'needs_information', f'{exc}')
