"""AI Personal Schedule Agent v27 - modular Streamlit application.
Run: streamlit run app.py
"""
from datetime import date, time, timedelta
import html
import os
import re
from uuid import uuid4

import pandas as pd
import streamlit as st
from auth import require_login
import card_menu
from agent import api as agent
from agent import todo_editor
from agent.controller import agent_turn_v26, detail_form_turn
from agent.field_edit import FIELDS, SUPPORTED
from agent.registration_edit import CREATE_FIELDS, LABELS
from agent.creation_conflict import KEEP_BOTH, KEEP_GAP, MOVE_EXISTING, NEW_TIME, SPLIT
from services.calendar import format_session_interval, quest_date_label, quest_todos_with_dates
from services.todo_details import checklist, display_titles, progress_label
from services.plain_text import domain_label, plain
from agent.navigation import read_day, screen_title, with_ro
from services.priorities import empty_message, top_three
from services.overlaps import _span as overlap_span, overlap_pairs, overlap_text, travel_gaps, travel_note
from services import priority_reasons
from first_screen import FIRST_EXAMPLES, has_todos, start_block
from agent.readers import YES_WORDS
from calendar_ui import open_calendar_day, render_calendar
from todo_list_schedule_ui import basic_fields, iso_value
from services import speech

st.set_page_config(page_title='AI Personal Schedule Agent', page_icon='📅', layout='wide')
require_login()
# Visual tokens follow the Figma "AI Agent - Mobile UI" draft; .streamlit/config.toml sets the dark base theme.
st.markdown("""<style>
:root {--ui-card:#1e222b;--ui-card-2:#262b36;--ui-line:#2e3442;--ui-text:#e6e9f0;--ui-muted:#8b93a3;
 --ui-accent:#8aa8ff;--ui-accent-strong:#6f8fe8;--dom-class:#8aa8ff;--dom-careers:#5fd39a;
 --dom-life:#f0a560;--dom-rel:#c39bff}
/* UI 1단계: hide Streamlit's own developer controls (Deploy, ⋮ menu, Running…) */
[data-testid="stAppDeployButton"], [data-testid="stMainMenu"], [data-testid="stStatusWidget"],
[data-testid="stToolbarActions"] {display:none !important}
/* UI 2단계: the screens are switched by the tab bar fixed at the bottom; the sidebar and its >> button are gone. */
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapseButton"] {display:none !important}
[data-testid="stMainBlockContainer"] {padding-bottom:6.5rem !important}
/* UI 3단계: no empty band above the content, tighter gaps. */
header[data-testid="stHeader"] {display:none !important}
[data-testid="stMainBlockContainer"] {padding-top:1rem !important}
/* 12-16: one 720px column on every tab (PC), the calendar's width; a phone is narrower anyway. */
[data-testid="stMainBlockContainer"] {max-width:calc(720px + 3rem) !important;padding-left:1.5rem;padding-right:1.5rem;
 margin-left:auto;margin-right:auto}
[data-testid="stMain"] [data-testid="stVerticalBlock"] {gap:.65rem}
h1 {margin:0 !important;padding:.2rem 0 !important}
.st-key-day_head [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;align-items:center;gap:.35rem}
.st-key-day_head [data-testid="stColumn"] {min-width:0!important;width:auto!important;flex:0 0 auto!important}
.st-key-day_head [data-testid="stColumn"]:nth-child(2) {flex:1 1 0!important}
.st-key-day_head h1 {font-size:clamp(16px,4.3vw,28px) !important;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
 text-align:center}
.st-key-day_head button {min-height:44px;min-width:40px;padding:0 .5rem}
.st-key-day_head [data-testid="stPopoverButton"] [data-testid="stIconMaterial"]:last-child:not(:first-child) {display:none}
.st-key-bottom_tabs {position:fixed;left:0;right:0;bottom:0;z-index:999;background:var(--ui-card);
 border-top:1px solid var(--ui-line);padding:.4rem .75rem calc(.4rem + env(safe-area-inset-bottom))}
.st-key-bottom_tabs [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.5rem;max-width:720px;margin:0 auto}
.st-key-bottom_tabs [data-testid="stColumn"] {min-width:0!important;flex:1 1 0!important}
.st-key-bottom_tabs button {min-height:48px;border:0;background:transparent}
.st-key-bottom_tabs [data-testid^="stBaseButton-primary"] {background:var(--ui-card-2)!important}
.st-key-bottom_tabs [data-testid^="stBaseButton-primary"], .st-key-bottom_tabs [data-testid^="stBaseButton-primary"] p,
.st-key-bottom_tabs [data-testid^="stBaseButton-primary"] span {color:var(--ui-accent)!important;font-weight:700}
h1 {letter-spacing:-.02em;font-size:clamp(1.7rem,6vw,2.3rem) !important}
[data-testid="stCaptionContainer"] {color:var(--ui-muted)}
.quest-card {margin:.35rem 0 .5rem;padding:1rem 1.15rem;background:var(--ui-card);border:1px solid var(--ui-line);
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
/* UI 6단계: a 오늘 card is one line (time · title) with the category colour; it opens to details and edit. */
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) [data-testid="stExpander"] details {border-left:4px solid var(--dom-class);border-radius:.75rem}
:is([class*="st-key-day_card_dom-careers"],[class*="st-key-cal_card_dom-careers"]) [data-testid="stExpander"] details {border-left-color:var(--dom-careers)}
:is([class*="st-key-day_card_dom-lifestyle"],[class*="st-key-cal_card_dom-lifestyle"]) [data-testid="stExpander"] details {border-left-color:var(--dom-life)}
:is([class*="st-key-day_card_dom-relationship"],[class*="st-key-cal_card_dom-relationship"]) [data-testid="stExpander"] details {border-left-color:var(--dom-rel)}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) summary {padding-top:.7rem;padding-bottom:.7rem;font-variant-numeric:tabular-nums}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) .quest-card {border:0;padding:0;margin:0;background:transparent}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) .quest-card h3 {display:none}
.st-key-first_three [data-testid="stVerticalBlock"] {gap:.2rem}
/* 12-20: 세부 할 일 checkboxes and their edit form on a 일정 card. */
[class*="st-key-card_items_"] {gap:.1rem!important}
[class*="st-key-card_edit_"] {margin-top:.9rem}
[class*="st-key-card_items_"] label {min-height:40px;align-items:center}
[data-testid="stExpander"] [class*="st-key-card_form_"] [data-testid="stForm"] [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.4rem}
[data-testid="stExpander"] [class*="st-key-card_form_"] [data-testid="stForm"] [data-testid="stColumn"]:first-child {min-width:0!important;flex:1 1 0!important}
[data-testid="stExpander"] [class*="st-key-card_form_"] [data-testid="stForm"] [data-testid="stColumn"]:last-child {min-width:0!important;flex:0 0 64px!important}
[class*="st-key-card_form_"] [data-testid="stColumn"]:last-child button {width:100%;min-height:40px;padding:0}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) [data-testid="stForm"] [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.4rem}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) [data-testid="stForm"] [data-testid="stColumn"] {min-width:0!important;flex:1 1 0!important}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) [data-testid="stForm"] [data-testid="stColumn"]:first-child {flex:1.7 1 0!important}
.dom-careers {--dom:var(--dom-careers)}
.dom-lifestyle {--dom:var(--dom-life)}
.dom-relationship {--dom:var(--dom-rel)}
body:has(.cal-month) [data-testid="stHorizontalBlock"]:has(> :nth-child(7)), .st-key-cal_head [data-testid="stHorizontalBlock"] {
 flex-wrap:nowrap!important; gap:4px!important}
body:has(.cal-month) [data-testid="stHorizontalBlock"]:has(> :nth-child(7)) > *, .st-key-cal_head [data-testid="stHorizontalBlock"] > * {
 min-width:0!important; width:0!important; flex:1 1 0!important}
.st-key-cal_head [data-testid="stHorizontalBlock"] > :nth-child(2) {flex:4 1 0!important}
.st-key-cal_head {margin-top:.25rem}
.st-key-cal_head [data-testid="stPopoverButton"] [data-testid="stIconMaterial"]:last-child:not(:first-child) {display:none}
.st-key-cal_head button {min-height:44px}
/* UI 9단계: the tapped day slides in from the right over the month (phone and PC alike). */
.st-key-cal_panel_head [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;align-items:center}
.st-key-cal_panel_head [data-testid="stColumn"] {flex:1 1 0!important;min-width:0!important;width:auto!important}
.st-key-cal_panel_head [data-testid="stColumn"]:last-child {flex:0 0 44px!important}
.st-key-cal_panel_head button {min-height:44px;width:44px;padding:0}
.st-key-cal_panel_head h3 {padding:.25rem 0}
.st-key-cal_panel {position:fixed;top:0;right:0;bottom:calc(4.4rem + env(safe-area-inset-bottom));z-index:998;
 width:min(92vw,440px);background:#14161c;border-left:1px solid var(--ui-line);box-shadow:-8px 0 24px rgba(0,0,0,.5);
 overflow-y:auto;padding:1rem .9rem 1.5rem;animation:cal-slide .22s ease-out}
@keyframes cal-slide {from {transform:translateX(100%)} to {transform:none}}
.st-key-cal_month {max-width:720px;margin:0 auto;width:100%}
[class*="st-key-start_"]:not([class*="st-key-start_chat"]) {border-color:var(--ui-accent)!important}
[class*="st-key-start_chat_"] button {min-height:48px;font-size:1rem}
/* 12-18: 지금 할 일 card, 먼저 할 일 with one reason each, and the '지금' line in the day's cards. */
.st-key-now_card {border-color:var(--ui-accent)!important}
.now-head {display:flex;justify-content:space-between;align-items:baseline;font-size:.85rem;color:var(--ui-muted)}
.now-head b {color:var(--ui-accent);font-size:.95rem}
.now-title {font-size:1.35rem;font-weight:700;line-height:1.3;margin:.15rem 0;overflow-wrap:anywhere}
.now-meta {margin-bottom:1rem;font-size:.85rem;color:var(--ui-muted);font-variant-numeric:tabular-nums}
.st-key-now_buttons [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.5rem}
.st-key-now_buttons [data-testid="stColumn"] {min-width:0!important;flex:1 1 0!important}
.first-why {margin:.35rem 0 0;padding-left:1.2rem}
.first-why li {margin:.15rem 0;line-height:1.35}
.first-why li span {display:block;font-size:.82rem;color:var(--ui-muted)}
.now-line {display:flex;align-items:center;gap:.5rem;color:var(--ui-accent);font-size:.75rem;line-height:1.4;margin:0 0 1rem}
.now-line::before, .now-line::after {content:'';flex:1;border-top:1px solid var(--ui-accent);opacity:.6}
/* A travel-time warning sits between the two cards it is about, like a link between them. */
/* Streamlit pulls what follows a text block up by 1rem; the bottom margin gives that back, or the next card covers it. */
.travel-gap {margin:0 0 1rem 1.1rem;padding:.15rem 0 .15rem .8rem;border-left:2px dashed #9a5a00;
 color:#e0a64a;font-size:.82rem;line-height:1.35}
.cal-month {display:block;text-align:center;white-space:nowrap;padding:.45rem 0}
.weekday {text-align:center;color:var(--ui-muted);font-size:.8rem}
body:has(.cal-month) [data-testid="stHorizontalBlock"]:has(> :nth-child(7)) button {min-height:44px;padding:0;width:100%}
/* Calendar: an empty circle per session in its category colour, a filled one for a deadline. */
.cal-events {display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:4px;min-height:12px;padding-bottom:12px}
.cal-events b {font-size:.7rem;font-weight:500;color:var(--ui-muted);line-height:1}
.cal-legend {display:flex;flex-wrap:wrap;gap:.35rem 1rem;font-size:.8rem;color:var(--ui-muted);margin:.25rem 0 .5rem}
.cal-legend span {display:inline-flex;align-items:center;gap:.35rem}
.dot {display:inline-block;width:8px;height:8px;border-radius:50%;background:transparent;border:2px solid var(--dot);
 box-sizing:border-box}
.dot.due {background:var(--dot)}
.cal-legend .dot.due {--dot:var(--ui-muted)}
.dot.study {--dot:#6ea8fe} .dot.career {--dot:#f4a259} .dot.people {--dot:#e58fb8} .dot.life {--dot:#6cc28a}
.dot.etc {--dot:#9aa0aa}
/* One box per day: the date and its sessions sit together, so a label never reads as the next week's. */
body:has(.cal-month) [data-testid="stHorizontalBlock"]:has(> :nth-child(7)) {align-items:stretch!important;margin-bottom:4px}
body:has(.cal-month) [data-testid="stHorizontalBlock"]:has(> :nth-child(7)) > [data-testid="stColumn"]:has(button) {
 background:var(--ui-card);border:1px solid var(--ui-line);border-radius:.6rem;padding:3px 3px 7px}
[data-testid^="stBaseButton-primary"] {color:#14161c;font-weight:600}
[data-testid^="stBaseButton-primary"] p {color:#14161c}
[data-testid="stChatMessage"] {background:var(--ui-card);border-radius:1rem}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {background:#2a3550}
[data-testid="stExpander"] details {background:var(--ui-card);border-color:var(--ui-line);border-radius:1rem}
/* UI 4단계: round [AI] button above the tab bar, chat as a bottom sheet (fixed; only the conversation scrolls). */
.st-key-ai_fab {position:fixed;right:max(1.25rem, calc(50vw - 360px));bottom:calc(5rem + env(safe-area-inset-bottom));z-index:1000;
 width:auto!important}
.st-key-ai_fab button {width:58px;height:58px;min-height:58px;border-radius:50%;padding:0;background:var(--ui-accent);
 border:0;box-shadow:0 6px 18px rgba(0,0,0,.45)}
.st-key-ai_fab button p {color:#14161c;font-weight:800;font-size:1.1rem}
.st-key-chat_sheet {position:fixed;bottom:0;left:50%;transform:translateX(-50%);width:min(100%,720px);z-index:1001;
 max-height:82vh;max-height:82dvh;background:var(--ui-card);border:1px solid var(--ui-line);border-bottom:0;
 border-radius:18px 18px 0 0;box-shadow:0 -10px 32px rgba(0,0,0,.5);padding:.6rem .9rem calc(.6rem + env(safe-area-inset-bottom));
 gap:.45rem;flex-wrap:nowrap}
.st-key-chat_sheet > div {flex-shrink:0}
.st-key-chat_sheet [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.4rem}
.st-key-chat_sheet [data-testid="stColumn"] {min-width:0!important}
.st-key-chat_sheet [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:first-child {flex:1 1 0!important}
.st-key-chat_sheet [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:not(:first-child) {flex:0 0 auto!important;width:auto!important}
.st-key-chat_scroll {overflow-y:auto;flex:1 1 auto!important;flex-shrink:1!important;min-height:0;max-height:52vh;max-height:52dvh;
 overscroll-behavior:contain;padding-right:.2rem}
.st-key-chat_autoscroll {display:none}
.st-key-chat_sheet textarea::placeholder {color:var(--ui-muted);opacity:.6}
[data-testid="stColumn"]:has(.st-key-voice_box) {flex:0 0 56px!important;width:56px!important;max-width:56px}
.st-key-voice_box iframe {width:56px!important}
@media(max-width:450px){
 .st-key-create_proposal_actions [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important; gap:.4rem}
 .st-key-create_proposal_actions [data-testid="stColumn"] {min-width:0!important; flex:1 1 0!important}
 [data-testid="stMainBlockContainer"] {padding-inline:1rem}
 [data-testid="stChatMessage"] {min-width:0;overflow-wrap:anywhere}
 .quest-card {padding:.9rem}
 .cal-events {gap:2px}
 .cal-events .dot {width:6px;height:6px;border-width:1.5px}
}
</style>""", unsafe_allow_html=True)

