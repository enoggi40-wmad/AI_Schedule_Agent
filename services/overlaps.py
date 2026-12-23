"""Schedules on the same screen whose times overlap ([겹쳐도 그대로 저장] keeps both). Reading only."""
from datetime import datetime, timedelta

from services.calendar import format_session_interval


def _span(session):
    start = datetime.fromisoformat(f"{session['work_date']}T{session['start_time']}")
    return start, start + timedelta(minutes=int(session['minutes'] or 0))


def overlap_pairs(sessions):
    """[(a, b), ...] for every two sessions whose times overlap; a session that only touches the next one
    (18:00~19:00 and 19:00~20:00) does not count."""
    spans = []
    for session in sessions:
        try:
            spans.append((*_span(session), session))
        except (TypeError, ValueError):
            continue  # an old row with no usable time cannot be compared
    pairs = []
    for index, (start, end, first) in enumerate(spans):
        for other_start, other_end, second in spans[index + 1:]:
            if start < other_end and other_start < end:
                pairs.append((first, second))
    return pairs


def overlap_text(pairs, titles):
    """'일정이 겹쳐요! ‘저녁’ 18:00–19:00과 ‘DB공부’ 18:30–19:30. …'"""
    def name(session):
        return f"‘{titles.get(session['todo_id'], '')}’ {format_session_interval(session).replace('~', '–')}"
    parts = [f'{name(a)} · {name(b)}' for a, b in pairs]
    return '일정이 겹쳐요! ' + ' / '.join(parts) + '. 아래 [일정 수정]으로 시간을 바꿀 수 있어요.'


def travel_gaps(sessions, place_of):
    """UI 8단계: [(a, b, from, to, need, gap)] for two schedules in a row at different places whose gap is
    shorter than the saved travel time from a's place to b's (minutes). place_of(session) gives a place."""
    from services.legacy import travel_minutes
    spans = []
    for session in sessions:
        try:
            spans.append((*_span(session), session))
        except (TypeError, ValueError):
            continue
    spans.sort(key=lambda span: span[0])
    found = []
    for (_s, end, first), (start, _e, second) in zip(spans, spans[1:]):
        if start < end:
            continue  # an overlap is said by '일정이 겹쳐요!'
        origin, destination = place_of(first), place_of(second)
        need = travel_minutes(origin, destination)
        gap = int((start - end).total_seconds() // 60)
        if need and gap < need:
            found.append((first, second, origin, destination, need, gap))
    return found


def travel_note(origin, destination, need, gap, title):
    """'헬스장에서 학교까지 30분 걸리는데 ‘스터디’까지 사이가 10분뿐이에요.'"""
    room = f'사이가 {gap}분뿐이에요' if gap > 0 else '사이 시간이 없어요'
    return f'{origin}에서 {destination}까지 {need}분 걸리는데 ‘{title}’까지 {room}.'


def travel_notes(sessions, place_of, titles):
    """{todo_id: [note, ...]}: the lines to show right above the later card (일정 screen and calendar day)."""
    notes = {}
    for _first, second, origin, destination, need, gap in travel_gaps(sessions, place_of):
        notes.setdefault(second['todo_id'], []).append(
            travel_note(origin, destination, need, gap, titles[second['todo_id']]))
    return notes
