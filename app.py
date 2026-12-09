"""AI Personal Schedule Agent v27 - modular Streamlit application.
Run: streamlit run app.py
"""
from datetime import date, time
import html
from uuid import uuid4

import pandas as pd
import streamlit as st
from auth import require_login
from agent import api as agent
from agent import todo_editor
from agent.controller import agent_turn_v26, detail_form_turn
from agent.field_edit import FIELDS, SUPPORTED
from agent.registration_edit import CREATE_FIELDS, LABELS
from agent.creation_conflict import MOVE_EXISTING, NEW_TIME
from services.calendar import format_session_interval, quest_date_label, quest_todos_with_dates
from services.todo_details import checklist, display_titles, progress_label
from services.plain_text import domain_label, plain
from agent.navigation import read_day, screen_title, with_ro
from services.priorities import empty_message, top_three
from agent.readers import YES_WORDS
from calendar_ui import open_calendar_day, render_calendar
from agent.daily_range import is_daily
from todo_list_schedule_ui import basic_fields, iso_value, schedule_form
from services import speech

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
body:has(.cal-month) [data-testid="stHorizontalBlock"]:is(:has(> :nth-child(7)), :has(.cal-month)) {
 flex-wrap:nowrap!important; gap:4px!important}
body:has(.cal-month) [data-testid="stHorizontalBlock"]:is(:has(> :nth-child(7)), :has(.cal-month)) > * {
 min-width:0!important; width:0!important; flex:1 1 0!important}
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
.chat-jump {display:none}
@media(min-width:641px){
 [data-testid="stColumn"]:has(.st-key-chat_panel) {position:sticky;top:3.75rem;align-self:flex-start}
 .st-key-chat_panel {max-height:calc(100vh - 5rem);overflow-y:auto;padding-right:.25rem}
}
@media(max-width:640px){
 .chat-jump {display:block;position:fixed;right:1rem;bottom:1rem;z-index:1000;padding:.8rem 1.15rem;
  border-radius:999px;background:var(--ui-accent);color:#14161c!important;font-weight:700;text-decoration:none!important;
  box-shadow:0 6px 18px rgba(0,0,0,.45)}
 #ai-chat {scroll-margin-top:4rem}
}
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

