"""One chat turn for a device, and the buttons that go with the answer (the same ones app.py shows).

A button is {'label', 'send'}: the client sends 'send' back as the next text, with the turn_id it came with.
Call these with the device active.
"""
from copy import copy
from datetime import date
import re
import secrets

from agent.actions import DETAIL_OFFER
from agent.controller import agent_turn_v26, detail_form_turn
from agent.creation_conflict import KEEP_BOTH, KEEP_GAP, MOVE_EXISTING, NEW_TIME, SPLIT
from agent.field_edit import FIELDS, SUPPORTED
from agent.model_call import Stopped, Stopper, Unavailable, stoppable
from agent.navigation import read_day, screen_title, with_ro
from agent.readers import AgentError, YES_WORDS, _session
from agent.registration_edit import CREATE_FIELDS, LABELS
from agent.short_answers import copula
from agent.undo import HINT, done_text
from agent.understand import when_label
from database.connection import DOMAINS, korea_now
from services.plain_text import domain_label, plain
from services.todo_details import display_titles

MAX_LOG = 100
EDIT_CREATE = 'edit_create'
_FIELD_TYPES = {'domain': 'choice', 'fixed': 'choice', 'minutes': 'number', 'content': 'textarea',
                **dict.fromkeys(('date', 'start_date', 'end_date', 'deadline'), 'date'),
                **dict.fromkeys(('time', 'deadline_time'), 'time')}


class StaleButton(Exception):
    pass


# ---------------------------------------------------------------- 하루's way of speaking

_ISO = re.compile(r'(\d{4})-(\d{2})-(\d{2})')
_REWORD = (
    (re.compile(r'(?:진행 중인 요청을|변경을|등록을) 취소했어\. DB는 (?:그대로야|변경하지 않았어)\.'), '알겠어요. 그대로 뒀어요.'),
    (re.compile(r'\s*DB는 (?:그대로야|변경하지 않았어)\.'), ' 바뀐 건 없어요.'),
    (re.compile(r'일정 1개만 삭제 \(할 일 자체 유지\): (?P<when>\S+ \d{2}:\d{2}) (?P<title>.+)'), r'‘\g<title>’ \g<when> 일정을 지울까요?'),
    (re.compile(r'일정 1개를 삭제했어\. 할 일 자체는 유지했어\.'), '일정을 지웠어요. 할 일 목록에는 남아 있어요.'),
    (re.compile(r"저장했어요\.\n\n'(?P<title>.+?)' 완료 처리 · 향후 일정은 .*?제외"), r'‘\g<title>’ 끝낸 걸로 했어요. 수고했어요!'),
)
# The older sentences are 반말; only the end of a sentence changes, and never a title in quotes.
_POLITE = (('해 줘', '해 주세요'), ('줘', '주세요'), ('이야', '이에요'), ('거야', '거예요'), ('야', '예요'), ('까', '까요'), ('래', '래요'), ('지', '지요'),
           *((end, end + '요') for end in ('했어', '됐어', '었어', '았어', '겠어', '없어', '있어', '같아', '싶어', '않아', '렸어', '꿨어', '겼어', '웠어', '졌어',
                                          '냈어', '췄어', '렀어', '쳤어', '셨어', '났어', '왔어', '갔어', '해', '돼', '워', '려', '많아', '좋아')))
_POLITE_END = re.compile('(' + '|'.join(sorted({re.escape(old) for old, _ in _POLITE}, key=len, reverse=True)) + r')(?=[.?!](?:\s|$))')
_QUOTED = re.compile(r'(‘[^’\n]*’|“[^”\n]*”|\'[^\'\n]*\')')


