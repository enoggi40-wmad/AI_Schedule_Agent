"""12-20: one menu for everything that can be edited: [수정] unfolds what to change, [삭제] asks once more.

Opened by double-click or right-click (phone: double-tap or long press) on a card; card_menu.js presses the
card's hidden button. Picking something opens a small window for that one thing. Each screen passes
``propose(tid, build)``: it saves or stages the change its own way and returns an error text, or None.
"""
from datetime import date, time, timedelta
from pathlib import Path

import streamlit as st

from agent import api as agent
from agent import todo_editor
from services.plain_text import domain_label
from services.todo_details import checklist

FIELDS = (('time', '날짜·시간·길이', 'schedule'), ('title', '제목', 'title'), ('domain', '분류', 'label'),
          ('place', '장소', 'location_on'), ('deadline', '마감일', 'event'), ('details', '세부 할 일·노트', 'checklist'))
LABELS = {name: label for name, label, _ in FIELDS}
HINT = '두 번 누르거나 꾹 누르면(PC는 오른쪽 클릭도) 수정·삭제할 수 있어요.'

STYLE = """<style>
/* The menu's button is there for card_menu.js, not for the eye. */
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"],[class*="st-key-urgent_card_"],.st-key-now_card) {
 position:relative;touch-action:manipulation}
:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) summary, [class*="st-key-urgent_card_"], .now-title {
 touch-action:manipulation;-webkit-touch-callout:none;user-select:none;-webkit-user-select:none}
[class*="st-key-card_dots_"] {position:absolute!important;top:0;right:0;width:1px!important;height:1px!important;
 overflow:hidden;opacity:0}
.st-key-card_gestures {display:none}
[class*="_menu_body_"] {gap:.15rem!important;min-width:210px}
[class*="_menu_body_"] button {justify-content:flex-start;min-height:42px;padding:0 .75rem}
[class*="_menu_body_"] button > div {justify-content:flex-start;width:100%}
[class*="_menu_body_"] button:hover {background:var(--ui-card-2)}
[class*="_menu_body_"] [data-testid="stExpander"] details {border:0;background:transparent}
[class*="_menu_body_"] [data-testid="stExpander"] [data-testid="stVerticalBlock"] {gap:0}
[data-testid="stPopoverBody"]:has([class*="_menu_body_"]) {width:250px!important;min-width:0!important;
 max-height:430px!important;padding:.5rem!important}
body[data-card-menu] [data-testid="stPopoverBody"]:has([class*="_menu_body_"]) {transform:none!important;
 left:var(--menu-x)!important;top:var(--menu-y)!important}
@media (pointer:coarse) {:is([class*="st-key-day_card_"],[class*="st-key-cal_card_"]) .quest-card {
 -webkit-touch-callout:none;user-select:none;-webkit-user-select:none}}
</style>"""


def menu_n():
    """Part of every menu's key. After a pick it goes up, so the menus come back closed."""
    return st.session_state.get('_menu_n', 0)


def open_sessions(tid, sessions):
    """The stored rows of these sessions that can still be changed."""
    rows = {row['id']: row for row in todo_editor.schedule_rows(tid)}
    return [rows[s['id']] for s in sessions if s['id'] in rows and dict(s).get('quest_type') != '완료']


def pick(tid, field, rows, on_details=None):
    st.session_state['_menu_n'] = menu_n() + 1
    if field == 'details' and on_details:
        on_details(tid)
        return
    snapshot = todo_editor.todo_snapshot(tid)
    if snapshot is not None:
        st.session_state['_field_dialog'] = (field, snapshot, rows)


def _delete(action, args):
    st.session_state['_menu_n'] = menu_n() + 1
    action(*args)


def menu_items(tid, rows, deletes, prefix, on_details=None, place=None):
    """deletes: [(label, action, args)]. place: True when the place of the to-do itself is meant (할 일 screen)."""
    with st.container(key=f'{prefix}_menu_body_{tid}'):
        with st.expander('수정', icon=':material/edit:', expanded=prefix == 'now'):
            for field, label, icon in FIELDS:
                if rows or field not in ('time', 'place') or (field == 'place' and place):
                    st.button(label, key=f'{prefix}_pick_{field}_{tid}', icon=f':material/{icon}:', type='tertiary',
                              use_container_width=True, on_click=pick,
                              args=(tid, field, [] if field == 'place' and place else rows, on_details))
        for n, (label, action, args) in enumerate(deletes):
            st.button(label, key=f'{prefix}_delete_{tid}_{n}', icon=':material/delete:', type='tertiary',
                      use_container_width=True, on_click=_delete, args=(action, args))


def hidden_menu(tid, rows, deletes, prefix, **options):
    with st.container(key=f'card_dots_{prefix}_{tid}'):
        with st.popover('메뉴', key=f'{prefix}_menu_{tid}_{menu_n()}'):
            menu_items(tid, rows, deletes, prefix, **options)


def session_deletes(tid, rows, propose):
    """One [삭제] per session of the day: only that session goes, after 승인."""
    def drop(row):
        snapshot = todo_editor.todo_snapshot(tid)
        if snapshot is not None:
            propose(tid, lambda: todo_editor.propose_session_delete(snapshot, row))
    return [('삭제' if len(rows) == 1 else f"{row['start_time']} 일정 삭제", drop, (row,)) for row in rows]


def gestures():
    import streamlit.components.v1 as components
    st.markdown(STYLE, unsafe_allow_html=True)
    with st.container(key='card_gestures'):
        components.html('<script>' + Path(__file__).with_name('card_menu.js').read_text(encoding='utf-8')
                        + '</script>', height=0)


