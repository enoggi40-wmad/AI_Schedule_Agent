"""Date-scoped TODO editing through the controller and real Streamlit widgets."""
from contextlib import redirect_stdout
from datetime import date, datetime, time, timezone
from io import StringIO
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')
from agent.controller import AgentContextV26, agent_turn_v26
from agent.readers import editable_todos_on
from database.connection import db

DAY = '2026-12-11'


def snapshot():
    return [[tuple(r) for r in db.execute(f'SELECT * FROM {table} ORDER BY rowid')]
            for table in ('todo', 'work_sessions', 'selected_pattern_dates')]


class Picker(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.execute('PRAGMA database_list').fetchone()['file'], '')
        with db:
            for table in ('work_sessions', 'selected_pattern_dates', 'todo'):
                db.execute(f'DELETE FROM {table}')
            db.executemany("""INSERT INTO todo(id,title,schedule_date,deadline,progress,domain)
                           VALUES(?,?,?,?,'미진행','Careers')""", [
                (6, '졸업 작품 제작', '2026-12-08', '2026-12-15'), (9, '졸업 작품 제작', '', DAY),
                (17, '촬영', '', ''), (21, '초안', '', '2026-12-15'), (27, '철야', '', ''),
                (31, '전날 종료', '', ''), (33, '날짜 미정', '', ''), (40, '다음 주 제출', '', '2026-12-18'),
                (51, '종료됨', DAY, DAY), (53, '취소됨', DAY, DAY)])
            db.execute("UPDATE todo SET progress='완료' WHERE id=51")
            db.execute('UPDATE todo SET canceled=1 WHERE id=53')
            db.executemany('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)',
                           [(6, 21, '2026-12-09', '08:00', 25), (11, 9, DAY, '09:00', 40),
                            (12, 9, DAY, '10:00', 20), (13, 27, '2026-12-10', '23:30', 60),
                            (14, 31, '2026-12-10', '23:00', 60)])
            db.execute('INSERT INTO selected_pattern_dates VALUES(17,?)', (DAY,))
        self.ctx = AgentContextV26()
        self.before = snapshot()

    def turn(self, text):
        def no_model(_):
            self.fail(f'Unexpected model call on {text}')
        with redirect_stdout(StringIO()):
            return agent_turn_v26(text, self.ctx, client=no_model)

    def test_date_membership(self):
        self.assertEqual([r['id'] for r in editable_todos_on(DAY)], [6, 9, 17, 21, 27])
        self.assertIn(6, [r['id'] for r in editable_todos_on('2026-12-08')])
        self.assertIn(6, [r['id'] for r in editable_todos_on('2026-12-15')])
        self.assertNotIn(6, [r['id'] for r in editable_todos_on('2026-12-16')])

    def test_screenshot_and_approval(self):
        self.assertEqual(self.turn('아니 Todo목록 보여줘봐봐')['status'], 'answered')
        self.assertIn('날짜', self.turn('수정할거야')['message'])
        self.assertIn('TODO ID:9', self.turn(DAY)['message'])
        self.assertIn('TODO ID 9', self.turn('2번')['message'])
        self.turn('마감일')
        self.assertEqual(self.turn('2026-12-13')['status'], 'awaiting_user_approval')
        self.assertEqual(snapshot(), self.before)
        self.assertEqual(self.turn('승인')['status'], 'committed')
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=9').fetchone()[0], '2026-12-13')
        self.assertEqual(snapshot()[1:], self.before[1:])
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], '2026-12-15')

    def test_empty_invalid_and_repeat_date(self):
        self.turn('수정할 TODO 목록 보여줘')
        self.assertIn('존재하지', self.turn('2026-02-30')['message'])
        self.assertIn('없어', self.turn('2027-07-07')['message'])
        self.turn('TODO ID:6')
        self.assertIsNone(self.ctx.field_edit_draft['selected'])
        self.turn(DAY)
        self.turn('TODO ID:33')
        self.assertIsNone(self.ctx.field_edit_draft['selected'])
        self.turn('2026-12-18')
        self.assertEqual(list(self.ctx.field_edit_draft['candidates']), [40])
        self.assertIsNone(self.ctx.field_edit_draft['selected'])
        self.assertEqual(self.turn('취소')['status'], 'cancelled')
        self.assertEqual(snapshot(), self.before)

    def test_stale_membership(self):
        self.turn(DAY + ' TODO 수정')
        with db:
            db.execute('DELETE FROM selected_pattern_dates WHERE todo_id=17')
        result = self.turn('TODO ID:17')
        self.assertIn('바뀌어서', result['message'])
        self.assertNotIn(17, self.ctx.field_edit_draft['candidates'])
        self.assertIsNone(self.ctx.pending)

    def test_session_edit_stays_separate(self):
        self.turn(DAY + ' TODO 수정')
        self.turn('회차 ID:11 수정')
        self.assertEqual(self.ctx.field_edit_draft['kind'], 'session')
        self.assertEqual(self.ctx.field_edit_draft['selected'], 11)
        self.assertEqual(snapshot(), self.before)

    def app(self):
        from streamlit.testing.v1 import AppTest
        return AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30).run()

    def click(self, app, label):
        next(b for b in app.button if b.label == label).click().run()
        self.assertFalse(app.exception)

    def test_streamlit_tap_date_item_field_approve(self):
        app = self.app()
        self.assertFalse({'날짜로 TODO 수정', '날짜에서 선택', '전체 할 일에서 선택'} & {b.label for b in app.button})
        app.chat_input[0].set_value('Todo수정').run()
        self.assertEqual(app.sidebar.radio[0].value, '🎯 일정')
        self.assertIn('전체 할 일에서 선택', [b.label for b in app.button])
        self.click(app, '날짜에서 선택')
        self.assertEqual(app.sidebar.radio[0].value, '🗓️ 캘린더')
        self.assertEqual(app.radio(key='cal_scope').value, '날짜별')
        app.date_input(key='calendar_month').set_value(date(2026, 12, 1)).run()
        app.button(key='cal_day_2026-12-15').click().run()
        self.assertIn('마감', app.button(key='cal_todo_6').label)
        app.button(key='cal_todo_6').click().run()
        self.click(app, '마감일 수정')
        next(d for d in app.date_input if d.label == '새 마감일').set_value(date(2026, 12, 13))
        self.click(app, '변경 제안 보기')
        self.assertEqual(snapshot(), self.before)
        self.click(app, '승인')
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], '2026-12-13')
        self.assertEqual(snapshot()[1:], self.before[1:])

    def test_streamlit_many_and_cancel(self):
        with db:
            db.execute("INSERT INTO todo(id,title,deadline,progress) VALUES(77,'자료 조사',?,'미진행')", (DAY,))
        before = snapshot()
        app = self.app()
        app.chat_input[0].set_value(DAY + ' 수정할 TODO 목록 보여줘').run()
        self.click(app, '날짜에서 선택')
        self.assertEqual(len(app.selectbox[0].options), 6)
        app.selectbox[0].select(77).run()
        self.click(app, '할 일 정보 수정')
        app.text_input(key='todo_77_title').set_value('새 자료 조사')
        self.click(app, '변경 제안 보기')
        self.click(app, '취소')
        self.assertEqual(snapshot(), before)
        self.click(app, '할 일 정보 수정')
        app.text_input(key='todo_77_title').set_value('새 자료 조사')
        self.click(app, '변경 제안 보기')
        self.click(app, '승인')
        self.assertEqual(tuple(db.execute('SELECT title,domain FROM todo WHERE id=77').fetchone()), ('새 자료 조사', None))

    def test_calendar_single_occurrence(self):
        # session_valid checks the current date on both preview and approval.
        self.enterContext(patch('services.legacy.korea_now', return_value=datetime(2026, 12, 2, tzinfo=timezone.utc)))
        app = self.app()
        app.sidebar.radio[0].set_value('🗓️ 캘린더').run()
        app.date_input(key='calendar_month').set_value(date.fromisoformat(DAY)).run()
        self.assertIn('진행 기간', app.button(key='cal_todo_6').label)
        self.assertIn('전날부터', app.button(key='cal_todo_27').label)
        app.button(key='cal_todo_9').click().run()
        app.button(key='cal_session_12').click().run()
        app.time_input[0].set_value(time(14, 15))
        self.click(app, '변경 제안 보기')
        self.assertEqual(snapshot(), self.before)
        self.click(app, '승인')
        after = snapshot()
        self.assertEqual(after[0], self.before[0])
        self.assertEqual(after[2], self.before[2])
        self.assertEqual([s[0] for s in after[1] if s not in self.before[1]], [12])
        self.assertEqual(db.execute('SELECT start_time FROM work_sessions WHERE id=12').fetchone()[0], '14:15')

    def test_calendar_deadline_with_late_session(self):
        now = datetime(2026, 12, 2, tzinfo=timezone.utc)
        self.enterContext(patch('agent.deadlines.korea_now', return_value=now))
        with db:
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) "
                       "VALUES(55,6,'2026-12-15','09:00',30)")
        before = snapshot()
        app = self.app()
        app.chat_input[0].set_value('2026-12-15 TODO 수정').run()
        self.click(app, '날짜에서 선택')
        for approved in (False, True):
            app.button(key='cal_day_2026-12-15').click().run()
            app.button(key='cal_todo_6').click().run()
            self.click(app, '마감일 수정')
            next(d for d in app.date_input if d.label == '새 마감일').set_value(date(2026, 12, 13))
            self.click(app, '변경 제안 보기')
            self.assertTrue(any('회차 ID:55' in m.value and '2026-12-13 09:00' in m.value for m in app.markdown))
            self.assertEqual(snapshot(), before)
            if approved:
                self.click(app, '승인')
            else:
                app.button(key='cal_day_2026-12-10').click().run()
                self.assertNotIn('승인', [b.label for b in app.button])
        after = snapshot()
        self.assertEqual([r[0] for r in after[0] if r not in before[0]], [6])
        self.assertEqual([r[0] for r in after[1] if r not in before[1]], [55])
        self.assertEqual(after[2], before[2])
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], '2026-12-13')
        self.assertEqual(db.execute('SELECT work_date FROM work_sessions WHERE id=55').fetchone()[0], '2026-12-13')

    def test_calendar_undated_and_stale_approval(self):
        app = self.app()
        app.chat_input[0].set_value('투두 편집해줘').run()
        self.click(app, '전체 할 일에서 선택')
        self.assertEqual(app.radio(key='cal_scope').value, '전체 TODO 목록')
        self.assertEqual(snapshot(), self.before)
        app.selectbox(key='cal_pick').select(33).run()
        self.click(app, '마감일 수정')
        next(d for d in app.date_input if d.label == '새 마감일').set_value(date(2026, 12, 15))
        self.click(app, '변경 제안 보기')
        with db:
            db.execute("UPDATE todo SET notes='다른 화면에서 작성' WHERE id=33")
        before_approval = snapshot()
        self.click(app, '승인')
        self.assertEqual(snapshot(), before_approval)
        self.assertTrue(app.error)

    def test_ordinary_list_keeps_edit_controls_hidden(self):
        with db:
            db.execute('UPDATE todo SET canceled=1 WHERE id!=6')
        before = snapshot()
        app = self.app()
        app.chat_input[0].set_value('TODO 목록 보여줘').run()
        self.assertFalse({'날짜로 TODO 수정', '날짜에서 선택', '전체 할 일에서 선택', '1. 졸업 작품 제작'}
                         & {b.label for b in app.button})
        app.chat_input[0].set_value('1번 TODO 수정').run()
        self.assertIn('수정할 항목', [s.label for s in app.selectbox])  # 오늘 screen has its own selectbox
        self.assertEqual(snapshot(), before)

    def test_calendar_tab_without_legacy_api_export(self):
        from agent import api
        app = self.app()
        with patch.dict(vars(api)):
            vars(api).pop('editable_todos_on', None)
            app.sidebar.radio[0].set_value('🗓️ 캘린더').run()
            self.assertFalse(app.exception)
            app.date_input(key='calendar_month').set_value(date.fromisoformat(DAY)).run()
            self.assertIn('진행 기간', app.button(key='cal_todo_6').label)
            self.assertIn('전날부터', app.button(key='cal_todo_27').label)
        self.assertEqual(snapshot(), self.before)

    def test_scope_exits_on_cancel_read_or_reset(self):
        app = self.app()
        for action in ('취소', 'TODO 목록 보여줘', '새 채팅'):
            app.chat_input[0].set_value('할 일 수정해줘').run()
            self.assertIn('전체 할 일에서 선택', [b.label for b in app.button])
            if action == '새 채팅':
                self.click(app, action)
            else:
                app.chat_input[0].set_value(action).run()
            self.assertFalse(app.exception)
            self.assertFalse({'날짜에서 선택', '전체 할 일에서 선택'} & {b.label for b in app.button})
            self.assertEqual(app.sidebar.radio[0].value, '🎯 일정')
            self.assertEqual(snapshot(), self.before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
