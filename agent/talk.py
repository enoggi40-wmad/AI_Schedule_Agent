"""Everyday talk with 하루 in the web app (ctx.talk): what the older rules and the tool-calling path answered badly.

rewrite()  short everyday forms → the words the rest of the code reads ('ㄴㄴ' on a proposal → '취소', '세시 반' → '오후 3시 30분')
before()   questions and follow-ups the code can answer alone, without the model: '모레는?', '알바 몇 시에 끝나?', and a
           change with no name in it ('1시간만 미뤄줘', '아 목요일이었다') about the item just talked about
after()    remembers that item
answer()   what the reader called talk (chat), a question (ask) or something the app cannot do (cant)

Changes only become the usual proposals of agent/understand.py: the same checks, the same approval, the same undo.
"""
from datetime import date, datetime, timedelta
import re

from agent import short_answers as _short
from agent import understand as _understand
from agent.actions import _clean_todo_changes, _schedule_title, _stage_simple_todo, _stage_todo_edit, _user_evidence
from agent.navigation import day_label
from agent.readers import AgentError, _session, _session_query, _snapshot, _todo
from agent.turn_state import Intent, classify_turn, clear_work
from database.connection import MODEL, db, korea_now
from services.calendar import format_session_interval

NAME = '하루'

# ---------------------------------------------------------------- the user's words

_HOURS = {'열한': 11, '열두': 12, '한': 1, '두': 2, '세': 3, '네': 4, '다섯': 5, '여섯': 6, '일곱': 7, '여덟': 8, '아홉': 9, '열': 10}
_HOUR_WORD = re.compile(r'(?<![가-힣])(' + '|'.join(_HOURS) + r')\s*(시간|시)(?=$|[\s,.?!~]|반|에|로|부터|까지|쯤|정도|만|씩|동안|짜리|요|이요|야|이야|으로)')
_TYPOS = ((re.compile(r'바[꺼까](?=\s|줘|죠|주)'), '바꿔'), (re.compile(r'땡(?=겨|기|길)'), '당'), (re.compile(r'(?<=[겨꿔려])죠(?=$|[\s.!])'), '줘'),
          (re.compile(r'스케쥴'), '스케줄'), (re.compile(r'새벽(?:에)?\s*(?=\d{1,2}\s*시)'), '오전 '), (re.compile(r'(\d)\s*(시간|시)\s*반'), r'\1\2 반'))
_END = r'[\s,.!~ㅋㅎㅠㅜ]*'
_NO = re.compile(r'(?:(?:ㄴㄴ+|노노|아니(?:야|에요|요|다)?|아냐|아|됐어요?|됐다|냅둬|놔\s*둬|그냥|그대로|둬|두자|하지\s*마|지우지\s*마|삭제하지\s*마|'
                 r'안\s*할래|안\s*해|잘못\s*말했(?:어|네|다)|실수(?:야|했어)?|취소)(?:줘|주세요|요|라)?' + _END + r')+')
_KEEP_IT = re.compile(r'취소\s*(?:하지\s*마|안\s*(?:해|할래|할게))(?:요|세요|라)?')
_YES = re.compile(r'(?:ㅇㅇ+|ㅇㅋ|ㅇㅇㅋ|웅|엉|그래|오케이|오키|그렇게\s*해\s*(?:줘|주세요)?|맞아|해\s*줘|고고)요?' + _END)
_BACK = re.compile(r'(?:아니(?:다|야)?|아|그냥|다시|역시|방금\s*(?:거|건)?|,|\s)*(?:원래대로|원상\s*복구|되돌려|되돌리)(?:\s*(?:기|해|돌려|놔|놓아|할래|하자|줄래|줘|주세요))*' + _END)
_BARE_CLOCK = re.compile(r'(?:그럼|그러면|음|아니|아)?[\s,]*(\d{1,2})\s*시(?:\s*(반)|\s*(\d{1,2})\s*분)?\s*(?:에|로|부터|쯤|정도)?\s*'
                         r'(?:요|이요|야|이야|할게|하자|할래|해\s*줘|갈게|시작)?' + _END)


def normalize(text):
    text = _HOUR_WORD.sub(lambda m: f'{_HOURS[m[1]]}{m[2]}', text)
    for pattern, repl in _TYPOS:
        text = pattern.sub(repl, text)
    return text


