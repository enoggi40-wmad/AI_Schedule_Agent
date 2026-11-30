"""AI Personal Schedule Agent v27 - modular Streamlit application.
Run: streamlit run app.py
"""
import calendar
from datetime import date
import html
from uuid import uuid4

import pandas as pd
import streamlit as st
from auth import require_login
from agent import api as agent
from agent import todo_editor
from services.calendar import format_session_interval
from services.todo_details import checklist, progress_label

st.set_page_config(page_title='AI Personal Schedule Agent', page_icon='📅', layout='wide')
require_login()
# Visual tokens follow the Figma "AI Agent - Mobile UI" draft; .streamlit/config.toml sets the dark base theme.
st.markdown("""<style>
:root {--ui-card:#1e222b;--ui-card-2:#262b36;--ui-line:#2e3442;--ui-text:#e6e9f0;--ui-muted:#8b93a3;
 --ui-accent:#8aa8ff;--ui-accent-strong:#6f8fe8;--dom-class:#8aa8ff;--dom-careers:#5fd39a;
 --dom-life:#f0a560;--dom-rel:#c39bff}
h1 {letter-spacing:-.02em;font-size:clamp(1.7rem,6vw,2.3rem) !important}
[data-testid="stCaptionContainer"] {color:var(--ui-muted)}
.quest-card {margin:.7rem 0 1rem;padding:1rem 1.15rem;background:var(--ui-card);border:1px solid var(--ui-line);
 border-radius:1rem;overflow-wrap:anywhere;font-family:inherit;--dom:var(--dom-class)}
.quest-card h3 {font-size:1.1rem;margin:0 0 .6rem;padding:0}
.quest-card ul {padding-left:1.25rem;margin:.45rem 0;color:var(--ui-text)}
.quest-card p {margin:.2rem 0}
.quest-card .quest-domain {font-size:.68rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;
 color:var(--dom);margin-bottom:.25rem}
.quest-card .quest-progress {font-size:.85rem;color:var(--ui-muted)}
.quest-card .quest-note {white-space:pre-wrap;margin:.7rem 0 0;padding-top:.6rem;border-top:1px solid var(--ui-line);
 font-size:.9rem}
.quest-card .quest-note.empty {color:var(--ui-muted)}
.quest-card progress {display:block;width:100%;height:.45rem;margin:.35rem 0;accent-color:var(--ui-accent)}
.sched-row {display:flex;gap:.75rem;align-items:baseline;flex-wrap:wrap;margin:.35rem 0;padding:.55rem .75rem;
 background:var(--ui-card-2);border-left:3px solid var(--dom);border-radius:.5rem}
.sched-row .sched-time {font-weight:700;color:var(--ui-accent);font-variant-numeric:tabular-nums}
.sched-row .sched-meta {font-size:.85rem;color:var(--ui-muted)}
.dom-careers {--dom:var(--dom-careers)}
.dom-lifestyle {--dom:var(--dom-life)}
.dom-relationship {--dom:var(--dom-rel)}
.todo-cal-wrap {background:var(--ui-card);border:1px solid var(--ui-line);border-radius:1rem;padding:.5rem;overflow-x:auto}
.todo-cal {width:100%;border-collapse:collapse;table-layout:fixed}
.todo-cal th,.todo-cal td {border:0}
.todo-cal th {font-size:12px;font-weight:600;color:var(--ui-muted);padding:8px 0;text-align:center}
.todo-cal td {border-top:1px solid var(--ui-line);padding:6px;vertical-align:top;height:84px;font-size:13px}
.todo-cal td.out {background:transparent}
.todo-cal .cal-day {display:inline-grid;place-items:center;width:24px;height:24px;font-size:12px;font-weight:700}
.todo-cal td.today .cal-day {background:var(--ui-accent);color:#14161c;border-radius:6px}
.todo-cal td.sun .cal-day {color:#ff8a8a}
.todo-cal td.sat .cal-day {color:var(--ui-accent)}
.todo-cal small {display:block;overflow-wrap:anywhere;margin:3px 0;padding:2px 5px;font-size:11px;line-height:1.35;
 background:var(--ui-card-2);border-left:2px solid var(--dom,var(--dom-class));border-radius:4px}
.todo-cal small.more {background:none;border:0;color:var(--ui-muted)}
[data-testid^="stBaseButton-primary"] {color:#14161c;font-weight:600}
[data-testid^="stBaseButton-primary"] p {color:#14161c}
[data-testid="stChatMessage"] {background:var(--ui-card);border-radius:1rem}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {background:#2a3550}
[data-testid="stExpander"] details {background:var(--ui-card);border-color:var(--ui-line);border-radius:1rem}
@media(max-width:450px){
 [data-testid="stMainBlockContainer"] {padding-inline:1rem}
 [data-testid="stChatMessage"] {min-width:0;overflow-wrap:anywhere}
 .quest-card {padding:.9rem}
 .todo-cal td {height:64px;padding:3px}
 .todo-cal small {font-size:10px;padding:1px 3px}
}
</style>""", unsafe_allow_html=True)

