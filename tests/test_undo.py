"""6단계(12-15): 승인 대신 되돌리기. 작은 변경은 바로 저장하고 되돌리면 DB가 정확히 전과 같아진다. 임시 DB만 쓴다."""
from datetime import timedelta
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'undo.sqlite'), TODO_AGENT_DEBUG='0')

from agent import todo_editor, undo
from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from database.connection import db, korea_now

DAY = korea_now().date() + timedelta(days=2)


def seed():
    with db:
        db.execute('DELETE FROM work_sessions')
        db.execute('DELETE FROM todo')
        db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,work_pattern) "
                       "VALUES(?,?,?,'미진행',60,'[]','','직접 지정')",
                       [(1, '수학 공부', 'Class Study'), (2, '운동', 'Lifestyle')])
        db.executemany('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)',
                       [(11, 1, DAY.isoformat(), '15:00', 90), (12, 2, DAY.isoformat(), '07:00', 30)])


def ctx():
    return AgentContextV26(ui_mode='streamlit', undo_mode=True)


def when():
    return f'{DAY.month}월 {DAY.day}일'


def add_then_undo():
    seed()
    before = undo.snapshot()
    c = ctx()
    r = agent_turn_v26(f'{when()} 오후 5시에 은행 30분 일정 추가해줘', c)
    assert r['status'] == 'committed' and r.get('undo'), r
    assert '‘은행’을' in r['message'] and '추가했어요.' in r['message'] and '되돌려줘' in r['message'], r
    assert c.pending is None and c.last_change, c
    assert db.execute("SELECT COUNT(*) FROM todo WHERE title='은행'").fetchone()[0] == 1
    r = agent_turn_v26('되돌려줘', c)
    assert r['status'] == 'undone' and r['message'] == '되돌렸어요. ‘은행’ 추가를 취소했어요.', r
    assert undo.snapshot() == before and c.last_change is None
    r = agent_turn_v26('되돌려줘', c)
    assert r['status'] == 'error' and r['message'] == undo.NOTHING, r


def move_then_undo():
    seed()
    before = undo.snapshot()
    c = ctx()
    r = agent_turn_v26(f'{when()} 수학 공부 오후 6시로 옮겨줘', c)
    assert r['status'] == 'committed' and r.get('undo'), r
    assert db.execute('SELECT start_time FROM work_sessions WHERE id=11').fetchone()[0] == '18:00'
    r = agent_turn_v26('방금 거 취소해', c)
    assert r['status'] == 'undone' and '‘수학 공부’가 바꾸기 전으로' in r['message'], r
    assert undo.snapshot() == before


def stale_refused():
    seed()
    c = ctx()
    r = agent_turn_v26(f'{when()} 수학 공부 오후 6시로 옮겨줘', c)
    assert r['status'] == 'committed', r
    with db:  # changed elsewhere (another screen) in between
        db.execute("UPDATE work_sessions SET start_time='19:00' WHERE id=11")
    changed = undo.snapshot()
    r = agent_turn_v26('되돌려줘', c)
    assert r['status'] == 'error' and r['message'] == undo.STALE, r
    assert undo.snapshot() == changed and c.last_change is None


def big_changes_still_ask():
    seed()
    before = undo.snapshot()
    c = ctx()
    r = agent_turn_v26(f'{when()} 수학 공부 삭제해줘', c)
    assert r['status'] == 'awaiting_user_approval' and undo.snapshot() == before, r
    agent_turn_v26('취소', c)
    r = agent_turn_v26(f'{when()} 오전 7시에 스트레칭 30분 일정 추가해줘', c)  # overlaps 운동
    assert r['status'] == 'needs_information' and undo.snapshot() == before, r
    r = agent_turn_v26('겹쳐도 그대로 저장', c)
    assert r['status'] == 'awaiting_user_approval' and undo.snapshot() == before, r
    agent_turn_v26('취소', c)
    assert undo.instant({'action': 'delete_todo', 'args': {}}) is False
    assert undo.instant({'action': 'create_recurring_todo', 'args': {}}) is False
    assert undo.instant({'action': 'update_todo', 'args': {'changes': {'deadline': '2030-01-01'}}}) is False
    assert undo.instant({'action': 'update_todo', 'args': {'changes': {'notes': 'x'}}}) is True


def only_last_change():
    seed()
    c = ctx()
    assert agent_turn_v26(f'{when()} 오후 5시에 은행 30분 일정 추가해줘', c)['status'] == 'committed'
    first = c.last_change
    assert agent_turn_v26(f'{when()} 수학 공부 오후 6시로 옮겨줘', c)['status'] == 'committed'
    assert c.last_change is not first
    agent_turn_v26('되돌려줘', c)
    assert db.execute("SELECT COUNT(*) FROM todo WHERE title='은행'").fetchone()[0] == 1  # the first stays
    assert db.execute('SELECT start_time FROM work_sessions WHERE id=11').fetchone()[0] == '15:00'


def list_screen():
    seed()
    before = undo.snapshot()
    todo = todo_editor.todo_snapshot(1)
    proposal = todo_editor.prepare_edit(todo, {}, notes='3장까지')
    assert todo_editor.is_small(proposal), proposal.pending
    message, rec = todo_editor.save_now(proposal)
    assert message.startswith('저장했어요.') and '노트 수정' in message and '되돌려줘' not in message, message
    assert db.execute('SELECT notes FROM todo WHERE id=1').fetchone()[0] == '3장까지'
    owner = ctx()
    owner.last_change = rec
    time_proposal = todo_editor.prepare_session_time(todo_editor.todo_snapshot(1), dict(db.execute('SELECT * FROM work_sessions WHERE id=11').fetchone()), '16:00')
    assert todo_editor.is_small(time_proposal)
    big = todo_editor.propose_delete(todo_editor.todo_snapshot(1))
    assert not todo_editor.is_small(big)
    assert todo_editor.undo(owner).startswith('되돌렸어요.')
    assert undo.snapshot() == before


def old_mode_unchanged():
    seed()
    c = AgentContextV26(ui_mode='streamlit')
    r = agent_turn_v26(f'{when()} 오후 5시에 은행 30분 일정 추가해줘', c)
    assert r['status'] == 'awaiting_user_approval', r


def main():
    add_then_undo()
    move_then_undo()
    stale_refused()
    big_changes_still_ask()
    only_last_change()
    list_screen()
    old_mode_unchanged()
    print('undo: ok')


if __name__ == '__main__':
    main()