# 6단계: small changes save at once with [되돌리기]. Older screen tests set TODO_AGENT_UNDO=0 to check the 승인 path.
UNDO_MODE = os.environ.get('TODO_AGENT_UNDO', '1') != '0'
# 12-20 우진님: '다른 할 일 보기' under the day's cards is kept but not shown (1 shows it again).
SHOW_OTHER_TODOS = os.environ.get('TODO_AGENT_OTHER_TODOS', '0') == '1'
TODAY, CALENDAR, TODOS = '🎯 일정', '🗓️ 캘린더', '📋 할 일 목록'
CHAT_RECENT = 6  # messages shown under the day's cards; older ones fold into an expander
EXAMPLES = ('오늘 일정 보여줘', '내일 오후 7시에 친구랑 저녁 약속 2시간', '지금 뭐부터 하면 좋을까?')

if 'agent_ctx' not in st.session_state:
    st.session_state.agent_ctx = agent.AgentContextV26(ui_mode='streamlit', undo_mode=UNDO_MODE)
if 'chat_log' not in st.session_state:
    st.session_state.chat_log = []


def reset_chat():
    st.session_state.agent_ctx = agent.AgentContextV26(ui_mode='streamlit', undo_mode=UNDO_MODE)
    st.session_state.chat_log = []
    st.session_state.pop('_requested_page', None)
    st.session_state.pop('_button_decision', None)
    st.session_state.pop('_proposal_widget', None)
    st.session_state.pop('_chat_edit_widget', None)
    st.session_state.pop('_chat_edit_answer', None)
    st.session_state.pop('_undo_click', None)
    st.session_state.active_page = TODAY