if 'agent_ctx' not in st.session_state:
    st.session_state.agent_ctx = agent.AgentContextV26(ui_mode='streamlit')
if 'chat_log' not in st.session_state:
    st.session_state.chat_log = []


def reset_chat():
    st.session_state.agent_ctx = agent.AgentContextV26(ui_mode='streamlit')
    st.session_state.chat_log = []
    st.session_state.pop('_requested_page', None)
    st.session_state.pop('_button_decision', None)
    st.session_state.pop('_proposal_widget', None)
    st.session_state.active_page = '💬 AI 채팅'


# Streamlit widget state must be changed BEFORE the radio widget is instantiated.
# The chat handler requests navigation via a separate key for the next rerun.
requested_page = st.session_state.pop('_requested_page', None)
if requested_page is not None:
    st.session_state['active_page'] = requested_page
page = st.sidebar.radio('화면', ['💬 AI 채팅', '🗓️ 캘린더', '🎯 Quest Log', '📋 TODO 목록'], key='active_page')
if st.session_state.get('_last_page') != page:
    # Reopening the TODO list starts its forms from the current DB rows.
    for key in [k for k in st.session_state if k.startswith('todo_')]:
        del st.session_state[key]
st.session_state['_last_page'] = page
st.sidebar.button('새 채팅', on_click=reset_chat, help='현재 대화의 초안과 승인 대기 제안을 비웁니다.')
st.sidebar.caption('실제 일정 변경은 채팅에서 승인 후 반영됩니다.')


def choose_proposal(pending, answer):
    if st.session_state.agent_ctx.pending is pending:
        st.session_state['_button_decision'] = (pending, answer)


DOMAIN_CLASSES = {'Careers': 'dom-careers', 'Lifestyle': 'dom-lifestyle', 'Relationship': 'dom-relationship'}


def domain_class(domain):
    return DOMAIN_CLASSES.get(domain or '', '')


def page_header(title, subtitle):
    st.title(title)
    st.caption(subtitle)


def todo_details_html(todo):
    """Checklist progress and notes shared by Quest Log cards and the TODO list."""
    parts = []
    try:
        items = checklist(todo)
        parts.append(f'<p class="quest-progress">{progress_label(items)}</p>')
        if items:
            complete = sum(item['progress'] == '완료' for item in items)
            parts.append(f'<progress aria-label="세부 할 일 진행률" value="{complete}" max="{len(items)}"></progress><ul>')
            for item in items:
                label = f"{item['title']} · {item['progress']}"
                parts.append(f'<li>{html.escape(label)}</li>')
            parts.append('</ul>')
    except ValueError as exc:
        parts.append(f'<p>{html.escape(str(exc))}</p>')
    note = html.escape(todo['notes'] or '작성된 노트 없음')
    empty = '' if todo['notes'] else ' empty'
    parts.append(f'<div class="quest-note{empty}"><strong>노트</strong><br>{note}</div>')
    return ''.join(parts)


def detail_summary(todo):
    try:
        return progress_label(checklist(todo))
    except ValueError:
        return '세부 할 일 확인 필요'


