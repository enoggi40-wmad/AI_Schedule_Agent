"""AI Personal Schedule Agent v27 - modular Streamlit application.
Run: streamlit run app.py
"""
import calendar
import html
from uuid import uuid4

import streamlit as st
from agent import api as agent
from services.calendar import format_session_interval
from services.todo_details import checklist, progress_label

st.set_page_config(page_title='AI Personal Schedule Agent', page_icon='📅', layout='wide')
st.markdown("""<style>
.quest-card {margin:.7rem 0 1rem;padding:1rem 1.15rem;border:1px solid #8993a65c;
 border-radius:1rem;overflow-wrap:anywhere;font-family:inherit;}
.quest-card h3 {font-size:1.1rem;margin:0 0 .45rem;padding:0}
.quest-card ul {padding-left:1.25rem;margin:.45rem 0}
.quest-card .quest-note {white-space:pre-wrap;margin:.5rem 0 0}
.quest-card progress {display:block;width:100%;height:.55rem;accent-color:#526ada}
@media(max-width:450px){
 [data-testid="stMainBlockContainer"] {padding-inline:1rem}
 [data-testid="stChatMessage"] {min-width:0;overflow-wrap:anywhere}
 .quest-card {padding:.9rem}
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
st.sidebar.button('새 채팅', on_click=reset_chat, help='현재 대화의 초안과 승인 대기 제안을 비웁니다.')
st.sidebar.caption('실제 일정 변경은 채팅에서 승인 후 반영됩니다.')


def choose_proposal(pending, answer):
    if st.session_state.agent_ctx.pending is pending:
        st.session_state['_button_decision'] = (pending, answer)


def quest_card(todo, sessions):
    parts = [f'<article class="quest-card"><h3>{html.escape(todo["title"] or "")}</h3>']
    for session in sessions:
        line = (f"{session['quest_type']} · {format_session_interval(session)} · "
                f"{session['minutes']}분 · {session['location'] or '장소 미정'}")
        parts.append(f'<div>{html.escape(line)}</div>')
    try:
        items = checklist(todo)
        parts.append(f'<p>{progress_label(items)}</p>')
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
    parts.append(f'<div class="quest-note"><strong>노트</strong><br>{note}</div></article>')
    st.markdown(''.join(parts), unsafe_allow_html=True)


if page == '💬 AI 채팅':
    st.title('AI Agent')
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
    st.subheader('월간 일정')
    focus = st.date_input('표시할 달', agent.korea_now().date(), key='calendar_month')
    year, month = focus.year, focus.month
    with agent.DB_LOCK:
        rows = agent._session_query(f'{year:04d}-{month:02d}-01', f'{year:04d}-{month:02d}-{calendar.monthrange(year,month)[1]:02d}')
    by_day = {}
    for r in rows:
        label = f"{format_session_interval(r)} {r['title']} ({r['minutes']}분)"
        by_day.setdefault(int(r['work_date'][-2:]), []).append(label)
    cells = ['<style>.todo-cal{width:100%;border-collapse:collapse;table-layout:fixed}.todo-cal th,.todo-cal td{border:1px solid #aaa4;padding:8px;vertical-align:top;height:80px}.todo-cal td{font-size:13px}.todo-cal small{display:block;overflow-wrap:anywhere;margin:3px 0}</style>', '<table class="todo-cal"><thead><tr>']
    for w in ['일','월','화','수','목','금','토']:
        cells.append(f'<th>{w}</th>')
    cells.append('</tr></thead><tbody>')
    weeks=calendar.Calendar(firstweekday=6).monthdayscalendar(year,month)
    for week in weeks:
        cells.append('<tr>')
        for day in week:
            events=''.join(f'<small>• {html.escape(item)}</small>' for item in by_day.get(day,[])[:4])
            cells.append(f'<td>{day if day else ""}{events}</td>')
        cells.append('</tr>')
    cells.append('</tbody></table>')
    st.markdown(''.join(cells),unsafe_allow_html=True)
    st.caption('읽기 전용 달력. 수정은 AI 채팅에서 진행해.')

elif page == '🎯 Quest Log':
    st.title('Quest Log')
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
    st.subheader('TODO 목록')
    with agent.DB_LOCK:
        rows=agent.active_todos()
    if not rows:
        st.info('등록된 TODO가 없어.')
    else:
        st.dataframe([{'ID':r['id'],'제목':r['title'],'분야':r['domain'],
                       '마감':r['deadline'],'진행 상태':r['progress']} for r in rows],
                     hide_index=True,use_container_width=True)
    st.caption('TODO 등록·수정·삭제는 AI 채팅에서 승인받아 진행해.')
