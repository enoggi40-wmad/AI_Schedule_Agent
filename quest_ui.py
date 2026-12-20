"""UI 7단계: the 할 일 screen as a quest map — 급한 일 3개, places on a map, a place's to-dos below it.

The map is a small HTML component (quest_map/index.html) that only reports taps and drags; this file
checks each one, saves it and shows the confirmations. Every to-do change goes through the to-do
editor: completing a to-do or moving it to another place is saved at once and can be undone
([되돌리기]); deleting asks first.
"""
from datetime import date, datetime, timedelta
import html
import os
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component

import card_menu
from agent import api as agent
from agent import todo_editor
from agent.navigation import day_label
from services import places
from services.plain_text import plain

_map = declare_component('quest_map', path=str(Path(__file__).with_name('quest_map')))


def _due(todo):
    """The deadline as a date, or None (empty, or old free text such as '날짜 미정')."""
    try:
        return date.fromisoformat(str(todo['deadline'] or '')[:10])
    except ValueError:
        return None


def _when(todo, nexts, now):
    """'내일 10:00', '12월 20일(일) 14:00', '마감 12월 19일(토)', '마감 지남', '언제든'."""
    start = nexts.get(todo['id'])
    if todo['progress'] == '완료':
        return '끝냄'
    if start:
        return f'{day_label(start.date())} {start:%H:%M}'
    due = _due(todo)
    if due:
        return '마감 지남' if due < now.date() else f'마감 {day_label(due)}'
    return '언제든'


def _next_sessions(now):
    """The next (or current) session of each to-do."""
    rows = agent.db.execute(
        "SELECT * FROM work_sessions WHERE work_date>=? ORDER BY work_date, start_time",
        ((now.date() - timedelta(days=1)).isoformat(),)).fetchall()
    nexts = {}
    for row in rows:
        start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        if start + timedelta(minutes=int(row['minutes'] or 0)) > now and row['todo_id'] not in nexts:
            nexts[row['todo_id']] = start
    return nexts


def urgent(todos, nexts, now, limit=3):
    """[(tag, colour, todo)]: overdue first, then the nearest session or deadline."""
    ranked = []
    for todo in todos:
        if todo['progress'] == '완료':
            continue
        moments = []
        start = nexts.get(todo['id'])
        if start:
            gap = max(0, (start.date() - now.date()).days)  # a session from last night counts as 오늘
            moments.append((start, f'{("오늘", "내일")[gap]} {start:%H:%M}' if gap < 2 else f'D-{gap}'))
        due = _due(todo)
        if due:
            gap = (due - now.date()).days
            tag = '마감 지남' if gap < 0 else '오늘 마감' if gap == 0 else f'D-{gap}'
            moments.append((datetime.combine(due, datetime.max.time()), tag))
        if moments:
            when, tag = min(moments)
            ranked.append((when, tag, todo))
    ranked.sort(key=lambda r: r[0])
    result = []
    for when, tag, todo in ranked[:limit]:
        colour = '#b8401f' if tag == '마감 지남' or when - now < timedelta(days=1) else '#9a5a00'
        result.append((tag, colour, todo))
    return result


def _urgent_cards(items, now):
    if not items:
        return
    st.markdown('<div class="urgent"><h2>급한 일</h2></div>', unsafe_allow_html=True)
    with st.container(key='urgent_row'):
        for column, (tag, colour, todo) in zip(st.columns(3), items):
            tid = todo['id']
            with column.container(key=f'urgent_card_{tid}'):
                st.markdown(f'<div class="urgent-card"><span style="background:{colour}">{html.escape(tag)}</span>'
                            f'<strong>{html.escape(todo["title"] or "")}</strong>'
                            f'<small>{html.escape(places.shown(todo["location"]))}</small></div>', unsafe_allow_html=True)
                card_menu.hidden_menu(tid, _next_row(tid, now), [('삭제', _ask_delete, (tid,))], 'urgent', place=True)