def quest_card(todo, sessions):
    domain = todo['domain'] or ''
    parts = [f'<article class="quest-card {domain_class(domain)}">']
    if domain:
        parts.append(f'<div class="quest-domain">{html.escape(domain)}</div>')
    parts.append(f'<h3>{html.escape(todo["title"] or "")}</h3>')
    for session in sessions:
        meta = f"{session['quest_type']} · {session['minutes']}분 · {session['location'] or '장소 미정'}"
        parts.append(f'<div class="sched-row"><span class="sched-time">'
                     f'{html.escape(format_session_interval(session))}</span>'
                     f'<span class="sched-meta">{html.escape(meta)}</span></div>')
    parts.append(todo_details_html(todo) + '</article>')
    st.markdown(''.join(parts), unsafe_allow_html=True)


def _reset_todo_form(todo_id):
    for key in [k for k in st.session_state if k.startswith(f'todo_{todo_id}_')]:
        del st.session_state[key]


def todo_edit_panel(todo):
    """Edit/delete form for one TODO. Writes go through agent.todo_editor."""
    tid = todo['id']
    # The row as first shown is the baseline: a change made elsewhere since then is rejected.
    snapshot = st.session_state.setdefault(f'todo_{tid}_snapshot', dict(todo))
    try:
        items = checklist(snapshot)
    except ValueError as exc:
        items = None
        st.warning(f'{exc} 세부 할 일은 여기서 수정할 수 없어.')
    deleting = st.session_state.get(f'todo_{tid}_delete')
    if deleting:
        st.warning('**삭제 확인**\n\n' + deleting.pending['summary'])
        yes, no = st.columns(2)
        if yes.button('삭제', key=f'todo_{tid}_delete_yes', type='primary'):
            try:
                result = todo_editor.confirm(deleting)
                st.session_state['_todo_flash'] = ('success', result['message'])
            except agent.AgentError as exc:
                st.session_state['_todo_flash'] = ('error', f'삭제하지 못했어: {exc}')
            _reset_todo_form(tid)
            st.rerun()
        if no.button('취소', key=f'todo_{tid}_delete_no'):
            _reset_todo_form(tid)
            st.rerun()
        return
    with st.form(f'todo_{tid}_form'):
        title = st.text_input('제목', snapshot['title'] or '', key=f'todo_{tid}_title')
        left, right = st.columns(2)
        domains = list(agent.DOMAINS)
        domain = left.selectbox('분야', domains, key=f'todo_{tid}_domain',
                                index=domains.index(snapshot['domain']) if snapshot['domain'] in domains else 0)
        deadline = right.date_input('마감', date.fromisoformat(snapshot['deadline']) if snapshot['deadline'] else None,
                                    key=f'todo_{tid}_deadline')
        states = list(agent.STATES)
        progress = st.selectbox('진행 상태', states, key=f'todo_{tid}_progress', disabled=bool(items),
                                index=states.index(snapshot['progress']) if snapshot['progress'] in states else 0,
                                help='세부 할 일이 있으면 세부 할 일 상태로 계산돼.')
        edited = None
        if items is not None:
            edited = st.data_editor(
                # Explicit columns: an empty list would give an editor without columns, so no row could be added.
                pd.DataFrame([(item['title'], item['progress']) for item in items],
                             columns=['세부 할 일', '상태'], dtype='object'),
                key=f'todo_{tid}_items', num_rows='dynamic', hide_index=True, use_container_width=True,
                column_config={'세부 할 일': st.column_config.TextColumn(required=True),
                               '상태': st.column_config.SelectboxColumn(options=states, required=True,
                                                                       default='미진행')})
            added = st.text_input('세부 할 일 추가 (쉼표로 여러 개)', key=f'todo_{tid}_add',
                                  placeholder='예: 기획, 개발, 테스트')
        notes = st.text_area('노트', snapshot['notes'] or '', key=f'todo_{tid}_notes')
        saved = st.form_submit_button('저장', type='primary')
    if saved:
        fields = {'title': title, 'domain': domain, 'progress': progress,
                  'deadline': deadline.isoformat() if deadline else ''}
        new_items = None if edited is None else [
            {'title': row.get('세부 할 일'), 'progress': row.get('상태')} for row in _records(edited)]
        if new_items is not None:
            new_items += [{'title': part, 'progress': '미진행'} for part in added.split(',') if part.strip()]
        try:
            result = todo_editor.edit_todo(snapshot, fields, items=new_items, notes=notes)
            st.session_state['_todo_flash'] = ('success', result['message'])
            _reset_todo_form(tid)
            st.rerun()
        except agent.AgentError as exc:
            if '바뀌었어' in str(exc):
                _reset_todo_form(tid)
                st.session_state['_todo_flash'] = ('error', str(exc))
                st.rerun()
            st.error(str(exc))
    if st.button('이 TODO 삭제', key=f'todo_{tid}_delete_ask'):
        try:
            st.session_state[f'todo_{tid}_delete'] = todo_editor.propose_delete(snapshot)
        except agent.AgentError as exc:
            _reset_todo_form(tid)
            st.session_state['_todo_flash'] = ('error', str(exc))
        st.rerun()


