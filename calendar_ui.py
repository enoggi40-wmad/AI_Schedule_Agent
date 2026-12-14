"""Interactive Streamlit month view, day details and approved calendar edits."""
import calendar
from collections import defaultdict
from datetime import date, time, timedelta
import html
import re
from uuid import uuid4

import streamlit as st

from agent import todo_editor
from agent.readers import AgentError, _session_query, editable_todos_on
from database.connection import DB_LOCK, db, korea_now
from services.calendar import format_session_interval
from services.todo_details import display_titles
from services.legacy import session_rows


def _clear_detail():
    for key in ('_cal_todo', '_cal_edit', '_cal_review', 'cal_pick', '_cal_notice'):
        st.session_state.pop(key, None)


def open_calendar_day(day, *, scope='날짜별'):
    _clear_detail()
    st.session_state['_cal_day'] = day
    st.session_state['calendar_month'] = day
    st.session_state['cal_scope'] = scope


def _pick_todo(tid):
    st.session_state['_cal_todo'] = tid
    for key in ('_cal_edit', '_cal_review', '_cal_notice'):
        st.session_state.pop(key, None)


def _start_edit(kind, todo, session=None):
    st.session_state['_cal_edit'] = (kind, dict(todo), dict(session) if session else None)


DOT_CLASS = {'Class Study': 'study', 'Careers': 'career', 'Relationship': 'people', 'Lifestyle': 'life'}
LEGEND = (('study', '공부'), ('career', '진로·일'), ('people', '사람·관계'), ('life', '생활'))
MAX_DOTS = 4


def _date_hint(cell, today, entries):
    date_label = cell.isoformat() + (' · 오늘' if cell == today else '')
    # Streamlit button help uses Markdown. Keep titles and separators literal.
    lines = [re.sub(r'([\\\x60*_{}\[\]<>#~|])', r'\\\1', entry[0]) for entry in entries]
    return '  \n'.join([date_label, *lines])


def _month_grid(day):
    first = day.replace(day=1)
    last = day.replace(day=calendar.monthrange(day.year, day.month)[1])
    today = korea_now().date()
    with DB_LOCK:
        events = _session_query(str(first), str(last))
        deadlines = db.execute("""SELECT id,deadline,title,domain FROM todo WHERE canceled=0
            AND COALESCE(progress,'')!='완료' AND deadline BETWEEN ? AND ? ORDER BY id""",
                                     (str(first), str(last))).fetchall()
    # One circle per TODO per day: its sessions that day go into one tooltip, and a deadline that day
    # turns the circle filled. day -> {todo_id: {'lines', 'css', 'due'}}
    marks = defaultdict(dict)
    for r in events:
        mark = marks[r['work_date']].setdefault(r['todo_id'], {
            'lines': [], 'css': DOT_CLASS.get(r['domain'], 'etc'), 'due': False})
        interval = format_session_interval(r).replace('~', '–', 1)
        mark['lines'].append(f"{interval} {r['title']} ({r['minutes']}분)")
    for r in deadlines:
        mark = marks[r['deadline']].setdefault(r['id'], {
            'lines': [], 'css': DOT_CLASS.get(r['domain'], 'etc'), 'due': False})
        mark['due'] = True
        mark['lines'].append(f"마감 · {r['title']}")
    labels = {day: [(' / '.join(m['lines']), m['css'], m['due']) for m in by_todo.values()]
              for day, by_todo in marks.items()}

    with st.container():
        prev, center, nxt = st.columns([1, 3, 1])
        prev.button('‹', key='cal_prev', help='이전 달', on_click=open_calendar_day,
                    args=((first - timedelta(days=1)).replace(day=1),), use_container_width=True)
        center.markdown(f'<strong class="cal-month">{day.year}년 {day.month}월</strong>', unsafe_allow_html=True)
        nxt.button('›', key='cal_next', help='다음 달', on_click=open_calendar_day,
                   args=(last + timedelta(days=1),), use_container_width=True)
    with st.expander('다른 날짜로 이동'):
        st.date_input('이동할 날짜', key='calendar_month', on_change=_jump_to_date)
    st.markdown('<div class="cal-legend">' + ''.join(
        f'<span><i class="dot {css}"></i>{name}</span>' for css, name in LEGEND)
        + '<span><i class="dot due"></i>마감</span></div>', unsafe_allow_html=True)
    with st.container():
        for column, weekday in zip(st.columns(7), '월화수목금토일'):
            column.markdown(f'<div class="weekday">{weekday}</div>', unsafe_allow_html=True)
        for week in calendar.Calendar().monthdayscalendar(day.year, day.month):
            for column, number in zip(st.columns(7), week):
                if not number:
                    column.write('')
                    continue
                cell = day.replace(day=number)
                entries = labels.get(cell.isoformat(), [])
                hint = _date_hint(cell, today, entries)
                column.button(str(number), key=f'cal_day_{cell}', help=hint,
                              type='primary' if cell == day else 'secondary',
                              use_container_width=True, on_click=open_calendar_day, args=(cell,))
                if entries:
                    dots = ''.join(f'<i class="dot {css}{" due" if due else ""}" title="{html.escape(text)}"></i>'
                                   for text, css, due in entries[:MAX_DOTS])
                    if len(entries) > MAX_DOTS:
                        dots += f'<b>+{len(entries) - MAX_DOTS}</b>'
                    column.markdown(f'<div class="cal-events">{dots}</div>', unsafe_allow_html=True)


