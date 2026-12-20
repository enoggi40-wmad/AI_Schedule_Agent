"""12-18 2·3단계: 먼저 할 일의 AI 한 줄 이유(사실 확인, 느리면 코드 이유)와 일정 화면 맨 위 '지금 할 일' 카드."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1', TODO_AGENT_UNDO='1')

from streamlit.testing.v1 import AppTest
from database.connection import db, korea_now
from services import priority_reasons as pr


def item(tid, title, *reasons, place=''):
    return {'todo': {'id': tid, 'title': title, 'location': place}, 'reasons': list(reasons)}


ITEMS = [item(1, 'DB 과제', '마감이 오늘이에요', '중요한 일이에요'),
         item(2, '교수님 면담', '오늘 18:00에 잡혀 있어요 (2시간 뒤)', place='학교'),
         item(3, '세금 신고', '마감이 지났어요 (12월 10일)')]


class Reasons(unittest.TestCase):
    def setUp(self):
        pr._CACHE.clear()
        pr._RUNNING.clear()

    def run_with(self, answer):
        calls = []

        def model(messages):
            calls.append(messages)
            if isinstance(answer, Exception):
                raise answer
            return answer
        with patch.dict(os.environ, TODO_AGENT_AI_REASONS='1'), patch.object(pr, 'ask_model', model):
            return pr.reasons(ITEMS, '2026-12-18'), calls

    def test_model_lines_are_checked_against_the_facts(self):
        lines, calls = self.run_with({'1': '오늘 마감인 중요한 일이에요',
                                      '2': '19:00에 학교에서 면담이에요',  # 19:00 is not in the facts
                                      '3': '세금 신고보다 DB 과제가 먼저예요'})  # names another to-do
        self.assertEqual(lines, ['오늘 마감인 중요한 일이에요', '오늘 18:00에 잡혀 있어요', '마감이 지났어요 (12월 10일)'])
        self.assertEqual(len(calls), 1)
        prompt = calls[0][1]['content']
        self.assertIn('교수님 면담', prompt)
        self.assertIn('장소는 학교예요', prompt)
        self.assertNotIn('2시간 뒤', prompt)  # a countdown would go stale in the cache
        # Same data: from the cache, no second model call.
        again, more = self.run_with({'1': 'x'})
        self.assertEqual(again, lines)
        self.assertEqual(more, [])

    def test_too_long_slash_and_bad_answers(self):
        lines, _ = self.run_with({'1': '마감이 오늘이에요 / 중요한 일이에요',
                                  '2': '오늘 18:00에 있으니 그 전에 준비를 꼭 끝내 두면 정말 좋아요',
                                  '3': 12})
        self.assertEqual(lines, ['마감이 오늘이에요, 중요한 일이에요', '오늘 18:00에 잡혀 있어요', '마감이 지났어요 (12월 10일)'])

    def test_falls_back_when_the_model_fails_or_is_slow(self):
        lines, _ = self.run_with(OSError('no model'))
        self.assertEqual(lines, [pr.code_reason(i) for i in ITEMS])
        pr._CACHE.clear()

        def slow(_messages):
            import time
            time.sleep(1)
            return {'1': '오늘 마감인 중요한 일이에요'}
        with patch.dict(os.environ, TODO_AGENT_AI_REASONS='1'), patch.object(pr, 'ask_model', slow):
            first = pr.reasons(ITEMS, '2026-12-18', wait=0.1)
            self.assertEqual(first, [pr.code_reason(i) for i in ITEMS])  # did not wait
            pr._RUNNING[pr._key(ITEMS, '2026-12-18')].join(5)
            self.assertEqual(pr.reasons(ITEMS, '2026-12-18')[0], '오늘 마감인 중요한 일이에요')  # landed later

    def test_off_in_tests_and_temporary_databases(self):
        with patch.dict(os.environ, {'TODO_AGENT_AI_REASONS': ''}):
            os.environ.pop('TODO_AGENT_AI_REASONS')
            self.assertFalse(pr.enabled())  # TODO_AGENT_DB_PATH is set here
        with patch.object(pr, 'ask_model', side_effect=AssertionError('no model call')):
            self.assertEqual(pr.reasons(ITEMS, '2026-12-18'), [pr.code_reason(i) for i in ITEMS])
            self.assertEqual(pr.reasons(ITEMS, '2026-12-18', ask=False), [pr.code_reason(i) for i in ITEMS])


class NowCard(unittest.TestCase):
    def setUp(self):
        self.now = korea_now().replace(hour=12, minute=0, second=0, microsecond=0)
        today = self.now.date().isoformat()
        with db:
            for table in ('work_sessions', 'selected_pattern_dates', 'todo'):
                db.execute(f'DELETE FROM {table}')
            db.executemany("INSERT INTO todo(id,title,domain,progress,location,notes,subtasks,minutes) "
                           "VALUES(?,?,'Careers','미진행',?,'','[]',60)",
                           [(1, '아침 운동', ''), (2, '보고서 쓰기', '도서관'), (3, '저녁 약속', '')])
            db.executemany('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)',
                           [(11, 1, today, '08:00', 60), (12, 2, today, '11:20', 80), (13, 3, today, '18:00', 60)])

    def app(self):
        fixed = self.now.replace(tzinfo=self.now.tzinfo)
        self.enterContext(patch('agent.api.korea_now', return_value=fixed))
        self.enterContext(patch('services.priorities.korea_now', return_value=fixed))
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        self.assertFalse(app.exception)
        return app

    def text(self, app):
        return ' '.join(m.value for m in app.markdown)

    def test_now_card_left_time_done_and_undo(self):
        app = self.app()
        html = self.text(app)
        self.assertIn('<span>지금 할 일</span><b>40분 남음</b>', html)  # 11:20 + 80분 = 12:40
        self.assertIn('<div class="now-title">보고서 쓰기</div>', html)
        self.assertIn('11:20~12:40 · 도서관', html)
        # The '지금 12:00' line sits after the started cards and before 저녁 약속.
        tree = [getattr(n, 'value', None) or getattr(n, 'label', '') for n in self.walk(app.main)]
        line = next(i for i, v in enumerate(tree) if isinstance(v, str) and 'class="now-line"' in v)
        self.assertLess(next(i for i, v in enumerate(tree) if '**보고서 쓰기**' in str(v)), line)
        self.assertLess(line, next(i for i, v in enumerate(tree) if '**저녁 약속**' in str(v)))
        self.assertIn('지금 12:00', tree[line])
        app.button(key='now_done_2').click().run()
        self.assertEqual(db.execute('SELECT progress FROM todo WHERE id=2').fetchone()[0], '완료')
        # Next: 저녁 약속 at 18:00.
        self.assertIn('<span>다음 할 일</span><b>6시간 뒤 시작</b>', self.text(app))
        app.button(key=next(b.key for b in app.button if (b.key or '').startswith('home_undo_'))).click().run()
        self.assertEqual(db.execute('SELECT progress FROM todo WHERE id=2').fetchone()[0], '미진행')

    def test_done_only_for_the_last_session(self):
        with db:
            db.execute('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(14,2,?,?,30)',
                       ((self.now.date() + timedelta(days=1)).isoformat(), '09:00'))
        app = self.app()
        self.assertFalse([b for b in app.button if b.key == 'now_done_2'])
        app.button(key='now_pick_title_2').click().run()  # [수정] unfolds the list; 제목 opens its window
        self.assertEqual(app.text_input(key='dlg_title_2').value, '보고서 쓰기')

    def test_nothing_left_today(self):
        with db:
            db.execute("UPDATE work_sessions SET start_time='07:00' WHERE id IN (12,13)")
            db.execute('UPDATE work_sessions SET minutes=30 WHERE id IN (12,13)')
        app = self.app()
        self.assertIn('오늘 남은 일정이 없어요. 수고했어요!', [c.value for c in app.caption])

    def walk(self, node):
        for child in getattr(node, 'children', {}).values():
            yield child
            yield from self.walk(child)


if __name__ == '__main__':
    unittest.main(verbosity=2)
