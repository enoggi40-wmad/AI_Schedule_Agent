"""Exercise pending-create edits via normal chat turns and actual Streamlit controls."""
from datetime import date, timedelta
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')
from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from agent.registration_edit import CREATE_FIELDS, LABELS
from database.connection import db, korea_now

DAY = (korea_now().date() + timedelta(days=7)).isoformat()
NEXT = (date.fromisoformat(DAY) + timedelta(days=2)).isoformat()
CREATE = f'{DAY} 오후 6시에 동아리 회의 60분 일정 추가해줘'


class RegistrationEdit(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.execute('PRAGMA database_list').fetchone()['file'], '')
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
        self.ctx = AgentContextV26(ui_mode='streamlit')

    def turn(self, text):
        return agent_turn_v26(text, self.ctx, client=lambda _: self.fail('Unexpected model call'))

    def count(self):
        return tuple(db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ('todo', 'work_sessions'))

    def test_direct_correction_and_single_approval(self):
        self.turn(CREATE)
        original = self.ctx.pending['args'].copy()
        result = self.turn('Lifestyle이 아니라 Career야')
        self.assertIn('Lifestyle → Careers', result['summary'])
        self.assertEqual(self.ctx.pending['args'], original | {'domain': 'Careers'})
        self.assertEqual(self.count(), (0, 0))
        self.assertEqual(self.turn('응')['status'], 'committed')
        # The next yes answers the existing checklist offer; it must never insert again.
        self.assertNotEqual(self.turn('응')['status'], 'committed')
        self.assertEqual(self.count(), (1, 1))
        self.assertEqual(tuple(db.execute('SELECT title,domain FROM todo').fetchone()), ('동아리 회의', 'Careers'))

    def test_choose_category_then_yes_and_cancel(self):
        self.turn(CREATE)
        self.turn('분류 바꿀거야')
        self.assertEqual(self.ctx.registration_question['field'], 'domain')
        self.assertEqual(self.turn('응')['status'], 'needs_information')
        self.assertEqual(self.turn('커리어')['status'], 'awaiting_user_approval')
        self.assertEqual(self.turn('취소')['status'], 'cancelled')
        self.assertEqual(self.count(), (0, 0))

    def test_revise_every_create_field(self):
        self.turn(CREATE)
        expected = self.ctx.pending['args'].copy()
        values = {'title': '운동 30분 일정', 'domain': 'Relationship', 'date': NEXT, 'time': '19:30',
                  'minutes': 35, 'deadline': NEXT, 'deadline_time': '23:00', 'content': '내일 15시 90분',
                  'location': '302호', 'project': '12월 모임', 'fixed': True}
        self.assertEqual(set(values), set(CREATE_FIELDS['create_todo']))
        for field, new in values.items():
            with self.subTest(field=field):
                self.turn('정정')
                self.turn(LABELS[field])
                result = self.turn('고정' if new is True else str(new))
                self.assertEqual(result['status'], 'awaiting_user_approval')
                expected[field] = new
                self.assertEqual(self.ctx.pending['args'], expected)
                self.assertEqual(self.count(), (0, 0))
        self.turn('승인')
        todo = db.execute('SELECT * FROM todo').fetchone()
        for field in values.keys() - {'date', 'time', 'fixed'}:
            self.assertEqual(todo[field], values[field])
        self.assertEqual(tuple(db.execute('SELECT work_date,start_time,minutes,location,fixed FROM work_sessions').fetchone()),
                         (NEXT, '19:30', 35, '302호', 1))

    def test_invalid_revision_preserves_preview(self):
        self.turn(CREATE)
        original = self.ctx.pending['args'].copy()
        self.turn('정정')
        self.turn('마감일')
        self.assertEqual(self.turn('2000-01-01')['status'], 'needs_information')
        self.assertEqual(self.turn('승인')['status'], 'needs_information')
        self.assertEqual(self.ctx.pending['args'], original)
        self.assertEqual(self.turn('초안으로 돌아가기')['status'], 'awaiting_user_approval')
        self.assertEqual(self.count(), (0, 0))

    def test_undated_draft_collects_only_missing_session_fields(self):
        self.turn('독서 일정 추가해줘')
        self.turn('시간 없이 TODO로만')
        self.turn('Lifestyle')
        self.assertEqual(self.ctx.pending['args']['date'], '')
        self.turn('정정')
        self.turn('수행 날짜')
        self.turn(DAY)
        self.assertEqual(self.ctx.registration_question['field'], 'time')
        self.turn('오후 4시')
        self.assertEqual(self.ctx.registration_question['field'], 'minutes')
        self.assertEqual(self.turn('30분')['status'], 'awaiting_user_approval')
        self.assertEqual(self.count(), (0, 0))
        self.turn('응')
        self.assertEqual(tuple(db.execute('SELECT work_date,start_time,minutes FROM work_sessions').fetchone()),
                         (DAY, '16:00', 30))

    def test_recurring_dates_rebuilt(self):
        self.turn(f'{DAY}부터 {NEXT}까지 매일 오후 6시에 독서 30분 일정 추가해줘')
        if not self.ctx.pending:
            self.turn('Lifestyle')
        self.assertEqual(self.ctx.pending['action'], 'create_recurring_todo')
        self.turn('정정')
        self.turn('반복 종료일')
        self.assertEqual(self.turn(DAY)['status'], 'awaiting_user_approval')
        self.assertEqual(self.ctx.pending['args']['dates'], [DAY])
        self.assertEqual(self.count(), (0, 0))
        self.turn('승인')
        self.assertEqual(self.count(), (1, 1))

    def test_new_request_discards_incomplete_revision(self):
        self.turn(CREATE)
        self.turn('정정')
        self.turn('제목')
        self.turn('TODO 목록 보여줘')
        self.assertIsNone(self.ctx.pending)
        self.assertIsNone(self.ctx.registration_question)
        self.assertEqual(self.turn('응')['status'], 'no_pending')
        self.assertEqual(self.count(), (0, 0))

    def test_conflict_rechecked_at_approval(self):
        self.turn(CREATE)
        self.turn('분류를 Career로 바꿔줘')
        self.assertEqual(self.ctx.pending['args']['domain'], 'Careers')
        with db:
            db.execute("INSERT INTO todo(id,title) VALUES(42,'먼저 확정된 회의')")
            db.execute("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(42,?,'18:15',30)", (DAY,))
        self.assertEqual(self.turn('승인')['status'], 'error')
        self.assertEqual(self.count(), (1, 1))
        self.assertEqual(db.execute('SELECT id FROM todo').fetchone()[0], 42)

    def test_clear_optional_text_and_keep_schedule(self):
        self.turn(CREATE)
        original = self.ctx.pending['args'].copy()
        for value in ('305호', ''):
            self.turn('정정')
            self.turn('장소')
            result = agent_turn_v26(value, self.ctx, registration_value=True)
            self.assertEqual(result['status'], 'awaiting_user_approval')
            self.assertEqual(self.ctx.pending['args'], original | {'location': value})
        self.assertEqual(self.count(), (0, 0))

    def test_streamlit_clicks_repeated_revision_and_approval(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30).run()
        def click(label):
            next(b for b in app.button if b.label == label).click().run()
            self.assertFalse(app.exception)
        def buttons():
            # UI 2·3단계: the tab bar, 새 채팅, the ◀ ▶ day buttons and the AI open/close buttons are always there; only the proposal's buttons count here.
            # 12-18: with no to-do yet the 일정 screen also has [AI에게 첫 일정 말하기] (drawn above the chat in the same run).
            return [b.label for b in app.main.button
                    if not (b.key or '').startswith(('tab_', 'new_chat', 'day_', 'ai_', 'start_'))]
        app.chat_input[0].set_value(CREATE).run()
        for label, value in [('분류', 'Careers'), ('내용', '계정 삭제 신청 30분')]:
            self.assertEqual(buttons(), ['승인', '정정', '취소'])
            click('정정')
            self.assertNotIn('승인', buttons())
            menu = app.selectbox[0]
            self.assertEqual(menu.options, [LABELS[k] for k in CREATE_FIELDS['create_todo']])
            menu.select(label).run()
            if label == '분류':
                app.selectbox[0].select(value)
            else:
                app.text_area[0].set_value(value)
            click('초안에 반영')
            self.assertEqual(self.count(), (0, 0))
        self.assertEqual(buttons(), ['승인', '정정', '취소'])
        click('승인')
        self.assertEqual(tuple(db.execute('SELECT domain,content FROM todo').fetchone()), ('Careers', '계정 삭제 신청 30분'))
        self.assertEqual(self.count(), (1, 1))


if __name__ == '__main__':
    unittest.main(verbosity=2)