def _day_half(hour, slots=()):
    """24-hour reading of a bare '3시': a time just offered, or else the waking half of the day."""
    offered = {int(slot['time'][:2]) for slot in slots or ()}
    for value in (hour % 12 + 12, hour % 12):
        if value in offered:
            return value
    return hour if hour > 12 else hour % 12 + (12 if hour == 12 or hour < 8 else 0)


def rewrite(text, ctx):
    text = normalize(text.strip())
    if ctx.draft and not ctx.pending and ctx.draft.get('intent') == 'create_todo':
        evidence = _user_evidence(text)
        title = (_schedule_title(text) or _understand.guess_title(text)) if classify_turn(text).intent == Intent.CREATE and evidence['date_value'] and evidence['time'] else ''
        if title and title != ctx.draft['fields'].get('title'):
            clear_work(ctx)  # a whole new plan, not the answer to the question about the last one
    waiting = ctx.pending or ctx.draft or ctx.slot_draft or ctx.repeat_draft or ctx.understand_draft or ctx.delete_target_draft
    if ctx.pending and ctx.pending['action'].startswith('delete') and _KEEP_IT.search(text) and len(text) < 30:
        return '취소'
    if waiting and _NO.fullmatch(text) and text.strip(' .!~') not in ('아', '그냥', '그대로'):
        return '취소'
    if ctx.pending and _YES.fullmatch(text):
        return '응'
    if ctx.last_change and not ctx.pending and _BACK.fullmatch(text):
        return '되돌려줘'
    slots = ((ctx.draft or {}).get('fields') or {}).get('suggest') or ctx.slot_draft or {}
    asked_time = (ctx.draft and ctx.draft.get('intent') == 'create_todo' and not ctx.draft['fields'].get('time')
                  or ctx.slot_draft or (ctx.understand_draft or {}).get('kind') == 'move')
    clock = _BARE_CLOCK.fullmatch(text) if asked_time and not ctx.pending else None
    if clock and 1 <= int(clock[1]) <= 24:
        hour, minute = _day_half(int(clock[1]), slots.get('slots')), 30 if clock[2] else int(clock[3] or 0)
        half = '오전' if hour < 12 else '오후'
        return f"{half} {hour % 12 or 12}시" + (f' {minute}분' if minute else '')
    return text


# ---------------------------------------------------------------- what is being talked about

def _idle(ctx):
    from agent.controller import _idle as idle
    return idle(ctx)


def _say(ctx, text, message, *, focus=None):
    ctx.detail_offer = ctx.detail_todo_id = None
    ctx.messages.append({'role': 'user', 'content': text})
    if focus:
        # Both memories of 'that one' point at the same thing, or '미뤄줘' would move the schedule talked about before.
        ctx.focus, ctx.last_read_session = focus, None
        if focus[0] == 'session':
            row = _session(focus[1])
            ctx.last_read_session = (_snapshot(row), row['title'])
    return _understand._say(ctx, 'answered', message)


def after(ctx):
    """Called when a turn is over: the one schedule or to-do it was about."""
    args = (ctx.pending or {}).get('args') or {}
    ids = args.get('session_ids') or ([args['session_id']] if args.get('session_id') else [])
    shown, seen = ctx.last_displayed_list, ctx.focus_list
    ctx.focus_list = shown
    if shown is not seen and len((shown or {}).get('items') or ()) > 1 and not ids:
        ctx.focus = ctx.last_read_session = None  # several were just shown: a change with no name must ask which
        return
    if ctx.last_read_session:
        ctx.focus = ('session', ctx.last_read_session[0][0])
    elif len(ids) == 1 and 'moves' not in args:
        ctx.focus = ('session', next(iter(ids)))
    elif args.get('todo_id') and not ids:
        ctx.focus = ('todo', args['todo_id'])


def _focus(ctx):
    """(session row or None, todo row) still in the database, or (None, None)."""
    kind, number = ctx.focus or (None, None)
    try:
        if kind == 'session':
            row = _session(number)
            return row, _todo(row['todo_id'])
        if kind == 'todo':
            return None, _todo(number)
    except AgentError:
        ctx.focus = None
    return None, None


def _named(text):
    """Unfinished to-dos whose title, or a word of it, is in the sentence. The best match only."""
    plain = _understand._squash(text)
    scored = []
    for row in db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료'"):
        title = _understand._squash(row['title'])
        words = [word for word in str(row['title']).split() if len(word) >= 2 and word in plain]
        score = len(title) + 100 if len(title) >= 2 and title in plain else max(map(len, words), default=0)
        if score:
            scored.append((score, row))
    best = max((score for score, _ in scored), default=0)
    return [row for score, row in scored if score == best]


