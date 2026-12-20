"""Direct edits and deletes from the TODO list screen.

The form never writes SQLite itself. It builds the same pending proposal the chat
builds and applies it with ``_commit_pending``, so validation, the stale-snapshot
check, the transaction, the post-write verification and the audit log are shared.
"""
import sqlite3

from agent.actions import (AgentContextV26, _audit, _clean_todo_changes, _commit_pending, _stage, _stage_scoped_sessions,
                           _stage_session_fields, _stage_simple_todo, _stage_todo_edit, stage_selected_session)
from agent.daily_range import day_text, plan_range, session_text
from agent import undo as _undo
from agent.readers import AgentError, _date, _int, _session, _snapshot, _time
from database.connection import DB_LOCK, STATES, db
from services.legacy import session_rows
from services.todo_details import checklist, checklist_changes, progress_label

LABELS = {'title': '제목', 'domain': '분류', 'deadline': '마감', 'deadline_time': '마감 시각', 'progress': '진행 상태',
          'location': '기본 장소', 'project': '프로젝트', 'content': '내용', 'minutes': '기본 소요 시간',
          'daily_minutes': '하루 목표 시간', 'fixed': 'TODO 전체 고정', 'start_time': '기본 시작 시각'}


def is_fixed(value):
    return str(value).casefold() in ('1', 'true')


def _current(snapshot):
    row = db.execute('SELECT * FROM todo WHERE id=?', (snapshot['id'],)).fetchone()
    if row is None or row['canceled']:
        raise AgentError('TODO를 찾지 못했거나 이미 취소됐어.')
    if dict(row) != snapshot:
        raise AgentError('화면을 연 뒤 TODO가 바뀌었어. 최신 내용으로 다시 열었으니 확인하고 다시 저장해 줘.')
    return row


def _clean_items(items, old_items):
    rows = [(str(item.get('title') or '').strip(), item.get('progress') or '미진행') for item in items]
    rows = [(title, state) for title, state in rows if title]
    titles = [title for title, _ in rows]
    if len(set(titles)) != len(titles):
        raise AgentError('세부 할 일 이름이 겹쳐. 서로 다른 이름으로 적어줘.')
    if any(state not in STATES for _, state in rows):
        raise AgentError('세부 할 일 상태는 ' + ', '.join(STATES) + ' 중 하나여야 해.')
    # Keep extra keys (e.g. legacy ids) of items whose title did not change.
    previous = {item['title']: item for item in old_items}
    return [previous.get(title, {}) | {'title': title, 'progress': state} for title, state in rows]


def prepare_edit(snapshot, fields, *, items=None, notes=None):
    """Prepare the entire form, including any session moves, for one commit."""
    with DB_LOCK:
        row = _current(snapshot)
        stored = {key: row[key] if row[key] is not None else '' for key in LABELS}
        stored['fixed'] = is_fixed(row['fixed'])
        changed = {key: value for key, value in fields.items() if key in stored and value != stored[key]}
        extra = {}
        if 'fixed' in changed:
            flag = changed.pop('fixed')
            if not isinstance(flag, bool):
                raise AgentError('고정 여부를 선택해 줘.')
            extra['fixed'] = '1' if flag else '0'
        if 'daily_minutes' in changed:
            extra['daily_minutes'] = _int(changed.pop('daily_minutes'), '하루 목표 시간', 1, 1440)
        if 'minutes' in changed and type(changed['minutes']) is int and changed['minutes'] == 0:
            extra['minutes'] = changed.pop('minutes')
        if 'start_time' in changed:
            extra['start_time'] = _time(changed.pop('start_time'), required=False)
        if 'deadline_time' in changed and changed['deadline_time'] and not fields.get('deadline', row['deadline']):
            raise AgentError('마감 시각을 설정할 마감일을 골라 줘.')
        if changed.get('deadline') == '' and row['deadline_time']:
            changed['deadline_time'] = ''
        if 'title' in changed:
            changed['title'] = changed['title'].strip()
            if not changed['title']:
                raise AgentError('제목을 비울 수 없어.')
        changes = (_clean_todo_changes(row, changed) if changed else {}) | extra
        summary = []
        if items is not None:
            old_items = checklist(row)
            new_items = _clean_items(items, old_items)
            if new_items != old_items:
                detail = checklist_changes(row, new_items)
                if not new_items:
                    # An empty checklist keeps the progress picked in the form.
                    detail['progress'] = changes.get('progress', row['progress'])
                changes |= detail
                summary.append('세부 할 일 ' + progress_label(new_items))
        if notes is not None and notes != (row['notes'] or ''):
            changes['notes'] = notes
            summary.append('노트 수정')
        changes = {key: value for key, value in changes.items() if value != row[key]}
        if not changes:
            raise AgentError('바뀐 내용이 없어.')
        def display(key, value):
            if key == 'fixed':
                return '고정' if is_fixed(value) else '유동'
            return value or '없음'
        summary = [f"{label} {display(key, row[key])} → {display(key, changes[key])}"
                   for key, label in LABELS.items() if key in changes] + summary
        ctx = AgentContextV26(ui_mode='streamlit')
        try:
            _stage_todo_edit('update_todo_details', row, changes, ctx,
                             summary=f"{row['title']} (TODO ID:{row['id']}) · " + ', '.join(summary))
        except (ValueError, TypeError) as exc:
            raise AgentError('저장된 마감일과 수행 회차의 날짜·시각을 확인해 줘.') from exc
        return ctx


