"""12-20: 두 번 누르기·꾹 누르기로 여는 메뉴: 고를 항목마다 그 항목만 저장되고, 되돌리기와 삭제 확인이 된다. 메모리 DB만 쓴다."""
from datetime import time, timedelta
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1', TODO_AGENT_UNDO='1')

from streamlit.testing.v1 import AppTest  # noqa: E402
from agent import todo_editor  # noqa: E402
from database.connection import db, korea_now  # noqa: E402
from services import places  # noqa: E402


class CardMenu(unittest.TestCase):
    def setUp(self):
        self.day = korea_now().date() + timedelta(days=1)
        places.ensure_table()
        with db:
            for table in ('work_sessions', 'todo', 'places', 'travel_times'):
                db.execute(f'DELETE FROM {table}')
            db.execute("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes,location,deadline) "
                       "VALUES(5,'발표 준비','Class Study','미진행','메모',?,30,'학교','')",
                       (json.dumps([{'title': '초안', 'progress': '완료'}, {'title': '연습', 'progress': '미진행'}],
                                   ensure_ascii=False),))
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location) "
                       "VALUES(51,5,?,'10:00',30,'학교')", (self.day.isoformat(),))

    def open(self, page):
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        if page == 'today':
            app.session_state['quest_date'] = self.day
        app.sidebar.radio[0].set_value({'today': '🎯 일정', 'cal': '🗓️ 캘린더', 'quest': '📋 할 일 목록'}[page]).run()
        if page == 'cal':
            app.button(key=f'cal_day_{self.day}').click().run()
        self.ok(app)
        return app

    def ok(self, app):
        self.assertFalse(app.exception, app.exception)

    def todo(self):
        return dict(db.execute('SELECT * FROM todo WHERE id=5').fetchone())

    def session(self):
        row = db.execute('SELECT * FROM work_sessions WHERE id=51').fetchone()
        return row and dict(row)

    def pick(self, app, prefix, field):
        app.button(key=f'{prefix}_pick_{field}_5').click().run()
        self.ok(app)

    def save(self, app, field):
        app.button(key=f'dlg_save_{field}').click().run()
        self.ok(app)

    def undo(self, app):
        next(b for b in app.button if b.label == '되돌리기').click().run()
        self.ok(app)

    PREFIX = {'today': 'card', 'cal': 'cal', 'quest': 'urgent'}

    def test_title_on_every_screen_then_undo(self):
        for page, prefix in self.PREFIX.items():
            with self.subTest(page):
                before = self.todo()
                app = self.open(page)
                self.pick(app, prefix, 'title')
                app.text_input(key='dlg_title_5').set_value('발표 연습')
                self.save(app, 'title')
                self.assertEqual(self.todo(), before | {'title': '발표 연습'})
                self.assertTrue(app.success)
                self.assertFalse([s.value for s in app.success if 'ID' in s.value])
                self.assertFalse([t for t in app.text_input if t.key == 'dlg_title_5'])  # the window closed
                self.undo(app)
                self.assertEqual(self.todo(), before)

    def test_time_on_every_screen(self):
        for page, prefix in self.PREFIX.items():
            with self.subTest(page):
                before = self.session()
                app = self.open(page)
                self.pick(app, prefix, 'time')
                app.time_input(key='dlg_start_51').set_value(time(14, 30))
                app.number_input(key='dlg_minutes_51').set_value(45)
                self.save(app, 'time')
                self.assertEqual(self.session(), before | {'start_time': '14:30', 'minutes': 45})
                self.undo(app)
                self.assertEqual(self.session(), before)

    def test_category_and_place(self):
        app = self.open('today')
        self.pick(app, 'card', 'domain')
        app.radio(key='dlg_domain_5').set_value('Careers')
        self.save(app, 'domain')
        self.assertEqual(self.todo()['domain'], 'Careers')
        self.pick(app, 'card', 'place')
        app.text_input(key='dlg_place_51').set_value('도서관')
        self.save(app, 'place')
        self.assertEqual((self.session()['location'], self.todo()['location']), ('도서관', '학교'))
        app = self.open('quest')  # there the place is the to-do's own
        self.pick(app, 'urgent', 'place')
        app.text_input(key='dlg_place_todo_5').set_value('집')
        self.save(app, 'place')
        self.assertEqual(self.todo()['location'], '집')

    def test_deadline_waits_for_approval(self):
        for page, prefix in self.PREFIX.items():
            with self.subTest(page):
                with db:
                    db.execute("UPDATE todo SET deadline='' WHERE id=5")
                app = self.open(page)
                self.pick(app, prefix, 'deadline')
                app.date_input(key='dlg_deadline_5').set_value(self.day + timedelta(days=3))
                self.save(app, 'deadline')
                self.assertFalse(self.todo()['deadline'])
                next(b for b in app.button if b.label == '승인').click().run()
                self.ok(app)
                self.assertEqual(self.todo()['deadline'], (self.day + timedelta(days=3)).isoformat())

    def test_details_window(self):
        app = self.open('cal')
        self.pick(app, 'cal', 'details')
        app.text_input(key='dlg_item_5_1').set_value('')
        app.text_area(key='dlg_new_5').set_value('자료 찾기\n질문 정리')
        app.text_area(key='dlg_notes_5').set_value('첫 줄\n둘째 줄')
        self.save(app, 'details')
        self.assertEqual([i['title'] for i in json.loads(self.todo()['subtasks'])], ['연습', '자료 찾기', '질문 정리'])
        self.assertEqual(self.todo()['notes'], '첫 줄\n둘째 줄')

    def test_details_on_the_day_card_open_in_the_card(self):
        app = self.open('today')
        self.pick(app, 'card', 'details')
        self.assertTrue([t for t in app.text_area if (t.key or '').endswith('_notes')])

    def test_delete_asks_first(self):
        for page, prefix in self.PREFIX.items():
            with self.subTest(page):
                app = self.open(page)
                app.button(key=f'{prefix}_delete_5_0').click().run()
                self.ok(app)
                self.assertIsNotNone(self.session())
                next(b for b in app.button if b.label == '취소').click().run()
                self.assertIsNotNone(self.session())
        app = self.open('today')
        app.button(key='card_delete_5_0').click().run()
        next(b for b in app.button if b.label == '승인').click().run()
        self.ok(app)
        self.assertIsNone(self.session())
        self.assertEqual(self.todo()['canceled'], 0)  # only that session goes

    def test_error_keeps_the_window_and_a_change_elsewhere_is_not_overwritten(self):
        app = self.open('today')
        self.pick(app, 'card', 'title')
        app.text_input(key='dlg_title_5').set_value('  ')
        self.save(app, 'title')
        self.assertTrue(app.error)
        self.assertEqual(self.todo()['title'], '발표 준비')
        app = self.open('today')
        self.pick(app, 'card', 'title')
        with db:
            db.execute("UPDATE todo SET title='다른 곳' WHERE id=5")
        app.text_input(key='dlg_title_5').set_value('덮어쓰기')
        self.save(app, 'title')
        self.assertEqual(self.todo()['title'], '다른 곳')

    def test_two_sessions_choose_which(self):
        with db:
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(52,5,?,'16:00',30)",
                       (self.day.isoformat(),))
        app = self.open('today')
        self.assertEqual([app.button(key=f'card_delete_5_{n}').label for n in (0, 1)], ['10:00 일정 삭제', '16:00 일정 삭제'])
        self.pick(app, 'card', 'time')
        app.radio(key='dlg_row_51').set_value(52).run()
        app.number_input(key='dlg_minutes_52').set_value(50)
        self.save(app, 'time')
        self.assertEqual(self.session()['minutes'], 30)
        self.assertEqual(db.execute('SELECT minutes FROM work_sessions WHERE id=52').fetchone()[0], 50)

    def test_map_row_field_opens_its_window_once(self):
        app = self.open('quest')
        import quest_ui  # the event as the map sends it
        original = quest_ui._map
        quest_ui._map = lambda **_: {'type': 'edit', 'id': 5, 'field': 'title', 'nonce': 1}
        try:
            app.session_state['quest_map'] = {'type': 'edit', 'id': 5, 'field': 'title', 'nonce': 1}
            app.run()
            self.ok(app)
            self.assertTrue([t for t in app.text_input if t.key == 'dlg_title_5'])

            del app.session_state['_field_dialog']  # ✕
            app.session_state['quest_map'] = {'type': 'edit', 'id': 5, 'field': 'title', 'nonce': 1}
            app.run()
            self.assertFalse([t for t in app.text_input if t.key == 'dlg_title_5'])
        finally:
            quest_ui._map = original

    def test_first_time_for_a_todo_without_one(self):
        with db:
            db.execute('DELETE FROM work_sessions')
        app = self.open('quest')
        app.session_state['quest_map'] = {'type': 'edit', 'id': 5, 'field': 'time', 'nonce': 2}
        app.run()
        self.ok(app)
        app.date_input(key='dlg_new_day_5').set_value(self.day)
        app.time_input(key='dlg_new_start_5').set_value(time(9, 0))
        self.save(app, 'time')
        rows = [tuple(r) for r in db.execute('SELECT todo_id,work_date,start_time,minutes,location FROM work_sessions')]
        self.assertEqual(rows, [(5, self.day.isoformat(), '09:00', 30, '학교')])
        self.undo(app)
        self.assertFalse(db.execute('SELECT 1 FROM work_sessions').fetchone())

    def test_rename_place(self):
        places.places()
        places.add('집')
        places.set_travel('학교', '집', 20)
        self.assertEqual(places.rename('학교', '새 학교'), '새 학교')
        self.assertEqual((self.todo()['location'], self.session()['location']), ('새 학교', '새 학교'))
        self.assertEqual({frozenset((l['a'], l['b'])) for l in places.links()}, {frozenset(('새 학교', '집'))})
        self.assertNotIn('학교', [p['name'] for p in places.places()])
        for old, new in (('새 학교', '집'), ('새 학교', ' '), ('어디서나', '밖'), ('없는 곳', '밖')):
            with self.assertRaises(ValueError):
                places.rename(old, new)


if __name__ == '__main__':
    unittest.main()