# Streamlit widget state must be changed BEFORE the radio widget is instantiated.
# The chat handler requests navigation via a separate key for the next rerun.
requested_page = st.session_state.pop('_requested_page', None)
if requested_page is not None:
    st.session_state['active_page'] = requested_page
page = st.sidebar.radio('화면', [TODAY, CALENDAR, TODOS], key='active_page')
if st.session_state.get('_last_page') != page:
    if st.session_state.get('_last_page') == CALENDAR:
        for key in ('_cal_edit', '_cal_review', '_cal_todo', '_cal_notice', '_cal_from_chat'):
            st.session_state.pop(key, None)
    # Reopening the TODO list starts its forms from the current DB rows.
    for key in [k for k in st.session_state if k.startswith('todo_')]:
        del st.session_state[key]
st.session_state['_last_page'] = page
TABS = ((TODAY, '일정', ':material/today:'), (CALENDAR, '캘린더', ':material/calendar_month:'),
        (TODOS, '할 일', ':material/checklist:'))


def bottom_tabs(current):
    """UI 2단계: 일정 / 캘린더 / 할 일 fixed at the bottom, the current one highlighted (same on phone and PC)."""
    with st.container(key='bottom_tabs'):
        for column, (target, label, icon) in zip(st.columns(len(TABS)), TABS):
            column.button(label, key=f'tab_{label}', icon=icon, use_container_width=True,
                          type='primary' if target == current else 'tertiary',
                          on_click=st.session_state.__setitem__, args=('_requested_page', target))


bottom_tabs(page)


def choose_proposal(pending, question, answer, *, form_value=False):
    ctx = st.session_state.agent_ctx
    if ctx.pending is pending and ctx.registration_question is question:
        st.session_state['_button_decision'] = (pending, question, answer, form_value)


def registration_edit_controls(pending, question, token):
    field = question['field']
    if not field:
        labels = [LABELS[k] for k in CREATE_FIELDS[pending['action']]]
        key = 'create_field_' + token
        def pick_field():
            choose_proposal(pending, question, st.session_state[key])
        st.selectbox('정정할 항목', labels, index=None, placeholder='항목 선택', key=key, on_change=pick_field)
    else:
        current = (pending['args'] | question['changes'])[field]
        label = LABELS[field]
        with st.form('create_value_' + token):
            if field == 'domain':
                value = st.selectbox(label, agent.DOMAINS, index=agent.DOMAINS.index(current), format_func=domain_label)
            elif field == 'fixed':
                value = st.radio(label, ('유동', '고정'), index=int(current), horizontal=True)
            elif field in ('date', 'start_date', 'end_date', 'deadline'):
                value = st.date_input(label, date.fromisoformat(current) if current else None, format='YYYY-MM-DD')
            elif field in ('time', 'deadline_time'):
                value = st.time_input(label, time.fromisoformat(current) if current else None, step=60)
                value = value.strftime('%H:%M') if value else ''
            elif field == 'minutes':
                value = st.number_input('소요 시간(분)', min_value=1, max_value=1440, value=current or None)
            elif field == 'content':
                value = st.text_area(label, current)
            else:
                value = st.text_input(label, current)
            if st.form_submit_button('초안에 반영'):
                choose_proposal(pending, question, str(value) if value is not None else '', form_value=True)
                st.rerun()
    st.button('초안으로 돌아가기', key='create_back_' + token, on_click=choose_proposal,
              args=(pending, question, '초안으로 돌아가기'))
    st.button('취소', key='create_cancel_' + token, on_click=choose_proposal, args=(pending, question, '취소'))


def detail_offer_form(ctx):
    """Right after a registration: numbered sub-task rows and a note, staged for approval."""
    tid = ctx.detail_offer
    if not tid or ctx.pending:
        return
    key = f'offer_{tid}'
    with st.form(key + '_form'):
        st.markdown('**세부 할 일 · 노트 추가**')
        rows = numbered_rows(key)
        more = st.form_submit_button('추가', key=key + '_more')
        notes = st.text_area('노트', key=key + '_notes', placeholder='예: 교수님 피드백 반영')
        send = st.form_submit_button('변경 제안 만들기', type='primary', key=key + '_send')
        later = st.form_submit_button('나중에', key=key + '_later')
    if more and not send:
        add_numbered_row(key)
        st.rerun()
    if send or later:
        if send:
            st.session_state['_detail_form'] = (tid, rows, notes)
        else:
            ctx.detail_offer = None
        for name in [k for k in st.session_state if k.startswith(key + '_')]:
            del st.session_state[name]
        st.rerun()


def undo_button(ctx):
    """6단계: one press puts the last instantly saved change back."""
    rec = ctx.last_change
    if rec:
        st.button('되돌리기', key=f'undo_{id(rec)}', icon=':material/undo:',
                  on_click=st.session_state.__setitem__, args=('_undo_click', rec))


def queue_edit_answer(token, answer):
    widget = st.session_state.get('_chat_edit_widget')
    if widget and widget[2] == token:
        st.session_state['_chat_edit_answer'] = (token, answer)


def chat_edit_select(label, choices, token, *, placeholder):
    key = 'edit_select_' + token

    def select():
        value = st.session_state.get(key)
        if value in choices:
            queue_edit_answer(token, choices[value])

    st.selectbox(label, list(choices), index=None, placeholder=placeholder, key=key, on_change=select)


def slot_buttons(ctx):
    """A6: one button per suggested free time, plus '다른 날 보기' and '취소'. True when shown."""
    draft = ctx.draft or {}
    source = (draft.get('fields') or {}).get('suggest') if draft.get('intent') == 'create_todo' else None
    if draft.get('conflict'):
        source = None
    source = source or ctx.slot_draft
    if ctx.pending or not source or not source.get('slots'):
        return False
    view = ('slots', tuple(slot['label'] for slot in source['slots']))
    widget = st.session_state.get('_chat_edit_widget')
    if not widget or widget[0] is not source or widget[1] != view:
        widget = (source, view, uuid4().hex)
        st.session_state['_chat_edit_widget'] = widget
    token = widget[2]
    for number, slot in enumerate(source['slots']):
        st.button(slot['label'], key=f'slot_{token}_{number}', use_container_width=True, help=slot.get('reason'),
                  on_click=queue_edit_answer, args=(token, slot['label']))
    other, cancel = st.columns(2)
    other.button('다른 날 보기', key=f'slot_{token}_other', use_container_width=True,
                 on_click=queue_edit_answer, args=(token, '다른 날'))
    cancel.button('취소', key=f'slot_{token}_cancel', use_container_width=True,
                  on_click=queue_edit_answer, args=(token, '취소'))
    return True


def chat_edit_controls(ctx):
    if slot_buttons(ctx):
        return
    conflict = (ctx.draft or {}).get('conflict')
    repeat = (ctx.repeat_draft if (ctx.repeat_draft or {}).keys() & {'conflict_session_id', 'time_choices', 'end_choices'}
              else None)
    draft = conflict or repeat or ctx.field_edit_draft
    if not draft or ctx.pending:
        st.session_state.pop('_chat_edit_widget', None)
        return
    stage = draft.get('stage') or ('move' if draft.get('moving_conflict') else
                                   'choose' if draft.get('conflict_session_id') else
                                   'end' if draft.get('end_choices') else 'new')
    view = (stage, draft.get('field'))
    widget = st.session_state.get('_chat_edit_widget')
    if not widget or widget[0] is not draft or widget[1] != view:
        widget = (draft, view, uuid4().hex)
        st.session_state['_chat_edit_widget'] = widget
    token = widget[2]

    def button(label, answer):
        st.button(label, key=f'edit_{token}_{answer}', use_container_width=True,
                  on_click=queue_edit_answer, args=(token, answer))

    if repeat:
        # A schedule over several days: until when ('이번 달 말까지', '4주 동안'), free times, overlap choices.
        for choice in repeat.get('end_choices') or ():
            button(choice, choice)
        for clock in repeat.get('time_choices') or ():
            button(clock, clock)
        if stage == 'choose':
            keep = KEEP_GAP if repeat.get('conflict_travel') else KEEP_BOTH  # UI 8단계: only the travel gap is short
            button(keep, keep)
            button(NEW_TIME, NEW_TIME)
            button(MOVE_EXISTING, MOVE_EXISTING)
        button('취소', '취소')
        return
    if conflict:
        # The three choices for an overlap, in the same words the question uses.
        if stage != 'choose':
            for clock in conflict['choices']:
                button(clock, clock)
        if stage == 'choose' and conflict.get('split'):
            button(SPLIT, SPLIT)  # 12-18: cut the longer schedule in two around the new one
        keep = KEEP_GAP if conflict.get('travel') else KEEP_BOTH  # UI 8단계: only the travel gap is short
        button(keep, keep)
        if stage != 'new':
            button(NEW_TIME, NEW_TIME)
        if stage != 'move' and not conflict['blocked']:
            button(MOVE_EXISTING, MOVE_EXISTING)
        button('취소', '취소')
        return
    if draft['kind'] == 'session':
        if stage == 'target' and draft['candidates']:
            for number, label in enumerate(draft['target_labels'], 1):
                button(label, f'{number}번')
        elif stage == 'field':
            for field in SUPPORTED['session']:
                label = FIELDS[field][0]
                button(label, label)
        if stage != 'target' or draft['candidates']:
            return
    if stage == 'scope':
        button('날짜에서 선택', '날짜에서 선택')
        button('전체 할 일에서 선택', '전체 TODO에서 선택')
        return
    find_session = draft['kind'] == 'session' and stage == 'target'
    if (find_session or 'filter_day' in draft and stage in {'date', 'target'}
            or stage == 'value' and draft['field'] == 'deadline'):
        finding = stage != 'value'
        initial = (draft.get('session_day') or draft.get('filter_day')) if finding else draft['old_value']
        day_key = 'edit_day_' + token
        def submit_day():
            queue_edit_answer(token, st.session_state[day_key].isoformat())
        with st.form('edit_date_form_' + token):
            day_label = '일정을 찾을 날짜' if find_session else '할 일을 찾을 날짜'
            st.date_input(day_label if finding else '새 마감일',
                          date.fromisoformat(initial) if initial else agent.korea_now().date(), key=day_key)
            st.form_submit_button('이 날짜로 찾기' if finding else '확인', on_click=submit_day)
    if stage == 'target' and draft['candidates']:
        names = display_titles(draft['candidates'].values())
        choices = {f"{n}. {names[r['id']]}": f"TODO ID:{r['id']}"
                   for n, r in enumerate(draft['candidates'].values(), 1)}
        if len(choices) <= 5:
            for label, answer in choices.items():
                button(label, answer)
        else:
            chat_edit_select('수정할 할 일', choices, token, placeholder='제목을 검색하거나 선택')
    elif stage == 'field':
        labels = [FIELDS[key][0] for key in SUPPORTED['todo']]
        chat_edit_select('수정할 항목', {label: label for label in labels}, token, placeholder='항목 선택')


