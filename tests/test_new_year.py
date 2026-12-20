"""12-20: 연말에 말한 1월 날짜와 해를 넘는 기간. 시계를 2026-12-20으로 고정하고 임시 DB만 쓴다."""
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'new_year.sqlite'), TODO_AGENT_DEBUG='0',
                  TODO_AGENT_NOW='2026-12-20T16:00')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent import readers  # noqa: E402
from agent.actions import AgentContextV26, _stage_delete_range  # noqa: E402
from agent.controller import _user_range, agent_turn_v26  # noqa: E402
from database.connection import db  # noqa: E402


class NewYear(unittest.TestCase):
    def setUp(self):
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')

    def test_year_of_a_day(self):
        self.assertEqual(readers._date('1월 3일'), '2027-01-03')
        self.assertEqual(readers._date('1/3'), '2027-01-03')
        self.assertEqual(readers._date('2026년 1월 3일'), '2026-01-03')
        self.assertEqual(readers._date('12월 19일'), '2026-12-19')  # yesterday stays yesterday
        self.assertEqual(readers._date('10월 5일'), '2026-10-05')
        with patch.object(readers, '_now_date', lambda: date(2027, 1, 5)):
            self.assertEqual(readers._date('1월 3일'), '2027-01-03')

    def test_ranges(self):
        for text, want in (('12월 30일부터 1월 2일까지', ('2026-12-30', '2027-01-02')),
                           ('12월 30일 ~ 2일', ('2026-12-30', '2027-01-02')),
                           ('1월 5일부터 1월 7일까지', ('2027-01-05', '2027-01-07')),
                           ('10월 30일부터 11월 2일까지', ('2026-10-30', '2026-11-02'))):
            self.assertEqual(_user_range(text), want, text)
        with self.assertRaises(readers.AgentError):
            _user_range('12월 5일부터 11월 3일까지')  # a slip, not an eleven-month range

    def test_single_schedule_in_january(self):
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('1월 3일 오후 3시에 은행 30분 일정 추가해줘', ctx)
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertEqual(agent_turn_v26('응', ctx)['status'], 'committed')
        self.assertEqual(db.execute('SELECT work_date FROM work_sessions').fetchone()[0], '2027-01-03')

    def test_repeat_then_delete_over_new_year(self):
        ctx = AgentContextV26(ui_mode='streamlit')
        agent_turn_v26('12월 30일부터 1월 2일까지 매일 운동 일정 추가해줘 저녁 7시부터 8시 반까지', ctx)
        self.assertEqual(agent_turn_v26('응', ctx)['status'], 'committed')
        days = [row[0] for row in db.execute('SELECT work_date FROM work_sessions ORDER BY work_date')]
        self.assertEqual(days, ['2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02'])
        ctx = AgentContextV26(ui_mode='streamlit')
        ctx.last_user_text = '12월 31일부터 1월 1일까지 일정 삭제해줘'
        # What the model's tool call does: its dates are checked against the dates the user said.
        result = _stage_delete_range({'start_date': '2026-12-31', 'end_date': '2027-01-01'}, ctx)
        self.assertEqual(result['status'], 'awaiting_user_approval', result)
        self.assertEqual(agent_turn_v26('응', ctx)['status'], 'committed')
        days = [row[0] for row in db.execute('SELECT work_date FROM work_sessions ORDER BY work_date')]
        self.assertEqual(days, ['2026-12-30', '2027-01-02'])


if __name__ == '__main__':
    unittest.main()