def _coming(todo_id, day=''):
    today = korea_now().date()
    rows = _session_query(day or today.isoformat(), day or (today + timedelta(days=60)).isoformat(), todo_id=todo_id)
    now = korea_now().replace(tzinfo=None)
    return [row for row in rows if day or datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
            + timedelta(minutes=row['minutes'] or 0) > now]


# ---------------------------------------------------------------- questions answered from the database

_CHANGES = re.compile(r'옮|미뤄|미루|삭제|지워|지우|등록|추가|바꿔|바꾸|넣어|수정|취소|완료|늘려|줄여|당겨|당기|늦춰|잡아|만들|빼')
_ITEM_ASK = re.compile(r'언제|몇\s*(?:시|분|시간)|며칠|얼마나|어디|까지(?:였|야|지|더라)|끝나')
_ASKS_ONLY = re.compile(r'(?:그거|그건|그게|이거|그럼|근데|아|지금|일정|스케줄|약속|마감|시작|끝나|언제|몇|시|분|시간|짜리|며칠|얼마나|어디|까지|부터|에서|에|은|는|이|가|'
                        r'하는데|하는|해|돼|되|걸려|걸리|였|더라|거|야|지|어|나|요|예|이에요|예요|\?|\s)+')
_DAY_WORD = (r'(?:오늘|내일|모레|(?:이번\s*주?\s*|다음\s*주?\s*)?[월화수목금토일]요일|\d{1,2}\s*월\s*\d{1,2}\s*일)')
_DAY_ASK = re.compile(r'(?:그럼|그러면|그리고|아|음|,|\s)*(?P<day>' + _DAY_WORD + r')(?:은|는|에|에는|엔)?\s*'
                      r'(?:내\s*)?(?:(?:일정|스케줄|약속)(?:은|이|은요)?)?\s*(?:뭐|뭐가|어때|어떻게\s*돼|어떤\s*거)?\s*'
                      r'(?:있|잡혀\s*있)?(?:어|나|지|니|더라|었지|을까)?(?:요|야|예요)?\s*[?.!~]*')
_TIME_ASK = re.compile(r'(?P<day>오늘|내일|모레)?\s*(?P<part>아침|오전|점심|오후|저녁|밤)?(?:에|에는|은|는)?\s*(?:나\s*)?시간\s*(?:이|은)?\s*'
                       r'(?:좀\s*)?(?:돼|되|있|비|남|괜찮)[가-힣]*\s*[?.!~]*')


def _item_answer(text, todo, row=None):
    day = _user_evidence(text)['date_value']
    rows = _coming(todo['id'], day)
    if row is not None and any(r['id'] == row['id'] for r in rows):
        rows = [r for r in rows if r['id'] == row['id']]
    title, due = f"‘{todo['title']}’", todo['deadline']
    if due and (not rows or re.search(r'마감|까지(?!\s*(?:해|하))', text)):
        return (_short.deadline_answer(f"{todo['title']} 마감 언제야?") or ''), None
    if not rows:
        return f'{title}{_understand._eun(todo["title"])} {day_label(date.fromisoformat(day)) + "에는 " if day else ""}잡아 둔 시간이 없어요.', None
    first = rows[0]
    when, end = f"{day_label(first['work_date'])} {first['start_time']}", _understand._end(first)
    if '어디' in text:
        place = first['location'] or todo['location']
        return (f'{title} 장소는 {_short.copula(place)}.' if place else f'{title} 장소는 아직 안 적어 뒀어요.'), first
    if '끝나' in text:
        return f'{title}{_understand._eun(todo["title"])} {day_label(first["work_date"])} {end}에 끝나요.', first
    if re.search(r'몇\s*(?:분|시간)|얼마나|짜리', text):
        return f"{title}{_understand._eun(todo['title'])} {first['minutes']}분이에요. {when}부터 {end}까지예요.", first
    more = f' 그 뒤로 {len(rows) - 1}번 더 있어요.' if len(rows) > 1 else ''
    return f"{title}{_understand._eun(todo['title'])} {day_label(first['work_date'])} {_short.copula(format_session_interval(first))}.{more}", first