def spoken(text):
    """'취소했어. DB는 그대로야.' -> '취소했어요. 바뀐 건 없어요.'; 2026-12-28 -> 12월 28일(월)."""
    for pattern, repl in _REWORD:
        text = pattern.sub(repl, text)
    ends = dict(_POLITE)
    text = ''.join(part if n % 2 else _POLITE_END.sub(lambda m: ends[m[1]], part) for n, part in enumerate(_QUOTED.split(text)))

    def day(match):
        try:
            value = date(*map(int, match.groups()))
        except ValueError:
            return match[0]
        return f"{value.month}월 {value.day}일({'월화수목금토일'[value.weekday()]})"
    text = re.sub(r'‘([^’\n]+)’(?:이에요|예요)', lambda m: f'‘{m[1]}’' + copula(m[1])[len(m[1]):], text)
    text = re.sub(r'\n\n(?=분류: |장소: )|(?<=^저장했어요\.)\n\n|(?<=저장 전이에요\*\*)\n\n', '\n', text)  # shorter bubbles
    return _ISO.sub(day, text)


def _button(label, send=None):
    return {'label': label, 'send': send or label}


def _proposal(ctx):
    """승인 / 정정 / 취소, or the field being corrected. Returns (buttons, form)."""
    pending, question = ctx.pending, ctx.registration_question or {}
    if question.get('kind') != EDIT_CREATE:
        fix = [_button('정정')] if pending['action'] in CREATE_FIELDS else []
        return [_button('승인', '응'), *fix, _button('취소')], None
    back = [_button('초안으로 돌아가기'), _button('취소')]
    field = question['field']
    if not field:
        return [_button(LABELS[key]) for key in CREATE_FIELDS[pending['action']]] + back, None
    value = (pending['args'] | question['changes']).get(field)
    form = {'field': field, 'label': LABELS[field], 'type': _FIELD_TYPES.get(field, 'text'), 'value': value}
    if field == 'domain':
        form['options'] = [{'label': domain_label(name), 'send': name} for name in DOMAINS]
    elif field == 'fixed':
        form['value'] = '고정' if value else '유동'
        form['options'] = [_button('유동'), _button('고정')]
    return back, form


def _slots(ctx):
    draft = ctx.draft or {}
    fields = draft.get('fields') or {}
    if draft.get('intent') == 'create_todo' and not draft.get('conflict') and fields.get('title') and fields.get('date') \
            and fields.get('time') and not fields.get('minutes'):
        return [_button(length) for length in ('30분', '1시간', '2시간', '취소')]  # the question is how long
    source = (draft.get('fields') or {}).get('suggest') if draft.get('intent') == 'create_todo' else None
    if draft.get('conflict'):
        source = None
    source = source or ctx.slot_draft
    if not source or not source.get('slots'):
        return []
    # '내일 12월 26일(토) 09:00–10:00' is '내일 09:00–10:00' on the button
    short = lambda label: re.sub(r'^(오늘|내일|모레) \d+월 \d+일\(.\)', r'\1', label)  # noqa: E731
    return ([_button(short(slot['label']), slot['label']) | {'reason': slot.get('reason')} for slot in source['slots']]
            + [_button('다른 날 보기', '다른 날'), _button('취소')])


def _asked(ctx):
    """The reader's own question (agent/understand.py): which one, or when."""
    draft = ctx.understand_draft or {}
    if draft.get('choices'):
        rows = []
        for number in draft['choices'][:8]:
            try:
                rows.append(_session(number))
            except AgentError:
                return []
        return [_button(f"{row['title']} · {when_label(row['work_date'], row['start_time'])}", f'{n}번')
                for n, row in enumerate(rows, 1)] + [_button('취소')]
    if draft.get('kind') == 'move':
        last = next((m['content'] for m in reversed(ctx.messages) if m.get('role') == 'assistant'), '')
        free = re.search(r'비어 있는 시간: ((?:\d{2}:\d{2}(?:, )?)+)', last)
        return [_button(clock) for clock in free[1].split(', ')] + [_button('취소')] if free else []
    return []


def _conflict(conflict):
    """The choices for a new schedule that overlaps one."""
    stage = conflict.get('stage') or ('move' if conflict.get('moving_conflict') else
                                      'choose' if conflict.get('conflict_session_id') else 'new')
    names = [] if stage == 'choose' else list(conflict['choices'])
    if stage == 'choose' and conflict.get('split'):
        names.append(SPLIT)
    names.append(KEEP_GAP if conflict.get('travel') else KEEP_BOTH)
    if stage != 'new':
        names.append(NEW_TIME)
    if stage != 'move' and not conflict['blocked']:
        names.append(MOVE_EXISTING)
    return [_button(name) for name in [*names, '취소']]