def _jump_to_date():
    open_calendar_day(st.session_state.calendar_month)


def _select_from_search():
    _pick_todo(st.session_state.cal_pick)


def _return_to_chat():
    st.session_state.active_page = '🎯 일정'


def _review(ctx):
    st.session_state['_cal_review'] = (uuid4().hex, ctx)
    st.session_state.pop('_cal_edit', None)
    st.rerun()


def _decide(token, approve):
    review = st.session_state.get('_cal_review')
    if not review or review[0] != token:
        return
    st.session_state.pop('_cal_review')
    if approve:
        try:
            result = todo_editor.confirm(review[1])
            st.session_state['_cal_notice'] = ('success', result['message'])
        except AgentError as exc:
            st.session_state['_cal_notice'] = ('error', str(exc))
    else:
        st.session_state['_cal_notice'] = ('info', '변경 제안을 취소했어.')


def _edit_controls(todo, sessions, render_fields):
    review = st.session_state.get('_cal_review')
    if review:
        token, ctx = review
        st.markdown('**변경 제안**\n\n' + ctx.pending['summary'])
        yes, no = st.columns(2)
        yes.button('승인', key='cal_yes_' + token, type='primary', on_click=_decide, args=(token, True))
        no.button('취소', key='cal_no_' + token, on_click=_decide, args=(token, False))
        return
    edit = st.session_state.get('_cal_edit')
    if not edit:
        st.button('마감일 수정', key='cal_deadline_edit', on_click=_start_edit, args=('deadline', todo))
        st.button('할 일 정보 수정', key='cal_todo_edit', on_click=_start_edit, args=('todo', todo))
        for s in sessions:
            label = f"이 일정 시간 수정 · {s['work_date']} {s['start_time']}"
            st.button(label, key=f"cal_session_{s['id']}", on_click=_start_edit, args=('session', todo, s))
        return
    kind, original, session = edit
    try:
        if kind == 'todo':
            proposal = render_fields(original, submit_label='변경 제안 보기')
            if proposal:
                _review(proposal)
        elif kind == 'deadline':
            with st.form('cal_deadline_form'):
                deadline = st.date_input('새 마감일', date.fromisoformat(original['deadline'])
                                         if original['deadline'] else None)
                if st.form_submit_button('변경 제안 보기'):
                    _review(todo_editor.prepare_edit(original, {'deadline': str(deadline) if deadline else ''}))
        else:
            st.caption(f"{session['work_date']} {session['start_time']} · {session['minutes']}분")
            with st.form('cal_time_form'):
                clock = st.time_input('새 시작 시간', time.fromisoformat(session['start_time']), step=60)
                if st.form_submit_button('변경 제안 보기'):
                    _review(todo_editor.prepare_session_time(original, session, clock.strftime('%H:%M')))
    except (AgentError, ValueError) as exc:
        st.error(str(exc))
    st.button('편집 닫기', on_click=st.session_state.pop, args=('_cal_edit', None))


