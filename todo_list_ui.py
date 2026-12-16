"""List navigation is read-only. Only a native Streamlit approval can commit a proposal."""
from datetime import date
import html
import os
from pathlib import Path
from uuid import uuid4

import streamlit as st
from streamlit.components.v1 import declare_component

from agent import api as agent, todo_editor
from agent.daily_range import is_daily
from services.plain_text import domain_label, plain
from services.todo_details import checklist, display_titles, progress_label
from todo_list_schedule_ui import iso_value, nearest, schedule_form, session_label

_picker = declare_component('todo_picker', path=str(Path(__file__).with_name('todo_list')))

_STYLE = """
<style>
[data-testid="stMainBlockContainer"]:has(.st-key-todo_workspace) {padding-top:4.75rem}
.st-key-todo_workspace {container-type:inline-size;container-name:tasks}
.st-key-todo_workspace [data-testid="stColumn"] {min-width:0}
.st-key-todo_workspace [data-testid="stButton"] button {min-height:44px}
.st-key-todo_workspace .st-key-todo_filters [data-testid="stHorizontalBlock"] {
 flex-wrap:nowrap;gap:.6rem}
.st-key-todo_workspace .st-key-todo_filters [data-testid="stColumn"] {min-width:0!important;width:auto!important}
.st-key-todo_workspace .st-key-todo_filters [data-testid="stColumn"]:first-child {flex:1 1 0!important}
.st-key-todo_workspace .st-key-todo_filters [data-testid="stColumn"]:last-child {flex:0 0 8rem!important}
.st-key-todo_workspace [data-testid="stTabs"] [role="tablist"] {gap:.8rem}
.st-key-todo_workspace [data-testid="stTabs"] [role="tab"] {padding-inline:0}
.st-key-todo_back {display:none}
.st-key-todo_workspace .st-key-todo_header {padding:0 0 .25rem}
.st-key-todo_header .name {font-size:1.18rem;font-weight:650;overflow-wrap:anywhere}
.st-key-todo_header .meta {font-size:.84rem;color:#adb8ce;margin-bottom:.3rem}
.st-key-todo_workspace .st-key-todo_panel {background:var(--ui-card);border-radius:16px;padding:1.15rem}
.st-key-todo_workspace [data-testid="stForm"] {padding:.75rem}
.st-key-todo_workspace [data-testid="stForm"] [data-testid="stHorizontalBlock"] {flex-wrap:wrap}
.st-key-todo_workspace [data-testid="stForm"] [data-testid="stColumn"] {min-width:min(155px,100%)!important}
.st-key-todo_workspace .todo-info {overflow-wrap:anywhere;white-space:pre-wrap;line-height:1.8}
@container tasks (max-width:740px) {
 .st-key-todo_back {display:block}
 .st-key-todo_grid [data-testid="stColumn"]:has(.st-key-todo_panel),
 .st-key-todo_grid [data-testid="stColumn"]:has(.st-key-todo_left) {flex:1 1 100%!important;width:100%!important}
 .st-key-todo_grid:has(.st-key-todo_open) [data-testid="stColumn"]:has(.st-key-todo_left),
 .st-key-todo_grid:not(:has(.st-key-todo_open)) [data-testid="stColumn"]:has(.st-key-todo_panel) {display:none}
 .st-key-todo_workspace .st-key-todo_panel {padding:.8rem}
 .st-key-todo_workspace [data-testid="stForm"] {padding:.5rem}
}
@media(pointer:coarse){
 .st-key-todo_workspace input, .st-key-todo_workspace textarea {font-size:16px}
 .st-key-todo_workspace [role="tab"],.st-key-todo_workspace [data-testid="stFormSubmitButton"] button {min-height:44px}
}
</style>"""

def todo_periods():
    """Confirmed sessions only: {todo_id: (first, last, count)}."""
    return {row[0]: (row[1], row[2], row[3]) for row in agent.db.execute(
        'SELECT todo_id, MIN(work_date), MAX(work_date), COUNT(*) FROM work_sessions GROUP BY todo_id')}