CHANGED = '그 사이 내용이 바뀌었어요. 지금 내용을 보고 다시 고쳐 주세요.'


def _fresh(tid):
    snapshot = todo_snapshot(tid)
    if snapshot is None:
        raise AgentError('할 일을 찾지 못했어요.')
    return snapshot, checklist(snapshot)


def prepare_tick(tid, index, title, done):
    """12-20: one checkbox on a 일정 card. Only that item changes, so it starts from the row as it is now
    (two quick ticks in a row both count)."""
    with DB_LOCK:
        snapshot, items = _fresh(tid)
        if index >= len(items) or items[index]['title'] != title:
            raise AgentError(CHANGED)
        items[index] = items[index] | {'progress': '완료' if done else '미진행'}
        return prepare_edit(snapshot, {}, items=items)


def prepare_details(tid, base_titles, base_notes, names, notes):
    """12-20: the 세부 할 일·노트 form on a 일정 card. names: (index in base_titles or None for a new one, name).
    Refused when the names or the note changed after the form was opened; a tick made meanwhile is kept."""
    with DB_LOCK:
        snapshot, old = _fresh(tid)
        if [item['title'] for item in old] != list(base_titles) or (snapshot['notes'] or '') != base_notes:
            raise AgentError(CHANGED)
        items = [{'title': name, 'progress': '미진행' if index is None else old[index]['progress']}
                 for index, name in names]
        return prepare_edit(snapshot, {}, items=items, notes=notes)


def edit_todo(snapshot, fields, *, items=None, notes=None):
    """Direct saves cannot implicitly approve collateral session moves."""
    ctx = prepare_edit(snapshot, fields, items=items, notes=notes)
    if ctx.pending['args'].get('moves'):
        raise AgentError('새 마감일에 맞춰 이동할 회차를 확인하고 승인해 줘.')
    return confirm(ctx)


def propose_delete(snapshot):
    """Stage a delete for the confirmation step; nothing is written yet."""
    with DB_LOCK:
        row = _current(snapshot)
        ctx = AgentContextV26(ui_mode='streamlit')
        ctx.last_todo_ids, ctx.selected_todo_id = [row['id']], row['id']
        ctx.last_user_text = f"TODO ID:{row['id']} 삭제"
        _stage_simple_todo('delete_todo', {'todo_id': row['id']}, ctx, verified_selection=True)
        return ctx


def propose_session_delete(todo_snapshot, session_snapshot):
    """Stage removing one session (the TODO stays) for the confirmation step; nothing is written yet."""
    with DB_LOCK:
        _current(todo_snapshot)
        row = _session(session_snapshot['id'])
        if row['todo_id'] != todo_snapshot['id'] or _snapshot(row) != _snapshot(session_snapshot):
            raise AgentError('화면을 연 뒤 일정이 바뀌었어. 다시 선택해 줘.')
        ctx = AgentContextV26(ui_mode='streamlit')
        ctx.last_user_text = f"{row['work_date']} {row['title']} 일정 삭제"
        _stage_scoped_sessions({'start': row['work_date'], 'end': row['work_date'], 'ids': [row['id']],
                                'todo_id': todo_snapshot['id']}, ctx, expected_ids=[row['id']])
        ctx.pending['snapshots']['todo'] = dict(todo_snapshot)
        return ctx


def confirm(ctx):
    with DB_LOCK:
        return _apply(ctx)


def is_small(ctx):
    """6단계: True when this list-screen proposal is saved at once (then 되돌리기) instead of waiting for 승인."""
    return _undo.instant(ctx.pending)


def save_now(ctx):
    """Save a small list-screen change at once; returns (message, record for 되돌리기)."""
    try:
        with DB_LOCK:
            result, rec = _undo.save_now(ctx)
    except (AgentError, sqlite3.Error, ValueError, TypeError) as exc:
        _audit('todo_list_error', error=str(exc))
        raise AgentError(str(exc)) from exc
    _audit('todo_list_commit', result=result)
    if result.get('status') != 'committed':
        raise AgentError(result.get('message') or '변경을 적용하지 못했어.')
    return result['message'].replace('\n\n' + _undo.HINT, ''), rec


def undo(owner):
    """Undo owner.last_change (owner: the app's chat context, shared so only the last change can be undone)."""
    return _undo.undo_last(owner)