def _repeat(repeat):
    names = [*(repeat.get('end_choices') or ()), *(repeat.get('time_choices') or ())]
    if repeat.get('conflict_session_id') and not repeat.get('moving_conflict'):
        names += [KEEP_GAP if repeat.get('conflict_travel') else KEEP_BOTH, NEW_TIME, MOVE_EXISTING]
    return [_button(name) for name in [*names, '취소']]


def _field_edit(draft):
    """Which schedule or to-do, then which field. Returns (buttons, form)."""
    stage, session = draft.get('stage'), draft['kind'] == 'session'
    buttons, form = [], None
    if stage == 'scope':
        return [_button('날짜에서 선택'), _button('전체 할 일에서 선택', '전체 TODO에서 선택')], None
    if session and stage == 'target' and draft['candidates']:
        return [_button(label, f'{n}번') for n, label in enumerate(draft['target_labels'], 1)], None
    if stage == 'field':
        return [_button(FIELDS[key][0]) for key in SUPPORTED['session' if session else 'todo']], None
    if session and stage != 'target':
        return [], None
    if stage == 'value' and draft['field'] == 'deadline':
        form = {'field': 'deadline', 'label': '새 마감일', 'type': 'date', 'value': draft['old_value'] or None}
    elif (session and stage == 'target') or ('filter_day' in draft and stage in ('date', 'target')):
        form = {'field': 'day', 'label': '일정을 찾을 날짜' if session else '할 일을 찾을 날짜', 'type': 'date',
                'value': draft.get('session_day') or draft.get('filter_day')}
    if stage == 'target' and draft['candidates']:
        rows = list(draft['candidates'].values())
        names = display_titles(rows)
        buttons = [_button(f"{n}. {names[row['id']]}", f"TODO ID:{row['id']}") for n, row in enumerate(rows, 1)]
    return buttons, form


def controls(device):
    """What to show under the last answer."""
    ctx = device.ctx
    buttons, form = [], None
    repeat = ctx.repeat_draft or {}
    conflict = (ctx.draft or {}).get('conflict')
    if ctx.pending:
        buttons, form = _proposal(ctx)
    elif device.offer_day:
        buttons = [_button(f"{screen_title(device.offer_day).split(' · ')[0]} 일정 보기", '이동')]
    elif slots := _slots(ctx):
        buttons = slots
    elif conflict:
        buttons = _conflict(conflict)
    elif repeat.keys() & {'conflict_session_id', 'time_choices', 'end_choices'}:
        buttons = _repeat(repeat)
    elif ctx.field_edit_draft:
        buttons, form = _field_edit(ctx.field_edit_draft)
    elif ctx.understand_draft:
        buttons = _asked(ctx)
    return {'turn_id': device.turn_id, 'waiting_for_approval': bool(ctx.pending), 'buttons': buttons, 'form': form,
            'detail_offer': None if ctx.pending else ctx.detail_offer,
            'can_undo': bool(ctx.last_change) and not ctx.pending,
            'link': None if ctx.pending or device.offer_day else device.link}


def _answer_text(ctx, result):
    if result is None:
        return '무엇을 할지 한 번 더 말해 주세요.'
    if result.get('status') != 'awaiting_user_approval':
        return (result.get('button_prompt') or result.get('question') or result.get('message')
                or '잘 못 알아들었어요. 조금만 다르게 말해 주세요.')
    proposal = ctx.pending or {}
    if proposal.get('conflict_move'):
        instruction = '승인하면 이 일정을 옮기고 새 할 일을 함께 등록해.'
    elif proposal.get('action') in CREATE_FIELDS:
        instruction = '승인하면 할 일 목록에 추가돼.'
    else:
        instruction = ''
    return '\n\n'.join(filter(None, ('**아직 저장 전이에요**', result.get('summary') or result.get('pending') or '', instruction)))