def _read(text, ctx):
    if _CHANGES.search(text):
        return None
    free = _TIME_ASK.fullmatch(text)
    if free:
        answer = _short.free_time_answer(f"{free['day'] or '오늘'} {(free['part'] or '') + '에' if free['part'] else ''} 비는 시간 있어?".replace('  ', ' '))
        if answer:
            return _say(ctx, text, answer)
    asked = _DAY_ASK.fullmatch(text)
    day = _user_evidence(text)['date_value'] if asked else ''
    if day:
        from agent.controller import day_schedule_text
        message = day_schedule_text(day, ctx)
        left = _session_query(day, day)
        return _say(ctx, text, message, focus=('session', left[0]['id']) if len(left) == 1 else None)
    named = _named(text)
    if len(named) == 1 and re.search(r'(?:끝나고|다음에|이후에|뒤에|하고\s*나서)\s*(?:는\s*)?(?:또\s*)?(?:뭐|일정|있)', text):
        rows = _coming(named[0]['id'], _user_evidence(text)['date_value'])
        if rows:
            end = _understand._end(rows[0])
            day = rows[0]['work_date']
            later = [r for r in _session_query(day, day) if r['start_time'] >= end > rows[0]['start_time']]
            head = f"{day_label(day)} ‘{named[0]['title']}’ 뒤에는 "
            return _say(ctx, text, head + (f'{_short.copula(_short._item(later[0]))}.' if later else '일정이 없어요.'),
                        focus=('session', later[0]['id']) if later else None)
    if not _ITEM_ASK.search(text):
        return None
    if len(named) == 1:
        rest = text
        for word in sorted([named[0]['title'], *str(named[0]['title']).split()], key=len, reverse=True):
            rest = rest.replace(word, ' ')
        rest = re.sub(_DAY_WORD, ' ', rest)
        if _ASKS_ONLY.fullmatch(rest):
            message, row = _item_answer(text, named[0])
            return _say(ctx, text, message, focus=('session', row['id']) if row else ('todo', named[0]['id']))
    elif not named and ctx.focus and _ASKS_ONLY.fullmatch(text):
        row, todo = _focus(ctx)
        if todo:
            return _say(ctx, text, _item_answer(text, todo, row)[0])
    return None


# ---------------------------------------------------------------- a change with no name in it: the item just talked about

_LATER, _EARLIER = re.compile(r'미뤄|미루|미룰|늦춰|늦추|늦게|뒤로'), re.compile(r'당겨|당기|앞당|앞으로|일찍')
_REFERS = re.compile(r'그거|그것|그건|그걸|그\s*일정|이거|아까\s*거|방금\s*거')
_DELETE, _DONE = re.compile(r'지워|지우|삭제|취소|빼\s*줘|빼줘|없애'), re.compile(r'끝냈|끝났|다\s*했|완료')
_LENGTH = re.compile(r'늘려|늘리|줄여|줄이|짜리|동안|더\b')
_FILLER = re.compile(
    r'(?:오전|오후|아침|저녁|밤|낮|새벽)?\s*\d{1,2}\s*시(?!간)(?:\s*\d{1,2}\s*분|\s*반)?|\d{1,2}:\d{2}|\d+\s*시간(?:\s*반)?|\d+\s*분|정오|자정|'
    + _DAY_WORD + r'|하루|이틀|사흘|나흘|일주일|\d+\s*[일주]|'
    r'그거|그것|그건|그걸|그\s*일정|이거|아까|방금|거|아니(?:야|다|라)?|그럼|그냥|다시|좀|만|정도|쯤|씩|시작(?:하게|하자)?|시간(?:은|을)?|말고|'
    r'미뤄|미루자|미룰래|늦춰|늦게|뒤로|당겨|앞당겨|앞으로|일찍|옮겨|옮기자|바꿔|바꾸자|변경|수정|늘려|늘리자|줄여|줄이자|더|짜리|동안|지워|삭제|취소|됐어|됐대|빼|없애|끝냈어|끝났어|완료|다\s*했어|'
    r'으로|로|에|은|는|을|를|이|부터|까지|해|하자|할게|할래|줄래|줘|주세요|주라|였(?:어|다|네|지)|었(?:어|다|네|지)|야|다|요|아|음|앗|참|[\s,.!~ㅋㅎㅠ]')


def _nearest(evidence, row, text):
    """A bare hour ('5시로') is the half of the day nearer to the item's own time."""
    if evidence['time_value']:
        return evidence['time_value']
    if not evidence['ambiguous_hour']:
        return ''
    minute = int(_understand._minute(text))
    start = int(row['start_time'][:2]) * 60 + int(row['start_time'][3:])
    hour = min((evidence['ambiguous_hour'] % 12, evidence['ambiguous_hour'] % 12 + 12), key=lambda h: abs(h * 60 + minute - start))
    return f'{hour:02d}:{minute:02d}'


