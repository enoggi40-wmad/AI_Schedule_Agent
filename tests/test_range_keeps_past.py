"""반복 기간 (12-08 대화): moving the start later keeps past sessions as records and trims only what is ahead.

Before, '반복 시작일 12월 11일' on a daily TODO that began 12월 1일 failed with
'이미 시작했거나 고정된 회차 ID 7를 기간에서 제외할 수 없어.'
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
    with tempfile.TemporaryDirectory(prefix="range-past-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent import todo_editor as editor
        from agent.daily_range import day_text
        from agent.readers import AgentError
        from database.connection import db, korea_now

        today = korea_now().date()
        iso = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,daily_minutes,start_time,work_pattern,"
                       "periodicity,subtasks,notes,deadline,fixed) "
                       "VALUES(6,'졸업 작품 제작','Careers','진행 중',180,180,'20:00','매일','반복','[]','',?,'0')",
                       (iso(5),))
            days = [*range(-7, -1), *range(1, 6)]  # a week already over, then five days ahead
            db.executemany("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,fixed) VALUES(6,?,?,180,0)",
                           [(iso(n), '20:00') for n in days])

        def stored():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT * FROM work_sessions ORDER BY id").fetchall()

        todo = dict(db.execute('SELECT * FROM todo WHERE id=6').fetchone())
        before = stored()
        proposal = editor.prepare_range(todo, editor.schedule_rows(6), iso(3), iso(5))
        plan = proposal.pending['args']['plan']
        assert [r['work_date'] for r in plan['kept']] == [iso(n) for n in range(-7, -1)], plan['kept']
        assert [r['work_date'] for r in plan['removed']] == [iso(1), iso(2)], plan['removed']
        assert plan['added'] == [], plan['added']
        summary = proposal.pending['summary']
        assert summary.startswith(f'‘졸업 작품 제작’ 반복 기간을 {day_text(iso(3))} ~ {day_text(iso(5))}로 바꿔요.'), summary
        assert f'그대로 둬요 · {day_text(iso(-7))} ~ {day_text(iso(-2))} 일정 6개는' in summary, summary
        assert f'빼요 · {day_text(iso(1))} 20:00, {day_text(iso(2))} 20:00' in summary, summary
        assert 'ID' not in summary and '회차' not in summary, summary
        assert stored() == before, 'a proposal wrote to the database'

        result = editor.confirm(proposal)
        assert 'ID' not in result['message'], result
        left = [row['work_date'] for row in editor.schedule_rows(6)]
        assert left == [*(iso(n) for n in range(-7, -1)), iso(3), iso(4), iso(5)], left
        # The calendar's day list follows: no '진행 기간' on the days taken out, still there on its own days.
        from agent.readers import editable_todos_on
        listed = lambda n: 6 in [r['id'] for r in editable_todos_on(iso(n))]  # noqa: E731
        assert not any(listed(n) for n in (-1, 0, 1, 2)), [n for n in (-1, 0, 1, 2) if listed(n)]
        assert all(listed(n) for n in (-7, 3, 4, 5))

        # A fixed session still ahead is not dropped silently: a plain sentence, no ID.
        with db:
            db.execute('UPDATE work_sessions SET fixed=1 WHERE todo_id=6 AND work_date=?', (iso(3),))
        todo = dict(db.execute('SELECT * FROM todo WHERE id=6').fetchone())
        try:
            editor.prepare_range(todo, editor.schedule_rows(6), iso(4), iso(5))
        except AgentError as exc:
            message = str(exc)
        else:
            raise AssertionError('a fixed session was dropped')
        assert message == (f'{day_text(iso(3))} 20:00 일정은 고정돼 있어서 기간에서 뺄 수 없어요. '
                           '수행 일정에서 고정을 먼저 풀어 주세요.'), message

        # Only past days left outside: nothing changes, and the answer says why.
        with db:
            db.execute('UPDATE work_sessions SET fixed=0 WHERE todo_id=6')
        todo = dict(db.execute('SELECT * FROM todo WHERE id=6').fetchone())
        try:
            editor.prepare_range(todo, editor.schedule_rows(6), iso(3), iso(5))
        except AgentError as exc:
            assert str(exc) == '바뀌는 일정이 없어요. 이미 지난 일정은 기록으로 그대로 남아요.', exc
        else:
            raise AssertionError('expected no change')

        print('range keeps past test passed: past kept as records, future trimmed, no write before approval')


if __name__ == "__main__":
    main()
