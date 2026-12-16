"""UI 9단계(12-16): 캘린더 — 날짜를 누르면 오른쪽에서 밀려 나오는 그날 일정(폰·PC 같음), 한 줄 카드, [저장] 후 [되돌리기]."""
from datetime import time, timedelta
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1', TODO_AGENT_UNDO='1')

from streamlit.testing.v1 import AppTest
from database.connection import db, korea_now

CALENDAR = '🗓️ 캘린더'
HIDDEN = '.st-key-cal_panel{display:none}'


class CalendarPanel(unittest.TestCase):
    def setUp(self):
        self.day = korea_now().date() + timedelta(days=3)
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
            db.execute("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes) "
                       "VALUES(5,'운동','Lifestyle','미진행','','[]',30)")
            db.execute("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes,deadline) "
                       "VALUES(6,'보고서','Careers','미진행','','[]',60,?)", (self.day.isoformat(),))
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(51,5,?,'10:00',30)",
                       (self.day.isoformat(),))

    def app(self):
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        app.sidebar.radio[0].set_value(CALENDAR).run()
        self.assertFalse(app.exception)
        return app

    def hidden(self, app):
        return any(HIDDEN in m.value for m in app.markdown)

    def test_tap_date_opens_panel_with_one_line_cards(self):
        app = self.app()
        self.assertTrue(self.hidden(app))  # closed until a date is tapped (phone and PC)
        self.assertNotIn('캘린더', [t.value for t in app.title])
        app.button(key=f'cal_day_{self.day}').click().run()
        self.assertFalse(self.hidden(app))
        self.assertTrue(app.session_state['_cal_panel'])
        week = '월화수목금토일'[self.day.weekday()]
        self.assertIn(f'{self.day.month}월 {self.day.day}일({week})', [h.value for h in app.subheader])
        labels = [e.label for e in app.expander]
        self.assertIn('10:00\\~10:30 **운동**', labels)
        self.assertIn('마감 **보고서**', labels)
        app.button(key='cal_panel_close').click().run()
        self.assertTrue(self.hidden(app))
        # The month arrows change the month without opening the panel.
        app.button(key=f'cal_day_{self.day}').click().run()
        app.button(key='cal_next').click().run()
        self.assertTrue(self.hidden(app))
        self.assertNotIn('변경 제안 보기', [b.label for b in app.button])
        self.assertNotIn('다른 날짜로 이동', [e.label for e in app.expander])

    def test_time_saves_at_once_then_undo(self):
        before = dict(db.execute('SELECT * FROM work_sessions WHERE id=51').fetchone())
        app = self.app()
        app.button(key=f'cal_day_{self.day}').click().run()
        app.button(key='cal_todo_5').click().run()
        app.button(key='cal_session_51').click().run()
        app.time_input[0].set_value(time(11, 0))
        next(b for b in app.button if b.label == '저장').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(db.execute('SELECT start_time FROM work_sessions WHERE id=51').fetchone()[0], '11:00')
        self.assertNotIn('승인', [b.label for b in app.button])
        next(b for b in app.button if b.label == '되돌리기').click().run()
        self.assertEqual(dict(db.execute('SELECT * FROM work_sessions WHERE id=51').fetchone()), before)

    def test_deadline_still_asks(self):
        app = self.app()
        app.button(key=f'cal_day_{self.day}').click().run()
        app.button(key='cal_todo_6').click().run()
        next(b for b in app.button if b.label == '마감일 수정').click().run()
        next(d for d in app.date_input if d.label == '새 마감일').set_value(self.day + timedelta(days=1))
        next(b for b in app.button if b.label == '확인').click().run()
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], self.day.isoformat())
        self.assertTrue(any('이렇게 바꿀까요?' in m.value for m in app.markdown))
        next(b for b in app.button if b.label == '승인').click().run()
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0],
                         (self.day + timedelta(days=1)).isoformat())


if __name__ == '__main__':
    unittest.main(verbosity=2)