DOMAIN_CLASSES = {'Careers': 'dom-careers', 'Lifestyle': 'dom-lifestyle', 'Relationship': 'dom-relationship'}


def domain_class(domain):
    return DOMAIN_CLASSES.get(domain or '', '')


def page_header(title, subtitle):
    st.title(title)
    st.caption(subtitle)


def _shift_day(days):
    st.session_state['quest_date'] = st.session_state['quest_date'] + timedelta(days=days)


def _pick_day(key):
    picked = st.session_state.get(key)
    if picked:
        st.session_state['quest_date'] = picked


def day_header():
    """UI 3단계: one line '◀ 오늘 · 12월 16일(수) ▶ 📅' instead of title, subtitle and a date field."""
    current = st.session_state['quest_date']
    title = screen_title(current)
    if title == '오늘':
        title = f'오늘 · {current.month}월 {current.day}일({"월화수목금토일"[current.weekday()]})'
    with st.container(key='day_head'):
        back, name, ahead, pick = st.columns([1, 6, 1, 1])
        back.button('◀', key='day_prev', help='전날', on_click=_shift_day, args=(-1,))
        name.title(title)
        ahead.button('▶', key='day_next', help='다음 날', on_click=_shift_day, args=(1,))
        with pick.popover('', icon=':material/calendar_month:', help='날짜 고르기'):
            # 12-16 bug: a picker tied to 'quest_date' kept sending its old day back once the 📅 had been
            # opened, so ◀ ▶ stuck. The shown day is plain state; the picker is a new one for each day.
            key = f'quest_pick_{current.isoformat()}'
            st.date_input('날짜', value=current, key=key, on_change=_pick_day, args=(key,))
    return current


def note_html(todo):
    return f'<div class="quest-note"><strong>노트</strong><br>{html.escape(todo["notes"])}</div>' if todo['notes'] else ''


def todo_details_html(todo):
    """Checklist progress and notes shared by Quest Log cards and the TODO list."""
    parts = []
    try:
        items = checklist(todo)
        if items:  # UI 3단계: no '세부 할 일 없음' line on an empty checklist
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
    parts.append(note_html(todo))  # UI 3단계: no '작성된 노트 없음' block
    return ''.join(parts)


def quest_card(todo, sessions, *, date_label=None, details=True):
    domain = todo['domain'] or ''
    parts = [f'<article class="quest-card {domain_class(domain)}">']
    if domain:
        parts.append(f'<div class="quest-domain">{html.escape(domain_label(domain))}</div>')
    parts.append(f'<h3>{html.escape(todo["title"] or "")}</h3>')
    if date_label:
        parts.append(f'<p class="quest-dates">{html.escape(date_label)}</p>')
    for session in sessions:
        quest_type = session['quest_type'] if 'quest_type' in session.keys() else ''
        kind = {'CORE': '중요 · ', 'SUB': '보통 · ', '완료': '완료 · '}.get(quest_type, '')
        meta = f"{kind}{session['minutes']}분" + (f" · {session['location']}" if session['location'] else '')
        interval = html.escape(format_session_interval(session)).replace('(T)', '<abbr title="다음 날">(T)</abbr>')
        parts.append(f'<div class="sched-row"><span class="sched-time">{interval}</span>'
                     f'<span class="sched-meta">{html.escape(meta)}</span></div>')
    parts.append((todo_details_html(todo) if details else '') + '</article>')
    st.markdown(''.join(parts), unsafe_allow_html=True)


def numbered_rows(key, holder=None, label='세부 할 일'):
    """Option B: "세부 할 일 1번"; pressing 추가 after filling the last row opens the next one."""
    holder = holder or st
    count = st.session_state.get(key + '_count', 1)
    return [holder.text_input(f'{label} {i}번', key=f'{key}_item_{i}', placeholder='예: 기획' if i == 1 else '')
            for i in range(1, count + 1)]


def add_numbered_row(key):
    count = st.session_state.get(key + '_count', 1)
    if (st.session_state.get(f'{key}_item_{count}') or '').strip():
        st.session_state[key + '_count'] = count + 1


def todo_edit_fields(snapshot, submit_label='저장', *, list_fields=False):
    tid = snapshot['id']
    try:
        items = checklist(snapshot)
    except ValueError as exc:
        items = None
        st.warning(f'{exc} 세부 할 일은 여기서 수정할 수 없어.')
    with st.form(f'todo_{tid}_form'):
        if list_fields:
            info, details, extra = st.tabs(['기본 정보', '세부 할 일·노트', '추가 속성'])
        else:
            info = details = st.container()
        title = info.text_input('제목', snapshot['title'] or '', key=f'todo_{tid}_title')
        left, right = info.columns(2)
        domains = list(agent.DOMAINS)
        old_domain = snapshot['domain'] or ''
        if old_domain not in domains:
            domains.insert(0, old_domain)
        domain = left.selectbox('분류' if list_fields else '분야', domains, key=f'todo_{tid}_domain',
                                index=domains.index(old_domain), format_func=lambda value: domain_label(value) or '미지정')
        old_deadline = iso_value(snapshot['deadline'], date)
        deadline = right.date_input('마감일 변경', old_deadline,
                                    key=f'todo_{tid}_deadline', help='저장을 누르면 마감일과 함께 옮길 일정을 확인할 수 있어.')
        additional = basic_fields(snapshot, extra) if list_fields else {}
        states = list(agent.STATES)
        old_progress = snapshot['progress'] or ''
        if old_progress not in states:
            states.insert(0, old_progress)
        progress = info.selectbox('진행 상태', states, key=f'todo_{tid}_progress', disabled=bool(items),
                                index=states.index(old_progress), format_func=lambda value: value or '미지정',
                                help='세부 할 일이 있으면 세부 할 일 상태로 계산돼.')
        edited = None
        if items is not None:
            edited = details.data_editor(
                # Explicit columns: an empty list would give an editor without columns, so no row could be added.
                pd.DataFrame([(item['title'], item['progress']) for item in items],
                             columns=['세부 할 일', '상태'], dtype='object'),
                key=f'todo_{tid}_items', num_rows='dynamic', hide_index=True, use_container_width=True,
                column_config={'세부 할 일': st.column_config.TextColumn(required=True),
                               '상태': st.column_config.SelectboxColumn(options=list(agent.STATES), required=True,
                                                                       default='미진행')})
            details.caption('새 세부 할 일: 칸에 하나씩 적고 추가를 누르면 다음 칸이 생겨.')
            added = numbered_rows(f'todo_{tid}_new', details)
            more = details.form_submit_button('추가', key=f'todo_{tid}_more')
        notes = details.text_area('노트', snapshot['notes'] or '', key=f'todo_{tid}_notes')
        saved = st.form_submit_button(submit_label, type='primary')
    if items is not None and more and not saved:
        add_numbered_row(f'todo_{tid}_new')
        st.rerun()
    if saved:
        fields = {'title': title, 'domain': domain, 'progress': progress, **additional}
        if deadline or old_deadline or not snapshot['deadline']:
            fields['deadline'] = deadline.isoformat() if deadline else ''
        new_items = None if edited is None else [
            {'title': row.get('세부 할 일'), 'progress': row.get('상태')} for row in _records(edited)]
        if new_items is not None:
            new_items += [{'title': part.strip(), 'progress': '미진행'} for part in added if part.strip()]
        return todo_editor.prepare_edit(snapshot, fields, items=new_items, notes=notes)
    return None