_MOVES = re.compile(r'옮|미뤄|미루|당겨|당기|바꿔|바꾸|늦춰|늦추|늘려|늘리|줄여|줄이|변경')


def _follow_named(text, ctx):
    """'내일 알바 5시로 당겨줘': one known schedule is named and the rest is only its change."""
    if not _MOVES.search(text) or text.endswith('?'):
        return None
    named = _named(text)
    if len(named) != 1:
        return None
    rest = text
    for word in sorted([str(named[0]['title']), *str(named[0]['title']).split()], key=len, reverse=True):
        if len(word) >= 2:
            rest = rest.replace(word, ' ')
    rest = re.sub(r'일정|스케줄', ' ', rest)
    evidence = _user_evidence(rest)
    if evidence['date_value']:  # the day says which one; a sentence with only a day, or two, is left to the reader
        rows = _coming(named[0]['id'], evidence['date_value'])
        if len(re.findall(_DAY_WORD, rest)) != 1 or not (evidence['time'] or evidence['minutes_value']):
            return None
        rest = re.sub(_DAY_WORD, ' ', rest)
    else:
        rows = _coming(named[0]['id'])
    if len(rows) != 1:
        return None
    old, ctx.focus = ctx.focus, ('session', rows[0]['id'])
    result = _follow(rest.strip(), ctx, said_as=text)
    if result is None:
        ctx.focus = old
    return result


def _follow(text, ctx, *, said_as=None):
    if '말고' in text:
        text = text.split('말고', 1)[1].strip()
    if len(_understand._CLOCK.findall(text)) > 1 and not _understand.time_span(text):
        return None
    if not ctx.focus or text.endswith('?') or _FILLER.sub('', text) or re.search(r'매일|매주|마다', text):
        return None
    evidence = _user_evidence(text)
    said = evidence['date_value'] or evidence['time_value'] or evidence['ambiguous_hour'] or evidence['minutes_value'] or _understand._day_shift(text)
    row, todo = _focus(ctx)
    if not todo or not (said or _REFERS.search(text) and (_DELETE.search(text) or _DONE.search(text))):
        return None
    ctx.detail_offer = ctx.detail_todo_id = None
    asked = lambda: ctx.messages.append({'role': 'user', 'content': said_as or text})  # noqa: E731
    if _DONE.search(text):
        asked()
        _stage_simple_todo('complete_todo', {'todo_id': todo['id']}, ctx, verified_selection=True)
        return _understand._staged(ctx)
    days = _understand._day_shift(text)
    if row is None:
        new = evidence['date_value'] or (days and todo['deadline'] and
                                         (date.fromisoformat(todo['deadline'][:10]) + timedelta(days=days)).isoformat())
        if not new or _DELETE.search(text) or evidence['time'] or evidence['minutes_value']:
            return None
        asked()
        _stage_todo_edit('update_todo', todo, _clean_todo_changes(todo, {'deadline': new}), ctx)
        return _understand._staged(ctx)
    if _DELETE.search(text):
        if said:
            return None
        asked()
        return _understand._delete(ctx, [row])
    span, minutes = _understand.time_span(text), evidence['minutes_value']
    p = {'date': evidence['date_value'], 'time': '', 'shift_minutes': None}
    if p['date'] and p['date'] < row['work_date'] and re.search(r'요일', text) and not re.search(r'이번|다음|지난|저번', text):
        # '목요일로 미뤄줘' about next Wednesday's schedule: the Thursday after it, not this week's
        moved = date.fromisoformat(p['date'])
        while moved.isoformat() < row['work_date']:
            moved += timedelta(days=7)
        p['date'] = moved.isoformat()
    if days and not evidence['time']:
        p['date'] = (date.fromisoformat(row['work_date']) + timedelta(days=days)).isoformat()
    elif span:
        p['time'], p['span_minutes'] = span
    elif evidence['time']:
        p['time'] = _nearest(evidence, row, text)
    elif minutes and bool(_LATER.search(text)) != bool(_EARLIER.search(text)):
        p['shift_minutes'] = minutes * (1 if _LATER.search(text) else -1)
    elif minutes:
        more = re.search(r'더|추가', text) or (re.search(r'늘려|줄여', text) and not re.search(r'(?:분|시간|반)\s*(?:으로|로)', text))
        asked()
        return _understand._resize(ctx, row, {'add_minutes': minutes * (-1 if '줄' in text else 1)} if more else {'minutes': minutes})
    asked()
    return _understand._move(ctx, row, p)


