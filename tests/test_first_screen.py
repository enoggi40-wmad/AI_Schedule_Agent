"""12-18 4단계: 할 일이 하나도 없으면 세 탭 모두 시작 안내 하나(짧은 문장 + [AI에게 첫 일정 말하기]), 있으면 숨김."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')

from streamlit.testing.v1 import AppTest
from database.connection import db
from first_screen import FIRST_EXAMPLES

TABS = {'today': '🎯 일정', 'calendar': '🗓️ 캘린더', 'quest': '📋 할 일 목록'}


class FirstScreen(unittest.TestCase):
    def setUp(self):
        with db:
            for table in ('work_sessions', 'selected_pattern_dates', 'todo'):
                db.execute(f'DELETE FROM {table}')

    def app(self, page):
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        app.sidebar.radio[0].set_value(page).run()
        self.assertFalse(app.exception)
        return app

    def test_each_tab_shows_one_start_and_opens_the_chat(self):
        for key, page in TABS.items():
            with self.subTest(key):
                app = self.app(page)
                starts = [b for b in app.button if (b.key or '').startswith('start_chat_')]
                self.assertEqual([b.key for b in starts], [f'start_chat_{key}'])
                self.assertIn('**아직 일정이 없어요**', [m.value for m in app.markdown])
                self.assertFalse(any(m.value.startswith('**먼저 할 일') for m in app.markdown))
                if key == 'today':
                    self.assertFalse(app.info)  # no second empty box under it
                starts[0].click().run()
                self.assertTrue(app.session_state['chat_open'])
                labels = [b.label for b in app.button if (b.key or '').startswith('example_')]
                self.assertEqual(labels, list(FIRST_EXAMPLES))
        app = self.app(TABS['quest'])
        app.button(key='start_place').click().run()
        self.assertEqual(app.session_state['_quest_open_add'], 1)

    def test_hidden_once_there_is_a_todo(self):
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes) "
                       "VALUES(1,'운동','Lifestyle','미진행','','[]',30)")
        for page in TABS.values():
            app = self.app(page)
            self.assertFalse([b for b in app.button if (b.key or '').startswith(('start_chat_', 'start_place'))])
            self.assertNotIn('**아직 일정이 없어요**', [m.value for m in app.markdown])


if __name__ == '__main__':
    unittest.main(verbosity=2)