def _show_day_list(rows, sessions, day, assigned, render_card, render_fields):
    by_todo = defaultdict(list)
    for session in sessions:  # already sorted by date and start time
        by_todo[session['todo_id']].append(session)
    by_id = {row['id']: row for row in rows}
    ordered = [by_id[tid] for tid in by_todo]
    ordered.extend(row for row in rows if row['id'] not in by_todo)
    active, ongoing = [], []
    for todo in ordered:
        tid = todo['id']
        shown = by_todo.get(tid, [])
        labels = []
        if any(session['work_date'] < day for session in shown):
            labels.append('전날부터 이어지는 일정')
        if todo['deadline'] == day:
            labels.append('마감')
        if tid in assigned:
            labels.append('지정 수행일')
        if not shown and todo['schedule_date'] == day:
            labels.append('시작일')
        if shown or labels:
            active.append((todo, shown, ' · '.join(labels)))
        else:
            ongoing.append((todo, [], '진행 기간'))

    def show_cards(items):
        for todo, shown, label in items:
            tid = todo['id']
            with st.container(key=f'cal_card_{tid}'):
                render_card(todo, shown, date_label=label)
                if st.session_state.get('_cal_todo') == tid:
                    _edit_controls(todo, shown, render_fields)
                    st.button('수정 접기', key=f'cal_close_{tid}', on_click=_pick_todo, args=(None,))
                else:
                    st.button('수정', key=f'cal_todo_{tid}', on_click=_pick_todo, args=(tid,),
                              help='이 할 일의 수정 메뉴 열기')

    if active:
        show_cards(active)
    else:
        st.info('이 날짜에 잡힌 일정이나 마감이 없어요.')
    if ongoing:
        with st.expander(f'진행 기간에 포함된 할 일 {len(ongoing)}개'):
            show_cards(ongoing)


def render_calendar(render_card, render_fields):
    st.title('캘린더')
    state = st.session_state
    if state.get('_cal_from_chat'):
        st.button('오늘 화면으로 돌아가기', on_click=_return_to_chat)
    day = state.setdefault('_cal_day', korea_now().date())
    day_key = day.isoformat()
    state.setdefault('calendar_month', day)
    scope = st.radio('조회 범위', ('날짜별', '전체 TODO 목록'), horizontal=True, key='cal_scope', format_func=lambda v: v.replace('TODO', '할 일'),
                     on_change=_clear_detail, label_visibility='collapsed')
    daily = scope == '날짜별'
    if daily:
        _month_grid(day)
        st.subheader(f'{day.month}월 {day.day}일 할 일')
    else:
        st.subheader('전체 할 일 목록')
    with DB_LOCK:
        rows = (editable_todos_on(day_key) if daily else
                db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료' ORDER BY id").fetchall())
        sessions = _session_query(day_key, day_key, include_overlaps=True) if daily else []
        assigned = {r[0] for r in db.execute('SELECT todo_id FROM selected_pattern_dates WHERE work_date=?',
                                             (day_key,))} if daily else set()
    by_id = {r['id']: r for r in rows}
    notice = state.pop('_cal_notice', None)
    if notice:
        getattr(st, notice[0])(notice[1])
    if state.get('_cal_todo') is not None and state['_cal_todo'] not in by_id:
        _clear_detail()
    if not rows:
        st.info('이 날짜에 해당하는 할 일이 없어요.' if daily else '수정할 할 일이 없어요.')
        return
    if daily:
        _show_day_list(rows, sessions, day_key, assigned, render_card, render_fields)
        return

    names = display_titles(rows)
    st.selectbox('할 일 검색 및 선택', list(names), index=None, format_func=names.get,
                 placeholder='제목을 입력하거나 목록에서 선택', key='cal_pick', on_change=_select_from_search)
    todo = by_id.get(state.get('_cal_todo'))
    if todo is None:
        return
    with DB_LOCK:
        shown = session_rows(todo['id'])
    render_card(todo, [], date_label=f"마감일 {todo['deadline'] or '미정'} · {todo['progress'] or '미진행'}")
    for session in shown:
        interval = format_session_interval(session)
        st.text(f"{session['work_date']}  {interval}  ·  {session['minutes']}분")
    if any('(T)' in format_session_interval(session) for session in shown):
        st.caption('(T) = 다음 날')
    _edit_controls(todo, shown, render_fields)
