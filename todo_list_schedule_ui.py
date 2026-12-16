"""TODO list fields for the TODO itself, one occurrence, or a daily series."""
from datetime import date, time

import streamlit as st

from agent import todo_editor
from agent.actions import length_text
from agent.daily_range import day_text, is_daily
from database.connection import korea_now
from services.calendar import format_session_interval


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
        fields['fixed'] = st.checkbox('할 일 전체 고정', todo_editor.is_fixed(todo['fixed']), key=base+'fixed',
                                      help='켜면 연결된 모든 일정의 이동을 막아요.')
    return fields


def session_label(row):
    """'12월 15일(화) · 19:00–04:00 (다음 날) · 9시간' (UI 1단계: words instead of 2026-12-15 and 540분)."""
    span = format_session_interval(row).replace('~', '–').replace('(T)', ' (다음 날)')
    return f"{day_text(row['work_date'])} · {span} · {length_text(row['minutes'])}"


def nearest(rows):
    now = korea_now().strftime('%Y-%m-%d %H:%M')
    return next((i for i, r in enumerate(rows) if f"{r['work_date']} {r['start_time']}" >= now), len(rows)-1)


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
    by_id = {row['id']: row for row in rows}
    default = st.session_state.get(base+'initial')
    if default is not None and default not in by_id:
        st.warning('선택한 일정이 사라졌어요. 취소하고 다시 선택해 주세요.')
        return None
    if rows:
        index = list(by_id).index(default) if default is not None else nearest(rows)
        sid = st.selectbox('수정할 수행 일정', [*by_id, 'add'], index=index,
                           format_func=lambda n: '＋ 새 일정 추가' if n == 'add' else session_label(by_id[n]),
                           key=base+'pick')
        if sid != 'add':
            selected = by_id[sid]
    if not selected:
        st.caption('날짜와 시작 시각을 지정해 이 할 일에 수행 일정을 추가하세요.')
    initial = selected if selected is not None else {
        'work_date': None if rows else todo['schedule_date'], 'start_time': todo['start_time'], 'location': todo['location'],
        'minutes': todo['daily_minutes'] if is_daily(todo) else todo['minutes'], 'fixed': todo['fixed']}
    form = base + (str(selected['id']) if selected else 'new')
    if selected and todo_editor.is_fixed(todo['fixed']):
        st.info('일정을 옮기려면 할 일 정보 → 추가 속성에서 전체 고정을 해제해 주세요.')
    with st.form(form, enter_to_submit=False):
        day = st.date_input('수행 날짜', iso_value(initial['work_date'], date), key=form+'_date')
        clock = _clock_input('시작 시각', initial['start_time'], form+'_time')
        initial_minutes = _minutes(initial['minutes'])
        minutes = st.number_input('소요 시간(분)', min_value=1, max_value=max(1440, initial_minutes or 0),
                                  value=initial_minutes, key=form+'_minutes')
        location = st.text_input('장소', initial['location'] or '', max_chars=100, key=form+'_location')
        fixed = st.checkbox('이 일정 고정', todo_editor.is_fixed(initial['fixed']), key=form+'_fixed')
        saved = st.form_submit_button('변경 확인' if selected else '추가 확인')
    if saved:
        return todo_editor.prepare_schedule(todo, selected, day and day.isoformat(), clock, minutes, location, fixed,
                                            add_to=rows if selected is None else None)
    return None