def _records(edited):
    rows = edited.to_dict('records') if hasattr(edited, 'to_dict') else list(edited)
    return [{key: None if pd.isna(value) else value for key, value in row.items()} for row in rows]


def _home_propose(tid, build):
    """Build the same proposal the calendar and the to-do list build; small ones save at once, the rest wait for 승인."""
    try:
        proposal = build()
        if UNDO_MODE and todo_editor.is_small(proposal):
            # 6단계: a small change is saved at once; [되돌리기] sits under the chat.
            message, rec = todo_editor.save_now(proposal)
            st.session_state.agent_ctx.last_change = rec
            st.session_state['_home_notice'] = ('success', plain(message))  # no internal IDs on screen
            return
        st.session_state['_home_review'] = (uuid4().hex, tid, proposal)
    except (agent.AgentError, ValueError) as exc:
        st.session_state['_home_notice'] = ('error', plain(str(exc)))


def _home_decide(token, approve):
    review = st.session_state.get('_home_review')
    if not review or review[0] != token:
        return
    st.session_state.pop('_home_review')
    if not approve:
        st.session_state['_home_notice'] = ('info', '바꾸지 않았어요.')
        return
    try:
        todo_editor.confirm(review[2])
        st.session_state['_home_notice'] = ('success', '저장했어요.')
    except agent.AgentError as exc:
        st.session_state['_home_notice'] = ('error', plain(str(exc)))


def home_review(tid):
    """A change that waits for 승인 (a big one, or any with undo off), shown in place of the card's form."""
    review = st.session_state.get('_home_review')
    if not (review and review[1] == tid):
        return False
    token, _, proposal = review
    with st.container(border=True):
        st.markdown('**변경 제안 (아직 저장되지 않음)**\n\n' + plain(proposal.pending['summary']))
        yes, no = st.columns(2)
        yes.button('승인', key=f'home_yes_{token}', type='primary', use_container_width=True,
                   on_click=_home_decide, args=(token, True))
        no.button('취소', key=f'home_no_{token}', use_container_width=True, on_click=_home_decide, args=(token, False))
    return True


def day_card(todo, sessions):
    """UI 6단계: one line 'time · title' with the category colour; tapping it opens the details."""
    tid = todo['id']
    if home_review(tid):
        return
    colour = domain_class(todo['domain']) or 'dom-class'
    times = ', '.join(format_session_interval(s) for s in sessions)
    with st.container(key=f'day_card_{colour}_{tid}'):
        with st.expander(f"{times}\u2003**{todo['title'] or ''}**".replace('~', '\\~'),
                         expanded=st.session_state.get('_home_open') == tid,
                         key=f"card_fold_{tid}_{st.session_state.get('_card_n', 0)}"):
            quest_card(todo, sessions, details=False)  # 분류, 중요/보통 · 길이 · 장소
            card_details(todo)  # 세부 할 일, 노트
        rows = card_menu.open_sessions(tid, sessions)
        card_menu.hidden_menu(tid, rows, card_menu.session_deletes(tid, rows, _menu_drop), 'card',
                              on_details=_details_from_menu)


def _card_saved(tid, rec_before):
    """After a save from a card: the card stays open and [되돌리기] is offered for this change."""
    st.session_state['_home_open'] = tid
    rec = st.session_state.agent_ctx.last_change
    if rec is not rec_before:
        st.session_state['_home_undo'] = rec
        return True
    return False


def _tick(tid, index, title, key):
    before = st.session_state.agent_ctx.last_change
    _home_propose(tid, lambda: todo_editor.prepare_tick(tid, index, title, st.session_state[key]))
    if not _card_saved(tid, before):
        return
    snapshot = todo_editor.todo_snapshot(tid)
    if snapshot and snapshot['progress'] == '완료':
        st.session_state['_home_notice'] = ('success', '세부 할 일을 모두 끝내서 할 일도 완료로 바꿨어요. '
                                            '아래 ‘완료’에서 체크를 풀면 다시 돌아와요.')
    else:
        st.session_state.pop('_home_notice', None)  # the tick and the progress line already show it


def _open_details(tid):
    snapshot = todo_editor.todo_snapshot(tid)
    if snapshot is not None:
        st.session_state['_home_open'] = tid
        st.session_state['_card_edit'] = (uuid4().hex, tid, [item['title'] for item in checklist(snapshot)],
                                          snapshot['notes'] or '')


def _close_details():
    st.session_state.pop('_card_edit', None)


def _save_details(tid, drop=None, more=False):
    """[저장], [추가] and ✕ all save what is in the form; only [저장] closes it."""
    edit = st.session_state.get('_card_edit')
    if not edit or edit[1] != tid:
        return
    token, _, titles, notes = edit
    value = lambda name: st.session_state.get(f'card_{token}_{name}') or ''  # noqa: E731
    names = [(i, value(i).strip()) for i in range(len(titles)) if i != drop]
    if any(not name for _, name in names):
        st.session_state['_card_error'] = '이름이 빈 세부 할 일이 있어요. 지우려면 ✕를 눌러 주세요.'
        return
    if value('new').strip():
        names.append((None, value('new').strip()))
    elif more:
        st.session_state['_card_error'] = '새 세부 할 일을 적고 [추가]를 눌러 주세요.'
        return
    new_notes = value('notes')
    if [name for _, name in names] == titles and new_notes == notes:
        _close_details()
        return
    before = st.session_state.agent_ctx.last_change
    _home_propose(tid, lambda: todo_editor.prepare_details(tid, titles, notes, names, new_notes))
    saved = _card_saved(tid, before)
    notice = st.session_state.get('_home_notice')
    if not saved and notice and notice[0] == 'error':
        st.session_state['_card_error'] = st.session_state.pop('_home_notice')[1]
        return  # what was typed stays in the form
    if saved:
        st.session_state['_card_notice'] = (tid, '저장했어요.', st.session_state.agent_ctx.last_change)
        snapshot = todo_editor.todo_snapshot(tid)
        if snapshot['progress'] != '완료':
            st.session_state.pop('_home_notice', None)
    _close_details()
    if saved and (drop is not None or more):
        _open_details(tid)


def card_details(todo):
    """12-20: 세부 할 일 as checkboxes that save at once, and a form for their names and the 노트."""
    tid = todo['id']
    try:
        items = checklist(todo)
    except ValueError as exc:
        st.caption(str(exc))
        st.markdown(f'<div class="quest-card">{note_html(todo)}</div>', unsafe_allow_html=True)
        return
    saved = st.session_state.get('_card_notice')
    if saved and saved[0] == tid:
        st.session_state.pop('_card_notice')
        rec = saved[2]
        with st.container(key=f'card_saved_{tid}'):
            st.caption(saved[1])
            if rec is not None and rec is st.session_state.agent_ctx.last_change:
                st.button('되돌리기', key=f'card_undo_{id(rec)}', icon=':material/undo:', on_click=_home_undo, args=(rec,))
    edit = st.session_state.get('_card_edit')
    if edit and edit[1] == tid:
        _details_form(*edit)
        return
    if items:
        complete = sum(item['progress'] == '완료' for item in items)
        st.markdown(f'<div class="quest-card"><p class="quest-progress">{progress_label(items)}</p>'
                    f'<progress aria-label="세부 할 일 진행률" value="{complete}" max="{len(items)}"></progress></div>',
                    unsafe_allow_html=True)
        with st.container(key=f'card_items_{tid}'):
            for index, item in enumerate(items):
                key = f'card_item_{tid}_{index}'
                st.session_state[key] = item['progress'] == '완료'  # the box always shows what is saved
                label = re.sub(r'([\\`*_{}\[\]<>#~|$:+.-])', r'\\\1', item['title'])
                if item['progress'] not in ('완료', '미진행'):
                    label += f" · {item['progress']}"
                st.checkbox(label, key=key, on_change=_tick, args=(tid, index, item['title'], key))
    if todo['notes']:
        st.markdown(f'<div class="quest-card">{note_html(todo)}</div>', unsafe_allow_html=True)
    st.button('세부 할 일·노트 수정' if items or todo['notes'] else '세부 할 일·노트 추가',
              key=f'card_edit_{tid}', icon=':material/edit:', on_click=_open_details, args=(tid,))


