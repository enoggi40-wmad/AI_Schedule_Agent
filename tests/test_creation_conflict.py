"""One-day registration collisions through chat with a private SQLite connection."""
from datetime import timedelta
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0')

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from agent.creation_conflict import MOVE_EXISTING, NEW_TIME
from database.connection import db, korea_now

DAY = korea_now().date() + timedelta(days=7)
NEXT = DAY + timedelta(days=1)


def snapshot():
    return {name: [dict(row) for row in db.execute(f'SELECT * FROM {name} ORDER BY rowid')]
            for name in ('todo', 'work_sessions', 'travel_times', 'selected_pattern_dates')}


class DayConflict(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.execute('PRAGMA database_list').fetchone()['file'], '')
        with db:
            for table in ('work_sessions', 'selected_pattern_dates', 'todo', 'travel_times'):
                db.execute(f'DELETE FROM {table}')
            db.execute("INSERT INTO todo(id,title,deadline,progress,domain) VALUES(42,'졸업 작품 제작',?,'진행 중','Careers')",
                       (str(NEXT),))
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,42,?,'20:00',60)",
                           ((61, str(DAY)), (62, str(NEXT))))
        self.ctx = AgentContextV26(ui_mode='streamlit')
        self.before = snapshot()

    def turn(self, text):
        return agent_turn_v26(text, self.ctx, client=lambda _: self.fail(f'Unexpected model call for {text}'))

    def start(self):
        result = self.turn(f'{DAY} 오후 8시에 동아리 회식 2시간 일정 추가해줘')
        self.assertEqual(result['status'], 'needs_information')
        self.assertIn('겹쳐', result['question'])

    def preview(self):
        self.start()
        self.turn(MOVE_EXISTING)
        self.assertIn('22:00', self.ctx.draft['conflict']['choices'])
        p = self.turn('22:00')
        self.assertEqual(p['status'], 'awaiting_user_approval')
        # 12-15 B단계: the moved session is named by title, day and time, not by its ID.
        self.assertNotIn('ID', p['summary'])
        self.assertIn('기존 일정 ‘졸업 작품 제작’', p['summary'])
        self.assertIn('20:00–21:00)은 22:00–23:00에 하도록 옮기고', p['summary'])
        self.assertIn('동아리 회식', p['summary'])

    def test_photo_three_turns_one_approval(self):
        now = korea_now().replace(year=DAY.year, month=DAY.month, day=DAY.day, hour=11)
        for name in ('agent.readers.korea_now', 'services.legacy.korea_now', 'agent.creation_conflict.korea_now'):
            self.enterContext(patch(name, return_value=now))
        for message in ('오늘 동아리 회식 일정 추가', '오후 8시', '2시간'):
            self.assertEqual(self.turn(message)['status'], 'needs_information')
        self.assertEqual(self.ctx.draft['conflict']['original']['id'], 61)
        self.turn(MOVE_EXISTING)
        self.assertIn('22:00', self.ctx.draft['conflict']['choices'])
        self.turn('22:00')
        self.assertEqual(snapshot(), self.before)
        self.assertEqual(self.turn('승인')['status'], 'committed')
        after = snapshot()
        self.assertEqual(after['todo'][:-1], self.before['todo'])
        self.assertEqual(after['todo'][-1]['title'], '동아리 회식')
        self.assertEqual(after['work_sessions'][:2],
                         [self.before['work_sessions'][0] | {'start_time': '22:00'}, self.before['work_sessions'][1]])
        new = after['work_sessions'][-1]
        self.assertEqual((new['todo_id'], new['work_date'], new['start_time'], new['minutes']),
                         (after['todo'][-1]['id'], str(DAY), '20:00', 120))
        self.turn('승인')
        self.assertEqual(snapshot(), after)

    def test_change_new_time_only(self):
        self.start()
        self.turn(NEW_TIME)
        self.assertIn('21:00', self.ctx.draft['conflict']['choices'])
        self.turn('오후 9시')
        self.assertNotIn('conflict_move', self.ctx.pending)
        self.assertEqual(snapshot(), self.before)
        self.assertEqual(self.turn('승인')['status'], 'committed')
        self.assertEqual(snapshot()['work_sessions'][:2], self.before['work_sessions'])

    def test_cancel_at_each_step(self):
        for answers in ((), (MOVE_EXISTING,), (MOVE_EXISTING, '22:00'), (NEW_TIME,)):
            with self.subTest(answers=answers):
                self.start()
                for text in answers:
                    self.turn(text)
                self.assertEqual(self.turn('취소')['status'], 'cancelled')
                self.assertEqual(snapshot(), self.before)
                self.assertIsNone(self.ctx.draft)
                self.assertIsNone(self.ctx.pending)

    def test_reject_overlapping_typed_time(self):
        self.start()
        self.turn(MOVE_EXISTING)
        self.assertEqual(self.turn('21:30')['status'], 'needs_information')
        self.assertIsNone(self.ctx.pending)
        self.assertEqual(self.turn('응')['status'], 'needs_information')
        self.assertEqual(snapshot(), self.before)

    def test_fixed_and_multiple_blockers(self):
        with db:
            db.execute("UPDATE todo SET fixed='1' WHERE id=42")
        self.start()
        self.assertIn('고정', self.ctx.draft['conflict']['blocked'])
        self.turn(MOVE_EXISTING)
        self.assertEqual(self.ctx.draft['conflict']['stage'], 'choose')
        self.turn('취소')
        with db:
            db.execute("UPDATE todo SET fixed='0' WHERE id=42")
            db.execute("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(42,?,'21:15',30)", (str(DAY),))
        self.start()
        self.assertIn('여러 회차', self.ctx.draft['conflict']['blocked'])
        self.assertIsNone(self.ctx.pending)

    def test_changed_target_at_approval(self):
        self.preview()
        with db:
            db.execute("UPDATE work_sessions SET start_time='20:15' WHERE id=61")
        changed = snapshot()
        self.assertEqual(self.turn('승인')['status'], 'error')
        self.assertEqual(snapshot(), changed)

    def test_collision_appearing_after_preview(self):
        self.preview()
        with db:
            db.execute("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(42,?,'22:30',30)", (str(DAY),))
        changed = snapshot()
        self.assertEqual(self.turn('승인')['status'], 'error')
        self.assertEqual(snapshot(), changed)

    def test_failed_insert_rolls_back_move(self):
        self.preview()
        db.execute("CREATE TEMP TRIGGER fail_insert BEFORE INSERT ON todo BEGIN SELECT RAISE(ABORT,'test failure'); END")
        try:
            self.assertEqual(self.turn('승인')['status'], 'error')
            self.assertEqual(snapshot(), self.before)
        finally:
            db.execute('DROP TRIGGER fail_insert')

    def test_revision_keeps_only_necessary_move(self):
        self.preview()
        self.turn('Relationship')
        self.assertEqual(self.ctx.pending['conflict_move']['original']['id'], 61)
        self.turn('분류를 Careers로 바꿔줘')
        self.assertEqual(self.ctx.pending['conflict_move']['time'], '22:00')
        self.turn('정정')
        self.turn('시작 시각')
        self.turn('23:00')
        self.assertNotIn('conflict_move', self.ctx.pending)
        self.assertNotIn('회차 ID 61', self.ctx.pending['summary'])
        self.assertEqual(self.turn('승인')['status'], 'committed')
        self.assertEqual(snapshot()['work_sessions'][:2], self.before['work_sessions'])

    def test_deadline_and_travel_constrain_suggestions(self):
        with db:
            db.execute("UPDATE todo SET deadline=?,deadline_time='21:15' WHERE id=42", (str(DAY),))
        self.start()
        self.turn(MOVE_EXISTING)
        self.assertNotIn('22:00', self.ctx.draft['conflict']['choices'])
        self.assertEqual(self.turn('22:00')['status'], 'needs_information')
        self.turn('취소')
        with db:
            db.execute("UPDATE todo SET deadline_time='23:59' WHERE id=42")
            db.execute("UPDATE work_sessions SET location='학교' WHERE id=61")
            db.execute("INSERT INTO travel_times VALUES('식당','학교',30)")
        self.start()
        self.turn(NEW_TIME)
        self.turn('23:00')
        self.turn('정정')
        self.turn('장소')
        self.turn('식당')
        self.turn('정정')
        self.turn('시작 시각')
        self.turn('20:00')
        self.turn(MOVE_EXISTING)
        self.assertNotIn('22:00', self.ctx.draft['conflict']['choices'])
        self.assertEqual(self.turn('22:30')['status'], 'awaiting_user_approval')

    def test_new_date_belongs_only_to_new_todo(self):
        self.start()
        self.turn(MOVE_EXISTING)
        self.assertEqual(self.turn(f'{NEXT} 22:00')['status'], 'needs_information')
        self.assertIsNone(self.ctx.pending)
        self.turn(NEW_TIME)
        self.assertEqual(self.turn(f'{NEXT} 22:00')['status'], 'awaiting_user_approval')
        self.assertEqual(self.ctx.pending['args']['date'], str(NEXT))
        self.assertNotIn('conflict_move', self.ctx.pending)
        self.assertEqual(snapshot(), self.before)

    def test_direct_new_time_or_independent_request(self):
        self.start()
        self.turn('23:10')
        self.assertNotIn('conflict_move', self.ctx.pending)
        self.turn('취소')
        self.start()
        self.turn(MOVE_EXISTING)
        self.turn('TODO 목록 보여줘')
        self.assertIsNone(self.ctx.draft)
        self.assertIsNone(self.ctx.pending)
        self.assertEqual(snapshot(), self.before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
