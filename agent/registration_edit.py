"""Revise one field of a pending TODO creation before it can be approved."""
import re

from agent.actions import _repeat_dates, _stage, stage_single_creation, validate_creation_schedule
from agent.creation_conflict import validate_new_time
from agent.field_edit import FIELDS, parse_field_changes
from agent.readers import AgentError, YES_WORDS
from agent.turn_state import Intent, classify_turn
from database.connection import DOMAINS
from services.plain_text import DOMAIN_LABELS


CREATE_FIELDS = {
    'create_todo': ('title', 'domain', 'date', 'time', 'minutes', 'deadline', 'deadline_time',
                    'location', 'project', 'content', 'fixed'),
    'create_recurring_todo': ('title', 'domain', 'start_date', 'end_date', 'time', 'minutes', 'location'),
}
LABELS = {**{key: info[0] for key, info in FIELDS.items()}, 'date': '수행 날짜', 'time': '시작 시각',
          'start_date': '반복 시작일', 'end_date': '반복 종료일', 'fixed': '고정 여부'}
OPTIONAL_TEXT = {'location', 'content', 'project'}
FIELD_QUESTION = '어떤 항목을 정정할까?'


def _domain(text):
    name = re.sub(r'(?:이야|야|이에요|예요|입니다|으로|로)$', '', text.strip(), flags=re.I).strip()
    if name.casefold() in {'career', '커리어', '진로'}:
        return 'Careers'
    korean = next((domain for domain, label in DOMAIN_LABELS.items() if label == name), None)
    if korean:  # 12-20: the screen shows 공부·진로·일·생활·사람·관계
        return korean
    return next((domain for domain in DOMAINS if domain.casefold() == name.casefold()), None)


def display_value(field, value):
    if field == 'fixed':
        return '고정' if value else '유동'
    if field == 'minutes' and value:
        return f'{value}분'
    return str(value or '미입력')


def _value(args, field, text):
    if field in OPTIONAL_TEXT | {'title'}:
        value = text.strip()
        limit = {'title': 200, 'content': 1000}.get(field, 100)
        if len(value) > limit or (field == 'title' and not value):
            raise AgentError(f'{LABELS[field]}을 확인해 줘. 최대 {limit}자야.')
        return value
    if field == 'domain':
        value = _domain(text)
        if value:
            return value
        raise AgentError('분류를 선택해 줘. ' + ', '.join(DOMAINS))
    if field == 'fixed':
        if text in ('고정', '유동'):
            return text == '고정'
        raise AgentError('고정 또는 유동을 골라 줘.')
    if field in ('deadline', 'deadline_time') and not text:
        return ''
    parser_key = {'time': 'deadline_time', 'date': 'work_date', 'start_date': 'work_date',
                  'end_date': 'work_date'}.get(field, field)
    if field == 'minutes' and re.fullmatch(r'\d{1,4}', text):
        text += '분'
    return parse_field_changes(args, parser_key, text)[parser_key]