def _details_form(token, tid, titles, notes):
    error = st.session_state.pop('_card_error', None)
    if error:
        st.error(error)
    with st.container(key=f'card_form_{tid}'):
        # Enter must not press the first button (a ✕).
        with st.form(f'card_{token}', enter_to_submit=False):
            st.markdown('**세부 할 일**')
            for index, title in enumerate(titles):
                name, drop = st.columns([6, 1])
                name.text_input(f'세부 할 일 {index + 1}번', title, key=f'card_{token}_{index}', label_visibility='collapsed')
                drop.form_submit_button('✕', key=f'card_{token}_drop_{index}', help=f'{title} 지우기', use_container_width=True,
                                        on_click=_save_details, args=(tid, index))
            name, more = st.columns([6, 1])
            name.text_input('새 세부 할 일', key=f'card_{token}_new', placeholder='새 세부 할 일', label_visibility='collapsed')
            more.form_submit_button('추가', key=f'card_{token}_more', use_container_width=True, on_click=_save_details, args=(tid, None, True))
            st.text_area('노트', notes, key=f'card_{token}_notes', height=160)
            st.form_submit_button('저장', key=f'card_{token}_save', type='primary', on_click=_save_details, args=(tid,))
        st.button('닫기', key=f'card_close_{tid}', on_click=_close_details)


def _menu_propose(tid, build):
    """A change from a card's menu: told right above that card, with [되돌리기]; returns an error text or None."""
    before = st.session_state.agent_ctx.last_change
    _home_propose(tid, build)
    notice = st.session_state.get('_home_notice')
    if notice and notice[0] == 'error':
        return st.session_state.pop('_home_notice')[1]
    rec = st.session_state.agent_ctx.last_change
    if rec is not before:
        st.session_state['_home_undo'] = rec
    st.session_state['_notice_tid'] = tid
    return None


def _menu_drop(tid, build):
    error = _menu_propose(tid, build)
    if error:
        st.session_state['_home_notice'] = ('error', error)


def _details_from_menu(tid):
    _open_details(tid)
    st.session_state['_card_n'] = st.session_state.get('_card_n', 0) + 1  # opens the card even if it was closed by hand


def open_answer_screen(screen):
    """UI 5단계: the button under a short answer opens the screen that shows the whole list."""
    st.session_state.pop('_answer_screen', None)
    if screen['page'] == 'calendar':
        open_calendar_day(date.fromisoformat(screen['day']))
        st.session_state['_requested_page'] = CALENDAR
    elif screen['page'] == 'todo':
        st.session_state['_requested_page'] = TODOS
    else:
        st.session_state['_goto_day'] = screen['day']
        st.session_state['_requested_page'] = TODAY


def go_to_offer(day):
    """[이동] under "화면도 … 이동할까요?"."""
    if st.session_state.pop('_offer_day', None) == day:
        st.session_state['_goto_day'] = day
        st.session_state.chat_log.append(('assistant', f'화면을 {with_ro(screen_title(day))} 바꿨어요.'))


def first_three(shown=None):
    """먼저 할 일: the same three the chat gives for '뭐부터 할까?'. A recommendation only.

    12-18 2단계: each one gets one short reason; the local model rewords the code's facts (checked, cached,
    and the code's own reason when the model is slow or says something the facts do not)."""
    with agent.DB_LOCK:
        items = top_three()
        empty = '' if items else empty_message()
    if shown is not None and [item['todo']['id'] for item in items] == [shown]:
        return  # the one to-do is already the 지금 할 일 card: not twice
    with st.container(border=True, key='first_three'):
        if items:
            why = priority_reasons.reasons(items, agent.korea_now().date().isoformat())
            rows = ''.join(f"<li><b>{html.escape(item['todo']['title'])}</b><span>{html.escape(line)}</span></li>"
                           for item, line in zip(items, why))
            st.markdown(f'**먼저 할 일**<ol class="first-why">{rows}</ol>', unsafe_allow_html=True)
        else:
            st.markdown('**먼저 할 일**')
            st.caption(empty)


def _left(minutes):
    hours, rest = divmod(max(1, minutes), 60)
    return f'{hours}시간 {rest}분' if hours and rest else f'{hours}시간' if hours else f'{rest}분'


def _now_done(tid):
    snapshot = todo_editor.todo_snapshot(tid)
    if snapshot is not None:
        _home_propose(tid, lambda: todo_editor.prepare_edit(snapshot, {'progress': '완료'}))
        st.session_state['_home_undo'] = st.session_state.agent_ctx.last_change


def _home_undo(rec):
    ctx = st.session_state.agent_ctx
    st.session_state.pop('_home_undo', None)
    if ctx.last_change is not rec:
        st.session_state['_home_notice'] = ('error', '되돌릴 변경이 없어요. 그 뒤에 다른 변경이 있었어요.')
        return
    try:
        st.session_state['_home_notice'] = ('success', plain(todo_editor.undo(ctx)))
        edit = st.session_state.get('_card_edit')
        if edit:
            _open_details(edit[1])  # an open 세부 할 일·노트 form shows the restored names, not the undone ones
    except agent.AgentError as exc:
        st.session_state['_home_notice'] = ('error', plain(str(exc)))


