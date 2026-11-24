"""AI Personal Schedule Agent v27 - modular Streamlit application.
Run: streamlit run app.py
"""
"""python -m streamlit run app.py"""
import calendar
import html

import streamlit as st
from agent import api as agent
from services.calendar import format_session_interval

st.set_page_config(page_title='AI Personal Schedule Agent', page_icon='📅', layout='wide')
st.title('📅 AI Personal Schedule Agent')
st.caption('로컬 Ollama · SQLite · 대화형 일정 관리 v27 (모듈화 1단계)')

if 'agent_ctx' not in st.session_state:
    st.session_state.agent_ctx = agent.AgentContextV26(ui_mode='streamlit')
if 'chat_log' not in st.session_state:
    st.session_state.chat_log = []


def reset_chat():
    st.session_state.agent_ctx = agent.AgentContextV26(ui_mode='streamlit')
    st.session_state.chat_log = []
    st.session_state.pop('_requested_page', None)
    st.session_state.active_page = '💬 AI 채팅'


# Streamlit widget state must be changed BEFORE the radio widget is instantiated.
# The chat handler requests navigation via a separate key for the next rerun.
requested_page = st.session_state.pop('_requested_page', None)
if requested_page is not None:
    st.session_state['active_page'] = requested_page
page = st.sidebar.radio('화면', ['💬 AI 채팅', '🗓️ 캘린더', '🎯 Quest Log', '📋 TODO 목록'], key='active_page')
st.sidebar.button('새 채팅', on_click=reset_chat, help='현재 대화의 초안과 승인 대기 제안을 비웁니다.')
st.sidebar.caption('실제 일정 변경은 채팅에서 승인 후 반영됩니다.')

if page == '💬 AI 채팅':
    st.info('일정을 자연어로 요청해 봐. AI가 필요한 정보만 질문하고, 변경 전에 승인을 요청해.')
    for role, message in st.session_state.chat_log:
        with st.chat_message(role):
            st.markdown(message)
    user_text = st.chat_input('예: 내일 오후 6시에 운동할 거야')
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
                                + '\n\n승인하려면 **응**, 취소하려면 **취소**라고 말해줘.')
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
    day=st.date_input('날짜',agent.korea_now().date(),key='quest_date')
    with agent.DB_LOCK:
        # Page navigation must not replace the chat's latest query targets.
        result=agent._read_quest_log({'date':day.isoformat()},agent.AgentContextV26())
    if not result['sessions']:
        st.info('이 날짜에 등록된 수행 일정이 없어.')
    for s in result['sessions']:
        marker='🔴 CORE' if s['quest_type']=='CORE' else '🔵 SUB'
        st.write(f"**{format_session_interval(s)} · {marker} · {s['title']}** | {s['minutes']}분 | 📍 {s['location'] or '장소 미정'}")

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