def _short_day(value):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return ''
    year = '' if day.year == agent.korea_now().year else f'{day.year}년 '
    return f'{year}{day.month}월 {day.day}일'


def period_label(todo, span):
    """A planned start or deadline is not evidence that a session still exists."""
    if not span:
        deadline = _short_day(todo['deadline'])
        return f'~ {deadline}' if deadline else '미정'
    start, end = _short_day(span[0]), _short_day(span[1])
    if start and end and start != end:
        return f'{start} ~ {end}'
    return start or end or '날짜 미정'


def _items(rows, spans, names, today):
    result = []
    for row in rows:
        tid = row['id']
        span = spans.get(tid)
        done = row['progress'] == '완료'
        late = bool(span and span[1] and span[1] < today.isoformat())
        group = '완료' if done else '지난 일정 · 미완료' if late else '진행 중·예정'
        state = 'done' if done else 'doing' if row['progress'] == '진행 중' else ''
        period = period_label(row, span)
        parts = [domain_label(row['domain']), period if span else '수행 일정 없음']
        if span and span[2] > 1:
            parts.append(f'일정 {span[2]}건')
        parts.append(row['progress'])
        try:
            items = checklist(row)
            if items:
                parts.append(progress_label(items).split(' · ')[0])
        except ValueError:
            parts.append('세부 할 일 확인 필요')
        due = iso_value(row['deadline'], date)
        badge = ''
        if due and not done:
            gap = (due - today).days
            badge = ('기한 초과 · ' + _short_day(row['deadline']) if gap < 0 else
                     '오늘 마감' if not gap else 'D-1' if gap == 1 else _short_day(row['deadline']) + ' 마감')
        item = dict(title=names[tid], group=group, meta=' · '.join(filter(None, parts)),
                    period=period, state=state, due=badge, late=bool(due and due < today))
        result.append(((done, late, due or date.max, (span or ('9999',))[0], tid), tid, item))
    return {tid: item for _, tid, item in sorted(result)}


@st.dialog('할 일 표', width='large')
def _table(rows, items):
    # Keep sorting, export and full-screen inspection out of the main list.
    data = []
    for key, item in items.items():
        todo = rows[key]
        try:
            progress = progress_label(checklist(todo))
        except ValueError:
            progress = '세부 할 일 확인 필요'
        data.append({'제목': item['title'], '분야': domain_label(todo['domain']), '기간': item['period'],
                     '마감': todo['deadline'], '진행 상태': todo['progress'], '세부 할 일': progress})
    st.dataframe(data, hide_index=True, use_container_width=True)


def _clear_form():
    state = st.session_state
    tid = state.get('todo_selected')
    for key in list(state):
        if key.startswith(f'todo_{tid}_'):
            del state[key]
    state.pop('todo_review', None)


def _open(tid=None, mode='view', sid=None):
    _clear_form()
    state = st.session_state
    state.todo_selected = tid
    state.todo_mode = mode
    state.todo_show_detail = tid is not None
    if sid is not None:
        state[f'todo_{tid}_schedule_initial'] = sid


def _picker_event():
    # Accept navigation only, scoped to the rows rendered in this Streamlit session.
    event = st.session_state.get('todo_picker')
    if not isinstance(event, dict) or event.get('action') not in ('view', 'edit', 'delete'):
        return
    token = event.get('token')
    if isinstance(token, str) and token in st.session_state.get('todo_tokens', {}):
        st.session_state.todo_request = (token, event['action'])


def _show_picker(rows, items, tid):
    state = st.session_state
    tokens = {uuid4().hex: (key, rows[key]) for key in items}
    state.todo_tokens = tokens
    _picker(items=[dict(items[key], token=t) for t, (key, _) in tokens.items()],
            selected=next((t for t, (key, _) in tokens.items() if key == tid), None),
            key='todo_picker', on_change=_picker_event)


