"""Saved TODO attribute edits through Streamlit and the shared approval transaction."""
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
from datetime import time, timedelta
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')

from streamlit.testing.v1 import AppTest
from agent import todo_editor as editor
from agent.daily_range import day_text
from agent.readers import AgentError
from database.connection import db, korea_now
from tests.todo_list_helpers import approve, cancel, open_todo


class ListAttributes(unittest.TestCase):
    def setUp(self):
        self.first = korea_now().date() + timedelta(days=7)
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
            db.executemany("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes,start_time) "
                           "VALUES(?,?,'Careers','진행 중','초안','[]',30,'10:00')",
                           [(41, '작품'), (42, '자료 조사'), (43, '발표')])
            db.execute("UPDATE todo SET work_pattern='매일', daily_minutes=30 WHERE id=42")
            self.add(61, 41, 0)
            self.add(62, 41, 1)
            self.add(71, 42, 0, '13:00')
            self.add(73, 42, 2, '15:00')

    def day(self, offset):
        return (self.first + timedelta(days=offset)).isoformat()

    def add(self, sid, tid, offset, clock='10:00'):
        db.execute('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,30)',
                   (sid, tid, self.day(offset), clock))

    def todo(self, tid=41):
        return dict(db.execute('SELECT * FROM todo WHERE id=?', (tid,)).fetchone())

    def snapshot(self):
        return [[dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY id')]
                for table in ('todo', 'work_sessions')]

    def app(self):
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30).run()
        app.sidebar.radio[0].set_value('📋 할 일 목록').run()
        self.assertFalse(app.exception)
        return app

    def test_info_preview_cancel_approve_and_reopen(self):
        app = self.app()
        original = self.snapshot()
        # 12-14 list screen: the panel opens on 보기; 수정 → '할 일 정보' shows the form, submitted with 변경 확인.
        save = 'FormSubmitter:todo_41_form-변경 확인'
        def fill():
            open_todo(app, 41, section='할 일 정보')
            app.text_area(key='todo_41_content').set_value('자료 검토')
            app.text_input(key='todo_41_project').set_value('졸업')
            app.text_input(key='todo_41_location').set_value('교실')
            app.number_input(key='todo_41_minutes').set_value(50)
            app.time_input(key='todo_41_start_time').set_value(time(9, 5))
            app.date_input(key='todo_41_deadline').set_value(self.first + timedelta(days=5))
            app.time_input(key='todo_41_deadline_time').set_value(time(16, 25))
            app.checkbox(key='todo_41_fixed').check()
            app.button(key=save).click().run()
            self.assertFalse(app.exception)
            self.assertIn('16:25', app.warning[-1].value)
            self.assertEqual(self.snapshot(), original)
        fill()
        cancel(app, 41)
        self.assertEqual(self.snapshot(), original)
        fill()
        approve(app, 41)
        self.assertFalse(app.exception)
        expected = original[0][0] | dict(content='자료 검토', project='졸업', location='교실', minutes=50,
            start_time='09:05', deadline=self.day(5), deadline_time='16:25', fixed='1')
        self.assertEqual(self.snapshot(), [[expected, *original[0][1:]], original[1]])
        self.assertEqual(open_todo(self.app(), 41, section='할 일 정보').text_input(key='todo_41_project').value, '졸업')

    def test_ui_selects_and_changes_one_session(self):
        before = self.snapshot()
        app = open_todo(self.app(), 41, section='수행 일정')
        # 12-14: the picker starts on the nearest upcoming session (61) instead of empty.
        self.assertEqual(app.selectbox(key='todo_41_schedule_pick').value, 61)
        app.selectbox(key='todo_41_schedule_pick').select(62).run()
        base = 'todo_41_schedule_62'
        app.date_input(key=base+'_date').set_value(self.first + timedelta(days=4))
        app.time_input(key=base+'_time').set_value(time(18, 15))
        app.number_input(key=base+'_minutes').set_value(75)
        app.text_input(key=base+'_location').set_value('강의실')
        app.checkbox(key=base+'_fixed').check()
        app.button(key='FormSubmitter:'+base+'-변경 확인').click().run()
        self.assertFalse(app.exception)
        # Session 62 is the one a day after the first, at 10:00; the screen names it by date and time, not by ID.
        from agent.actions import _day_word
        self.assertIn(f"‘작품’을 {_day_word(self.day(1))} 10:00", app.warning[-1].value)
        self.assertNotIn('62', app.warning[-1].value.replace(self.day(1), '').replace(self.day(4), ''))
        self.assertEqual(self.snapshot(), before)
        approve(app, 41)
        expected = before[1][1] | dict(work_date=self.day(4), start_time='18:15', minutes=75, location='강의실', fixed=1)
        self.assertEqual(self.snapshot(), [before[0], [before[1][0], expected, *before[1][2:]]])

    def test_ui_range_shrink_extend_and_preserve_inner_exceptions(self):
        app = open_todo(self.app(), 41)
        self.assertNotIn('반복 기간', app.radio(key='todo_41_section').options)
        open_todo(app, 42, section='반복 기간')
        before = self.snapshot()
        app.date_input(key='todo_42_schedule_last').set_value(self.first + timedelta(days=3))
        app.button(key='FormSubmitter:todo_42_schedule_range-반복 기간 변경 제안').click().run()
        self.assertFalse(app.exception)
        self.assertIn(f"더해요 · {day_text(self.day(3))} 10:00", app.warning[-1].value)
        self.assertEqual(self.snapshot(), before)
        approve(app, 42)
        rows = editor.schedule_rows(42)
        self.assertEqual(rows[:-1], before[1][2:])
        self.assertEqual([r['work_date'] for r in rows], [self.day(n) for n in (0, 2, 3)])
        p = editor.prepare_range(self.todo(42), rows, self.day(2), self.day(3))
        self.assertIn(f'빼요 · {day_text(self.day(0))} 13:00', p.pending['summary'])
        self.assertNotIn('ID', p.pending['summary'])
        editor.confirm(p)
        self.assertEqual(editor.schedule_rows(42), rows[1:])
        self.assertEqual(self.snapshot()[0], before[0])

    def first_proposal(self):
        return editor.prepare_schedule(self.todo(43), None, self.day(5), '16:30', 45, '서재', True)

    def test_first_session_and_duplicate_approval(self):
        before = self.snapshot()
        p = self.first_proposal()
        self.assertEqual(self.snapshot(), before)
        editor.confirm(p)
        saved = self.snapshot()
        self.assertEqual(saved[0], before[0])
        self.assertEqual(saved[1][:-1], before[1])
        self.assertEqual([saved[1][-1][k] for k in ('todo_id', 'work_date', 'start_time', 'minutes', 'location', 'fixed')],
                         [43, self.day(5), '16:30', 45, '서재', 1])
        with self.assertRaises(AgentError):
            editor.confirm(p)
        self.assertEqual(self.snapshot(), saved)

    def test_another_first_session_arrives_before_approval(self):
        p = self.first_proposal()
        with db:
            self.add(89, 43, 5, '17:30')
        before = self.snapshot()
        with self.assertRaisesRegex(AgentError, '바뀌었어'):
            editor.confirm(p)
        self.assertEqual(self.snapshot(), before)

    def test_fixed_parent_and_explicit_occurrence_unlock(self):
        with db:
            db.execute("UPDATE todo SET fixed='1' WHERE id=41")
            db.execute('UPDATE work_sessions SET fixed=1 WHERE id=61')
        row = editor.schedule_rows(41)[0]
        def move(fixed):
            return editor.prepare_schedule(self.todo(), row, self.day(0), '08:00', 30, '', fixed)
        with self.assertRaisesRegex(AgentError, '고정'):
            move(False)
        editor.confirm(editor.prepare_edit(self.todo(), {'fixed': False}))
        with self.assertRaisesRegex(AgentError, '고정'):
            move(True)
        editor.confirm(move(False))
        self.assertEqual(editor.schedule_rows(41)[0], row | {'start_time': '08:00', 'fixed': 0})

    def test_late_conflict_and_stale_target(self):
        row = editor.schedule_rows(41)[0]
        p = editor.prepare_schedule(self.todo(), row, self.day(3), '11:00', 30, '', False)
        with db:
            self.add(88, 43, 3, '11:00')
        before = self.snapshot()
        with self.assertRaisesRegex(AgentError, '충돌'):
            editor.confirm(p)
        self.assertEqual(self.snapshot(), before)
        p = editor.prepare_schedule(self.todo(), row, self.day(3), '12:00', 30, '', False)
        with db:
            db.execute("UPDATE work_sessions SET location='다른 수정' WHERE id=61")
        before = self.snapshot()
        with self.assertRaisesRegex(AgentError, '변경'):
            editor.confirm(p)
        self.assertEqual(self.snapshot(), before)

    def test_range_protects_fixed_past_and_newly_added_occurrence(self):
        todo = self.todo(42)
        def shorten():
            return editor.prepare_range(todo, editor.schedule_rows(42), self.day(2), self.day(3))
        with db:
            db.execute('UPDATE work_sessions SET fixed=1 WHERE id=71')
        with self.assertRaisesRegex(AgentError, '고정'):
            shorten()
        with db:
            db.execute('UPDATE work_sessions SET fixed=0,work_date=? WHERE id=71', (self.day(-10),))
        # A session that already happened stays as a record; the new period only trims what is ahead.
        past = shorten()
        self.assertEqual([r['id'] for r in past.pending['args']['plan']['kept']], [71])
        self.assertEqual(past.pending['args']['plan']['removed'], [])
        self.assertIn(f'그대로 둬요 · {day_text(self.day(-10))} 일정 1개', past.pending['summary'])
        with db:
            db.execute('UPDATE work_sessions SET work_date=? WHERE id=71', (self.day(0),))
        p = shorten()
        with db:
            self.add(89, 42, 1, '08:30')
        before = self.snapshot()
        with self.assertRaisesRegex(AgentError, '바뀌었어'):
            editor.confirm(p)
        self.assertEqual(self.snapshot(), before)

    def test_range_conflict_and_failed_insert_roll_back_all_removals(self):
        todo = self.todo(42)
        rows = editor.schedule_rows(42)
        p = editor.prepare_range(todo, rows, self.day(2), self.day(4))
        with db:
            self.add(88, 43, 4)
        before = self.snapshot()
        with self.assertRaisesRegex(AgentError, '겹쳐'):
            editor.confirm(p)
        self.assertEqual(self.snapshot(), before)
        with db:
            db.execute('DELETE FROM work_sessions WHERE id=88')
        p = editor.prepare_range(todo, rows, self.day(2), self.day(4))
        before = self.snapshot()
        with db:
            db.execute("CREATE TEMP TRIGGER skip_add BEFORE INSERT ON work_sessions "
                       "WHEN NEW.todo_id=42 BEGIN SELECT RAISE(IGNORE); END")
        try:
            with self.assertRaisesRegex(AgentError, '되돌렸어'):
                editor.confirm(p)
            self.assertEqual(self.snapshot(), before)
        finally:
            db.execute('DROP TRIGGER skip_add')

    def test_legacy_empty_values_and_deadline_validation(self):
        with db:
            db.execute("UPDATE todo SET deadline='날짜 미정', content=NULL, start_time='10:00:00' WHERE id=41")
        app = open_todo(self.app(), 41, section='할 일 정보')
        before = self.todo()
        app.text_area(key='todo_41_notes').set_value('새 메모')
        app.button(key='FormSubmitter:todo_41_form-변경 확인').click().run()
        self.assertFalse(app.exception)
        # 12-14: every list edit, a note too, is shown for approval first; old values stay until then.
        self.assertEqual(self.todo(), before)
        approve(app, 41)
        self.assertFalse(app.exception)
        self.assertEqual(self.todo(), before | {'notes': '새 메모'})
        with self.assertRaisesRegex(AgentError, '마감일'):
            editor.prepare_edit(self.todo(), {'deadline_time': '12:00'})
        with self.assertRaisesRegex(AgentError, '마감일'):
            editor.prepare_edit(self.todo(43), {'deadline_time': '12:00'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
