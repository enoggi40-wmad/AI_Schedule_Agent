"""TODO list fields for the TODO itself, one occurrence, or a daily series."""
from datetime import date, time

import streamlit as st

from agent import todo_editor
from agent.daily_range import is_daily


def iso_value(value, kind):
    try:
        return kind.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _minutes(value):
    try:
        return max(0, int(value or 0)) or None
    except (TypeError, ValueError):
        return None


def _clock_input(label, old, key):
    value = st.time_input(label, iso_value(old, time), step=60, key=key)
    return value.strftime('%H:%M') if value is not None else ''


def _changed_clock(current, stored):
    old = iso_value(stored, time)
    return current != (old.strftime('%H:%M') if old else '')


def basic_fields(todo, container):
    base = f"todo_{todo['id']}_"
    fields = {}
    with container:
        fields['content'] = st.text_area('내용', todo['content'] or '', key=base+'content', max_chars=1000)
        fields['project'] = st.text_input('프로젝트', todo['project'] or '', key=base+'project', max_chars=100)
        fields['location'] = st.text_input('기본 장소', todo['location'] or '', key=base+'location', max_chars=100)
        deadline_clock = _clock_input('마감 시각', todo['deadline_time'], base+'deadline_time')
        if _changed_clock(deadline_clock, todo['deadline_time']):
            fields['deadline_time'] = deadline_clock
        daily = is_daily(todo) or todo['work_pattern'] in ('주 N회', '특정 요일')
        duration_key = 'daily_minutes' if daily else 'minutes'
        initial = _minutes(todo[duration_key])
        minutes = st.number_input('하루 목표 시간(분)' if daily else '기본 소요 시간(분)',
                                  min_value=1, max_value=max(1440, initial or 0), value=initial,
                                  key=base+duration_key, help='이미 등록한 수행 회차의 길이는 수행 일정에서 변경해.')
        if minutes is not None:
            fields[duration_key] = minutes
        elif initial:
            fields[duration_key] = None if daily else 0
        clock = _clock_input('기본 시작 시각', todo['start_time'], base+'start_time')
        if _changed_clock(clock, todo['start_time']):
            fields['start_time'] = clock
        fields['fixed'] = st.checkbox('TODO 전체 고정', todo_editor.is_fixed(todo['fixed']), key=base+'fixed',
                                      help='켜면 이 TODO의 모든 회차 이동을 막아.')
    return fields


def schedule_form(todo, mode):
    tid = todo['id']
    base = f'todo_{tid}_schedule_'
    if base+'rows' not in st.session_state:
        st.session_state[base+'rows'] = todo_editor.schedule_rows(tid)
    rows = st.session_state[base+'rows']
    if mode == '반복 기간':
        with st.form(base+'range'):
            start = st.date_input('반복 시작일', iso_value(rows[0]['work_date'], date) if rows else None,
                                  key=base+'first')
            end = st.date_input('반복 종료일', iso_value(rows[-1]['work_date'], date) if rows else None,
                                key=base+'last')
            saved = st.form_submit_button('반복 기간 변경 제안')
        if saved:
            return todo_editor.prepare_range(todo, rows, start and start.isoformat(), end and end.isoformat())
        return None

    selected = None
    if rows:
        by_id = {row['id']: row for row in rows}
        def label(sid):
            row = by_id[sid]
            return f"{row['work_date']} {row['start_time']} · {row['minutes']}분 · 회차 ID {sid}"
        sid = st.selectbox('수정할 수행 회차', list(by_id), index=0 if len(rows) == 1 else None,
                           format_func=label, placeholder='날짜와 시간을 확인하고 선택', key=base+'pick')
        if sid is None:
            return None
        selected = by_id[sid]
    else:
        st.caption('날짜와 시작 시각을 지정하면 이 TODO에 첫 수행 회차가 추가돼.')
    initial = selected if selected is not None else {
        'work_date': todo['schedule_date'], 'start_time': todo['start_time'], 'location': todo['location'],
        'minutes': todo['daily_minutes'] if is_daily(todo) else todo['minutes'], 'fixed': todo['fixed']}
    form = base + (str(selected['id']) if selected else 'first_session')
    if selected and todo_editor.is_fixed(todo['fixed']):
        st.info('회차를 옮기려면 먼저 TODO 정보의 추가 속성에서 전체 고정을 해제해 줘.')
    with st.form(form):
        day = st.date_input('수행 날짜', iso_value(initial['work_date'], date), key=form+'_date')
        clock = _clock_input('시작 시각', initial['start_time'], form+'_time')
        initial_minutes = _minutes(initial['minutes'])
        minutes = st.number_input('소요 시간(분)', min_value=1, max_value=max(1440, initial_minutes or 0),
                                  value=initial_minutes, key=form+'_minutes')
        location = st.text_input('회차 장소', initial['location'] or '', max_chars=100, key=form+'_location')
        fixed = st.checkbox('이 회차 고정', todo_editor.is_fixed(initial['fixed']), key=form+'_fixed')
        saved = st.form_submit_button('회차 변경 제안' if selected else '첫 회차 추가 제안')
    if saved:
        return todo_editor.prepare_schedule(todo, selected, day and day.isoformat(), clock, minutes, location, fixed)
    return None
