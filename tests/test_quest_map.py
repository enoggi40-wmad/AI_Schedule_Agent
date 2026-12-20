"""UI 7단계(12-16): 할 일 퀘스트 지도 — 장소, 이동 시간, 급한 일 3개, 완료·장소 수정(되돌리기)·삭제(승인)."""
from datetime import timedelta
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
from services import places

TODOS = '📋 할 일 목록'


class QuestMap(unittest.TestCase):
    nonce = 0

    def setUp(self):
        today = korea_now().date()
        self.today = today
        with db:
            for table in ('work_sessions', 'todo', 'travel_times'):
                db.execute(f'DELETE FROM {table}')
            db.execute('DROP TABLE IF EXISTS places')
            rows = [(1, '졸업 작품 발표', '학교', (today + timedelta(days=5)).isoformat(), '미진행'),
                    (2, '교수님 면담', '학교', '', '미진행'),
                    (3, 'DB 과제', '도서관', (today + timedelta(days=3)).isoformat(), '미진행'),
                    (4, '운동', '', '', '미진행'),
                    (5, '실험 보고서', '학교', (today - timedelta(days=1)).isoformat(), '완료'),
                    (6, '세금 신고', '', '날짜 미정', '미진행')]
            for tid, title, place, due, progress in rows:
                db.execute("INSERT INTO todo(id,title,domain,location,deadline,progress,notes,subtasks,minutes) "
                           "VALUES(?,?,'Careers',?,?,?,'','[]',30)", (tid, title, place, due, progress))
            db.execute('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(9,2,?,?,30)',
                       ((today + timedelta(days=1)).isoformat(), '10:00'))

    def todo(self, tid):
        return dict(db.execute('SELECT * FROM todo WHERE id=?', (tid,)).fetchone())

    def test_places_come_from_todos_and_keep_their_spot(self):
        spots = {p['name']: p for p in places.places()}
        self.assertEqual(set(spots), {'어디서나', '학교', '도서관'})
        self.assertEqual((spots['학교']['total'], spots['학교']['left']), (3, 2))
        self.assertEqual(spots['어디서나']['left'], 2)
        places.move('학교', .3, .4)
        again = {p['name']: p for p in places.places()}
        self.assertEqual((again['학교']['x'], again['학교']['y']), (.3, .4))
        self.assertEqual(again['도서관']['x'], spots['도서관']['x'])  # others stay where they were
        places.move('학교', 5, -1)
        self.assertEqual({p['name']: (p['x'], p['y']) for p in places.places()}['학교'], (.95, .05))

    def test_add_remove_and_travel(self):
        places.places()
        self.assertEqual(places.add('  헬스장 '), '헬스장')
        with self.assertRaises(ValueError):
            places.add('헬스장')
        with self.assertRaises(ValueError):
            places.add('어디서나')
        places.set_travel('학교', '헬스장', 30)
        places.set_travel('헬스장', '학교', 25)  # one line per pair, both ways
        self.assertEqual(places.links(), [{'a': '학교', 'b': '헬스장', 'minutes': 25}])
        self.assertEqual(db.execute("SELECT minutes FROM travel_times WHERE origin='헬스장' AND destination='학교'")
                         .fetchone()[0], 25)
        with self.assertRaises(ValueError):
            places.set_travel('학교', '어디서나', 10)
        with self.assertRaises(ValueError):
            places.remove('학교')  # still has to-dos
        places.remove('헬스장')
        self.assertEqual(places.links(), [])
        self.assertNotIn('헬스장', [p['name'] for p in places.places()])
        places.set_travel('학교', '도서관', 10)
        places.set_travel('학교', '도서관', 0)
        self.assertEqual(places.links(), [])

    def run_app(self):
        app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        app.sidebar.radio[0].set_value(TODOS).run()
        self.assertFalse(app.exception)
        return app

    def send(self, app, **event):
        QuestMap.nonce += 1
        app.session_state['quest_map'] = {**event, 'nonce': QuestMap.nonce}
        app.run()
        self.assertFalse(app.exception)
        return app

    def test_screen_urgent_three_and_list_folded(self):
        app = self.run_app()
        self.assertEqual(app.title[0].value, '할 일')
        self.assertIn('남은 할 일 5개', [c.value for c in app.caption])
        self.assertTrue(any('급한 일</h2>' in m.value for m in app.markdown))
        urgent = ''.join(m.value for m in app.markdown if '<div class="urgent-card"' in m.value)
        self.assertEqual(urgent.count('<div class="urgent-card"'), 3)
        self.assertLess(urgent.index('교수님 면담'), urgent.index('DB 과제'))  # tomorrow 10:00 before D-3
        self.assertIn('D-3', urgent)
        self.assertNotIn('실험 보고서', urgent)  # done
        self.assertNotIn('세금 신고', urgent)  # no date
        self.assertNotIn('전체 목록 · 검색 · 표', [e.label for e in app.expander])  # kept, not shown (12-20)
        with patch.dict(os.environ, TODO_AGENT_FULL_LIST='1'):
            app.run()
        self.assertFalse(app.exception)
        self.assertIn('전체 목록 · 검색 · 표', [e.label for e in app.expander])

    def test_done_and_place_save_at_once_then_undo(self):
        app = self.run_app()
        before = self.todo(3)
        self.send(app, type='done', id=3, done=True)
        self.assertEqual(self.todo(3)['progress'], '완료')
        undo = next(b for b in app.button if b.label == '되돌리기')
        undo.click().run()
        self.assertEqual(self.todo(3), before)
        self.send(app, type='place', id=4, place='도서관')
        self.assertEqual(self.todo(4)['location'], '도서관')
        next(b for b in app.button if b.label == '되돌리기').click().run()
        self.assertEqual(self.todo(4)['location'], '')
        self.send(app, type='place', id=3, place='어디서나')
        self.assertEqual(self.todo(3)['location'], '')

    def test_place_change_to_a_new_place(self):
        # 12-16 bug: with only '어디서나' on the map, 장소 수정 had nothing else to pick. The chooser now
        # takes a new name; it goes on the map and the to-do moves there in the same tap.
        with db:
            db.execute("UPDATE todo SET location=''")
        app = self.run_app()
        self.assertEqual([p['name'] for p in places.places()], ['어디서나'])
        html = (ROOT / 'quest_map' / 'index.html').read_text(encoding='utf-8')
        self.assertIn("emit({type:'place', id:t.id, place:v, add:true})", html)
        self.send(app, type='place', id=4, place=' 헬스장 ', add=True)
        self.assertEqual(self.todo(4)['location'], '헬스장')
        self.assertIn('헬스장', [p['name'] for p in places.places()])
        self.assertTrue(any('‘헬스장’(으)로 바꿨어요' in s.value for s in app.success))
        # A name already on the map is used as it is, not added twice.
        self.send(app, type='place', id=2, place='헬스장', add=True)
        self.assertEqual(self.todo(2)['location'], '헬스장')
        self.assertEqual([p['name'] for p in places.places()].count('헬스장'), 1)
        # The same place again says so instead of doing nothing.
        self.send(app, type='place', id=2, place='헬스장')
        self.assertTrue(any('이미 ‘헬스장’에 있어요' in e.value for e in app.error))

    def test_select_once_and_ok_closes_notice(self):
        # 12-16 bug: after 장소 수정 the map kept jumping back to that place when another one was tapped,
        # because the same render (with the place to show) comes again on every height change.
        import quest_ui
        seen = []
        real = quest_ui._map
        with patch.object(quest_ui, '_map', side_effect=lambda **kw: seen.append(kw['select']) or real(**kw)):
            app = self.run_app()
            self.send(app, type='place', id=4, place='도서관')
            app.run()
        picked = [s for s in seen if s]
        self.assertEqual([s['name'] for s in picked], ['도서관'])  # sent once, with a number
        self.assertIsNone(seen[-1])
        html = (ROOT / 'quest_map' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('if (s && s.n !== picked) { picked = s.n; sel = s.name }', html)
        # [확인] next to [되돌리기] closes the notice and keeps the change.
        app = self.run_app()
        self.send(app, type='place', id=4, place='학교')
        self.assertEqual({'확인', '되돌리기'} & {b.label for b in app.button}, {'확인', '되돌리기'})
        app.button(key='quest_flash_ok').click().run()
        self.assertFalse([b for b in app.button if (b.key or '').startswith(('quest_flash_ok', 'quest_undo_'))])
        self.assertFalse(app.success)
        self.assertEqual(self.todo(4)['location'], '학교')

    def test_delete_asks_first(self):
        app = self.run_app()
        self.send(app, type='delete', id=4)
        self.assertIsNotNone(db.execute('SELECT 1 FROM todo WHERE id=4').fetchone())
        app.button(key='quest_delete_no_4').click().run()
        self.assertIsNotNone(db.execute('SELECT 1 FROM todo WHERE id=4').fetchone())
        self.send(app, type='delete', id=4)
        app.button(key='quest_delete_yes_4').click().run()
        self.assertFalse(app.exception)
        self.assertIsNone(db.execute('SELECT 1 FROM todo WHERE id=4 AND canceled=0').fetchone())

    def test_map_events_and_repeat_ignored(self):
        app = self.run_app()
        self.send(app, type='add', name='헬스장')
        self.assertIn('헬스장', [p['name'] for p in places.places()])
        self.send(app, type='travel', a='학교', b='헬스장', minutes=30)
        self.assertEqual(places.links(), [{'a': '학교', 'b': '헬스장', 'minutes': 30}])
        self.assertTrue(any('30분으로 저장' in s.value for s in app.success))
        app.run()  # the same event again does nothing
        self.send(app, type='add', name='헬스장')
        self.assertTrue(any('이미 지도에' in e.value for e in app.error))
        self.send(app, type='edit', id=2)
        self.assertEqual(app.session_state['todo_selected'], 2)
        self.assertEqual(app.session_state['todo_mode'], 'edit')


if __name__ == '__main__':
    unittest.main(verbosity=2)