def _pick_row(rows):
    if len(rows) == 1:
        return rows[0]
    picked = st.radio('어느 일정을 바꿀까요?', [row['id'] for row in rows], horizontal=True, key=f"dlg_row_{rows[0]['id']}",
                      format_func=lambda sid: next(r['start_time'] for r in rows if r['id'] == sid))
    return next(row for row in rows if row['id'] == picked)


def _form(field, snapshot, row):
    """The inputs of one field; returns what builds the proposal."""
    tid = snapshot['id']
    if field == 'time' and row is None:  # nothing ahead yet (할 일 screen): this makes a session
        now, stored = agent.korea_now(), todo_editor.schedule_rows(tid)
        st.caption('아직 잡힌 시간이 없어요. 언제 할지 정해 주세요.')
        day = st.date_input('날짜', now.date() + timedelta(days=now.hour >= 22), format='YYYY-MM-DD', key=f'dlg_new_day_{tid}')
        clock = st.time_input('시작', time((now.hour + 1) % 24), step=300, key=f'dlg_new_start_{tid}')
        minutes = st.number_input('분', min_value=1, max_value=1440, value=int(snapshot['minutes'] or 60), step=10,
                                  key=f'dlg_new_minutes_{tid}')
        return lambda: todo_editor.prepare_schedule(snapshot, None, day.isoformat(), clock.strftime('%H:%M'), int(minutes),
                                                    snapshot['location'] or '', False, add_to=stored)
    if field == 'time':
        sid = row['id']
        day = st.date_input('날짜', date.fromisoformat(row['work_date']), format='YYYY-MM-DD', key=f'dlg_day_{sid}')
        clock = st.time_input('시작', time.fromisoformat(row['start_time']), step=300, key=f'dlg_start_{sid}')
        minutes = st.number_input('분', min_value=1, max_value=1440, value=int(row['minutes']), step=10,
                                  key=f'dlg_minutes_{sid}')
        return lambda: todo_editor.prepare_schedule(snapshot, row, day.isoformat(), clock.strftime('%H:%M'), int(minutes),
                                                    row['location'] or '', todo_editor.is_fixed(row['fixed']))
    if field == 'place':
        if row is None:
            place = st.text_input('장소', snapshot['location'] or '', max_chars=20, key=f'dlg_place_todo_{tid}',
                                  placeholder='비우면 어디서나')
            return lambda: todo_editor.prepare_edit(snapshot, {'location': ' '.join(place.split())})
        place = st.text_input('장소', row['location'] or '', max_chars=100, placeholder='예: 학교', key=f"dlg_place_{row['id']}")
        st.caption('이 일정의 장소만 바뀌어요.')
        return lambda: todo_editor.prepare_schedule(snapshot, row, row['work_date'], row['start_time'], row['minutes'],
                                                    place, todo_editor.is_fixed(row['fixed']))
    if field == 'title':
        title = st.text_input('제목', snapshot['title'] or '', key=f'dlg_title_{tid}')
        return lambda: todo_editor.prepare_edit(snapshot, {'title': title})
    if field == 'domain':
        domains, old = list(agent.DOMAINS), snapshot['domain'] or ''
        if old not in domains:
            domains.insert(0, old)
        domain = st.radio('분류', domains, index=domains.index(old), key=f'dlg_domain_{tid}',
                          format_func=lambda value: domain_label(value) or '미지정')
        return lambda: todo_editor.prepare_edit(snapshot, {'domain': domain})
    if field == 'deadline':
        try:
            old = date.fromisoformat(snapshot['deadline'] or '')
        except ValueError:
            old = None
        due = st.date_input('마감일', old, format='YYYY-MM-DD', key=f'dlg_deadline_{tid}', help='비우면 마감일이 없어져요.')
        return lambda: todo_editor.prepare_edit(snapshot, {'deadline': due.isoformat() if due else ''})
    titles = [item['title'] for item in checklist(snapshot)]
    names = [st.text_input(f'세부 할 일 {n}번', title, key=f'dlg_item_{tid}_{n}') for n, title in enumerate(titles, 1)]
    if titles:
        st.caption('이름을 비우면 지워져요.')
    added = st.text_area('새 세부 할 일', key=f'dlg_new_{tid}', placeholder='한 줄에 하나씩', height=90)
    notes = st.text_area('노트', snapshot['notes'] or '', key=f'dlg_notes_{tid}', height=140)
    rows = [(n, name.strip()) for n, name in enumerate(names) if name.strip()]
    rows += [(None, line.strip()) for line in added.splitlines() if line.strip()]
    return lambda: todo_editor.prepare_details(tid, titles, snapshot['notes'] or '', rows, notes)


def _close():
    st.session_state.pop('_field_dialog', None)


def show_dialog(propose):
    """The window for the field just picked, shown until it is saved or closed. It keeps the rows it was opened with, so a change made elsewhere
    meanwhile is noticed instead of overwritten. Closing it changes nothing."""
    picked = st.session_state.get('_field_dialog')
    if not picked:
        return
    field, snapshot, rows = picked

    def body():
        st.caption(snapshot['title'] or '')
        try:
            row = _pick_row(rows) if rows and field in ('time', 'place') else None
            with st.form(f"dlg_{field}_{snapshot['id']}", border=False):
                build = _form(field, snapshot, row)
                saved = st.form_submit_button('저장', type='primary', use_container_width=True, key=f'dlg_save_{field}')
        except ValueError as exc:
            st.error(str(exc))
            return
        if saved:
            error = propose(snapshot['id'], build)
            if error:
                st.error(error)  # the window stays, with what was typed
            else:
                _close()
                st.rerun()

    st.dialog(LABELS[field] + ' 수정', on_dismiss=_close)(body)()
