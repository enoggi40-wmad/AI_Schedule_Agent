"""Offline smoke test for the final laptop package. Runs with its own temporary DB."""
import contextlib
import io
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

fd, path = tempfile.mkstemp(prefix='agent_final_', suffix='.db')
os.close(fd)
os.environ['TODO_AGENT_DB_PATH'] = path
os.environ['TODO_AGENT_DEBUG'] = '0'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database.connection import db, korea_now
from agent.controller import AgentContextV26, agent_turn_v26


def turn(text, ctx):
    def no_ollama(_):
        raise AssertionError('This flow should not call Ollama')
    with contextlib.redirect_stdout(io.StringIO()):
        return agent_turn_v26(text, ctx, client=no_ollama)


def add_todo(title, domain):
    cursor = db.execute(
        "INSERT INTO todo(title,domain,progress,canceled,minutes) VALUES(?,?, '미진행',0,240)",
        (title, domain)
    )
    return cursor.lastrowid


def add_session(tid, day, t, minutes):
    db.execute(
        'INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,0)',
        (tid, day, t, minutes, '')
    )

try:
    first = (korea_now().date() + timedelta(days=1)).isoformat()
    second = (korea_now().date() + timedelta(days=2)).isoformat()
    graduation = add_todo('졸업작품 제작', 'Careers')
    exercise = add_todo('운동 일정', 'Lifestyle')
    add_session(graduation, first, '21:00', 240)
    add_session(graduation, second, '21:00', 240)
    add_session(exercise, first, '16:00', 60)
    db.commit()

    ctx = AgentContextV26()
    response = turn('졸업 작품 일정 수정해줘 16:00 시작으로', ctx)
    assert response['status'] == 'needs_information', response
    assert '운동' in response['message'], response
    assert ctx.pending is None
    response = turn('21:00', ctx)
    assert response['status'] == 'awaiting_user_approval', response
    assert ctx.pending['action'] == 'reschedule_plan', ctx.pending
    assert len(ctx.pending['args']['edits']) == 3
    assert db.execute('SELECT start_time FROM work_sessions WHERE todo_id=?', (graduation,)).fetchone()[0] == '21:00'
    response = turn('응', ctx)
    assert response['status'] == 'committed', response
    times = db.execute('SELECT todo_id, start_time FROM work_sessions ORDER BY todo_id, work_date').fetchall()
    assert [(r['todo_id'], r['start_time']) for r in times] == [
        (graduation, '16:00'), (graduation, '16:00'), (exercise, '21:00')
    ], times

    # A separate request for an ordinary recurring task should not change existing records.
    ctx2 = AgentContextV26()
    response = turn('졸업작품 제작할거야', ctx2)
    assert ctx2.pending is None
    assert db.execute('SELECT COUNT(*) FROM work_sessions').fetchone()[0] == 3
    print('PASS: natural-language bulk reschedule, conflict resolution, atomic approval, DB verification')
finally:
    db.close()
    os.unlink(path)
