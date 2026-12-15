"""2단계(12-15): 새 일정이 겹칠 때 세 가지 선택과 일정 화면의 '일정이 겹쳐요!'.

[겹쳐도 그대로 저장] / [새 일정 시간 바꾸기] / [기존 일정 시간 바꾸기]. 하루 일정과 여러 날 일정이 같다.
기존 일정은 저절로 옮기지 않는다. 임시 DB만 쓴다.
"""
from datetime import timedelta
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'overlap.sqlite'), TODO_AGENT_DEBUG='0')

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from agent.creation_conflict import KEEP_BOTH, MOVE_EXISTING, NEW_TIME
from database.connection import db, korea_now
from services.overlaps import overlap_pairs, overlap_text

DAY = korea_now().date() + timedelta(days=7)
NEXT = DAY + timedelta(days=1)


def words(day):
    return f'{day.month}월 {day.day}일'


def sessions(title):
    return [tuple(row) for row in db.execute(
        'SELECT s.work_date, s.start_time, s.minutes FROM work_sessions s JOIN todo t ON t.id=s.todo_id '
        'WHERE t.title=? ORDER BY s.work_date', (title,))]


class Overlap(unittest.TestCase):
    def setUp(self):
        with db:
            for table in ('work_sessions', 'todo'):
                db.execute(f'DELETE FROM {table}')
            db.execute("INSERT INTO todo(id,title,progress,domain,minutes,subtasks,notes) "
                       "VALUES(1,'데이터 베이스 공부','미진행','Class Study',150,'[]','')")
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,1,?,'15:00',150)",
                           ((11, str(DAY)), (12, str(NEXT))))
        self.ctx = AgentContextV26(ui_mode='streamlit')

    def turn(self, text):
        return agent_turn_v26(text, self.ctx, client=lambda _: self.fail(f'model call for {text}'))

    def ask_single(self):
        result = self.turn(f'{words(DAY)} 오후 4시에 동아리 회의 1시간 일정 추가해줘')
        self.assertEqual(result['status'], 'needs_information', result)
        self.assertTrue(result['question'].startswith('그 시간에 ‘데이터 베이스 공부’(15:00–17:30)이 있어서 겹쳐요.'),
                        result['question'])
        self.assertIn('겹쳐도 그대로 저장할까요, 새 일정 시간을 바꿀까요, 기존 일정 시간을 바꿀까요?', result['question'])

    def test_single_keep_both(self):
        self.ask_single()
        result = self.turn(KEEP_BOTH)
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertIn('겹치는 일정: ‘데이터 베이스 공부’', self.ctx.pending['summary'])
        self.assertEqual(sessions('데이터 베이스 공부')[0], (str(DAY), '15:00', 150))
        done = self.turn('응')
        self.assertEqual(done['status'], 'committed', done)
        self.assertEqual(sessions('동아리 회의'), [(str(DAY), '16:00', 60)])
        self.assertEqual(sessions('데이터 베이스 공부')[0], (str(DAY), '15:00', 150), 'the old one is not moved')
        # The screen check: these two overlap; touching ends do not.
        rows = [dict(r) for r in db.execute('SELECT * FROM work_sessions WHERE work_date=?', (str(DAY),))]
        pairs = overlap_pairs(rows)
        self.assertEqual(len(pairs), 1)
        text = overlap_text(pairs, {1: '데이터 베이스 공부', 2: '동아리 회의'} | {
            r['id']: r['title'] for r in db.execute('SELECT id,title FROM todo')})
        self.assertTrue(text.startswith('일정이 겹쳐요! ‘데이터 베이스 공부’ 15:00–17:30 · ‘동아리 회의’ 16:00–17:00'), text)
        with db:
            db.execute("UPDATE work_sessions SET start_time='17:30' WHERE work_date=? AND todo_id!=1", (str(DAY),))
        rows = [dict(r) for r in db.execute('SELECT * FROM work_sessions WHERE work_date=?', (str(DAY),))]
        self.assertEqual(overlap_pairs(rows), [], 'gone once the overlap is gone')

    def test_single_new_time_and_old_time(self):
        self.ask_single()
        result = self.turn(NEW_TIME)
        self.assertIn('새 일정 ‘동아리 회의’를 몇 시로 바꿀까요?', result.get('question') or result['message'])
        self.assertTrue(self.ctx.draft['conflict']['choices'], result)
        self.ctx = AgentContextV26(ui_mode='streamlit')
        self.ask_single()
        result = self.turn(MOVE_EXISTING)
        self.assertIn('기존 일정 ‘데이터 베이스 공부’를 몇 시로 바꿀까요?', result.get('question') or result['message'])

    def test_multi_day_keep_both(self):
        result = self.turn(f'{words(DAY)}부터 {words(NEXT)}까지 매일 운동 일정 추가해줘 오후 4시부터 5시까지')
        self.assertEqual(result['status'], 'needs_information', result)
        self.assertIn('그 시간에 ‘데이터 베이스 공부’(15:00–17:30)이 있어서 겹쳐요.', result['question'])
        self.assertIn('기존 일정 시간을 바꿀까요?', result['question'])
        result = self.turn(KEEP_BOTH)
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertTrue(self.ctx.pending['args'].get('allow_overlap'))
        self.assertEqual(self.turn('응')['status'], 'committed')
        self.assertEqual(sessions('운동'), [(str(DAY), '16:00', 60), (str(NEXT), '16:00', 60)])
        self.assertEqual(sessions('데이터 베이스 공부'), [(str(DAY), '15:00', 150), (str(NEXT), '15:00', 150)])

    def test_multi_day_new_time(self):
        self.turn(f'{words(DAY)}부터 {words(NEXT)}까지 매일 운동 일정 추가해줘 오후 4시부터 5시까지')
        result = self.turn(NEW_TIME)
        self.assertIn('‘운동’을 매일 몇 시에 시작할까요?', result['question'])
        choices = self.ctx.repeat_draft['time_choices']
        self.assertTrue(choices, result)
        result = self.turn(choices[0])
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertEqual(self.ctx.pending['args']['time'], choices[0])

    def test_multi_day_move_existing(self):
        self.turn(f'{words(DAY)}부터 {words(NEXT)}까지 매일 운동 일정 추가해줘 오후 4시부터 5시까지')
        result = self.turn(MOVE_EXISTING)
        self.assertIn('기존 일정 ‘데이터 베이스 공부’', result['question'])
        self.assertIn('몇 시로 바꿀까요?', result['question'])
        clock = self.ctx.repeat_draft['time_choices'][0]
        result = self.turn(clock)
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertEqual(self.ctx.pending['action'], 'reschedule_session')
        self.assertEqual(self.ctx.pending['args']['time'], clock)


if __name__ == '__main__':
    unittest.main(verbosity=2)
