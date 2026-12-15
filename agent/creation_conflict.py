"""Read-only planning for one new TODO and one same-day occurrence."""
from datetime import datetime, timedelta

from agent.readers import AgentError, _session
from database.connection import korea_now
from services.calendar import format_session_interval
from services.legacy import session_collision, session_valid


NEW_TIME = '새 일정 시간 바꾸기'
MOVE_EXISTING = '기존 일정 시간 바꾸기'
KEEP_BOTH = '겹쳐도 그대로 저장'


def creation_collision(args, *, exclude=None, planned_times=None):
    if not args['date']:
        return None, ''
    return session_collision(args['date'], args['time'], args['minutes'], args['location'], None,
                             exclude_session_id=exclude, planned_times=planned_times)


def blocked_move(args, row):
    if row['work_date'] != args['date']:
        return '다른 날짜에 시작한 회차야.'
    if row['fixed'] or str(row['todo_fixed']) in ('1', 'True'):
        return '기존 회차가 고정 일정이야.'
    if not session_valid(row['work_date'], row['start_time'], row['minutes'], '', '')[0]:
        return '이미 시작했거나 기존 회차 시간을 확인해야 해.'
    other, _ = creation_collision(args, exclude=row['id'])
    if other:
        return '여러 회차와 겹쳐서 한 회차만 옮겨서는 해결되지 않아.'
    return ''


def conflict_state(args, row, reason):
    original = dict(_session(row['id']))
    blocked = blocked_move(args, original)
    return {'stage': 'choose', 'original': original, 'blocked': blocked}, overlap_question(original, blocked)


def overlap_question(original, blocked=''):
    """'그 시간에 ‘저녁’(18:00–19:00)이 있어서 겹쳐요. …' with the three choices in words."""
    interval = format_session_interval(original).replace('~', '–')
    question = f"그 시간에 ‘{original['title']}’({interval})이 있어서 겹쳐요. "
    if blocked:
        return question + '기존 일정은 옮길 수 없어요. 겹쳐도 그대로 저장할까요, 새 일정 시간을 바꿀까요?'
    return question + '겹쳐도 그대로 저장할까요, 새 일정 시간을 바꿀까요, 기존 일정 시간을 바꿀까요?'


def validate_new_time(args):
    ok, reason = session_valid(args['date'], args['time'], args['minutes'], args['deadline'], args['deadline_time'])
    if not ok:
        raise AgentError(reason)


def validate_move(args, original, clock):
    current = _session(original['id'])
    if dict(current) != original:
        raise AgentError('선택한 회차가 바뀌었어. 충돌하는 일정을 다시 확인해 줘.')
    blocker, _ = creation_collision(args)
    if not blocker or blocker['id'] != original['id']:
        raise AgentError('겹치는 회차가 달라졌어. 새 일정의 시간을 다시 확인해 줘.')
    reason = blocked_move(args, current)
    if reason:
        raise AgentError(reason)
    validate_new_time(args)
    ok, reason = session_valid(current['work_date'], clock, current['minutes'], current['deadline'], current['deadline_time'])
    if not ok:
        raise AgentError(reason)
    conflict, reason = session_collision(current['work_date'], clock, current['minutes'], current['location'],
                                         current['todo_id'], exclude_session_id=current['id'])
    if conflict:
        raise AgentError(f"그 시각은 ‘{conflict['title']}’ 회차와 겹쳐 ({reason}).")
    conflict, reason = creation_collision(args, planned_times={current['id']: clock})
    if conflict:
        raise AgentError(f'옮긴 뒤에도 새 일정과 겹쳐 ({reason}). 다른 시각을 골라 줘.')


def choice_notes(args, state, choices, *, moving):
    """'07:30(‘운동’ 끝나고 바로), 06:30(‘운동’ 전에 끝나요)': why each offered time is there (B단계)."""
    old = state['original']
    other = args['title'] if moving else old['title']
    try:
        fixed = datetime.fromisoformat(f"{args['date']}T{args['time']}" if moving
                                       else f"{old['work_date']}T{old['start_time']}")
    except ValueError:
        return ', '.join(choices)
    fixed_start = fixed.hour * 60 + fixed.minute
    fixed_end = fixed_start + int(args['minutes'] if moving else old['minutes'])
    length = int(old['minutes'] if moving else args['minutes'])
    notes = []
    for clock in choices:
        start = int(clock[:2]) * 60 + int(clock[3:])
        if start == fixed_end:
            notes.append(f'{clock}(‘{other}’ 끝나고 바로)')
        elif start + length == fixed_start:
            notes.append(f'{clock}(‘{other}’ 전에 끝나요)')
        else:
            notes.append(clock)
    return ', '.join(notes)


def suggested_times(args, state, *, moving):
    """Prefer slots near the other appointment, including exact non-round boundaries."""
    old = state['original']
    day = datetime.fromisoformat(args['date'])
    try:
        anchor = (datetime.fromisoformat(f"{args['date']}T{args['time']}") if moving else
                  datetime.fromisoformat(f"{old['work_date']}T{old['start_time']}"))
    except ValueError:
        # A malformed legacy occurrence still permits choosing a different start for the new TODO.
        anchor = datetime.fromisoformat(f"{args['date']}T{args['time']}")
    anchor_minutes = int((anchor - day).total_seconds() // 60)
    after = anchor_minutes + (args['minutes'] if moving else old['minutes'])
    before = anchor_minutes - (old['minutes'] if moving else args['minutes'])
    candidates = set(range(0, 1440, 15)) | {before, after}

    def distance(minute):
        return (min(abs(minute - before), abs(minute - after)), minute < after, minute)

    choices = []
    now = korea_now().replace(tzinfo=None)
    for minute in sorted(candidates, key=distance):
        if not 0 <= minute < 1440 or day + timedelta(minutes=minute) < now:
            continue
        clock = f'{minute // 60:02d}:{minute % 60:02d}'
        try:
            if moving:
                validate_move(args, old, clock)
            else:
                candidate = args | {'time': clock}
                validate_new_time(candidate)
                if creation_collision(candidate)[0]:
                    continue
        except AgentError:
            continue
        choices.append(clock)
        if len(choices) == 3:
            break
    return choices