def _next_row(tid, now):
    """[the next (or current) session of a to-do], the one its 날짜·시간 change is about; [] without one."""
    for row in sorted(todo_editor.schedule_rows(tid), key=lambda r: (r['work_date'] or '', r['start_time'] or '')):
        try:
            start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        except ValueError:
            continue
        if start + timedelta(minutes=int(row['minutes'] or 0)) > now:
            return [row]
    return []


def _ask_delete(tid):
    snapshot = todo_editor.todo_snapshot(tid)
    if snapshot is not None:
        st.session_state['_quest_delete'] = (tid, todo_editor.propose_delete(snapshot))


def _menu_propose(tid, build):
    """A change picked in a menu: saved at once with [되돌리기], or shown for 승인; returns an error text or None."""
    try:
        proposal = build()
        if _owner().undo_mode and todo_editor.is_small(proposal):
            message, rec = todo_editor.save_now(proposal)
            _owner().last_change = rec
            st.session_state['_quest_flash'] = ('success', plain(message))
            st.session_state['_quest_undo'] = rec
        else:
            st.session_state['_quest_review'] = proposal
    except (agent.AgentError, ValueError) as exc:
        return plain(str(exc))
    return None


def _review_decide(approve):
    proposal = st.session_state.pop('_quest_review', None)
    if proposal is None:
        return
    if not approve:
        st.session_state['_quest_flash'] = ('info', '바꾸지 않았어요.')
        return
    try:
        todo_editor.confirm(proposal)
        st.session_state['_quest_flash'] = ('success', '저장했어요.')
    except agent.AgentError as exc:
        st.session_state['_quest_flash'] = ('error', plain(str(exc)))


_STYLE = """<style>
.urgent h2 {font-size:1rem;margin:0 0 .4rem;padding:0}
.st-key-urgent_row [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.5rem}
.st-key-urgent_row [data-testid="stColumn"] {min-width:0!important;flex:1 1 0!important}
.urgent-card {min-height:6.2rem;background:var(--ui-card);border:1px solid var(--ui-line);border-radius:14px;padding:.6rem;
 display:flex;flex-direction:column;gap:.25rem;min-width:0}
.urgent-card span {align-self:flex-start;font-size:.75rem;font-weight:700;color:#fff;border-radius:999px;padding:.05rem .5rem}
.urgent-card strong {font-size:.9rem;line-height:1.3;overflow-wrap:anywhere}
.urgent-card small {font-size:.75rem;color:var(--ui-muted)}
.st-key-quest_flash_buttons [data-testid="stHorizontalBlock"] {flex-wrap:nowrap!important;gap:.5rem}
.st-key-quest_flash_buttons [data-testid="stColumn"] {flex:0 0 auto!important;width:auto!important;min-width:0!important}
</style>"""


def _owner():
    from todo_list_ui import _owner as owner  # the chat's context: one shared [되돌리기]
    return owner()


def _save_small(proposal, message, place=None):
    """A small change (완료, 장소) is saved at once; [되돌리기] takes it back."""
    _, rec = todo_editor.save_now(proposal)
    _owner().last_change = rec
    st.session_state['_quest_flash'] = ('success', message)
    st.session_state['_quest_undo'] = rec
    if place:
        st.session_state['_quest_select'] = place