def prepare_session_time(todo_snapshot, session_snapshot, start_time):
    """Stage the selected occurrence only, using the rows originally shown on screen."""
    with DB_LOCK:
        _current(todo_snapshot)
        row = _session(session_snapshot['id'])
        if row['todo_id'] != todo_snapshot['id'] or _snapshot(row) != _snapshot(session_snapshot):
            raise AgentError('화면을 연 뒤 회차가 바뀌었어. 다시 선택해 줘.')
        if row['start_time'] == start_time:
            raise AgentError('현재와 같은 시작 시간이야.')
        ctx = AgentContextV26(ui_mode='streamlit')
        _stage_session_fields(ctx, row, {'start_time': start_time})
        return ctx


def todo_snapshot(tid):
    """The TODO row as stored now, for a form that must notice later changes."""
    with DB_LOCK:
        row = db.execute('SELECT * FROM todo WHERE id=? AND canceled=0', (tid,)).fetchone()
        return dict(row) if row else None


def schedule_rows(tid):
    with DB_LOCK:
        return [dict(row) for row in session_rows(tid)]


def prepare_schedule(snapshot, original, day, clock, minutes, location, fixed, *, add_to=None):
    with DB_LOCK:
        todo = _current(snapshot)
        if todo['progress'] == '완료':
            raise AgentError('완료된 TODO의 수행 회차는 수정할 수 없어.')
        values = {'work_date': _date(day), 'start_time': _time(clock), 'minutes': _int(minutes, '소요 시간', 1, 1440),
                  'location': location.strip(), 'fixed': fixed}
        if not isinstance(fixed, bool) or len(values['location']) > 100:
            raise AgentError('장소(최대 100자)와 고정 여부를 확인해 줘.')
        ctx = AgentContextV26(ui_mode='streamlit')
        if original is None:
            # A first occurrence requires an empty schedule. Adding to a series
            # requires the exact set of occurrences shown when the form opened.
            if schedule_rows(todo['id']) != (add_to or []):
                raise AgentError('화면을 연 뒤 회차가 바뀌었어. 수정할 회차를 다시 선택해 줘.')
            stage_selected_session(todo, values['work_date'], values['start_time'], values['minutes'],
                                   values['location'], fixed, ctx)
            ctx.pending['expect_no_sessions'] = not add_to
        else:
            try:
                row = _session(original['id'])
            except AgentError as exc:
                raise AgentError('화면을 연 뒤 회차가 바뀌었어. 다시 선택해 줘.') from exc
            if row['todo_id'] != todo['id'] or _snapshot(row) != _snapshot(original):
                raise AgentError('화면을 연 뒤 회차가 바뀌었어. 다시 선택해 줘.')
            old = dict(row) | {'location': row['location'] or '', 'fixed': is_fixed(row['fixed'])}
            changes = {k: v for k, v in values.items() if v != old[k]}
            if not changes:
                raise AgentError('바뀐 회차 정보가 없어.')
            _stage_session_fields(ctx, row, changes)
        return ctx


def prepare_range(snapshot, before, start, end):
    with DB_LOCK:
        todo = _current(snapshot)
        if schedule_rows(todo['id']) != before:
            raise AgentError('화면을 연 뒤 일정이 바뀌었어요. 다시 열어서 확인해 주세요.')
        plan = plan_range(todo, before, start, end)
        lines = [f"‘{todo['title']}’ 반복 기간을 {day_text(start)} ~ {day_text(end)}로 바꿔요."]
        kept = plan['kept']
        if kept:
            first, last = kept[0]['work_date'], kept[-1]['work_date']
            span = day_text(first) if first == last else f'{day_text(first)} ~ {day_text(last)}'
            lines.append(f'그대로 둬요 · {span} 일정 {len(kept)}개는 이미 지났거나 시작해서 기록으로 남겨요.')
        if plan['removed']:
            lines.append('빼요 · ' + ', '.join(session_text(row) for row in plan['removed']))
        for day, clock, minutes, location, fixed in plan['added']:
            lines.append(f"더해요 · {day_text(day)} {clock} · {minutes}분" + (f' · {location}' if location else '')
                         + (' · 고정' if fixed else ''))
        ctx = AgentContextV26(ui_mode='streamlit')
        _stage('edit_daily_range', {'todo_id': todo['id'], 'start': start, 'end': end, 'before': before, 'plan': plan},
               ctx, snapshots={'todo': dict(todo)}, summary='\n\n'.join(lines))
        return ctx


def _apply(ctx):
    try:
        result = _commit_pending(ctx)
    except (AgentError, sqlite3.Error, ValueError, TypeError) as exc:
        _audit('todo_list_error', error=str(exc))
        raise AgentError(str(exc)) from exc
    _audit('todo_list_commit', result=result)
    if result.get('status') != 'committed':
        raise AgentError(result.get('message') or '변경을 적용하지 못했어.')
    return result
