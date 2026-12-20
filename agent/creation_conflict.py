"""Read-only planning for one new TODO and one same-day occurrence."""
from datetime import datetime, timedelta

from agent.readers import AgentError, _session
from database.connection import korea_now
from services.calendar import format_session_interval
from services.legacy import TRAVEL_SHORT, session_collision, session_valid, travel_sentence


NEW_TIME = '새 일정 시간 바꾸기'
MOVE_EXISTING = '기존 일정 시간 바꾸기'
KEEP_BOTH = '겹쳐도 그대로 저장'
KEEP_GAP = '그대로 저장'
SPLIT = '사이에 끼워 넣기'  # 12-18: the new schedule goes inside a longer one, which is cut in two  # UI 8단계: the same choice when the gap is only shorter than the travel time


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


def _minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:5])


def split_parts(args, original):
    """12-18: ((start, minutes), (start, minutes)) of the two parts left when the new schedule goes inside the
    existing one on the same day, or None. The existing one keeps its start and end ('기존 일정 그대로')."""
    if not args.get('date') or not args.get('time') or original['work_date'] != args['date']:
        return None
    if original['fixed'] or str(original.get('todo_fixed')) in ('1', 'True'):
        return None
    old_start, new_start = _minutes(original['start_time']), _minutes(args['time'])
    old_end, new_end = old_start + int(original['minutes']), new_start + int(args['minutes'])
    if not (old_start < new_start and new_end < old_end) or old_end > 24 * 60:
        return None  # only strictly inside, and not across midnight
    clock = lambda m: f'{m // 60:02d}:{m % 60:02d}'  # noqa: E731
    return (original['start_time'], new_start - old_start), (clock(new_end), old_end - new_end)


def can_split(args, original):
    """Inside, not fixed, and the new schedule meets nothing else."""
    if not split_parts(args, original):
        return False
    other, _ = session_collision(args['date'], args['time'], args['minutes'], args.get('location', ''), None,
                                 exclude_session_id=original['id'], travel=False)
    return not other


def conflict_state(args, row, reason):
    original = dict(_session(row['id']))
    blocked = blocked_move(args, original)
    travel = travel_sentence(row) if reason == TRAVEL_SHORT else ''
    split = not travel and can_split(args, original)
    state = {'stage': 'choose', 'original': original, 'blocked': blocked, 'travel': travel, 'split': split}
    question = overlap_question(original, blocked, travel)
    if split:
        question = question.replace('겹쳐요. ', f"겹쳐요. ‘{original['title']}’ 사이에 끼워 넣을 수도 있어요. ", 1)
    return state, question


def overlap_question(original, blocked='', travel=''):
    """'그 시간에 ‘저녁’(18:00–19:00)이 있어서 겹쳐요. …' with the three choices in words.

    travel (UI 8단계): '헬스장에서 학교까지 30분 걸리는데 사이가 10분뿐이에요.' when the times do not overlap
    but the gap to ‘저녁’ is shorter than the saved travel time.
    """
    interval = format_session_interval(original).replace('~', '–')
    if travel:
        question = f"앞뒤 일정 ‘{original['title']}’({interval})과 장소가 달라요. {travel} "
        keep = '그대로 저장할까요'
    else:
        question = f"그 시간에 ‘{original['title']}’({interval})이 있어서 겹쳐요. "
        keep = '겹쳐도 그대로 저장할까요'
    if blocked:
        return question + f'기존 일정은 옮길 수 없어요. {keep}, 새 일정 시간을 바꿀까요?'
    return question + f'{keep}, 새 일정 시간을 바꿀까요, 기존 일정 시간을 바꿀까요?'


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
    need = _travel_need(args, old)
    notes = []
    for clock in choices:
        start = int(clock[:2]) * 60 + int(clock[3:])
        if start == fixed_end:
            notes.append(f'{clock}(‘{other}’ 끝나고 바로)')
        elif start + length == fixed_start:
            notes.append(f'{clock}(‘{other}’ 전에 끝나요)')
        elif need and start == fixed_end + need:
            notes.append(f'{clock}(‘{other}’ 끝나고 이동 {need}분 뒤)')
        elif need and start + length + need == fixed_start:
            notes.append(f'{clock}(이동 {need}분 두고 ‘{other}’ 전에 끝나요)')
        else:
            notes.append(clock)
    return ', '.join(notes)


def _travel_need(args, old):
    """Travel minutes between the new schedule's place and the other one's (0 when not saved)."""
    from services.legacy import own_place, travel_minutes
    here = own_place(args.get('location') or '')
    there = own_place(old.get('location') or '', old.get('todo_id'))
    return travel_minutes(here, there) or travel_minutes(there, here) or 0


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
    need = _travel_need(args, old)
    before, after = before - need, after + need  # UI 8단계: right after the travel time, not right after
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
