"""Chat, TODO list, and approval safety on an isolated synthetic calendar."""
import os
import sys
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')
from agent.controller import AgentContextV26, agent_turn_v26
from database.connection import db


def turn(ctx, text):
    def unexpected_model(messages):
        raise AssertionError('Unexpected model call for an explicit deadline edit')
    with redirect_stdout(StringIO()):
        return agent_turn_v26(text, ctx, client=unexpected_model)


def snapshot():
    return tuple([tuple(r) for r in db.execute(f'SELECT * FROM {table} ORDER BY id')]
                 for table in ('todo', 'work_sessions'))


class Deadlines(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.execute('PRAGMA database_list').fetchone()['file'], '')
        clock = datetime(2026, 12, 2, 12, tzinfo=timezone(timedelta(hours=9)))
        self.enterContext(patch('agent.deadlines.korea_now', return_value=clock))
        self.enterContext(patch('agent.readers.korea_now', return_value=clock))
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
            db.execute('DELETE FROM travel_times')
            db.executemany("""INSERT INTO todo(id,title,domain,deadline,progress,notes,subtasks)
                VALUES(?,?,'Careers','2026-12-15','미진행','보관할 노트','[]')""",
                           [(1, '졸업작품제작'), (2, '면담')])
            db.executemany("""INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location)
                VALUES(?,?,?,? ,60,?)""", [(10, 1, '2026-12-11', '10:00', '작업실'),
                                          (11, 1, '2026-12-14', '10:00', '작업실'),
                                          (12, 1, '2026-12-15', '10:00', '작업실'),
                                          (20, 2, '2026-12-13', '10:00', '학교')])
            db.executemany('INSERT INTO travel_times VALUES(?,?,?)',
                           [('작업실', '학교', 30), ('학교', '작업실', 30)])
        self.ctx = AgentContextV26(ui_mode='streamlit')
        self.before = snapshot()

    def propose(self, text='졸업작품제작 마감일을 13일로 바꿔줘'):
        result = turn(self.ctx, text)
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertEqual(snapshot(), self.before)
        return result['summary']

    def test_chat_multiturn_delegate_approve(self):
        result = turn(self.ctx, '졸업작품제작 마감일 변경해줘')
        self.assertEqual(result['status'], 'needs_information', result)
        summary = self.propose('2026-12-13')
        self.assertIn('2026-12-15 → 2026-12-13', summary)
        self.assertIn('회차 ID:11', summary)
        self.assertIn('회차 ID:12', summary)
        self.assertEqual(turn(self.ctx, '너가 조정해줘')['summary'], summary)
        self.assertEqual(snapshot(), self.before)
        self.assertEqual(turn(self.ctx, '응')['status'], 'committed')
        self.assert_moved()
        after = snapshot()
        self.assertEqual(turn(self.ctx, '응')['status'], 'no_pending')
        self.assertEqual(snapshot(), after)

    def assert_moved(self):
        after = snapshot()
        todos, sessions = (list(rows) for rows in self.before)
        columns = [c[1] for c in db.execute('PRAGMA table_info(todo)')]
        todo = list(todos[0])
        todo[columns.index('deadline')] = '2026-12-13'
        todos[0] = tuple(todo)
        for index, (day, clock) in enumerate([('2026-12-12', '10:00'), ('2026-12-13', '11:30')], 1):
            old = sessions[index]
            sessions[index] = (*old[:2], day, clock, *old[4:])
        self.assertEqual(after, (todos, sessions))

    def test_cancel_one_shot_from_to(self):
        self.propose('졸업작품제작 마감일을 12월 15일에서 13일로 앞당겨 줘')
        self.assertEqual(turn(self.ctx, '취소')['status'], 'cancelled')
        self.assertEqual(turn(self.ctx, '승인')['status'], 'no_pending')
        self.assertEqual(snapshot(), self.before)

    def test_plain_deadline_only(self):
        self.propose('TODO ID:1 마감일을 12월 18일로 변경해줘')
        self.assertNotIn('moves', self.ctx.pending['args'])
        self.assertEqual(turn(self.ctx, '승인')['status'], 'committed')
        self.assertEqual(snapshot()[1], self.before[1])

    def test_fixed_session_and_fixed_parent(self):
        for table, target in [('work_sessions', 11), ('todo', 1)]:
            with self.subTest(table=table), db:
                db.execute(f'UPDATE {table} SET fixed=1 WHERE id=?', (target,))
                before = snapshot()
                result = turn(AgentContextV26(), '졸업작품제작 마감일을 13일로 바꿔줘')
                self.assertIn('고정', result['message'])
                self.assertEqual(snapshot(), before)
                db.execute(f'UPDATE {table} SET fixed=0 WHERE id=?', (target,))

    def test_stale_collision(self):
        self.propose()
        with db:
            db.execute("""INSERT INTO work_sessions(todo_id,work_date,start_time,minutes)
                       VALUES(2,'2026-12-13','11:30',60)""")
        before = snapshot()
        self.assertEqual(turn(self.ctx, '승인')['status'], 'error')
        self.assertEqual(snapshot(), before)

    def test_started_and_no_free_time(self):
        for day, clock in [('2026-12-01', '10:00'), ('2026-12-02', '12:01')]:
            with self.subTest(day=day):
                with db:
                    db.execute('UPDATE todo SET deadline_time=? WHERE id=1', (clock,))
                result = turn(AgentContextV26(), f'졸업작품제작 마감일을 {day}로 바꿔줘')
                self.assertIn('빈 시간', result['message'])
                self.assertEqual(snapshot()[1], self.before[1])
        with db:
            db.execute("UPDATE work_sessions SET work_date='2026-12-02' WHERE id=11")
        result = turn(AgentContextV26(), '졸업작품제작 마감일을 12월 1일로 바꿔줘')
        self.assertIn('이미 시작', result['message'])

    def test_duplicate_titles(self):
        with db:
            db.execute("UPDATE todo SET title='졸업작품제작' WHERE id=2")
        self.before = snapshot()
        pick = turn(self.ctx, '졸업작품제작 마감일을 13일로 바꿔줘')
        self.assertIn('TODO ID:2', pick['message'])
        self.propose('2번')
        self.assertEqual(self.ctx.pending['args']['todo_id'], 2)

    def test_title_ending_in_possessive_particle(self):
        with db:
            db.execute("UPDATE todo SET title='정기 회의' WHERE id=1")
            db.execute("UPDATE todo SET title='정기 회' WHERE id=2")
        self.before = snapshot()
        self.propose('정기 회의 마감일을 13일로 바꿔줘')
        self.assertEqual(self.ctx.pending['args']['todo_id'], 1)

    def test_deadline_clock_and_tightly_packed_day(self):
        # At noon, choosing 12:00 for the final session would leave no room
        # for the first one. The two-hour window must accommodate both.
        with db:
            db.execute('DELETE FROM work_sessions WHERE id=10')
            db.execute("UPDATE work_sessions SET start_time='12:00' WHERE id IN (11,12)")
            db.execute("UPDATE todo SET deadline_time='14:00' WHERE id=1")
        self.before = snapshot()
        self.propose('졸업작품제작 마감일을 12월 2일로 변경해줘')
        self.assertEqual([(m['session_id'], m['time']) for m in self.ctx.pending['args']['moves']],
                         [(11, '12:00'), (12, '13:00')])
        self.assertEqual(turn(self.ctx, '응')['status'], 'committed')

    def test_error_midway_rolls_back_moves(self):
        self.propose()
        with db:
            db.execute("""CREATE TEMP TRIGGER reject_deadline BEFORE UPDATE OF deadline ON todo
                        BEGIN SELECT RAISE(ABORT,'test rollback'); END""")
        try:
            self.assertEqual(turn(self.ctx, '응')['status'], 'error')
            self.assertEqual(snapshot(), self.before)
        finally:
            with db:
                db.execute('DROP TRIGGER reject_deadline')

    def test_stale_new_late_session(self):
        self.propose()
        with db:
            db.execute("""INSERT INTO work_sessions(todo_id,work_date,start_time,minutes)
                       VALUES(1,'2026-12-14','19:00',30)""")
        before = snapshot()
        self.assertEqual(turn(self.ctx, '승인')['status'], 'error')
        self.assertEqual(snapshot(), before)

    def test_streamlit_chat_and_list(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30).run()
        app.chat_input[0].set_value('졸업작품제작 마감일을 13일로 바꿔줘').run()
        self.assertFalse(app.exception)
        # The proposal lists the session that moves with the deadline, without its internal ID.
        self.assertTrue(any('함께 옮겨' in m.value and 'ID' not in m.value for m in app.markdown))
        next(b for b in app.button if b.label == '취소').click().run()
        self.assertEqual(snapshot(), self.before)
        from tests.todo_list_helpers import approve, cancel, open_todo
        app.sidebar.radio[0].set_value('📋 할 일 목록').run()
        for decision in ('no', 'yes'):
            # 12-14 list screen: 수정 → 할 일 정보 → 변경 확인 → review card (승인 / 취소).
            open_todo(app, 1, section='할 일 정보')
            app.date_input(key='todo_1_deadline').set_value(date(2026, 12, 13))
            app.button(key='FormSubmitter:todo_1_form-변경 확인').click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any('함께 옮겨' in w.value and 'ID' not in w.value for w in app.warning))
            self.assertEqual(snapshot(), self.before)
            (approve if decision == 'yes' else cancel)(app, 1)
            self.assertFalse(app.exception)
            if decision == 'no':
                self.assertEqual(snapshot(), self.before)
        self.assert_moved()


if __name__ == '__main__':
    unittest.main(verbosity=2)
