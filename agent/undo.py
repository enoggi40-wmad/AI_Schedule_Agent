"""승인 대신 되돌리기 (6단계, 12-15).

Small changes are saved at once and can be undone with one press. The record keeps the exact rows a
change touched (before and after), so an undo puts the database back exactly as it was, and refuses
when one of those rows was changed again in between.

Large changes (deletes, many sessions at once, deadline moves, keeping an overlap, moving another
schedule) still wait for 승인: instant() says which is which.
"""
import re

from agent.readers import AgentError
from database.connection import DB_LOCK, db

TABLES = {'todo': ('id',), 'work_sessions': ('id',), 'selected_pattern_dates': ('todo_id', 'work_date')}
ORDER = ('todo', 'work_sessions', 'selected_pattern_dates')  # parents first when inserting
STALE = '그 사이 바뀌어서 되돌릴 수 없어요.'
NOTHING = '되돌릴 변경이 없어요.'
ASKED = re.compile(r'\s*(?:(?:방금|아까)\s*(?:거|것|한\s*거|저장한\s*거|바꾼\s*거|추가한\s*거)?\s*(?:좀\s*)?'
                   r'(?:취소|되돌려|되돌리기|원래대로)\s*(?:해|해\s*줘|해\s*주세요|줘|주세요)?'
                   r'|되돌리기|되돌려\s*(?:줘|주세요)?|실행\s*취소|원래대로\s*(?:해\s*줘|돌려\s*줘))[.!]?\s*')


def instant(pending):
    """True for a change that is saved at once (then 되돌리기); False for one that still needs 승인."""
    if not pending:
        return False
    action, args = pending['action'], pending['args']
    if action == 'create_todo':
        return not args.get('allow_overlap') and not pending.get('conflict_move')  # a split is saved at once too
    if action == 'create_session':
        return not args.get('allow_overlap')
    if action == 'reschedule_session':
        return 'moves' not in args and not args.get('allow_overlap') and not args.get('allow_travel')
    if action in ('update_todo', 'update_todo_details'):
        changes = args.get('changes') or {}
        return not args.get('moves') and not changes.keys() & {'deadline', 'deadline_time', 'canceled'}
    return action == 'complete_todo'


def snapshot():
    """Every row of the tables a change can touch, keyed by primary key."""
    taken = {}
    for table, key in TABLES.items():
        rows = db.execute(f'SELECT * FROM {table}').fetchall()
        taken[table] = {tuple(row[k] for k in key): dict(row) for row in rows}
    return taken


def record(before, after):
    """What changed, row by row; None when nothing changed."""
    changes = {}
    for table in TABLES:
        old, new = before[table], after[table]
        diff = {'added': {k: new[k] for k in new.keys() - old.keys()},
                'removed': {k: old[k] for k in old.keys() - new.keys()},
                'changed': {k: (old[k], new[k]) for k in old.keys() & new.keys() if old[k] != new[k]}}
        if any(diff.values()):
            changes[table] = diff
    if not changes:
        return None
    todo = changes.get('todo', {})
    added = next(iter(todo.get('added', {}).values()), None)
    if added:
        return {'changes': changes, 'title': added['title'], 'kind': 'added'}
    changed = next(iter(todo.get('changed', {}).values()), None)
    if changed:
        return {'changes': changes, 'title': changed[0]['title'], 'kind': 'changed'}
    sessions = changes.get('work_sessions', {})
    row = next(iter(sessions.get('added', {}).values()), None) or next(
        (old for old, _new in sessions.get('changed', {}).values()), None) or next(
        iter(sessions.get('removed', {}).values()), None)
    owner = row and before['todo'].get((row['todo_id'],))
    return {'changes': changes, 'title': owner['title'] if owner else '', 'kind': 'changed'}


def _row(table, key):
    names = TABLES[table]
    found = db.execute(f'SELECT * FROM {table} WHERE ' + ' AND '.join(f'{n}=?' for n in names), key).fetchone()
    return dict(found) if found else None


def _where(table):
    return ' AND '.join(f'{n}=?' for n in TABLES[table])


