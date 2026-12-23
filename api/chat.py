"""One chat turn for a device, and the buttons that go with the answer (the same ones app.py shows).

A button is {'label', 'send'}: the client sends 'send' back as the next text, with the turn_id it came with.
Call these with the device active.
"""
import secrets

from agent.controller import agent_turn_v26, detail_form_turn
from agent.creation_conflict import KEEP_BOTH, KEEP_GAP, MOVE_EXISTING, NEW_TIME, SPLIT
from agent.field_edit import FIELDS, SUPPORTED
from agent.navigation import read_day, screen_title, with_ro
from agent.readers import YES_WORDS
from agent.registration_edit import CREATE_FIELDS, LABELS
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
    source = (draft.get('fields') or {}).get('suggest') if draft.get('intent') == 'create_todo' else None
    if draft.get('conflict'):
        source = None
    source = source or ctx.slot_draft
    if not source or not source.get('slots'):
        return []
    return ([_button(slot['label']) | {'reason': slot.get('reason')} for slot in source['slots']]
            + [_button('다른 날 보기', '다른 날'), _button('취소')])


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
        buttons = [_button('이동')]
    elif slots := _slots(ctx):
        buttons = slots
    elif conflict:
        buttons = _conflict(conflict)
    elif repeat.keys() & {'conflict_session_id', 'time_choices', 'end_choices'}:
        buttons = _repeat(repeat)
    elif ctx.field_edit_draft:
        buttons, form = _field_edit(ctx.field_edit_draft)
    return {'turn_id': device.turn_id, 'waiting_for_approval': bool(ctx.pending), 'buttons': buttons, 'form': form,
            'detail_offer': None if ctx.pending else ctx.detail_offer,
            'can_undo': bool(ctx.last_change) and not ctx.pending,
            'link': None if ctx.pending or device.offer_day else device.link}


def _answer_text(ctx, result):
    if result is None:
        return '입력 내용을 다시 확인해 줘.'
    if result.get('status') != 'awaiting_user_approval':
        return (result.get('button_prompt') or result.get('question') or result.get('message')
                or '요청을 처리하지 못했어. 다시 알려줘.')
    proposal = ctx.pending or {}
    if proposal.get('conflict_move'):
        instruction = '승인하면 이 일정을 옮기고 새 할 일을 함께 등록해.'
    elif proposal.get('action') in CREATE_FIELDS:
        instruction = '승인하면 할 일 목록에 추가돼.'
    else:
        instruction = '아래 버튼을 누르거나 **응** 또는 **취소**라고 말해줘.'
    return ('**변경 제안 (아직 저장되지 않음)**\n\n' + (result.get('summary') or result.get('pending') or '')
            + '\n\n' + instruction)


def _finish(device, shown, result, *, looked=None, shown_day=None):
    response = plain(_answer_text(device.ctx, result))
    result = result or {}
    status = result.get('status') or 'error'
    today = korea_now().date().isoformat()
    if looked and looked != (shown_day or today):
        device.offer_day = looked
        response += f'\n\n화면도 {with_ro(screen_title(looked))} 이동할까요?'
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
    offer = _start(device, turn_id)
    shown = (plain(text) if form_value else text) or '값 지우기'
    if (offer and not form_value and not ctx.pending
            and text.strip().lower().rstrip('.!') in YES_WORDS | {'이동', '이동해', '이동해줘'}):
        return _finish(device, shown, {'status': 'navigate', 'day': offer,
                                       'message': f'화면을 {with_ro(screen_title(offer))} 바꿨어요.'})
    result = agent_turn_v26(text, ctx, registration_value=form_value)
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