def before(text, ctx):
    """An answer without the model, or None."""
    if not _idle(ctx) or ctx.pending:
        return None
    if _WHO.fullmatch(text):
        return _say(ctx, text, WHO_TEXT)
    if re.fullmatch(r'[ㅋㅎ\s!~.]+', text):
        return _say(ctx, text, '저도 덩달아 웃게 되네요. 좋은 일 있으면 들려주세요.')
    if re.fullmatch(r'[ㅠㅜ\s!~.]+', text):
        return _say(ctx, text, '무슨 일 있어요? 편하게 말해 주세요.')
    if ctx.last_change and _NO.fullmatch(text):
        return _say(ctx, text, '방금 바꾼 걸 없던 일로 하려면 [되돌리기]를 눌러 주세요.')
    if re.search(r'(?:뭐|뭘)\s*(?:를\s*)?(?:할\s*수\s*있|할\s*줄\s*알|해\s*줄\s*수\s*있)', text) and not _named(text):
        from agent.casual import WHAT_TEXT
        return _say(ctx, text, WHAT_TEXT)
    try:
        return _read(text, ctx) or _follow_named(text, ctx) or _follow(text, ctx)
    except AgentError as exc:
        return _understand._say(ctx, 'needs_information', str(exc))


# ---------------------------------------------------------------- talk, questions, and what the app cannot do

_WHO = re.compile(r'(?:너|넌|네|니|당신)?\s*(?:는|은|가|의)?\s*(?:이름(?:이|은)?\s*(?:뭐|뭔|무엇)|누구|사람|로봇|정체(?:가|는)?\s*뭐|AI|에이아이)\s*'
                  r'(?:이)?(?:야|니|지|냐|예요|에요|이에요|세요|인가요|데|맞아|맞지)*' + r'\s*[?？.!~]*', re.I)
WHO_TEXT = f'저는 {NAME}예요. 일정을 같이 챙겨 드리는 AI예요.'
CANT_TEXT = '그건 아직 제가 못 해요. 대신 일정을 넣거나 옮기고, 비는 시간을 찾아 드릴 수 있어요.'
# The small local model names the mood; the words are written here, because its own come out odd or promise things.
MOODS = {
    'tired': ('오늘 많이 힘들었군요. 잠깐이라도 푹 쉬어요.', '고생 많았어요. 오늘은 이만하면 충분해요.'),
    'sad': ('많이 속상했겠어요. 오늘은 자신한테 조금 너그러워도 돼요.', '마음이 안 좋겠어요. 여기까지 온 것도 잘한 거예요.'),
    'angry': ('그럴 만해요. 숨 한 번 크게 쉬고 천천히 가요.', '정말 짜증 났겠어요. 여기서라도 편하게 털어놔요.'),
    'worried': ('걱정되는 마음, 이해해요. 하나씩 하면 돼요.', '긴장되죠? 준비한 만큼 잘될 거예요.'),
    'bored': ('심심할 땐 가볍게 산책 어때요? 바람만 쐬어도 기분이 달라져요.', '이럴 때 미뤄 둔 영화 한 편도 좋아요.'),
    'lonely': ('혼자인 날엔 마음이 허전하죠. 저라도 옆에 있을게요.', '제가 여기 있어요. 하고 싶은 말 있으면 편하게 해요.'),
    'happy': ('저도 기분이 좋아지네요. 오늘을 다이어리에 남겨 봐요!', '듣기만 해도 좋네요. 이 기분 오래가길 바라요!'),
    'celebrate': ('정말 축하해요! 오늘은 마음껏 기뻐해요.', '축하해요! 특별한 날이네요.'),
    'love': ('저도 이렇게 이야기하는 시간이 좋아요.', '그 말 들으니 힘이 나요. 고마워요!'),
    'cheer': ('지금도 충분히 잘하고 있어요. 저는 늘 응원해요!', '할 수 있어요! 한 걸음씩만 가요.'),
    'hungry': ('밥부터 챙겨 먹어요. 든든해야 힘이 나요.', '맛있는 거 먹고 힘내요!'),
    'sleepy': ('졸릴 땐 잠깐 눈 붙이는 게 최고예요.', '피곤했나 봐요. 오늘은 일찍 자요.'),
    'sick': ('아프면 쉬는 게 먼저예요. 많이 아프면 꼭 병원에 가요.', '얼른 나았으면 좋겠어요. 따뜻하게 하고 쉬어요.'),
    'hello': ('안녕하세요! 오늘도 반가워요.', '어서 와요! 기다리고 있었어요.'),
    'bye': ('오늘도 수고했어요. 푹 쉬고 또 만나요.', '잘 가요! 좋은 시간 보내요.'),
    'sorry': ('괜찮아요. 신경 쓰지 마세요.', '아니에요, 전혀 괜찮아요.'),
    'praise': ('고마워요! 더 잘해 볼게요.', '그렇게 말해 주니 힘이 나요!'),
    'about_you': ('저는 하루가 차곡차곡 채워지는 걸 보는 게 좋아요.', '이렇게 이야기 나누는 게 제일 좋아요.'),
    'other': ('그랬군요. 편하게 더 이야기해 줘요.', '그렇군요. 저는 여기서 듣고 있어요.'),
}
_FEELS = (('tired', r'힘들|지친|지쳤|지쳐|피곤|고단'), ('sleepy', r'졸려|졸리|졸립|잠\s*와'), ('hungry', r'배고|배\s*고'), ('sick', r'아프|아파|감기|몸살'),
          ('angry', r'짜증|화나|화난|빡[쳐치친]|열\s*받'), ('sad', r'슬프|슬퍼|속상|우울|망했|망한|울고'), ('worried', r'걱정|불안|긴장|떨려|떨린'),
          ('lonely', r'외로|외롭|혼자'), ('bored', r'심심|지루'), ('cheer', r'응원|위로|칭찬'), ('celebrate', r'생일|합격|축하'),
          ('bye', r'잘\s*자|굿나잇|바이|잘\s*있어'), ('hello', r'안녕|하이|ㅎㅇ|반가'), ('happy', r'행복|신나|신난|기분\s*(?:이\s*)?좋|배부'))