def registration_edit_turn(text, ctx, reply, *, form_value=False):
    pending = ctx.pending
    if not pending or pending['action'] not in CREATE_FIELDS:
        return None
    action, args = pending['action'], pending['args']
    state = ctx.registration_question or {}
    editing = state.get('kind') == 'edit_create'
    field = state.get('field') if editing else None
    changes = state.get('changes', {}) if editing else {}
    current = args | changes
    value = None

    if form_value:
        if not field:
            return None
        value = text
    else:
        edit_request = re.fullmatch(r'(?:초안\s*)?정정(?:해\s*(?:줘|주세요))?[.!]?', text)
        label = re.sub(r'(?:을|를)?\s*(?:바꿀\s*거야|바꿔\s*(?:줘|주세요)|정정|변경|수정)[.!]?$', '', text).strip()
        target = next((key for key in CREATE_FIELDS[action] if LABELS[key] == label), None)
        replacement = re.fullmatch(r'(.+?)(?:이|가)?\s*(?:아니라|말고|대신)\s*(.+?)'
                                   r'(?:\s*(?:바꿔|변경해|정정해)\s*(?:줘|주세요))?[.!]?', text)
        category = re.fullmatch(r'(?:분류|카테고리|영역)(?:를|을|는|은)?\s+(.+?)'
                                r'(?:\s*(?:바꿔|변경해|정정해)\s*(?:줘|주세요))?[.!]?', text)
        if not category:  # 12-20: '생활로 바꿔줘' names one of the four categories without the word 분류
            category = re.fullmatch(r'(공부|진로·일|진로|생활|사람·관계)(?:으로|로)\s*(?:바꿔|변경해|정정해|해)\s*(?:줘|주세요)[.!]?', text)
        chosen = category and (_domain(category[1]) or _domain(re.sub(r'(?:으로|로)$', '', category[1].strip())))
        if edit_request:
            field = None
        elif target and (editing or label != text):
            field = target
        elif replacement and _domain(replacement[1]) and _domain(replacement[2]):
            field = 'domain'
            if _domain(replacement[1]) == current['domain']:
                value = _domain(replacement[2])
        elif chosen:
            field, value = 'domain', chosen
        elif not editing:
            return None
        elif text == '초안으로 돌아가기':
            ctx.registration_question = None
            ctx.approval_reconfirm = False
            return reply(ctx, 'awaiting_user_approval', pending['summary'], summary=pending['summary'])
        elif text.casefold().rstrip('.!') in YES_WORDS:
            pass  # An approval during editing only repeats the current question.
        elif classify_turn(text, awaiting_title=field in OPTIONAL_TEXT | {'title'}).intent in {
                Intent.CREATE, Intent.READ, Intent.DELETE, Intent.UPDATE, Intent.CANCEL, Intent.COMPOUND}:
            return None
        elif field:
            value = text

    ctx.last_user_text = text
    ctx.messages.append({'role': 'user', 'content': text})
    ctx.registration_question = {'kind': 'edit_create', 'field': field, 'changes': changes}
    if not field:
        labels = ', '.join(LABELS[key] for key in CREATE_FIELDS[action])
        return reply(ctx, 'needs_information', FIELD_QUESTION + (' ' + labels if ctx.ui_mode != 'streamlit' else ''))
    if value is None:
        previous = display_value(field, current[field])
        return reply(ctx, 'needs_information', f"현재 {LABELS[field]} · {previous}\n\n새 값을 선택하거나 입력해 줘.")
    try:
        changes = changes | {field: _value(current, field, value)}
        updated = args | changes
        if action == 'create_recurring_todo':
            days = updated['dates'] = _repeat_dates(updated['start_date'], updated['end_date'])
            validate_creation_schedule(updated, days)
            result = _stage(action, updated, ctx)
        else:
            required = []
            if updated['date'] or updated['time']:
                required.extend(('date', 'time', 'minutes'))
            if updated['deadline_time']:
                required.append('deadline')
            missing = next((key for key in required if not updated[key]), None)
            if missing:
                ctx.registration_question.update(field=missing, changes=changes)
                return reply(ctx, 'needs_information', f'이 정정에 필요한 {LABELS[missing]}도 알려줘.')
            if updated['date']:
                validate_new_time(updated)
            result = stage_single_creation(updated, ctx, previous_move=pending.get('conflict_move'))
    except (AgentError, ValueError) as exc:
        return reply(ctx, 'needs_information', str(exc))
    if result['status'] != 'awaiting_user_approval':
        return result
    diffs = [f'{LABELS[key]} · {display_value(key, args[key])} → {display_value(key, updated[key])}'
             for key in changes if updated[key] != args[key]]
    if diffs:
        result['summary'] = ctx.pending['summary'] = '\n\n'.join([*diffs, result['summary']])
    return result
