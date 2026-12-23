"""12-20: right after a schedule is saved at once, its time can be corrected in one sentence.

Reported dialogue: '내일 9시부터 12시야.' asked for the length again, and '승인' after the saved change
answered '지금 저장할 변경 내용이 없어요'. Throwaway database; the model must not be asked.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ['TODO_AGENT_DB_PATH'] = str(Path(tempfile.mkdtemp(prefix='fix-')) / 'test.sqlite')
os.environ['TODO_AGENT_DEBUG'] = '0'
os.environ['TODO_AGENT_NOW'] = '2026-12-20T22:00'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent import understand  # noqa: E402
from agent.actions import AgentContextV26  # noqa: E402
from agent.controller import agent_turn_v26  # noqa: E402
from database.connection import db  # noqa: E402


def no_model(*_args, **_kwargs):
    raise AssertionError('the model must not be asked here')


class FixAfterSave(unittest.TestCase):
    def setUp(self):
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
        self.ctx = AgentContextV26(ui_mode='streamlit', undo_mode=True)
        result = self.talk('내일 일정 추가해줘.', '모바일 UI UX 수업', '공부', '1번')
        self.assertEqual(result['status'], 'committed')
        self.assertEqual(self.saved(), ('2026-12-21', '09:00', 60))

    def talk(self, *turns):
        for text in turns:
            result = agent_turn_v26(text, self.ctx, client=no_model)
        return result

    def saved(self):
        rows = db.execute('SELECT work_date, start_time, minutes FROM work_sessions').fetchall()
        self.assertEqual(len(rows), 1)
        return tuple(rows[0])

    def test_reported_dialogue(self):
        result = self.talk('내일 9시부터 12시야.')
        self.assertEqual(result['status'], 'committed')
        self.assertEqual(self.saved(), ('2026-12-21', '09:00', 180))
        for said in ('승인', '응', '확인'):
            result = self.talk(said)
            self.assertIn('이미 저장했어요. ‘모바일 UI UX 수업’ 내일 09:00–12:00', result['message'], said)
        result = self.talk('되돌려줘')
        self.assertIn('지금 시간: 내일 09:00–10:00', result['message'])
        self.assertEqual(self.saved(), ('2026-12-21', '09:00', 60))

    def test_other_wordings(self):
        for said, expected in (('9시~12시로 해줘', ('2026-12-21', '09:00', 180)),
                               ('12시까지야', ('2026-12-21', '09:00', 180)),
                               ('아니 11시 반까지', ('2026-12-21', '09:00', 150)),
                               ('3시간짜리야', ('2026-12-21', '09:00', 180)),
                               ('2시간이야', ('2026-12-21', '09:00', 120)),
                               ('오후 2시부터 4시까지로 바꿔줘', ('2026-12-21', '14:00', 120)),
                               ('1시부터 3시야', ('2026-12-21', '13:00', 120)),
                               ('모레 9시부터 12시야', ('2026-12-22', '09:00', 180))):
            with self.subTest(said=said):
                self.setUp()
                self.assertEqual(self.talk(said)['status'], 'committed')
                self.assertEqual(self.saved(), expected)

    def test_approval_right_after_adding(self):
        self.assertIn('이미 저장했어요.', self.talk('승인')['message'])
        self.assertEqual(self.saved(), ('2026-12-21', '09:00', 60))

    def test_sentences_about_something_else_are_left_alone(self):
        row = {'work_date': '2026-12-21', 'start_time': '09:00', 'minutes': 60}
        for text in ('내일 9시부터 12시까지 영어 공부 추가해줘', '노트: 12시까지야', '금요일까지 제출이야', '내일 일정 뭐야',
                     '운동 9시부터 12시로 바꿔줘', '1시간 뒤에 알려줘'):
            self.assertIsNone(understand.time_fix(text, row), text)

    def test_model_reading_resize_with_both_ends(self):
        read = understand._checked({'kind': 'resize', 'targets': ['s1']}, '수업 내일 9시부터 12시야')
        self.assertEqual((read['kind'], read['time'], read['span_minutes']), ('move', '09:00', 180))


if __name__ == '__main__':
    unittest.main()