_ASKING = re.compile(r'(?:줘|줄래|주세요|\?|뭐야|어때|까|니|냐|나요|알려\S*|해|봐)\s*[?.!~]*$')
_FAVOUR = re.compile(r'(?:줘|주세요|줄래|주라)\s*[?.!~]*$')
_KIND_WORDS = re.compile(r'놀아|응원|위로|칭찬|안아|들어|축하|말|얘기|이야기')
UNKNOWN_TEXT = '그건 적어 둔 일정만으로는 알 수 없어요. 날짜나 일정 이름을 말해 주면 찾아볼게요.'
_CLAIMS = re.compile(r'했어요|했습니다|드렸|옮겼|바꿨|추가됐|저장|삭제|등록|예약|알림|취소')
_OFFERS = re.compile(r'(?:드릴|줄|할|볼|잡을|넣을|찾을|조정할|추가할|바꿀)까요|원하시면|필요하시?면|말씀해|알려\s*주')


def feels(text):
    """The mood the sentence names itself, or ''."""
    return next((mood for mood, words in _FEELS if re.search(words, text)), '')


def no_change(text):
    """Nothing in the sentence is about a schedule: no day, time, length, item or word of changing."""
    evidence = _user_evidence(text)
    return not (evidence['date_value'] and not re.fullmatch(r'(?:나\s*)?오늘(?:은|도)?\s*[^\s]+(?:\s*[^\s]+)?', text) or evidence['time'] or evidence['minutes']
                or _CHANGES.search(text) or _DONE.search(text) or _named(text))


_QUESTION = re.compile(r'\?|뭐|언제|몇|어디|어때|있어|있나|있지|있니|알려|보여|바빠|한가|비어|까\s*$|니\s*$|지\s*$|나\s*$')


def tells_plan(text):
    """'내일 새벽 2시에 비행기', '엄마 생일 1월 3일이야': a day, and nothing asked. It is something to write down."""
    evidence = _user_evidence(text)
    if not evidence['date_value'] or _QUESTION.search(text) or evidence['date_value'] < korea_now().date().isoformat():
        return False
    return bool(evidence['time'] or evidence['date_value'] != korea_now().date().isoformat() and not feels(text))


def _warm(mood, ctx):
    """One of the sentences for this mood, not the same one twice in a row."""
    lines = MOODS.get(mood) or MOODS['other']
    last = next((m['content'] for m in reversed(ctx.messages) if m.get('role') == 'assistant'), '')
    return next(line for line in lines if line != last)


