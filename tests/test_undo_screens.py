"""6단계(12-15): 화면에서 작은 변경은 바로 저장되고 [되돌리기] 한 번으로 정확히 원래대로 돌아간다 (채팅, 할 일 목록)."""
from datetime import timedelta
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1', TODO_AGENT_UNDO='1')

from streamlit.testing.v1 import AppTest
from database.connection import db, korea_now
from tests.todo_list_helpers import open_todo


class UndoScreens(unittest.TestCase):
    def setUp(self):
        self.first = korea_now().date() + timedelta(days=7)
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
            db.execute("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes,start_time) "
                       "VALUES(41,'작품','Careers','진행 중','초안','[]',30,'10:00')")
            db.execute('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(61,41,?,?,30)',
                       (self.first.isoformat(), '10:00'))

    def snapshot(self):
        return [[dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY id')]
                for table in ('todo', 'work_sessions')]

    def undo_button(self, app):
        return next(b for b in app.button if b.label == '되돌리기')

    def test_chat_add_saves_then_undo(self):
        before = self.snapshot()
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        day = self.first + timedelta(days=1)
        app.chat_input[0].set_value(f'{day.month}월 {day.day}일 오후 3시에 은행 30분 일정 추가해줘').run()
        self.assertFalse(app.exception)
        self.assertEqual(len(self.snapshot()[0]), 2)  # saved without 승인
        labels = [b.label for b in app.button]
        self.assertNotIn('승인', labels)
        self.assertIn('되돌리기', labels)
        self.assertTrue(any('추가했어요' in m.markdown[0].value for m in app.chat_message if m.markdown), labels)
        self.undo_button(app).click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn('되돌리기', [b.label for b in app.button])
        self.assertTrue(any('되돌렸어요' in m.markdown[0].value for m in app.chat_message if m.markdown))

    def test_list_note_saves_then_undo(self):
        before = self.snapshot()
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        app.sidebar.radio[0].set_value('📋 할 일 목록').run()
        open_todo(app, 41, section='할 일 정보')
        app.text_area(key='todo_41_content').set_value('자료 검토')
        app.button(key='FormSubmitter:todo_41_form-변경 확인').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.snapshot()[0][0]['content'], '자료 검토')  # saved without 승인
        self.assertTrue(any('저장했어요' in s.value or '바꿨어요' in s.value for s in app.success))
        self.undo_button(app).click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(any('되돌렸어요' in s.value for s in app.success))

    def test_list_delete_still_asks(self):
        before = self.snapshot()
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        app.sidebar.radio[0].set_value('📋 할 일 목록').run()
        open_todo(app, 41, mode='view')
        app.button(key='todo_41_delete_ask').click().run()
        app.radio(key='todo_41_scope').set_value('할 일 전체').run()
        app.button(key='todo_41_remove_all').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.snapshot(), before)
        self.assertIn('삭제 승인', [b.label for b in app.button])


if __name__ == '__main__':
    unittest.main(verbosity=2)