def _records(edited):
    rows = edited.to_dict('records') if hasattr(edited, 'to_dict') else list(edited)
    return [{key: None if pd.isna(value) else value for key, value in row.items()} for row in rows]


if page == '💬 AI 채팅':
    page_header('AI Agent', '개인 일정 관리 비서')
    if not st.session_state.chat_log:
        st.caption('기존 TODO에 세부 할 일이나 노트를 추가할 수 있어. '
                   '예: 프로젝트 제출에 기획, 개발, 테스트, 보고서 작성 추가해줘')
    for role, message in st.session_state.chat_log:
        with st.chat_message(role):
            st.markdown(message)
    user_text = st.chat_input('예: 내일 오후 6시에 운동할 거야')
    decision = st.session_state.pop('_button_decision', None)
    if decision and decision[0] is st.session_state.agent_ctx.pending:
        user_text = decision[1]
    if user_text:
        st.session_state.chat_log.append(('user', user_text))
        with st.chat_message('user'):
            st.markdown(user_text)
        with st.chat_message('assistant'):
            try:
                # SQLite 단일 연결을 보호하고, 기존 CLI 출력은 UI 메시지로만 캡처한다.
                import io
                from contextlib import redirect_stdout
                output = io.StringIO()
                with agent.DB_LOCK, redirect_stdout(output):
                    result = agent.agent_turn_v26(user_text, st.session_state.agent_ctx)
                # 도구 실행의 stdout이나 Ollama의 추론 텍스트를 채팅으로 출력하지 않는다.
                if result is None:
                    response = '입력 내용을 다시 확인해 줘.'
                elif result.get('status') == 'awaiting_user_approval':
                    response = ('**변경 제안 (아직 저장되지 않음)**\n\n'
                                + (result.get('summary') or result.get('pending') or '')
                                + '\n\n아래 버튼을 누르거나 **응** 또는 **취소**라고 말해줘.')
                else:
                    response = result.get('question') or result.get('message') or '요청을 처리하지 못했어. 다시 알려줘.'
                st.markdown(response)
                st.session_state.chat_log.append(('assistant', response))
                if result and result.get('status') == 'calendar_ready':
                    st.session_state['_requested_page'] = '🗓️ 캘린더'
                    st.rerun()
            except Exception as exc:
                st.error(f'처리 중 오류: {exc}')
                st.session_state.chat_log.append(('assistant', f'처리 중 오류: {exc}'))
    pending = st.session_state.agent_ctx.pending
    widget = st.session_state.get('_proposal_widget')
    if pending:
        if not widget or widget[0] is not pending:
            widget = (pending, uuid4().hex)
            st.session_state['_proposal_widget'] = widget
        approve, cancel = st.columns(2)
        for column, label, answer, style in ((approve, '승인', '응', 'primary'),
                                              (cancel, '취소', '취소', 'secondary')):
            column.button(label, key=f'{widget[1]}_{answer}', type=style, use_container_width=True,
                          on_click=choose_proposal, args=(pending, answer))
    else:
        st.session_state.pop('_proposal_widget', None)