def _finish(device, shown, result, *, looked=None, shown_day=None):
    response = _answer_text(device.ctx, result)
    for extra in (DETAIL_OFFER, HINT):  # the buttons under the answer say this
        response = response.replace('\n\n' + extra, '')
    response = re.sub(r'\n\n다른 때가 좋으면 .*?말해 주세요\.', '', response)
    response = spoken(plain(response))
    result = result or {}
    status = result.get('status') or 'error'
    today = korea_now().date().isoformat()
    if looked and looked != (shown_day or today):
        device.offer_day = looked
    if '(T)' in response and not device.t_hint:
        device.t_hint = True
        response += '\n\n_(T) = 다음 날_'
    device.link = result.get('screen')
    goto = None
    if status == 'navigate':
        goto = {'page': 'today', 'day': result['day']}
    elif status == 'calendar_ready':
        goto = {'page': 'todo' if result.get('calendar_scope') else 'calendar', 'day': result.get('calendar_day')}
    device.log += [{'role': 'user', 'text': shown}, {'role': 'assistant', 'text': response}]
    del device.log[:-MAX_LOG]
    return {'status': status, 'message': response, 'goto': goto, **controls(device)}


def _start(device, turn_id):
    if turn_id is not None and turn_id != device.turn_id:
        raise StaleButton
    offer, device.offer_day = device.offer_day, None
    device.turn_id = secrets.token_hex(8)
    return offer


def turn(device, text, *, turn_id=None, form_value=False, shown_day=None):
    ctx = device.ctx
    if form_value and (turn_id is None or not ctx.pending or not (ctx.registration_question or {}).get('field')):
        raise StaleButton
    old_id = device.turn_id
    offer = _start(device, turn_id)
    shown = (plain(text) if form_value else text) or '값 지우기'
    if (offer and not form_value and not ctx.pending
            and text.strip().lower().rstrip('.!') in YES_WORDS | {'이동', '이동해', '이동해줘'}):
        return _finish(device, shown, {'status': 'navigate', 'day': offer,
                                       'message': f'화면을 {with_ro(screen_title(offer))} 바꿨어요.'})
    before, change = copy(ctx), ctx.last_change
    before.messages = list(ctx.messages)
    device.stopper = Stopper()
    try:
        with stoppable(device.stopper):
            result = agent_turn_v26(text, ctx, registration_value=form_value)
    except (Stopped, Unavailable) as exc:
        # The model is asked before anything is saved, so this turn changed nothing, unless it was the second
        # request of a two-in-one sentence.
        half = ctx.last_change is not change
        if not half:
            device.ctx = before
        ctx.queued_turns = []
        if isinstance(exc, Unavailable) and not half:
            device.turn_id, device.offer_day = old_id, offer  # the buttons on the screen still work
            raise
        return _finish(device, shown, {'status': 'committed' if half else 'stopped', 'message':
                       '앞부분만 저장하고 멈췄어요. 나머지는 다시 말해 주세요.' if half else '멈췄어요. 바뀐 건 없어요.'})
    finally:
        device.stopper = None
    if before.pending and result and result.get('status') == 'committed' and result.get('action') == 'update_todo' and not result.get('undo'):
        result = {**result, 'message': done_text(before.pending['summary'])}  # what was changed, not only that something was
    looked = read_day(text) if result and result.get('status') == 'answered' else None
    return _finish(device, shown, result, looked=looked, shown_day=shown_day)


def details(device, todo_id, items, notes):
    """The 세부 할 일·노트 form offered right after a registration."""
    if device.ctx.pending or todo_id != device.ctx.detail_offer:
        raise StaleButton
    _start(device, None)
    names = [name.strip() for name in items if name.strip()]
    shown = ' / '.join(part for part in (names and '세부 할 일: ' + ', '.join(names),
                                         notes.strip() and '노트: ' + notes.strip()) if part) or '세부 할 일 입력'
    return _finish(device, shown, detail_form_turn(device.ctx, todo_id, items, notes))