def now_card(todos, sessions_by_todo, remaining, now):
    """12-18 3단계: '지금 할 일' at the top of today: the session on now (with the time left) or the next one."""
    spans = []
    for tid in remaining:
        for session in sessions_by_todo[tid]:
            if session.get('quest_type') == '완료':
                continue
            try:
                start, end = overlap_span(session)
            except (TypeError, ValueError):
                continue
            if end > now:
                spans.append((start, end, tid, session))
    spans.sort(key=lambda span: (span[0], span[3]['id']))
    on = next((span for span in spans if span[0] <= now), None)
    span = on or (spans[0] if spans else None)
    with st.container(border=True, key='now_card'):
        if span is None:
            st.markdown('**지금 할 일**')
            st.caption('오늘 남은 일정이 없어요. 수고했어요!' if remaining or sessions_by_todo
                       else '오늘 잡힌 일정이 없어요.')
            return
        start, end, tid, session = span
        todo = todos[tid]
        minutes = int((end - now).total_seconds() // 60) if on else int((start - now).total_seconds() // 60)
        when = f'{_left(minutes)} 남음' if on else f'{_left(minutes)} 뒤 시작'
        place = (session.get('location') or todo['location'] or '').strip()
        detail = format_session_interval(session) + (f' · {place}' if place else '')
        head = '지금 할 일' if on else '다음 할 일'
        st.markdown(f'<div class="now-head"><span>{head}</span><b>{html.escape(when)}</b></div>'
                    f'<div class="now-title">{html.escape(todo["title"] or "")}</div>'
                    f'<div class="now-meta">{html.escape(detail)}</div>', unsafe_allow_html=True)
        # [완료] finishes the to-do, so it is shown only for its last session (a daily one keeps going).
        later = [s for s in sessions_by_todo[tid] if s['id'] != session['id'] and s.get('quest_type') != '완료'
                 and overlap_span(s)[0] > start]
        with agent.DB_LOCK:
            ahead = agent.db.execute('SELECT 1 FROM work_sessions WHERE todo_id=? AND work_date>? LIMIT 1',
                                     (tid, now.date().isoformat())).fetchone()
        buttons = st.container(key='now_buttons')
        done, edit = buttons.columns(2)
        if not later and not ahead:
            done.button('완료', key=f'now_done_{tid}', type='primary', use_container_width=True,
                        on_click=_now_done, args=(tid,))
        with edit.popover('수정', key=f'now_edit_{tid}_{card_menu.menu_n()}', use_container_width=True):
            rows = card_menu.open_sessions(tid, [session])
            card_menu.menu_items(tid, rows, card_menu.session_deletes(tid, rows, _menu_drop), 'now',
                                 on_details=_details_from_menu)
    return tid


def today_view():
    """Remaining work first, finished work folded, other TODOs last."""
    goto = st.session_state.pop('_goto_day', None)  # a day picked in the chat ('내일 화면 보여줘', [이동])
    if goto:
        st.session_state['quest_date'] = date.fromisoformat(goto)
    st.session_state.setdefault('quest_date', agent.korea_now().date())
    day = day_header()
    alert = st.empty()  # '일정이 겹쳐요!' goes at the top, filled once the day is read
    today = day == agent.korea_now().date()
    top = st.container()  # 지금 할 일 and 먼저 할 일, filled once the day is read
    with agent.DB_LOCK:
        # Reading the day must not replace the chat's latest query targets.
        result = agent._read_quest_log({'date': day.isoformat()}, agent.AgentContextV26())
        todos = {row['id']: row for row in quest_todos_with_dates()}
        # The day's sessions of finished TODOs: shown folded, not mixed with the remaining work.
        shown = {s['id'] for s in result['sessions']}
        finished = [dict(s) | {'quest_type': '완료'} for s in agent._session_query(
            day.isoformat(), day.isoformat(), include_completed=True)
            if s['id'] not in shown and not s['canceled'] and s['todo_id'] in todos]
    sessions_by_todo = {}
    for session in sorted([*result['sessions'], *finished], key=lambda s: (s['start_time'] or '', s['id'])):
        sessions_by_todo.setdefault(session['todo_id'], []).append(session)
    remaining = [tid for tid in sessions_by_todo if todos[tid]['progress'] != '완료']
    done = [tid for tid in sessions_by_todo if tid not in remaining]
    notice = st.session_state.pop('_home_notice', None)
    rec = st.session_state.get('_home_undo')
    if rec is not None and not notice:
        st.session_state.pop('_home_undo', None)

    def show_notice():
        getattr(st, notice[0])(notice[1])
        if rec is not None and rec is st.session_state.agent_ctx.last_change:
            st.button('되돌리기', key=f'home_undo_{id(rec)}', icon=':material/undo:', on_click=_home_undo, args=(rec,))
    near = st.session_state.pop('_notice_tid', None)  # a change from a card's menu is told right above that card
    if notice and near not in remaining:
        show_notice()
    now = agent.korea_now().replace(tzinfo=None)
    if today and sessions_by_todo:
        with top:
            now_tid = now_card(todos, sessions_by_todo, remaining, now)
    first_time = not todos
    if first_time:
        with top:
            start_block('today', '“내일 오후 3시에 교수님 면담 추가해줘”처럼 말하면 AI가 일정으로 넣어 줘요. '
                                 '말한 일정은 여기와 캘린더, 할 일 화면에 바로 보여요.')
    elif today:
        with top:
            first_three(now_tid if today and sessions_by_todo else None)
    # Both kept with [겹쳐도 그대로 저장]: say so in red until one of them is moved.
    pairs = overlap_pairs([s for tid in remaining for s in sessions_by_todo[tid] if s.get('quest_type') != '완료'])
    overlapping = {s['id'] for pair in pairs for s in pair}
    if pairs:
        alert.error(overlap_text(pairs, {tid: todo['title'] for tid, todo in todos.items()}))
    # UI 8단계: less time between two places than the saved travel time: a soft line between the two cards
    # (12-16: right above the later card, not under it).
    with agent.DB_LOCK:
        gaps = travel_gaps([s for tid in remaining for s in sessions_by_todo[tid] if s.get('quest_type') != '완료'],
                           lambda s: s.get('location') or todos[s['todo_id']]['location'] or '')
    short = {}
    for _first, second, origin, destination, need, gap in gaps:
        short.setdefault(second['todo_id'], []).append(
            travel_note(origin, destination, need, gap, todos[second['todo_id']]['title']))
    if remaining:
        line_drawn = not today
        for tid in remaining:
            if not line_drawn and all(overlap_span(s)[0] > now for s in sessions_by_todo[tid]
                                      if s.get('quest_type') != '완료'):
                # 12-18: a thin '지금' line between what has started and what is still ahead today.
                st.markdown(f'<div class="now-line"><span>지금 {now:%H:%M}</span></div>', unsafe_allow_html=True)
                line_drawn = True
            for note in short.get(tid, ()):
                st.markdown(f'<div class="travel-gap">🚶 {html.escape(note)}</div>', unsafe_allow_html=True)
            if notice and near == tid:
                show_notice()
            day_card(todos[tid], sessions_by_todo[tid])
            if any(s['id'] in overlapping for s in sessions_by_todo[tid]):
                # [일정 수정] under an overlapping card goes straight to its date and time.
                st.button('일정 수정', key=f'overlap_edit_{tid}', type='primary', use_container_width=True,
                          on_click=card_menu.pick, args=(tid, 'time', card_menu.open_sessions(tid, [
                              s for s in sessions_by_todo[tid] if s['id'] in overlapping])))
        st.caption('카드를 ' + card_menu.HINT)
    elif done:
        st.success('이 날짜의 일정을 모두 끝냈어.')
    elif not first_time:
        st.info('이 날짜에 잡힌 일정이 없어요. AI에게 "내일 오후 3시에 공부 1시간"처럼 말해서 추가해 보세요.')
    if done:
        with st.expander(f'완료 {len(done)}개'):
            for tid in done:
                quest_card(todos[tid], sessions_by_todo[tid], details=False)
                card_details(todos[tid])  # a box unticked here brings the to-do back
    other_ids = [tid for tid in todos if tid not in sessions_by_todo and todos[tid]['progress'] != '완료']
    if other_ids and SHOW_OTHER_TODOS:
        dates = {tid: quest_date_label(todos[tid]) for tid in other_ids}
        names = display_titles(todos[tid] for tid in other_ids)
        selected = st.selectbox('다른 할 일 보기', other_ids, index=None, placeholder='할 일 선택',
                                format_func=lambda tid: f"{dates[tid]} · {names[tid]}")
        if selected is not None:
            quest_card(todos[selected], [], date_label=dates[selected])
    if remaining:
        card_menu.gestures()
    card_menu.show_dialog(_menu_propose)


VOICE_EMPTY = '잘 안 들렸어요. 마이크 가까이에서 다시 말해 주세요.'


def _voice_send():
    text = str(st.session_state.get('voice_edit') or '').strip()
    st.session_state.pop('_voice_text', None)
    if text:
        st.session_state['_voice_send'] = text


def _voice_clear():
    st.session_state.pop('_voice_text', None)


def voice_input(box, check=None):
    """🎤 beside the chat input: record, turn into text on this laptop, let the user check it, then send."""
    if not speech.available():
        return
    from streamlit_mic_recorder import mic_recorder
    with box:
        audio = mic_recorder(start_prompt='🎤', stop_prompt='⏹', just_once=True,
                             use_container_width=True, key='voice')
    box = check or box  # the recognised text and its buttons go under the input
    if audio:
        with box, st.spinner('알아듣는 중…'):
            try:
                text = speech.transcribe(audio['bytes'])
            except Exception:  # noqa: BLE001 - a broken recording must not break the page
                text = ''
        if text:
            st.session_state['_voice_text'] = st.session_state['voice_edit'] = text
        else:
            box.info(VOICE_EMPTY)
    if st.session_state.get('_voice_text'):
        box.text_area('알아들은 말 · 고친 뒤 보내도 돼요', key='voice_edit')
        send, clear = box.columns(2)
        send.button('보내기', key='voice_send', type='primary', on_click=_voice_send, use_container_width=True)
        clear.button('지우기', key='voice_clear', on_click=_voice_clear, use_container_width=True)


def _set_chat_open(value):
    st.session_state['chat_open'] = value


def ai_button():
    """The round [AI] button above the tab bar; it opens the chat sheet and is hidden while the sheet is open."""
    if not st.session_state.get('chat_open'):
        with st.container(key='ai_fab'):
            st.button('AI', key='ai_open', help='AI로 일정 관리', on_click=_set_chat_open, args=(True,))


def chat_md(text):
    """Two '~' in one sentence ('14:00~15:00 …, 18:00~18:30 …') would be struck through in Markdown."""
    return str(text).replace('~', '\\~')


def chat_history():
    log = st.session_state.chat_log
    older, recent = log[:-CHAT_RECENT], log[-CHAT_RECENT:]
    if older:
        with st.expander(f'이전 대화 {len(older)}개'):
            for role, message in older:
                with st.chat_message(role):
                    st.markdown(chat_md(message))
    for role, message in recent:
        with st.chat_message(role):
            st.markdown(chat_md(message))


if page == TODAY:
    today_view()
elif page == CALENDAR:
    render_calendar(quest_card, todo_edit_fields)
else:
    from quest_ui import render_quest  # UI 7단계: 급한 일 3개, the place map, then the full list folded
    render_quest(todo_edit_fields, todo_details_html)

# UI 4단계: the chat is a bottom sheet opened by the round [AI] button, the same on every screen.
ai_button()
chat_panel = st.container(key='chat_sheet')
if not st.session_state.get('chat_open'):
    # Closed: kept on the page (its widgets keep their state) but out of sight.
    st.markdown('<style>.st-key-chat_sheet{display:none!important}</style>', unsafe_allow_html=True)
head_title, head_new, head_close = chat_panel.columns([5, 2, 1], vertical_alignment='center')
head_title.markdown('**AI**')
head_new.button('새 채팅', key='new_chat', icon=':material/refresh:', on_click=reset_chat,
                help='현재 대화의 초안과 승인 대기 제안을 비웁니다.')
head_close.button('', key='ai_close', icon=':material/close:', help='닫기', on_click=_set_chat_open, args=(False,))
example = st.session_state.pop('_example', None) or st.session_state.pop('_voice_send', None)
examples = chat_panel.container()
conversation = chat_panel.container(key='chat_scroll')  # only this part scrolls; filled after reading the input
input_col, mic_col = chat_panel.columns([6, 1], vertical_alignment='bottom', gap='small')
user_text = input_col.chat_input('AI로 일정 관리해 보세요') or example
voice_input(mic_col.container(key='voice_box'), chat_panel.container(key='voice_check'))
if not st.session_state.chat_log and not user_text and not st.session_state.agent_ctx.pending:
    examples.caption('평소 말투로 말하면 돼요. 작은 변경은 바로 저장하고 [되돌리기]로 되돌릴 수 있어요.')
    for number, sample in enumerate(EXAMPLES if has_todos() else FIRST_EXAMPLES):  # 12-18: first sentences
        examples.button(sample, key=f'example_{number}', use_container_width=True,
                        on_click=st.session_state.__setitem__, args=('_example', sample))
with conversation:
    chat_history()
    edit_answer = st.session_state.pop('_chat_edit_answer', None)
    edit_widget = st.session_state.get('_chat_edit_widget')
    if edit_answer and edit_widget and edit_answer[0] == edit_widget[2]:
        user_text = edit_answer[1]
    undo_click = st.session_state.pop('_undo_click', None)
    if undo_click is not None and undo_click is st.session_state.agent_ctx.last_change:
        user_text = '되돌려줘'
    decision = st.session_state.pop('_button_decision', None)
    detail_form = st.session_state.pop('_detail_form', None)
    if detail_form and detail_form[0] != st.session_state.agent_ctx.detail_offer:
        detail_form = None  # the offer expired (another turn came first)
    registration_value = False
    if (decision and len(decision) == 4 and decision[0] is st.session_state.agent_ctx.pending
            and decision[1] is st.session_state.agent_ctx.registration_question):
        user_text, registration_value = decision[2:]
    if detail_form:
        names = [name.strip() for name in detail_form[1] if name.strip()]
        user_text = ' / '.join(part for part in (names and '세부 할 일: ' + ', '.join(names),
                                                 detail_form[2].strip() and '노트: ' + detail_form[2].strip())
                               if part) or '세부 할 일 입력'
    if user_text or registration_value:
        # A value picked in the proposal form is shown in the words of the screen ('공부', not 'Class Study').
        display_text = (plain(user_text) if registration_value else user_text) or '값 지우기'
        st.session_state.chat_log.append(('user', display_text))
        st.session_state.pop('_answer_screen', None)  # a screen button belongs to the last answer only
        with st.chat_message('user'):
            st.markdown(chat_md(display_text))
        with st.chat_message('assistant'):
            try:
                # SQLite 단일 연결을 보호하고, 기존 CLI 출력은 UI 메시지로만 캡처한다.
                import io
                from contextlib import redirect_stdout
                output = io.StringIO()
                offer = st.session_state.pop('_offer_day', None)
                if (offer and user_text and not registration_value and not st.session_state.agent_ctx.pending
                        and user_text.strip().lower().rstrip('.!') in YES_WORDS | {'이동', '이동해', '이동해줘'}):
                    # '응' to "화면도 … 이동할까요?": the screen moves, nothing else changes.
                    result = {'status': 'navigate', 'day': offer,
                              'message': f'화면을 {with_ro(screen_title(offer))} 바꿨어요.'}
                else:
                    with agent.DB_LOCK, redirect_stdout(output):
                        result = (detail_form_turn(st.session_state.agent_ctx, *detail_form) if detail_form else
                                  agent_turn_v26(user_text, st.session_state.agent_ctx, registration_value=registration_value))
                # 도구 실행의 stdout이나 Ollama의 추론 텍스트를 채팅으로 출력하지 않는다.
                if result is None:
                    response = '입력 내용을 다시 확인해 줘.'
                elif result.get('status') == 'awaiting_user_approval':
                    proposal = st.session_state.agent_ctx.pending or {}
                    if proposal.get('conflict_move'):
                        instruction = '승인하면 이 일정을 옮기고 새 할 일을 함께 등록해.'
                    elif proposal.get('action') in CREATE_FIELDS:
                        instruction = '승인하면 할 일 목록에 추가돼.'
                    else:
                        instruction = '아래 버튼을 누르거나 **응** 또는 **취소**라고 말해줘.'
                    response = ('**변경 제안 (아직 저장되지 않음)**\n\n'
                                + (result.get('summary') or result.get('pending') or '')
                                + '\n\n' + instruction)
                else:
                    response = (result.get('button_prompt') or result.get('question')
                                or result.get('message') or '요청을 처리하지 못했어. 다시 알려줘.')
                response = plain(response)  # no internal ID numbers or jargon on screen
                if result and result.get('screen'):
                    st.session_state['_answer_screen'] = result['screen']  # UI 5단계: [캘린더에서 보기] …
                looked = read_day(user_text) if result and result.get('status') == 'answered' else None
                shown_day = st.session_state.get('quest_date') or agent.korea_now().date()
                if looked and looked != shown_day.isoformat():
                    # The answer is in the chat; the screen moves only if the user wants it to.
                    st.session_state['_offer_day'] = looked
                    response += f'\n\n화면도 {with_ro(screen_title(looked))} 이동할까요?'
                if '(T)' in response and not st.session_state.get('_t_hint'):
                    st.session_state['_t_hint'] = True  # explained once per visit
                    response += '\n\n_(T) = 다음 날_'
                st.markdown(chat_md(response))
                st.session_state.chat_log.append(('assistant', response))
                if result and result.get('status') == 'calendar_ready':
                    if result.get('calendar_scope') == '전체 TODO 목록':
                        open_calendar_day(st.session_state.get('_cal_day') or agent.korea_now().date(),
                                          scope='전체 TODO 목록')
                    elif result.get('calendar_day'):
                        open_calendar_day(date.fromisoformat(result['calendar_day']))
                    st.session_state['_cal_from_chat'] = True
                    st.session_state['_requested_page'] = CALENDAR
                    st.rerun()
                if result and result.get('status') in ('committed', 'undone'):
                    st.rerun()  # redraw the day's cards above with the saved change
                if result and result.get('status') == 'navigate':
                    st.session_state['_goto_day'] = result['day']
                    st.rerun()  # the day's cards above are drawn before the chat
            except Exception as exc:
                st.error(f'처리 중 오류: {exc}')
                st.session_state.chat_log.append(('assistant', f'처리 중 오류: {exc}'))
    offer_day = st.session_state.get('_offer_day')
    if offer_day and not st.session_state.agent_ctx.pending:
        st.button('이동', key=f'offer_go_{offer_day}', type='primary', on_click=go_to_offer, args=(offer_day,))
    answer_screen = st.session_state.get('_answer_screen')
    if answer_screen and not st.session_state.agent_ctx.pending and not offer_day:
        st.button(answer_screen['label'], key=f"screen_{answer_screen['page']}_{len(st.session_state.chat_log)}",
                  icon=':material/open_in_new:', on_click=open_answer_screen, args=(answer_screen,))
    pending = st.session_state.agent_ctx.pending
    widget = st.session_state.get('_proposal_widget')
    if pending:
        question = st.session_state.agent_ctx.registration_question
        if not widget or len(widget) != 3 or widget[0] is not pending or widget[1] is not question:
            widget = (pending, question, uuid4().hex)
            st.session_state['_proposal_widget'] = widget
        if (question or {}).get('kind') == 'edit_create':
            registration_edit_controls(pending, question, widget[2])
        else:
            creating = pending['action'] in CREATE_FIELDS
            actions = [('승인', '응'), *([('정정', '정정')] if creating else []), ('취소', '취소')]
            with st.container(key='create_proposal_actions' if creating else 'proposal_actions'):
                for column, (label, answer) in zip(st.columns(len(actions)), actions):
                    column.button(label, key=f'{widget[2]}_{answer}', type='primary' if label == '승인' else 'secondary',
                                  use_container_width=True, on_click=choose_proposal, args=(pending, question, answer))
    else:
        st.session_state.pop('_proposal_widget', None)
        undo_button(st.session_state.agent_ctx)
    detail_offer_form(st.session_state.agent_ctx)
    chat_edit_controls(st.session_state.agent_ctx)
if st.session_state.get('chat_open') and st.session_state.chat_log:
    # Show the newest message: scroll the sheet's conversation to its end after each turn.
    import streamlit.components.v1 as components
    with st.container(key='chat_autoscroll'):
        components.html(f"""<script>/* {len(st.session_state.chat_log)} */
const go = () => {{ const box = window.parent.document.querySelector('.st-key-chat_scroll');
  if (box) box.scrollTop = box.scrollHeight; }};
[0, 150, 500, 1200].forEach(ms => setTimeout(go, ms));</script>""", height=0)