def _handle(event, todos):
    """One tap or drag from the map, once."""
    if not isinstance(event, dict) or event.get('nonce') == st.session_state.get('_quest_nonce'):
        return
    st.session_state['_quest_nonce'] = event.get('nonce')
    kind = event.get('type')
    by_id = {todo['id']: todo for todo in todos}
    try:
        if kind == 'move':
            places.move(event['name'], event['x'], event['y'])
        elif kind == 'add':
            name = places.add(event.get('name'))
            st.session_state['_quest_select'] = name
            st.session_state['_quest_flash'] = ('success', f'‘{name}’을 지도에 놓았어요. 끌어서 옮길 수 있어요.')
        elif kind == 'remove':
            places.remove(event.get('name'))
        elif kind == 'rename':
            name = places.rename(event.get('name'), event.get('new'))
            st.session_state['_quest_select'] = name
            st.session_state['_quest_flash'] = ('success', f"‘{event.get('name')}’ 이름을 ‘{name}’(으)로 바꿨어요.")
        elif kind == 'travel':
            places.set_travel(event['a'], event['b'], int(event['minutes']))
            minutes = int(event['minutes'])
            st.session_state['_quest_flash'] = ('success', f"{event['a']} ↔ {event['b']} 이동 시간을 "
                                                + (f'{minutes}분으로 저장했어요.' if minutes else '지웠어요.'))
        elif kind in ('done', 'place', 'edit', 'delete'):
            todo = by_id.get(event.get('id'))
            snapshot = todo and todo_editor.todo_snapshot(todo['id'])
            if snapshot is None:
                raise agent.AgentError('화면을 연 뒤 할 일이 바뀌었어요. 다시 골라 주세요.')
            if kind == 'done':
                progress = '완료' if event.get('done') else '미진행'
                _save_small(todo_editor.prepare_edit(snapshot, {'progress': progress}),
                            f"‘{todo['title']}’ " + ('끝냈어요.' if event.get('done') else '다시 할 일로 돌렸어요.'))
            elif kind == 'place':
                place = ' '.join(str(event.get('place') or '').split())
                if event.get('add') and place and place != places.ANYWHERE and \
                        place not in {p['name'] for p in places.places()}:
                    place = places.add(place)  # typed in the chooser: put it on the map too
                if places.key(place) == (todo['location'] or '').strip():
                    raise ValueError(f"‘{todo['title']}’은 이미 ‘{places.shown(places.key(place))}’에 있어요.")
                _save_small(todo_editor.prepare_edit(snapshot, {'location': places.key(place)}),
                            f"‘{todo['title']}’ 장소를 ‘{places.shown(places.key(place))}’(으)로 바꿨어요.", place)
            elif kind == 'edit' and event.get('field') in card_menu.LABELS:
                rows = _next_row(todo['id'], agent.korea_now().replace(tzinfo=None)) if event['field'] == 'time' else []
                card_menu.pick(todo['id'], event['field'], rows)
            elif kind == 'edit':
                # The full form is the 전체 목록 one: open it on this to-do.
                from todo_list_ui import _open
                _open(todo['id'], 'edit')
                st.session_state['_quest_list_open'] = True
            else:
                st.session_state['_quest_delete'] = (todo['id'], todo_editor.propose_delete(snapshot))
    except (agent.AgentError, ValueError, KeyError, TypeError) as exc:
        st.session_state['_quest_flash'] = ('error', plain(str(exc)))


def _undo_click(rec):
    if _owner().last_change is not rec:
        st.session_state['_quest_flash'] = ('error', '되돌릴 변경이 없어요. 그 뒤에 다른 변경이 있었어요.')
        return
    try:
        st.session_state['_quest_flash'] = ('success', plain(todo_editor.undo(_owner())))
    except agent.AgentError as exc:
        st.session_state['_quest_flash'] = ('error', plain(str(exc)))
    st.session_state.pop('_quest_undo', None)


def _delete_decide(approve):
    tid, proposal = st.session_state.pop('_quest_delete', (None, None))
    if not approve or proposal is None:
        return
    try:
        todo_editor.confirm(proposal)
        st.session_state['_quest_flash'] = ('success', '할 일과 연결된 일정을 모두 삭제했어요.')
    except agent.AgentError as exc:
        st.session_state['_quest_flash'] = ('error', plain(str(exc)))


