"""12-18 4단계: with no to-do at all, each tab shows one clear way to start instead of empty boxes.

A short line and one big button that opens the AI chat (whose example buttons then show first sentences).
It disappears as soon as there is one to-do.
"""
import streamlit as st

from database.connection import DB_LOCK, db

FIRST_EXAMPLES = ('내일 오후 3시에 교수님 면담 1시간 추가해줘', '매일 아침 7시에 운동 30분', '금요일까지 보고서 제출 추가해줘')


def has_todos():
    with DB_LOCK:
        return db.execute('SELECT 1 FROM todo WHERE canceled=0 LIMIT 1').fetchone() is not None


def _open_chat():
    st.session_state['chat_open'] = True


def start_block(key, line):
    """'아직 일정이 없어요.' + the line + [AI에게 첫 일정 말하기]. Not while the chat is already under way."""
    ctx = st.session_state.get('agent_ctx')
    if st.session_state.get('chat_log') or (ctx is not None and ctx.pending):
        return
    with st.container(border=True, key=f'start_{key}'):
        st.markdown('**아직 일정이 없어요**')
        st.caption(line)
        st.button('AI에게 첫 일정 말하기', key=f'start_chat_{key}', icon=':material/chat:', type='primary',
                  use_container_width=True, on_click=_open_chat)