def _schedule_view(todo, rows):
    tid = todo['id']
    if not rows:
        st.caption('등록된 수행 일정이 없어요.')
        if todo['progress'] != '완료':
            st.button('첫 일정 추가', key=f'todo_{tid}_first', on_click=_open, args=(tid, 'edit'))
        return
    # Keep a long daily series navigable without rendering hundreds of widgets.
    size = 6
    page = nearest(rows) // size
    if len(rows) > size:
        page = st.selectbox('표시할 기간', range((len(rows)+size-1)//size), index=page,
                            format_func=lambda n: rows[n*size]['work_date'] + ' ~ ' +
                            rows[min((n+1)*size, len(rows))-1]['work_date'], key=f'todo_{tid}_page')
    for row in rows[page*size:(page+1)*size]:
        label = session_label(row) + (f" · {row['location']}" if row['location'] else '')
        if todo_editor.is_fixed(row['fixed']) or todo_editor.is_fixed(todo['fixed']):
            label += ' · 고정'
        if todo['progress'] == '완료':
            st.text(label)
        else:
            st.button(label, key=f"todo_{tid}_pick_{row['id']}", icon=':material/edit_calendar:',
                      use_container_width=True, on_click=_open, args=(tid, 'edit', row['id']))


def _view(todo, rows, details_html):
    tid = todo['id']
    schedule, info, tasks = st.tabs(['수행 일정 ' + str(len(rows)), '기본 정보', '세부 할 일'])
    with schedule:
        _schedule_view(todo, rows)
    with info:
        attrs = [('마감', (todo['deadline'] or '미지정') + ' ' + (todo['deadline_time'] or '')),
                 ('계획 시작일', todo['schedule_date']), ('기본 장소', todo['location']), ('프로젝트', todo['project']), ('내용', todo['content'])]
        lines = [f'{label}　{html.escape(value)}' for label, value in attrs if value]
        st.markdown('<div class="todo-info">' + '<br>'.join(lines) + '</div>', unsafe_allow_html=True)
    with tasks:
        st.markdown('<div class="quest-card">' + details_html(todo) + '</div>', unsafe_allow_html=True)
    left, right = st.columns(2)
    left.button('수정', icon=':material/edit:', key=f'todo_{tid}_edit', on_click=_open, args=(tid, 'edit'),
                use_container_width=True)
    right.button('삭제', icon=':material/delete_outline:', key=f'todo_{tid}_delete_ask',
                 on_click=_open, args=(tid, 'delete'), use_container_width=True)


def _delete(todo, rows):
    tid = todo['id']
    if rows and todo['progress'] != '완료':
        scope = st.radio('삭제 범위', ['선택한 일정만', '할 일 전체'], horizontal=True, key=f'todo_{tid}_scope')
        if scope == '선택한 일정만':
            by_id = {r['id']: r for r in rows}
            sid = st.selectbox('삭제할 수행 일정', list(by_id), index=0 if len(rows) == 1 else None,
                               placeholder='날짜와 시각을 선택하세요',
                               format_func=lambda k: session_label(by_id[k]), key=f'todo_{tid}_remove')
            if sid is None:
                st.write('삭제할 날짜와 시각을 먼저 선택해 주세요.')
            st.write('목록에서 할 일도 지우려면 위에서 **할 일 전체**를 선택하세요.')
            if st.button('일정 삭제 내용 확인', key=f'todo_{tid}_remove_one', disabled=sid is None):
                return todo_editor.propose_session_delete(todo, by_id[sid])
            return None
    st.caption(f'할 일 전체와 연결된 일정 {len(rows)}건, 세부 할 일과 노트가 모두 삭제됩니다.')
    if st.button('전체 삭제 내용 확인', key=f'todo_{tid}_remove_all'):
        return todo_editor.propose_delete(todo)
    return None


def _review(tid, token, proposal):
    pending = proposal.pending
    deleting = pending['action'] in ('delete_sessions_by_ids', 'delete_todo')
    heading = '삭제 확인' if deleting else '변경 제안'
    st.warning(f"**{heading} · 아직 저장되지 않았어요**\n\n" + plain(pending['summary']))
    if pending['action'] == 'delete_sessions_by_ids':
        st.write('선택한 일정만 삭제하고 할 일은 목록에 남겨요.')
    if pending['action'] == 'delete_todo':
        st.caption('세부 할 일과 노트도 삭제됩니다. 복구할 수 없어요.')
    yes, no = st.columns(2)
    if yes.button('삭제 승인' if deleting else '승인', key=f'todo_{tid}_yes_{token}', type='primary',
                  use_container_width=True):
        st.session_state.pop('todo_review')
        try:
            result = todo_editor.confirm(proposal)
            message = result['message']
            if pending['action'] == 'delete_sessions_by_ids':
                message = '선택한 일정을 삭제했어요. 할 일은 목록에 남아 있어요.'
            elif pending['action'] == 'delete_todo':
                message = '할 일과 연결된 일정을 모두 삭제했어요.'
            st.session_state['_todo_flash'] = ('success', message)
        except agent.AgentError as exc:
            st.session_state['_todo_flash'] = ('error', str(exc))
        _open(None if pending['action'] == 'delete_todo' else tid)
        st.rerun()
    no.button('취소', key=f'todo_{tid}_no_{token}', on_click=_open, args=(tid,), use_container_width=True)


def _owner():
    """The chat's context holds the one change that can be undone, shared with this screen."""
    if 'agent_ctx' not in st.session_state:
        st.session_state.agent_ctx = agent.AgentContextV26(
            ui_mode='streamlit', undo_mode=os.environ.get('TODO_AGENT_UNDO', '1') != '0')
    return st.session_state.agent_ctx


def _save_now(tid, proposal):
    try:
        message, rec = todo_editor.save_now(proposal)
    except agent.AgentError as exc:
        st.session_state['_todo_flash'] = ('error', str(exc))
    else:
        _owner().last_change = rec
        st.session_state['_todo_flash'] = ('success', message)
        st.session_state['_todo_undo'] = rec
    _open(tid)
    st.rerun()


def _undo_click(rec):
    owner = _owner()
    if owner.last_change is not rec:
        st.session_state['_todo_flash'] = ('error', '되돌릴 변경이 없어요. 그 뒤에 다른 변경이 있었어요.')
        return
    try:
        st.session_state['_todo_flash'] = ('success', todo_editor.undo(owner))
    except agent.AgentError as exc:
        st.session_state['_todo_flash'] = ('error', str(exc))
    _clear_form()


def _detail(todo, item, edit_fields, details_html):
    state, tid = st.session_state, todo['id']
    with st.container(key='todo_back'):
        st.button('목록으로', icon=':material/arrow_back:', key='todo_return', on_click=_open)
    review = state.get('todo_review')
    mode = state.get('todo_mode', 'view')
    heading = {'delete': '삭제 범위 선택', 'edit': '할 일 수정'}.get(mode, item['meta'])
    if review:
        heading = '변경 내용 확인'
    with st.container(key='todo_header'):
        st.markdown(f'<div class="meta">{html.escape(heading)}</div>'
                    f'<div class="name">{html.escape(item["title"])}</div>', unsafe_allow_html=True)
    if review:
        if review[0] == tid:
            _review(*review)
        return
    if mode == 'view':
        _view(todo, todo_editor.schedule_rows(tid), details_html)
        return
    stored = state.get(f'todo_{tid}_snapshot')
    if stored is not None and stored != todo:
        # Never bind values submitted against an old row to its replacement.
        section = state.get(f'todo_{tid}_section')
        _clear_form()
        if section and todo['progress'] != '완료' and (section != '반복 기간' or is_daily(todo)):
            state[f'todo_{tid}_section'] = section
        state['_todo_flash'] = ('error', '화면을 연 뒤 할 일이 바뀌었어. 최신 내용을 확인해 주세요.')
        st.rerun()
    snapshot = state.setdefault(f'todo_{tid}_snapshot', todo)
    key = f'todo_{tid}_schedule_rows'
    if key not in state:
        state[key] = todo_editor.schedule_rows(tid)
    try:
        if mode == 'delete':
            proposal = _delete(snapshot, state[key])
        else:
            modes = ['할 일 정보'] if snapshot['progress'] == '완료' else ['수행 일정', '할 일 정보']
            if is_daily(snapshot) and snapshot['progress'] != '완료':
                modes.append('반복 기간')
            section = st.radio('편집할 항목', modes, horizontal=True, key=f'todo_{tid}_section',
                               label_visibility='collapsed')
            proposal = (edit_fields(snapshot, '변경 확인', list_fields=True) if section == '할 일 정보'
                        else schedule_form(snapshot, section))
        if proposal and _owner().undo_mode and todo_editor.is_small(proposal):
            _save_now(tid, proposal)  # 6단계: saved at once, [되돌리기] instead of 승인
        elif proposal:
            state.todo_review = (tid, uuid4().hex, proposal)
            st.rerun()
    except agent.AgentError as exc:
        st.error(plain(str(exc)))
    st.button('취소', key=f'todo_{tid}_cancel', on_click=_open, args=(tid,))


def render_todo_list(edit_fields, details_html, *, heading=True):
    state = st.session_state
    with agent.DB_LOCK:
        rows = {row['id']: dict(row) for row in agent.active_todos()}
        spans = todo_periods()
    st.markdown(_STYLE, unsafe_allow_html=True)
    if heading:  # UI 7단계: under the quest map the list sits in '전체 목록' without its own title
        st.title('할 일 목록')
    flash = state.pop('_todo_flash', None)
    if flash:
        getattr(st, flash[0])(plain(flash[1]))
    rec = state.get('_todo_undo')
    if rec is not None and rec is _owner().last_change:
        st.button('되돌리기', key=f'todo_undo_{id(rec)}', icon=':material/undo:', on_click=_undo_click, args=(rec,))
    elif rec is not None:
        state.pop('_todo_undo', None)
    if not rows:
        _open()
        state.pop('todo_tokens', None)
        st.info('등록된 할 일이 없어요. 일정 화면에서 AI에게 말해서 추가해 보세요.')
        return
    items = _items(rows.values(), spans, display_titles(rows.values()), agent.korea_now().date())
    with st.container(key='todo_workspace'):
        with st.container(key='todo_grid'):
            left, right = st.columns([1.1, 1], gap='medium')
            with left, st.container(key='todo_left'):
                with st.container(key='todo_filters'):
                    search, category = st.columns([2, 1])
                    query = search.text_input('할 일 검색', placeholder='할 일 검색', key='todo_search',
                                              label_visibility='collapsed', on_change=_open).strip().casefold()
                    choices = ['전체 분야', *dict.fromkeys(domain_label(row['domain']) or '미지정' for row in rows.values())]
                    area = category.selectbox('분야', choices, key='todo_area', label_visibility='collapsed',
                                              on_change=_open)
                visible = {k: v for k, v in items.items() if query in v['title'].casefold() and
                           (area == '전체 분야' or (domain_label(rows[k]['domain']) or '미지정') == area)}
                request = state.pop('todo_request', None)
                if request:
                    tid, old = state.get('todo_tokens', {}).get(request[0], (None, None))
                    if tid in visible and rows[tid] == old:
                        _open(tid, request[1])
                    else:
                        _open()
                        st.warning('목록이 바뀌었어요. 항목을 다시 선택해 주세요.')
                if state.get('todo_selected') not in visible:
                    _open()
                    state.todo_selected = next(iter(visible), None)
                tid = state.todo_selected
                if not visible:
                    state.todo_tokens = {}
                    st.info('조건에 맞는 할 일이 없어요.')
                    return
                _show_picker(rows, visible, tid)
                st.caption(f'{len(visible)}건 · 우클릭 또는 ⋯으로 수정·삭제할 수 있어요.')
                if st.button('표 보기', icon=':material/table_view:', key='todo_table'):
                    _table(rows, visible)
            with right, st.container(key='todo_panel'):
                with st.container(key='todo_open' if state.get('todo_show_detail') else 'todo_default'):
                    _detail(rows[tid], items[tid], edit_fields, details_html)