TODAY, CALENDAR, TODOS = '🎯 일정', '🗓️ 캘린더', '📋 할 일 목록'
CHAT_RECENT = 6  # messages shown under the day's cards; older ones fold into an expander
EXAMPLES = ('오늘 일정 보여줘', '내일 오후 7시에 친구랑 저녁 약속 2시간', '지금 뭐부터 하면 좋을까?')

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
    st.session_state.pop('_chat_edit_widget', None)
    st.session_state.pop('_chat_edit_answer', None)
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
st.sidebar.button('새 채팅', on_click=reset_chat, help='현재 대화의 초안과 승인 대기 제안을 비웁니다.')
st.sidebar.caption('일정 변경은 승인 버튼을 눌러야 저장됩니다.')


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
        st.button(slot['label'], key=f'slot_{token}_{number}', use_container_width=True,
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
    draft = conflict or ctx.field_edit_draft
    if not draft or (not conflict and draft['kind'] != 'todo') or ctx.pending:
        st.session_state.pop('_chat_edit_widget', None)
        return
    stage = draft['stage']
    view = (stage, draft.get('field'))
    widget = st.session_state.get('_chat_edit_widget')
    if not widget or widget[0] is not draft or widget[1] != view:
        widget = (draft, view, uuid4().hex)
        st.session_state['_chat_edit_widget'] = widget
    token = widget[2]

    def button(label, answer):
        st.button(label, key=f'edit_{token}_{answer}', use_container_width=True,
                  on_click=queue_edit_answer, args=(token, answer))

    if conflict:
        original = conflict['original']
        if stage != 'choose':
            for clock in conflict['choices']:
                button(clock, clock)
        if stage != 'new':
            button(f"‘{ctx.draft['fields']['title']}’ 시간 바꾸기", NEW_TIME)
        if stage != 'move' and not conflict['blocked']:
            button(f"‘{original['title']}’ {original['work_date']} 일정만 옮기기", MOVE_EXISTING)
        button('취소', '취소')
        return
    if stage == 'scope':
        button('날짜에서 선택', '날짜에서 선택')
        button('전체 할 일에서 선택', '전체 TODO에서 선택')
        return
    if ('filter_day' in draft and stage in {'date', 'target'}) or (stage == 'value' and draft['field'] == 'deadline'):
        finding = stage != 'value'
        initial = draft.get('filter_day') if finding else draft['old_value']
        day_key = 'edit_day_' + token
        def submit_day():
            queue_edit_answer(token, st.session_state[day_key].isoformat())
        with st.form('edit_date_form_' + token):
            st.date_input('할 일을 찾을 날짜' if finding else '새 마감일',
                          date.fromisoformat(initial) if initial else agent.korea_now().date(), key=day_key)
            st.form_submit_button('이 날짜로 찾기' if finding else '변경 제안 보기', on_click=submit_day)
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


def quest_card(todo, sessions, *, date_label=None):
    domain = todo['domain'] or ''
    parts = [f'<article class="quest-card {domain_class(domain)}">']
    if domain:
        parts.append(f'<div class="quest-domain">{html.escape(domain_label(domain))}</div>')
    parts.append(f'<h3>{html.escape(todo["title"] or "")}</h3>')
    if date_label:
        parts.append(f'<p class="quest-dates">{html.escape(date_label)}</p>')
    for session in sessions:
        kind = {'CORE': '중요 · ', 'SUB': '보통 · ', '완료': '완료 · '}.get(session['quest_type'], '')
        meta = f"{kind}{session['minutes']}분" + (f" · {session['location']}" if session['location'] else '')
        interval = html.escape(format_session_interval(session)).replace('(T)', '<abbr title="다음 날">(T)</abbr>')
        parts.append(f'<div class="sched-row"><span class="sched-time">{interval}</span>'
                     f'<span class="sched-meta">{html.escape(meta)}</span></div>')
    parts.append(todo_details_html(todo) + '</article>')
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


def _reset_todo_form(todo_id):
    for key in [k for k in st.session_state if k.startswith(f'todo_{todo_id}_')]:
        del st.session_state[key]


def todo_edit_fields(snapshot, submit_label='저장', *, list_fields=False):
    tid = snapshot['id']
    try:
        items = checklist(snapshot)
    except ValueError as exc:
        items = None
        st.warning(f'{exc} 세부 할 일은 여기서 수정할 수 없어.')
    with st.form(f'todo_{tid}_form'):
        info, extra = st.tabs(['기본 정보', '추가 속성']) if list_fields else (st.container(), None)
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
            edited = info.data_editor(
                # Explicit columns: an empty list would give an editor without columns, so no row could be added.
                pd.DataFrame([(item['title'], item['progress']) for item in items],
                             columns=['세부 할 일', '상태'], dtype='object'),
                key=f'todo_{tid}_items', num_rows='dynamic', hide_index=True, use_container_width=True,
                column_config={'세부 할 일': st.column_config.TextColumn(required=True),
                               '상태': st.column_config.SelectboxColumn(options=list(agent.STATES), required=True,
                                                                       default='미진행')})
            info.caption('새 세부 할 일: 칸에 하나씩 적고 추가를 누르면 다음 칸이 생겨.')
            added = numbered_rows(f'todo_{tid}_new', info)
            more = info.form_submit_button('추가', key=f'todo_{tid}_more')
        notes = info.text_area('노트', snapshot['notes'] or '', key=f'todo_{tid}_notes')
        # The callback runs before the next script run, so the panel knows a save is coming in.
        saved = st.form_submit_button(submit_label, type='primary', on_click=st.session_state.__setitem__,
                                      args=(f'todo_{tid}_saving', True))
    st.session_state.pop(f'todo_{tid}_saving', None)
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


def todo_edit_panel(todo):
    """Edit/delete form for one TODO. Writes go through agent.todo_editor."""
    tid = todo['id']
    # The row as first shown is the baseline: a change made elsewhere since then is rejected.
    # When the row changed (for example by a chat approval) and this run is not a save or a review,
    # start the form again from the saved row instead of showing old values.
    stored = st.session_state.get(f'todo_{tid}_snapshot')
    busy = any(st.session_state.get(f'todo_{tid}_{name}') for name in ('delete', 'edit_review', 'saving', 'more'))
    if stored is not None and stored != dict(todo) and not busy:
        _reset_todo_form(tid)
    snapshot = st.session_state.setdefault(f'todo_{tid}_snapshot', dict(todo))
    deleting = st.session_state.get(f'todo_{tid}_delete')
    proposal = deleting or st.session_state.get(f'todo_{tid}_edit_review')
    if proposal:
        label, key = ('삭제', 'delete') if deleting else ('승인', 'edit')
        changes = proposal.pending['args'].get('changes', {})
        heading = {'delete_todo': '삭제 확인', 'edit_daily_range': '반복 기간 변경 제안',
                   'create_session': '첫 일정 추가 제안', 'reschedule_session': '수행 일정 변경 제안'}.get(
                       proposal.pending['action'], '마감일 변경 제안' if {'deadline', 'deadline_time'} & changes.keys()
                       else '할 일 변경 제안')
        st.warning(f'**{heading}**\n\n' + plain(proposal.pending['summary']))
        yes, no = st.columns(2)
        if yes.button(label, key=f'todo_{tid}_{key}_yes', type='primary'):
            try:
                result = todo_editor.confirm(proposal)
                st.session_state['_todo_flash'] = ('success', result['message'])
            except agent.AgentError as exc:
                st.session_state['_todo_flash'] = ('error', str(exc))
            _reset_todo_form(tid)
            st.rerun()
        if no.button('취소', key=f'todo_{tid}_{key}_no'):
            _reset_todo_form(tid)
            st.rerun()
        return
    try:
        modes = ['할 일 정보']
        if snapshot['progress'] != '완료':
            modes.append('수행 일정')
            if is_daily(snapshot):
                modes.append('반복 기간')
        mode = st.radio('편집할 항목', modes, horizontal=True, key=f'todo_{tid}_section') if len(modes) > 1 else modes[0]
        proposal = todo_edit_fields(snapshot, list_fields=True) if mode == '할 일 정보' else schedule_form(snapshot, mode)
        if proposal:
            changes = proposal.pending['args'].get('changes', {})
            if (proposal.pending['action'] != 'update_todo_details' or changes.keys() &
                    {'deadline', 'deadline_time', 'fixed', 'minutes', 'daily_minutes', 'location', 'start_time', 'project', 'content'}):
                st.session_state[f'todo_{tid}_edit_review'] = proposal
                st.rerun()
            result = todo_editor.confirm(proposal)
            st.session_state['_todo_flash'] = ('success', result['message'])
            _reset_todo_form(tid)
            st.rerun()
    except agent.AgentError as exc:
        if '바뀌었어' in str(exc):
            _reset_todo_form(tid)
            st.session_state['_todo_flash'] = ('error', str(exc))
            st.rerun()
        st.error(str(exc))
    if st.button('이 할 일 삭제', key=f'todo_{tid}_delete_ask'):
        try:
            st.session_state[f'todo_{tid}_delete'] = todo_editor.propose_delete(snapshot)
        except agent.AgentError as exc:
            _reset_todo_form(tid)
            st.session_state['_todo_flash'] = ('error', str(exc))
        st.rerun()


def _records(edited):
    rows = edited.to_dict('records') if hasattr(edited, 'to_dict') else list(edited)
    return [{key: None if pd.isna(value) else value for key, value in row.items()} for row in rows]


def _home_propose(tid, build):
    """Build the same proposal the calendar and the to-do list build; it is saved only after 승인."""
    try:
        st.session_state['_home_review'] = (uuid4().hex, tid, build())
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


def home_edit(tid, sessions):
    """수정 under a card on the 오늘 screen: time, length, title and 분류, or removing this one session."""
    review = st.session_state.get('_home_review')
    if review and review[1] == tid:
        token, _, proposal = review
        with st.container(border=True):
            st.markdown('**변경 제안 (아직 저장되지 않음)**\n\n' + plain(proposal.pending['summary']))
            yes, no = st.columns(2)
            yes.button('승인', key=f'home_yes_{token}', type='primary', use_container_width=True,
                       on_click=_home_decide, args=(token, True))
            no.button('취소', key=f'home_no_{token}', use_container_width=True, on_click=_home_decide, args=(token, False))
        return
    snapshot = todo_editor.todo_snapshot(tid)
    if snapshot is None or snapshot['progress'] == '완료':
        return
    rows = {row['id']: row for row in todo_editor.schedule_rows(tid)}
    with st.expander('수정'):
        for session in sessions:
            original = rows.get(session['id'])
            if original is None or session.get('quest_type') == '완료':
                continue
            with st.form(f"home_session_{original['id']}"):
                st.caption('이 일정 · ' + format_session_interval(original))
                when, start, length = st.columns(3)
                day = when.date_input('날짜', date.fromisoformat(original['work_date']), format='YYYY-MM-DD')
                clock = start.time_input('시작', time.fromisoformat(original['start_time']), step=300)
                minutes = length.number_input('분', min_value=5, max_value=1440, value=int(original['minutes']), step=10)
                if st.form_submit_button('변경 제안 보기'):
                    _home_propose(tid, lambda: todo_editor.prepare_schedule(
                        snapshot, original, day.isoformat(), clock.strftime('%H:%M'), int(minutes),
                        original['location'] or '', todo_editor.is_fixed(original['fixed'])))
                    st.rerun()
            st.button('이 일정 삭제', key=f"home_delete_{original['id']}",
                      on_click=_home_propose, args=(tid, lambda o=original: todo_editor.propose_session_delete(snapshot, o)))
        with st.form(f'home_todo_{tid}'):
            title = st.text_input('제목', snapshot['title'] or '')
            domains = list(agent.DOMAINS)
            domain = st.selectbox('분류', domains, index=domains.index(snapshot['domain'])
                                  if snapshot['domain'] in domains else 0, format_func=domain_label)
            if st.form_submit_button('변경 제안 보기'):
                _home_propose(tid, lambda: todo_editor.prepare_edit(snapshot, {'title': title, 'domain': domain}))
                st.rerun()


def go_to_offer(day):
    """[이동] under "화면도 … 이동할까요?"."""
    if st.session_state.pop('_offer_day', None) == day:
        st.session_state['_goto_day'] = day
        st.session_state.chat_log.append(('assistant', f'화면을 {with_ro(screen_title(day))} 바꿨어요.'))


def first_three():
    """먼저 할 일: the same three the chat gives for '뭐부터 할까?'. A recommendation only."""
    with agent.DB_LOCK:
        items = top_three()
        empty = '' if items else empty_message()
    with st.container(border=True, key='first_three'):
        st.markdown('**먼저 할 일**' + (f' {len(items)}개' if items else ''))
        if items:
            st.markdown('\n'.join(f"{number}. **{item['todo']['title']}** — {' · '.join(item['reasons'][:2])}"
                                   for number, item in enumerate(items, 1)))
            st.caption('추천만 해요. 바꾸려면 카드의 수정을 누르거나 AI에게 말해 주세요.')
        else:
            st.caption(empty)


def today_view():
    """Remaining work first, finished work folded, other TODOs last."""
    goto = st.session_state.pop('_goto_day', None)  # a day picked in the chat ('내일 화면 보여줘', [이동])
    if goto:
        st.session_state['quest_date'] = date.fromisoformat(goto)
    st.session_state.setdefault('quest_date', agent.korea_now().date())
    page_header(screen_title(st.session_state['quest_date']), '할 일과 일정')
    day = st.date_input('날짜', key='quest_date')
    if day == agent.korea_now().date():
        first_three()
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
    if notice:
        getattr(st, notice[0])(notice[1])
    if remaining:
        for tid in remaining:
            quest_card(todos[tid], sessions_by_todo[tid])
            home_edit(tid, sessions_by_todo[tid])
    elif done:
        st.success('이 날짜의 일정을 모두 끝냈어.')
    else:
        st.info('이 날짜에 잡힌 일정이 없어요. AI에게 "내일 오후 3시에 공부 1시간"처럼 말해서 추가해 보세요.')
    if done:
        with st.expander(f'완료 {len(done)}개'):
            for tid in done:
                quest_card(todos[tid], sessions_by_todo[tid])
    other_ids = [tid for tid in todos if tid not in sessions_by_todo and todos[tid]['progress'] != '완료']
    if other_ids:
        dates = {tid: quest_date_label(todos[tid]) for tid in other_ids}
        names = display_titles(todos[tid] for tid in other_ids)
        selected = st.selectbox('다른 할 일 보기', other_ids, index=None, placeholder='할 일 선택',
                                format_func=lambda tid: f"{dates[tid]} · {names[tid]}")
        if selected is not None:
            quest_card(todos[selected], [], date_label=dates[selected])


VOICE_HINT = "말로 입력: '음성인식 입력'을 누르고 말한 뒤 '음성인식 완료'를 누르세요."
VOICE_EMPTY = '잘 안 들렸어요. 마이크 가까이에서 다시 말해 주세요.'


def _voice_send():
    text = str(st.session_state.get('voice_edit') or '').strip()
    st.session_state.pop('_voice_text', None)
    if text:
        st.session_state['_voice_send'] = text


def _voice_clear():
    st.session_state.pop('_voice_text', None)


def voice_input(box):
    """Under the chat: record, turn into text on this laptop, let the user check it, then send."""
    if not speech.available():
        return
    from streamlit_mic_recorder import mic_recorder
    box.caption(VOICE_HINT)
    with box:
        audio = mic_recorder(start_prompt='음성인식 입력', stop_prompt='음성인식 완료', just_once=True,
                             use_container_width=True, key='voice')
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


def todo_periods():
    """First and last session day of every TODO: {todo_id: (first, last)}."""
    return {row[0]: (row[1], row[2]) for row in agent.db.execute(
        'SELECT todo_id, MIN(work_date), MAX(work_date) FROM work_sessions GROUP BY todo_id')}


def _short_day(value):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return ''
    year = '' if day.year == agent.korea_now().year else f'{day.year}년 '
    return f'{year}{day.month}월 {day.day}일'


def period_label(todo, span):
    """'12월 1일 ~ 12월 13일': from the start day (or first session) to the last session (or deadline)."""
    first, last = span or ('', '')
    start = _short_day(todo['schedule_date'] or first)
    end = _short_day(last or todo['deadline'])
    if start and end:
        return start if start == end else f'{start} ~ {end}'
    return start or (f'~ {end}' if end else '미정')


def chat_history():
    log = st.session_state.chat_log
    older, recent = log[:-CHAT_RECENT], log[-CHAT_RECENT:]
    if older:
        with st.expander(f'이전 대화 {len(older)}개'):
            for role, message in older:
                with st.chat_message(role):
                    st.markdown(message)
    for role, message in recent:
        with st.chat_message(role):
            st.markdown(message)


if page == TODAY:
    # Wide screens: the day on the left, the chat beside it. Phones stack them (day first) and get
    # a floating button that jumps down to the chat.
    st.markdown('<a class="chat-jump" href="#ai-chat">AI에게 말하기</a>', unsafe_allow_html=True)
    schedule_col, chat_col = st.columns([7, 3], gap='large')
    with schedule_col:
        today_view()
    chat_panel = chat_col.container(key='chat_panel')
    chat_panel.markdown('<div id="ai-chat"></div>\n\n##### AI에게 말하기', unsafe_allow_html=True)
    example = st.session_state.pop('_example', None) or st.session_state.pop('_voice_send', None)
    examples = chat_panel.container()
    conversation = chat_panel.container()  # drawn above the input even though it is filled after reading it
    # Inline, not pinned: a pinned chat input makes the page open scrolled to the bottom.
    user_text = chat_panel.container().chat_input('예: 내일 오후 6시에 운동할 거야') or example
    voice_input(chat_panel.container(key='voice_box'))
    if not st.session_state.chat_log and not user_text and not st.session_state.agent_ctx.pending:
        examples.caption('일정 등록, 옮기기, 길이 바꾸기, 삭제, 완료를 평소 말투로 말하면 돼요. '
                         '저장하기 전에 꼭 확인을 받아요.')
        examples.markdown('**이렇게 말해보세요**')
        for number, sample in enumerate(EXAMPLES):
            examples.button(sample, key=f'example_{number}', use_container_width=True,
                            on_click=st.session_state.__setitem__, args=('_example', sample))
    with conversation:
        chat_history()
        edit_answer = st.session_state.pop('_chat_edit_answer', None)
        edit_widget = st.session_state.get('_chat_edit_widget')
        if edit_answer and edit_widget and edit_answer[0] == edit_widget[2]:
            user_text = edit_answer[1]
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
            with st.chat_message('user'):
                st.markdown(display_text)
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
                        response = result.get('question') or result.get('message') or '요청을 처리하지 못했어. 다시 알려줘.'
                    response = plain(response)  # no internal ID numbers or jargon on screen
                    looked = read_day(user_text) if result and result.get('status') == 'answered' else None
                    shown_day = st.session_state.get('quest_date') or agent.korea_now().date()
                    if looked and looked != shown_day.isoformat():
                        # The answer is in the chat; the screen moves only if the user wants it to.
                        st.session_state['_offer_day'] = looked
                        response += f'\n\n화면도 {with_ro(screen_title(looked))} 이동할까요?'
                    if '(T)' in response and not st.session_state.get('_t_hint'):
                        st.session_state['_t_hint'] = True  # explained once per visit
                        response += '\n\n_(T) = 다음 날_'
                    st.markdown(response)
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
                    if result and result.get('status') == 'committed':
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
        detail_offer_form(st.session_state.agent_ctx)
        chat_edit_controls(st.session_state.agent_ctx)

elif page == CALENDAR:
    render_calendar(todo_details_html, todo_edit_fields)

else:
    page_header('할 일 목록', '할 일 세부사항 확인과 수정')
    flash = st.session_state.pop('_todo_flash', None)
    if flash:
        getattr(st, flash[0])(plain(flash[1]))  # no IDs, '공부' not 'Class Study'
    with agent.DB_LOCK:
        rows=agent.active_todos()
        spans = todo_periods()
    if not rows:
        st.info('등록된 할 일이 없어요. 오늘 화면에서 AI에게 말해서 추가해 보세요.')
    else:
        names = display_titles(rows)
        st.dataframe([{'제목':names[r['id']],'분야':domain_label(r['domain']),
                       '기간':period_label(r, spans.get(r['id'])),
                       '마감':r['deadline'],'진행 상태':r['progress'],
                       '세부 할 일':detail_summary(r)} for r in rows],
                     hide_index=True,use_container_width=True)
        st.markdown('##### 할 일 수정')
        for r in rows:
            reviewing = bool(st.session_state.get(f"todo_{r['id']}_edit_review"))
            with st.expander(f"{names[r['id']]} · {detail_summary(r)}", expanded=reviewing):
                st.markdown(f'<div class="quest-card">{todo_details_html(r)}</div>',
                            unsafe_allow_html=True)
                todo_edit_panel(r)
    st.caption('새 할 일은 오늘 화면 아래 입력창에서 등록해. 수정·삭제는 각 할 일을 펼쳐서 할 수 있어.')
