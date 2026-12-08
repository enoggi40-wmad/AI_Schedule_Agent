"""Stage 2 reader: the model's reading is checked by code before anything is proposed.

The model is replaced by fixed readings, so this runs offline. Each case checks what the code does with
a reading: which item it picks, which values it keeps, what it asks, and that nothing is saved before
approval.
"""
from contextlib import closing
from datetime import timedelta
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="understand-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent import understand as u
        from agent.actions import AgentContextV26
        from database.connection import db, korea_now
        from services.plain_text import plain

        today = korea_now().date()
        later = today + timedelta(days=3)  # far enough that no time of day is in the past
        with db:
            db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline) VALUES(?,?,?,?,?,?,?,?)", [
                (1, '졸업 작품 제작', 'Careers', '미진행', 180, '[]', '', ''),
                (2, '교수님 면담', 'Class Study', '미진행', 60, '[]', '', ''),
                (4, '보고서 제출', 'Careers', '미진행', 60, '[]', '', (later + timedelta(days=2)).isoformat())])
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)", [
                (11, 1, later.isoformat(), '20:00', 180), (12, 2, later.isoformat(), '14:00', 60)])

        def sessions():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT id, work_date, start_time, minutes FROM work_sessions ORDER BY id").fetchall()

        before = sessions()

        def turn(text, reading, ctx=None):
            ctx = ctx or AgentContextV26(ui_mode='streamlit')
            view, s_map, t_map = u.build_view(ctx)
            refs = {row['title']: ref for ref, row in {**s_map, **t_map}.items()}
            reading = dict(reading, targets=[refs[name] for name in reading.get('targets', [])])
            u.ask_model = lambda _messages: dict(reading)
            return u.understand_turn(text, ctx), ctx

        day = f"{later.month}월 {later.day}일"
        # 1. A move: the code keeps the clock time the sentence says and proposes; nothing is saved yet.
        result, ctx = turn(f'교수님 면담 {day} 오후 4시로 옮겨줘',
                           {'kind': 'move', 'targets': ['교수님 면담'], 'date': later.isoformat(), 'time': '17:00'})
        assert result['status'] == 'awaiting_user_approval', result
        assert ctx.pending['args'] == {'session_id': 12, 'date': later.isoformat(), 'time': '16:00', 'minutes': 60}
        assert sessions() == before

        # 2. '30분 더' adds to the length; the model's own number is not used.
        result, ctx = turn('졸업 작품 제작 30분 더 할래', {'kind': 'resize', 'targets': ['졸업 작품 제작'], 'minutes': 30})
        assert ctx.pending['args']['minutes'] == 210, ctx.pending

        # 3. An item the user did not name is never changed ('발표 자료' is not '보고서 제출').
        result, ctx = turn('금요일까지 발표 자료 만들어야 해',
                           {'kind': 'deadline', 'targets': ['보고서 제출'], 'date': later.isoformat()})
        assert not ctx.pending or ctx.pending['action'] == 'create_todo', ctx.pending
        assert '보고서' not in str(result), result

        # 4. One candidate and no new time: ask when, with free times, and take the next answer.
        result, ctx = turn('면담 시간 좀 바꿔야 할 것 같은데', {'kind': 'move', 'targets': ['교수님 면담']})
        assert result['status'] == 'needs_information' and '교수님 면담' in result['question'], result
        assert '목록 번호' not in result['question'] and 'ID' not in result['question']
        follow = u.continue_draft('오후 5시', ctx)
        assert follow['status'] == 'awaiting_user_approval', follow
        assert ctx.pending['args']['time'] == '17:00'

        # 5. Overlap: no proposal, free times offered instead.
        result, ctx = turn(f'교수님 면담 {day} 밤 9시로 옮겨줘',
                           {'kind': 'move', 'targets': ['교수님 면담'], 'date': later.isoformat(), 'time': '21:00'})
        assert result['status'] == 'needs_information' and '비어 있는 시간' in result['question'], result
        assert not ctx.pending

        # 6. A deadline moved by days is computed by the code.
        result, ctx = turn('보고서 제출 마감 이틀 미뤄줘', {'kind': 'deadline', 'targets': ['보고서 제출'], 'shift_days': 5})
        assert ctx.pending['args']['changes'] == {'deadline': (later + timedelta(days=4)).isoformat()}, ctx.pending

        # 7. What the app shows has no internal numbers.
        shown = plain("'교수님 면담' 회차 12번: 14:00 → 16:00 / TODO 4번 '보고서 제출' (회차 ID:13)")
        assert '12' not in shown and '13' not in shown and 'TODO' not in shown and '회차' not in shown, shown
        assert sessions() == before
    print('test_understand: PASS')


if __name__ == '__main__':
    main()