def undo(rec):
    """Put back the rows of one record. Raises AgentError(STALE) if any of them changed since."""
    if not rec:
        raise AgentError(NOTHING)
    changes = rec['changes']
    with DB_LOCK:
        if db.in_transaction:
            raise AgentError('다른 DB 작업이 아직 끝나지 않았어요. 잠시 뒤 다시 해 주세요.')
        with db:
            db.execute('BEGIN IMMEDIATE')
            for table, diff in changes.items():
                for key, row in diff['added'].items():
                    if _row(table, key) != row:
                        raise AgentError(STALE)
                for key, (_old, new) in diff['changed'].items():
                    if _row(table, key) != new:
                        raise AgentError(STALE)
                for key in diff['removed']:
                    if _row(table, key) is not None:
                        raise AgentError(STALE)
            for table in reversed(ORDER):  # children first
                for key in changes.get(table, {}).get('added', {}):
                    db.execute(f'DELETE FROM {table} WHERE {_where(table)}', key)
            for table in ORDER:
                diff = changes.get(table)
                if not diff:
                    continue
                for key, (old, _new) in diff['changed'].items():
                    columns = [c for c in old if c not in TABLES[table]]
                    db.execute(f"UPDATE {table} SET {', '.join(f'{c}=?' for c in columns)} WHERE {_where(table)}",
                               [old[c] for c in columns] + list(key))
                for row in diff['removed'].values():
                    db.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
                               list(row.values()))
    return rec


_DONE = (('추가할까요?', '추가했어요.'), ('바꿀까요?', '바꿨어요.'), ('줄일까요?', '줄였어요.'), ('늘릴까요?', '늘렸어요.'),
         ('옮길까요?', '옮겼어요.'), ('더할까요?', '더했어요.'), ('완료할까요?', '완료했어요.'), ('처리할까요?', '처리했어요.'),
         ('저장할까요?', '저장했어요.'), ('넣을까요?', '넣었어요.'), ('줄어요.', '줄었어요.'))


def done_text(summary):
    """The proposal sentence in the past tense: '…추가할까요?' -> '…추가했어요.'"""
    text = summary or ''
    changed = False
    for ask, done in _DONE:
        if ask in text:
            text, changed = text.replace(ask, done), True
    return text if changed else '저장했어요.\n\n' + text


def undone_text(rec):
    title = (rec or {}).get('title')
    if not title:
        return '되돌렸어요. 바꾸기 전으로 돌아갔어요.'
    if rec.get('kind') == 'added':
        return f'되돌렸어요. ‘{title}’ 추가를 취소했어요.'
    text = f'되돌렸어요. ‘{title}’{_particle(title)} 바꾸기 전으로 돌아갔어요.'
    moved = [old for old, new in rec.get('changes', {}).get('work_sessions', {}).get('changed', {}).values()
             if any(old[k] != new[k] for k in ('work_date', 'start_time', 'minutes'))]
    return text + f' 지금 시간: {when(moved[0])}' if len(moved) == 1 else text


def when(row):
    """'내일 09:00–12:00' for a session row."""
    from agent.understand import when_label
    from services.calendar import format_session_interval
    return f"{when_label(row['work_date'])} {format_session_interval(row).replace('~', '–')}"


def _particle(word):
    code = ord(word[-1]) - 0xAC00 if word else -1
    return '이' if 0 <= code < 11172 and code % 28 else '가'


HINT = '잘못됐으면 [되돌리기]나 ‘되돌려줘’.'


def save_now(ctx):
    """Commit ctx.pending at once (same checks as 승인) and keep what changed for 되돌리기.

    Returns (result, record). The record is also stored as ctx.last_change."""
    from agent.actions import DETAIL_OFFER, _audit, _commit_pending
    summary = ctx.pending['summary']
    with DB_LOCK:
        before = snapshot()
        result = _commit_pending(ctx)
        after = snapshot()
    rec = record(before, after) if result.get('status') == 'committed' else None
    ctx.last_change = rec
    if rec:
        rec['action'] = result.get('action')
        message = done_text(summary)
        if result['message'].endswith(DETAIL_OFFER):
            message += '\n\n' + DETAIL_OFFER
        result = {**result, 'message': message + '\n\n' + HINT, 'undo': True}
    _audit('instant_commit', result=result, changed=bool(rec))
    return result, rec


def undo_last(ctx):
    """Undo ctx.last_change; the message to show. Raises AgentError when it cannot."""
    from agent.actions import _audit
    rec = getattr(ctx, 'last_change', None)
    try:
        undo(rec)
    except AgentError as exc:
        _audit('undo_refused', error=str(exc))
        if str(exc) == STALE:
            ctx.last_change = None
        raise
    ctx.last_change = None
    ctx.detail_offer = None
    if rec.get('kind') == 'added':
        ctx.detail_todo_id = None
    message = undone_text(rec)
    _audit('undo', message=message, action=rec.get('action'))
    return message