def _facts():
    today = korea_now().date()
    rows = list(_session_query((today - timedelta(days=1)).isoformat(), (today + timedelta(days=14)).isoformat()))[:40]
    todos = db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료' ORDER BY id DESC LIMIT 30").fetchall()
    lines, day = [], ''
    for row in rows:
        if row['work_date'] != day:
            day = row['work_date']
            lines.append(f'{day_label(day)} {_short._short_day(day)}')
        lines.append(f"- {row['start_time']}~{_understand._end(row)} {row['title']}")
    lines += ['시간을 안 잡은 할 일'] + [f"- {t['title']}" + (f" (마감 {_short._short_day(t['deadline'][:10])})" if t['deadline'] else '')
                                 for t in todos if t['id'] not in {r['todo_id'] for r in rows}]
    return rows, todos, '\n'.join(lines)


def _true(answer, rows, todos):
    """Every time and date in the answer is one of the schedule's."""
    today = korea_now().date()
    clocks, days = set(), {(today + timedelta(days=n)).strftime('%m-%d') for n in range(-1, 3)}
    for row in rows:
        clocks |= {row['start_time'], _understand._end(row)}
        days.add(row['work_date'][5:])
    days |= {t['deadline'][5:10] for t in todos if t['deadline']}
    said = {f'{int(h):02d}:{m}' for h, m in re.findall(r'(\d{1,2}):(\d{2})', answer)}
    if re.search(r'\d+\s*시(?!간)|\d+\s*(?:시간|분)', answer) or not said <= clocks:
        return False
    return {f'{int(m):02d}-{int(d):02d}' for m, d in re.findall(r'(\d{1,2})월\s*(\d{1,2})일', answer)} <= days


def ask_text(messages):
    """A short answer in words. Tests and the API replace or wrap this, like understand.ask_model."""
    from agent.model_call import post
    answer = post({'model': MODEL, 'stream': False, 'think': False, 'options': {'temperature': 0, 'num_predict': 160}, 'messages': messages}, 90)
    return str(answer['message']['content'])


def question(text, ctx):
    """A question about the schedule the code has no sentence for: the model answers from the list, the code checks it."""
    rows, todos, facts = _facts()
    now = korea_now()
    system = (f"너는 일정 앱의 AI '{NAME}'다. 아래 목록만 보고 한두 문장, 해요체로 짧게 답한다.\n"
              '- 시각은 목록에 적힌 HH:MM 그대로 쓴다. 계산한 시간이나 목록에 없는 일정은 말하지 않는다.\n'
              '- 찾는 일정이 없으면 없다고 말한다. 목록으로 알 수 없으면 "모름"이라고만 답한다.\n'
              '- 무엇을 바꿨다고 하거나, 해 주겠다고 하거나, 되묻지 않는다.')
    recent = [m for m in ctx.messages[:-1] if m.get('role') in ('user', 'assistant') and m.get('content')][-4:]
    history = ''.join(f"{'사용자' if m['role'] == 'user' else NAME}: {str(m['content'])[:160]}\n" for m in recent)
    user = f'지금 {now:%H:%M}, 오늘은 {_short._short_day(now.date())}\n\n{facts}\n\n{history}질문: {text}'
    try:
        answer = re.sub(r'\s+', ' ', ask_text([{'role': 'system', 'content': system}, {'role': 'user', 'content': user}])).strip()
    except (OSError, ValueError, KeyError, TypeError):
        answer = ''
    if (len(answer) >= 8 and re.search(r'[요죠][.!~]*$', answer) and '모름' not in answer and len(answer) <= 200 and _true(answer, rows, todos)
            and not _CLAIMS.search(answer) and not _OFFERS.search(answer)):
        return _understand._say(ctx, 'answered', answer)
    day = _user_evidence(text)['date_value']
    if day:
        from agent.controller import day_schedule_text
        return _understand._say(ctx, 'answered', day_schedule_text(day, ctx))
    named = _named(text)
    if len(named) == 1:
        return _understand._say(ctx, 'answered', _item_answer('언제', named[0])[0])
    return _understand._say(ctx, 'answered', UNKNOWN_TEXT)


def answer(kind, p, text, ctx):
    mood = feels(text) or p.get('mood')
    if kind == 'cant' and not _ASKING.search(text):
        kind = 'chat'  # '배부르다' asks for nothing
    if kind == 'cant' or (kind == 'chat' and _FAVOUR.search(text) and not _KIND_WORDS.search(text)):
        return _understand._say(ctx, 'answered', CANT_TEXT)
    if kind == 'chat':
        return _understand._say(ctx, 'answered', _warm(mood, ctx))
    return question(text, ctx)