elif page == '🗓️ 캘린더':
    page_header('Calendar', '날짜별 일정 확인')
    focus = st.date_input('표시할 달', agent.korea_now().date(), key='calendar_month')
    year, month = focus.year, focus.month
    with agent.DB_LOCK:
        rows = agent._session_query(f'{year:04d}-{month:02d}-01', f'{year:04d}-{month:02d}-{calendar.monthrange(year,month)[1]:02d}')
    by_day = {}
    for r in rows:
        label = f"{format_session_interval(r)} {r['title']} ({r['minutes']}분)"
        by_day.setdefault(int(r['work_date'][-2:]), []).append((label, domain_class(r['domain'])))
    today = agent.korea_now().date()
    cells = ['<div class="todo-cal-wrap"><table class="todo-cal"><thead><tr>']
    for w in ['월','화','수','목','금','토','일']:
        cells.append(f'<th>{w}</th>')
    cells.append('</tr></thead><tbody>')
    weeks=calendar.Calendar(firstweekday=0).monthdayscalendar(year,month)
    for week in weeks:
        cells.append('<tr>')
        for col, day in enumerate(week):
            if not day:
                cells.append('<td class="out"></td>')
                continue
            classes = ['sat' if col == 5 else 'sun' if col == 6 else '']
            if date(year, month, day) == today:
                classes.append('today')
            items = by_day.get(day, [])
            events = ''.join(f'<small class="{cls}">{html.escape(label)}</small>' for label, cls in items[:4])
            if len(items) > 4:
                events += f'<small class="more">+{len(items) - 4}개 더보기</small>'
            cells.append(f'<td class="{" ".join(c for c in classes if c)}"><span class="cal-day">{day}</span>{events}</td>')
        cells.append('</tr>')
    cells.append('</tbody></table></div>')
    st.markdown(''.join(cells),unsafe_allow_html=True)
    st.caption('읽기 전용 달력. 수정은 AI 채팅에서 진행해.')

elif page == '🎯 Quest Log':
    page_header('Quest Log', '할 일과 수행 회차 관리')
    day=st.date_input('날짜',agent.korea_now().date(),key='quest_date')
    with agent.DB_LOCK:
        # Page navigation must not replace the chat's latest query targets.
        result=agent._read_quest_log({'date':day.isoformat()},agent.AgentContextV26())
        todos = {row['id']: dict(row) for row in agent.active_todos()}
    if not result['sessions']:
        st.info('이 날짜에 등록된 수행 일정이 없어.')
        if not todos:
            st.caption('AI 채팅에서 첫 TODO를 등록하면 여기에 세부 할 일과 노트를 표시해.')
    sessions_by_todo = {}
    for session in result['sessions']:
        sessions_by_todo.setdefault(session['todo_id'], []).append(session)
    for todo_id, sessions in sessions_by_todo.items():
        quest_card(todos[todo_id], sessions)
    other_ids = [tid for tid in todos if tid not in sessions_by_todo]
    if other_ids:
        selected = st.selectbox('다른 TODO 확인', other_ids, index=None, placeholder='TODO 선택',
                                format_func=lambda tid: f"{todos[tid]['title']} · TODO ID:{tid}")
        if selected is not None:
            quest_card(todos[selected], [])

else:
    page_header('TODO 목록', '할 일 세부사항 확인과 수정')
    flash = st.session_state.pop('_todo_flash', None)
    if flash:
        getattr(st, flash[0])(flash[1])
    with agent.DB_LOCK:
        rows=agent.active_todos()
    if not rows:
        st.info('등록된 TODO가 없어.')
    else:
        st.dataframe([{'ID':r['id'],'제목':r['title'],'분야':r['domain'],
                       '마감':r['deadline'],'진행 상태':r['progress'],
                       '세부 할 일':detail_summary(r)} for r in rows],
                     hide_index=True,use_container_width=True)
        st.markdown('##### 세부사항')
        for r in rows:
            with st.expander(f"{r['title']} · TODO ID:{r['id']} · {detail_summary(r)}"):
                st.markdown(f'<div class="quest-card">{todo_details_html(r)}</div>',
                            unsafe_allow_html=True)
                todo_edit_panel(r)
    st.caption('TODO 등록은 AI 채팅에서 해. 수정·삭제는 각 TODO의 세부사항을 펼쳐서 할 수 있어.')
