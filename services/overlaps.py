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
