"""Offline regression tests for v27.1 hotfix. Never touches the user's DB."""
import contextlib
import io
import os
import tempfile
import sys
from datetime import timedelta
from pathlib import Path

fd, path = tempfile.mkstemp(prefix='v27_hotfix_', suffix='.db')
os.close(fd)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['TODO_AGENT_DB_PATH'] = path
os.environ['TODO_AGENT_DEBUG'] = '0'

from agent.controller import AgentContextV26, agent_turn_v26
from database.connection import db, korea_now


def turn(text, ctx):
    # If the direct path works, Ollama should never be invoked.
    def unavailable(_messages):
        raise AssertionError('Ollama should not be called for a clear reschedule request')
    with contextlib.redirect_stdout(io.StringIO()):
        return agent_turn_v26(text, ctx, client=unavailable)


def add(title, day, start, minutes=60, fixed=0):
    cur = db.execute("INSERT INTO todo(title,domain,progress,minutes,canceled,fixed) VALUES(?, 'Lifestyle', '미진행', ?, 0, 0)", (title, minutes))
    todo_id = cur.lastrowid
    sid = db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,fixed) VALUES(?,?,?,?,?)',
                     (todo_id, day, start, minutes, fixed)).lastrowid
    db.commit()
    return sid


day = (korea_now().date() + timedelta(days=1)).isoformat()
sid = add('운동 일정', day, '18:00')
ctx = AgentContextV26()
r = turn('내일 운동일정 수정해줘 오후 9시로', ctx)
assert r['status'] == 'awaiting_user_approval', r
assert ctx.pending['action'] == 'reschedule_session'
assert ctx.pending['args']['session_id'] == sid
assert ctx.pending['args']['time'] == '21:00'
assert db.execute('SELECT start_time FROM work_sessions WHERE id=?', (sid,)).fetchone()[0] == '18:00'
r = turn('응', ctx)
assert r['status'] == 'committed', r
assert db.execute('SELECT start_time FROM work_sessions WHERE id=?', (sid,)).fetchone()[0] == '21:00'

# Cancel should not write.
ctx = AgentContextV26()
r = turn('내일 운동 일정 오후 8시로 변경해줘', ctx)
assert r['status'] == 'awaiting_user_approval'
r = turn('취소', ctx)
assert r['status'] == 'cancelled'
assert db.execute('SELECT start_time FROM work_sessions WHERE id=?', (sid,)).fetchone()[0] == '21:00'

# Multiple matching sessions: no guessing, no pending write.
sid2 = add('운동', day, '17:00', 30)
ctx = AgentContextV26()
r = turn('내일 운동 일정 오후 10시로 수정해줘', ctx)
assert r['status'] == 'needs_information', r
assert ctx.pending is None

# A specific different title remains uniquely identifiable.
other = add('알고리즘 공부', day, '20:00', 60)
ctx = AgentContextV26()
r = turn('내일 알고리즘 공부를 오후 6시로 변경해줘', ctx)
assert r['status'] == 'awaiting_user_approval', r
assert ctx.pending['args']['session_id'] == other

# Collision at approval time must fail and preserve original session.
# A separate session appears between preview and approval.
blocking = add('저녁 식사', day, '18:00', 60)
r = turn('응', ctx)
assert r['status'] == 'error', r
assert db.execute('SELECT start_time FROM work_sessions WHERE id=?', (other,)).fetchone()[0] == '20:00'

# Ambiguous 9시 must not become 09:00 or 21:00.
ctx = AgentContextV26()
r = turn('내일 알고리즘 공부를 9시로 변경해줘', ctx)
assert r['status'] == 'needs_information' and ctx.pending is None, r

# Streamlit widget key must only be set before radio instantiation.
source = (Path(__file__).resolve().parents[1] / 'app.py').read_text(encoding='utf-8')
assert source.index("st.session_state['active_page'] = requested_page") < source.index('st.sidebar.radio(')
assert "st.session_state.active_page = '🗓️ 캘린더'" not in source

print('PASS: v27.1 hotfix tests (unique edit, approval, cancellation, ambiguity, collision, Streamlit navigation)')
db.close()
os.unlink(path)
