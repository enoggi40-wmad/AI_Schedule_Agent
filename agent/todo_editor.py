"""Direct edits and deletes from the TODO list screen.

The form never writes SQLite itself. It builds the same pending proposal the chat
builds and applies it with ``_commit_pending``, so validation, the stale-snapshot
check, the transaction, the post-write verification and the audit log are shared.
"""
import sqlite3

from agent.actions import AgentContextV26, _audit, _clean_todo_changes, _commit_pending, _stage, _stage_simple_todo
from agent.readers import AgentError
from database.connection import DB_LOCK, STATES, db
from services.todo_details import checklist, checklist_changes, progress_label

EDITABLE = ('title', 'domain', 'deadline', 'progress')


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


def edit_todo(snapshot, fields, *, items=None, notes=None):
    """Save the form. ``snapshot`` is the row shown when the form opened."""
    with DB_LOCK:
        row = _current(snapshot)
        stored = {key: row[key] if row[key] is not None else '' for key in EDITABLE}
        changed = {key: value for key, value in fields.items() if key in EDITABLE and value != stored[key]}
        if 'title' in changed:
            changed['title'] = changed['title'].strip()
            if not changed['title']:
                raise AgentError('제목을 비울 수 없어.')
        changes = _clean_todo_changes(row, changed) if changed else {}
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
        labels = {'title': '제목', 'domain': '분야', 'deadline': '마감', 'progress': '진행 상태'}
        summary = [f"{labels[key]} {changes[key] or '없음'}" for key in labels if key in changes] + summary
        ctx = AgentContextV26(ui_mode='streamlit')
        _stage('update_todo_details', {'todo_id': row['id'], 'changes': changes}, ctx,
               snapshots={'todo': snapshot},
               summary=f"{changes.get('title', row['title'])} (TODO ID:{row['id']}) · " + ', '.join(summary))
        return _apply(ctx)


def propose_delete(snapshot):
    """Stage a delete for the confirmation step; nothing is written yet."""
    with DB_LOCK:
        row = _current(snapshot)
        ctx = AgentContextV26(ui_mode='streamlit')
        ctx.last_todo_ids, ctx.selected_todo_id = [row['id']], row['id']
        ctx.last_user_text = f"TODO ID:{row['id']} 삭제"
        _stage_simple_todo('delete_todo', {'todo_id': row['id']}, ctx, verified_selection=True)
        return ctx


def confirm(ctx):
    with DB_LOCK:
        return _apply(ctx)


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
