"""12-20: the category question shows 공부·진로·일·생활·사람·관계, so those words must answer it.

Reported dialogue: '내일 일정 추가할 거예요.' → '모바일 UI/UX 수업.' → '공부' got "이해하지 못했어요".
Runs on a throwaway database; the model is replaced by a function that fails the test when called.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ['TODO_AGENT_DB_PATH'] = str(Path(tempfile.mkdtemp(prefix='category-')) / 'test.sqlite')
os.environ['TODO_AGENT_DEBUG'] = '0'
os.environ['TODO_AGENT_NOW'] = '2026-12-16T10:00'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.actions import AgentContextV26, _BARE_REQUEST  # noqa: E402
from agent.controller import agent_turn_v26  # noqa: E402
from database.connection import db  # noqa: E402


def no_model(*_args, **_kwargs):
    raise AssertionError('the model must not be asked here')


class CategoryAnswer(unittest.TestCase):
    def setUp(self):
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
        self.ctx = AgentContextV26(ui_mode='streamlit')

    def talk(self, *turns):
        for text in turns:
            result = agent_turn_v26(text, self.ctx, client=no_model)
        return result

    def ask(self):
        result = self.talk('내일 일정 추가할 거예요.', '모바일 UI/UX 수업.')
        self.assertIn('어느 분류에 넣을까?', result['question'])

    def test_reported_dialogue_is_saved(self):
        self.ask()
        result = self.talk('공부')
        self.assertIn('언제가 좋을까요', result['question'])
        result = self.talk('3시', '1시간')
        self.assertEqual(result['status'], 'awaiting_user_approval')
        self.talk('응')
        row = db.execute('SELECT t.title, t.domain, s.work_date, s.start_time, s.minutes '
                         'FROM todo t JOIN work_sessions s ON s.todo_id=t.id').fetchone()
        self.assertEqual(tuple(row), ('모바일 UI/UX 수업', 'Class Study', '2026-12-17', '15:00', 60))

    def test_every_category_and_wording(self):
        for said, domain in (('공부', 'Class Study'), ('진로·일', 'Careers'), ('생활', 'Lifestyle'),
                             ('사람·관계', 'Relationship'), ('진로', 'Careers'), ('공부요', 'Class Study'),
                             ('공부.', 'Class Study'), ('생활로 해줘', 'Lifestyle'), ('진로로 해줘', 'Careers'),
                             ('생활에 넣어줘', 'Lifestyle'), ('공부 분류로 해줘', 'Class Study'),
                             ('아무거나', 'Class Study'), ('Careers', 'Careers')):
            with self.subTest(said=said):
                self.setUp()
                self.ask()
                self.talk(said)
                self.assertEqual(self.ctx.draft['fields']['domain'], domain)
                self.assertEqual(self.ctx.draft['fields']['title'], '모바일 UI/UX 수업')

    def test_category_and_time_in_one_answer(self):
        self.ask()
        result = self.talk('생활 오후 3시', '1시간')
        self.assertEqual(result['status'], 'awaiting_user_approval')
        self.assertEqual((self.ctx.pending['args']['domain'], self.ctx.pending['args']['time']), ('Lifestyle', '15:00'))

    def test_unknown_category_is_asked_again(self):
        self.ask()
        result = self.talk('기타')
        self.assertIn('네 가지 중에서 골라 주세요. 어느 분류에 넣을까?', result['question'])
        self.assertEqual(self.ctx.draft['fields']['title'], '모바일 UI/UX 수업')

    def test_category_of_an_open_proposal_changes(self):
        self.ask()
        self.talk('공부', '3시', '1시간')
        for said, domain in (('분류를 생활로 바꿔줘', 'Lifestyle'), ('공부로 바꿔줘', 'Class Study')):
            result = self.talk(said)
            self.assertEqual(result['status'], 'awaiting_user_approval')
            self.assertEqual(self.ctx.pending['args']['domain'], domain)

    def test_request_without_an_activity(self):
        for text in ('일정 추가할래', '일정 추가할 거예요', '새 일정 만들어줘', '일정 하나 추가하고 싶어', '할 일 등록할게요.'):
            self.assertTrue(_BARE_REQUEST.fullmatch(text), text)
        for text in ('일정 추가 기능 발표', '운동 일정 추가해줘', '일정 만들기 과제', '내일 일정 추가할래'):
            self.assertFalse(_BARE_REQUEST.fullmatch(text), text)


if __name__ == '__main__':
    unittest.main()
