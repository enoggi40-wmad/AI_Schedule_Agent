"""UI 8단계(12-16): 퀘스트 지도에 적은 이동 시간을 일정 잡기에 쓴다.

장소가 다른 앞뒤 일정 사이가 이동 시간보다 짧으면 알려 주고(그대로 저장 / 시간 바꾸기), 빈 시간 추천은 이동 시간을
뺀다. 장소가 없거나(어디서나) 이동 시간을 적지 않은 두 장소는 이동 시간을 0으로 본다(추측하지 않는다).
"""
from datetime import timedelta
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0')

from unittest.mock import patch

from agent import understand as u
from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from agent.creation_conflict import KEEP_GAP, NEW_TIME
from agent.time_suggest import find_slots
from database.connection import db, korea_now
from services import places
from services.legacy import TRAVEL_SHORT, session_collision
from services.overlaps import travel_gaps

DAY = korea_now().date() + timedelta(days=7)


class TravelTime(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.execute('PRAGMA database_list').fetchone()['file'], '')
        with db:
            for table in ('work_sessions', 'selected_pattern_dates', 'todo', 'travel_times'):
                db.execute(f'DELETE FROM {table}')
            db.execute('DROP TABLE IF EXISTS places')
            # 운동 at the gym (its TODO's 기본 장소, the session has none), 면담 at school (the session's own place).
            db.execute("INSERT INTO todo(id,title,progress,domain,location,minutes) VALUES(1,'운동','미진행','Lifestyle','헬스장',30)")
            db.execute("INSERT INTO todo(id,title,progress,domain,location,minutes) VALUES(2,'교수님 면담','미진행','Class Study','',60)")
            db.execute("INSERT INTO todo(id,title,progress,domain,location,minutes) VALUES(3,'독서','미진행','Lifestyle','',60)")
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location) VALUES(11,1,?,'07:00',30,'')",
                       (str(DAY),))
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location) VALUES(12,2,?,'13:00',60,'학교')",
                       (str(DAY),))
        places.places()
        places.set_travel('헬스장', '학교', 30)
        self.ctx = AgentContextV26(ui_mode='streamlit')

    def turn(self, text, reading=None):
        """One chat turn; reading: what the sentence model would read (it is not running in tests)."""
        def model(_messages):
            if reading is None:
                raise OSError('no model in tests')
            view, s_map, t_map = u.build_view(self.ctx)
            refs = {row['title']: ref for ref, row in {**s_map, **t_map}.items()}
            return dict(reading, targets=[refs[name] for name in reading.get('targets', [])])
        with patch.object(u, 'ask_model', model):
            if reading is not None:  # the app reads a new sentence this way before any tool call
                return u.understand_turn(text, self.ctx, creating=reading['kind'] == 'create')
            return agent_turn_v26(text, self.ctx, client=lambda _: self.fail(f'Unexpected model call for {text}'))

    def test_collision_uses_todo_place_and_saved_minutes_only(self):
        row, reason = session_collision(str(DAY), '07:40', 60, '학교', None)
        self.assertEqual(reason, TRAVEL_SHORT)
        self.assertEqual((row['title'], row['travel_from'], row['travel_to'], row['travel_need'], row['travel_gap']),
                         ('운동', '헬스장', '학교', 30, 10))
        self.assertEqual(session_collision(str(DAY), '08:00', 60, '학교', None), (None, ''))  # 30 minutes is enough
        self.assertEqual(session_collision(str(DAY), '07:40', 60, '', None), (None, ''))  # 어디서나
        self.assertEqual(session_collision(str(DAY), '07:40', 60, '도서관', None), (None, ''))  # no saved minutes
        self.assertEqual(session_collision(str(DAY), '07:40', 60, '헬스장', None), (None, ''))  # same place
        self.assertEqual(session_collision(str(DAY), '07:40', 60, '학교', None, travel=False), (None, ''))
        # Before the next one too: 11:45–12:45 at the gym leaves 15 of 30 minutes before 면담 at school.
        row, reason = session_collision(str(DAY), '11:45', 60, '헬스장', None)
        self.assertEqual((reason, row['travel_from'], row['travel_to'], row['travel_gap']), (TRAVEL_SHORT, '헬스장', '학교', 15))
        # An overlap is still an overlap.
        self.assertEqual(session_collision(str(DAY), '07:15', 30, '학교', None)[1], '수행 시간 겹침')
        # A TODO with no place of its own takes its TODO's 기본 장소 when moved (운동 → 헬스장).
        self.assertEqual(session_collision(str(DAY), '12:15', 30, None, 1, exclude_session_id=11)[1], TRAVEL_SHORT)

    def test_named_place(self):
        self.assertEqual(places.named_place('내일 학교에서 스터디 1시간'), '학교')
        self.assertEqual(places.named_place('내일 중학교에서 봉사'), '')  # not 학교
        self.assertEqual(places.named_place('도서관에서 공부'), '')  # not on the map
        places.add('도서관')
        self.assertEqual(places.named_place('도서관에서 공부'), '도서관')

    def test_free_slots_leave_travel_time(self):
        # At the gym after 면담 at school (13:00–14:00): 14:30, after the 30 minutes on the way.
        slots = {s['time']: s['reason'] for s in find_slots(60, day=str(DAY), location='헬스장')}
        self.assertNotIn('14:00', slots)
        self.assertEqual(slots.get('14:30'), '‘교수님 면담’ 끝나고 이동 30분 뒤예요')
        # Somewhere without a place: right after, as before.
        slots = {s['time']: s['reason'] for s in find_slots(60, day=str(DAY))}
        self.assertEqual(slots.get('14:00'), '‘교수님 면담’ 끝나고 바로예요')

    def test_new_schedule_asks_then_keeps(self):
        before = [dict(r) for r in db.execute('SELECT * FROM work_sessions ORDER BY id')]
        result = self.turn(f'{DAY} 오전 7시 40분에 학교에서 스터디 1시간 일정 추가해줘', {'kind': 'create', 'targets': [], 'title': '스터디', 'date': str(DAY), 'time': '07:40', 'minutes': 60})
        self.assertEqual(result['status'], 'needs_information')
        self.assertIn('헬스장에서 학교까지 30분 걸리는데 사이가 10분뿐이에요.', result['question'])
        self.assertIn('그대로 저장할까요', result['question'])
        self.assertNotIn('겹쳐요', result['question'])
        self.assertEqual(self.ctx.draft['conflict']['travel'][:6], '헬스장에서 ')
        result = self.turn(KEEP_GAP)
        self.assertEqual(result['status'], 'awaiting_user_approval')
        self.assertIn('사이가 10분뿐이에요. 그대로 둬요.', result['summary'])
        self.assertNotIn('겹쳐요', result['summary'])
        self.assertEqual([dict(r) for r in db.execute('SELECT * FROM work_sessions ORDER BY id')], before)
        self.turn('응')
        self.assertEqual(db.execute("SELECT location FROM work_sessions WHERE start_time='07:40'").fetchone()[0], '학교')

    def test_new_schedule_new_time_after_travel(self):
        self.turn(f'{DAY} 오전 7시 40분에 학교에서 스터디 1시간 일정 추가해줘', {'kind': 'create', 'targets': [], 'title': '스터디', 'date': str(DAY), 'time': '07:40', 'minutes': 60})
        result = self.turn(NEW_TIME)
        self.assertIn('08:00(‘운동’ 끝나고 이동 30분 뒤)', result.get('question') or result['message'])
        result = self.turn('08:00')
        self.assertEqual(result['status'], 'awaiting_user_approval')
        self.assertIn('08:00–09:00', result['summary'])

    def test_move_warns_and_waits_for_approval(self):
        result = self.turn(f'{DAY} 운동 오후 12시 15분으로 옮겨줘',
                           {'kind': 'move', 'targets': ['운동'], 'date': str(DAY), 'time': '12:15'})
        self.assertEqual(result['status'], 'awaiting_user_approval')
        self.assertIn('헬스장에서 학교까지 30분 걸리는데 사이가 15분뿐이에요.', result['summary'])
        self.assertTrue(self.ctx.pending['args']['allow_travel'])
        self.turn('응')
        self.assertEqual(db.execute('SELECT start_time FROM work_sessions WHERE id=11').fetchone()[0], '12:15')

    def test_day_screen_gaps(self):
        db.execute("UPDATE work_sessions SET start_time='12:15' WHERE id=11")
        rows = [dict(r) for r in db.execute('SELECT s.*, t.location AS todo_location FROM work_sessions s '
                                            'JOIN todo t ON t.id=s.todo_id ORDER BY s.id')]
        gaps = travel_gaps(rows, lambda s: s['location'] or s['todo_location'])
        self.assertEqual([(a['id'], b['id'], o, d, need, gap) for a, b, o, d, need, gap in gaps],
                         [(11, 12, '헬스장', '학교', 30, 15)])
        db.execute("UPDATE work_sessions SET start_time='07:00' WHERE id=11")

    def test_calendar_day_note_between_the_two_cards(self):
        # 12-20: the calendar's day panel shows the same line as the 일정 screen.
        self.check_note_between_cards('calendar')

    def test_day_screen_note_between_the_two_cards(self):
        self.check_note_between_cards('day')

    def check_note_between_cards(self, screen):
        # 12-16: the warning sits between the two schedules it is about, not under the later one.
        from streamlit.testing.v1 import AppTest
        db.execute("UPDATE work_sessions SET start_time='12:15' WHERE id=11")
        db.commit()
        os.environ['AI_SCHEDULE_NO_LOGIN'] = '1'
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py'), default_timeout=60)
        app.session_state['quest_date'] = DAY
        app.run()
        if screen == 'calendar':
            app.sidebar.radio[0].set_value('🗓️ 캘린더').run()
            app.session_state['_cal_day'] = DAY
            app.session_state['_cal_panel'] = True
            app.run()
        self.assertFalse(app.exception)

        def walk(node):
            for child in getattr(node, 'children', {}).values():
                label = getattr(child, 'label', None) or getattr(child, 'value', None)
                if isinstance(label, str):
                    yield label
                yield from walk(child)
        order = list(walk(app.main))
        note = next(i for i, text in enumerate(order) if 'class="travel-gap"' in text)
        first = next(i for i, text in enumerate(order) if '**운동**' in text)
        second = next(i for i, text in enumerate(order) if '**교수님 면담**' in text)
        self.assertLess(first, note)
        self.assertLess(note, second)
        self.assertIn('헬스장에서 학교까지 30분 걸리는데 ‘교수님 면담’까지 사이가 15분뿐이에요.', order[note])
        db.execute("UPDATE work_sessions SET start_time='07:00' WHERE id=11")
        db.commit()
        app.run()
        self.assertFalse([text for text in walk(app.main) if 'class="travel-gap"' in text])  # enough time: no line


if __name__ == '__main__':
    unittest.main(verbosity=2)