def render_quest(edit_fields, details_html):
    state = st.session_state
    now = agent.korea_now().replace(tzinfo=None)
    with agent.DB_LOCK:
        todos = places.todos()
        nexts = _next_sessions(now)
    _handle(state.get('quest_map'), todos)  # a tap from the last run, before reading what to draw
    with agent.DB_LOCK:
        todos = places.todos()
        spots = places.places()
        lines = places.links()
    st.markdown(_STYLE, unsafe_allow_html=True)
    left = sum(todo['progress'] != '완료' for todo in todos)
    st.title('할 일')
    if not todos:
        # 12-18: nothing yet: how to start, and what the map is for.
        from first_screen import start_block
        start_block('quest', '할 일이 생기면 여기에 급한 일 3개와 장소 지도가 보여요. 집, 학교 같은 장소를 먼저 '
                             '지도에 놓아 두면, “학교에서 스터디”처럼 말할 때 그 장소에 들어가요.')
        st.button('장소 추가', key='start_place', icon=':material/add_location_alt:', use_container_width=True,
                  on_click=lambda: state.__setitem__('_quest_open_add', state.get('_quest_open_add', 0) + 1))
    else:
        st.caption(f'남은 할 일 {left}개')
    _urgent_cards(urgent(todos, nexts, now), now)
    flash = state.pop('_quest_flash', None)
    if flash:
        getattr(st, flash[0])(flash[1])
    rec = state.get('_quest_undo')
    if rec is not None and rec is not _owner().last_change:
        state.pop('_quest_undo', None)
        rec = None
    if flash or rec is not None:
        # [확인] closes the notice; [되돌리기] takes the change back.
        with st.container(key='quest_flash_buttons'):
            ok, back = st.columns(2)
            ok.button('확인', key='quest_flash_ok', on_click=state.pop, args=('_quest_undo', None))
            if rec is not None:
                back.button('되돌리기', key=f'quest_undo_{id(rec)}', icon=':material/undo:', on_click=_undo_click,
                            args=(rec,))
    review = state.get('_quest_review')
    if review:
        with st.container(border=True, key='quest_review_box'):
            st.markdown('**이렇게 바꿀까요?**\n\n' + plain(review.pending['summary']))
            yes, no = st.columns(2)
            yes.button('승인', key='quest_review_yes', type='primary', use_container_width=True,
                       on_click=_review_decide, args=(True,))
            no.button('취소', key='quest_review_no', use_container_width=True, on_click=_review_decide, args=(False,))
    pending = state.get('_quest_delete')
    if pending:
        tid, proposal = pending
        with st.container(border=True, key='quest_delete_box'):
            st.markdown('**삭제할까요?**\n\n' + plain(proposal.pending['summary']))
            st.caption('세부 할 일과 노트, 연결된 일정도 삭제됩니다. 복구할 수 없어요.')
            yes, no = st.columns(2)
            yes.button('삭제 승인', key=f'quest_delete_yes_{tid}', type='primary', use_container_width=True,
                       on_click=_delete_decide, args=(True,))
            no.button('취소', key=f'quest_delete_no_{tid}', use_container_width=True, on_click=_delete_decide, args=(False,))
    data = {
        'places': [{**spot, 'name': spot['name']} for spot in spots],
        'links': [{'a': places.shown(l['a']), 'b': places.shown(l['b']), 'minutes': l['minutes']} for l in lines],
        'todos': [{'id': todo['id'], 'title': todo['title'] or '', 'place': todo['place'],
                   'done': todo['progress'] == '완료', 'when': _when(todo, nexts, now)}
                  for todo in sorted(todos, key=lambda t: (t['progress'] == '완료', t['id']))],
    }
    # The place to show after an action, sent once: the map also gets this render again whenever its height
    # changes (another place tapped), so it carries a number and is used only the first time it is seen.
    select = state.pop('_quest_select', None)
    if select:
        state['_quest_select_n'] = state.get('_quest_select_n', 0) + 1
        select = {'name': select, 'n': state['_quest_select_n']}
    _map(data=data, select=select, open_add=state.get('_quest_open_add', 0), key='quest_map', default=None)
    # 12-20 우진님: the full list is kept but not shown (TODO_AGENT_FULL_LIST=1 shows it again).
    if os.environ.get('TODO_AGENT_FULL_LIST', '0') == '1':
        with st.expander('전체 목록 · 검색 · 표', expanded=bool(state.pop('_quest_list_open', False))):
            from todo_list_ui import render_todo_list
            render_todo_list(edit_fields, details_html, heading=False)
    card_menu.gestures()
    card_menu.show_dialog(_menu_propose)
