"""12-20: 일정 카드에서 세부 할 일 체크(바로 저장), 이름·추가·삭제, 노트 수정과 되돌리기. 메모리 DB만 쓴다."""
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
from agent.readers import AgentError  # noqa: E402
from database.connection import db, korea_now  # noqa: E402


class CardDetails(unittest.TestCase):
    def setUp(self):
        today = korea_now().date().isoformat()
        items = [{'title': '1. C++ 문법', 'progress': '미진행', 'id': 7}, {'title': '메모리', 'progress': '진행 중'},
                 {'title': '면접', 'progress': '미진행'}]
        with db:
            db.execute('DELETE FROM work_sessions')
            db.execute('DELETE FROM todo')
            db.execute("INSERT INTO todo(id,title,domain,progress,notes,subtasks,minutes,detail,complexity) "
                       "VALUES(41,'시험 준비','Careers','진행 중','첫 줄\n둘째 줄',?,30,1,'복잡한 TODO')",
                       (json.dumps(items, ensure_ascii=False),))
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(61,41,?,'10:00',30)",
                       (today,))
        self.app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
        self.ok()

    def ok(self):
        self.assertFalse(self.app.exception, self.app.exception)

    def row(self):
        return dict(db.execute('SELECT * FROM todo WHERE id=41').fetchone())

    def items(self):
        return [(i['title'], i['progress']) for i in json.loads(self.row()['subtasks'])]

    def box(self, index):
        return self.app.checkbox(key=f'card_item_41_{index}')

    def text(self):
        return '\n'.join(m.value for m in self.app.markdown)

    def press(self, part):
        next(b for b in self.app.button if part in (b.key or '')).click().run()
        self.ok()

    def field(self, name):
        fields = [*self.app.text_input, *self.app.text_area]
        return next(f for f in fields if (f.key or '').startswith('card_') and f.key.endswith('_' + name))

    def test_tick_and_untick_save_at_once(self):
        self.assertIn('0/3 · 0%', self.text())
        self.box(0).check().run()
        self.ok()
        self.assertEqual(self.items(), [('1. C++ 문법', '완료'), ('메모리', '진행 중'), ('면접', '미진행')])
        self.assertEqual(json.loads(self.row()['subtasks'])[0]['id'], 7)
        self.assertIn('1/3 · 33%', self.text())
        self.assertTrue(self.box(0).value)
        self.box(0).uncheck().run()
        self.ok()
        self.assertEqual(self.items()[0], ('1. C++ 문법', '미진행'))
        self.assertIn('0/3 · 0%', self.text())

    def test_all_done_finishes_and_untick_brings_it_back(self):
        for index in range(3):
            self.box(index).check().run()
            self.ok()
        self.assertEqual(self.row()['progress'], '완료')
        self.assertTrue(any('모두 끝내서' in s.value for s in self.app.success))
        self.assertTrue(any(e.label == '완료 1개' for e in self.app.expander))
        self.box(2).uncheck().run()
        self.ok()
        self.assertEqual(self.row()['progress'], '진행 중')

    def test_undo_after_all_done(self):
        self.box(0).check().run()
        self.box(1).check().run()
        before = self.row()
        self.box(2).check().run()
        self.press('home_undo_')
        self.assertEqual(self.row(), before)

    def test_rename_note_then_undo(self):
        before = self.row()
        self.press('card_edit_41')
        self.field('1').set_value('메모리 관리')
        self.field('notes').set_value('새 첫 줄\n\n셋째 줄')
        self.press('_save')
        self.assertEqual([t for t, _ in self.items()], ['1. C++ 문법', '메모리 관리', '면접'])
        self.assertEqual(self.items()[1][1], '진행 중')  # a new name keeps its state
        self.assertEqual(self.row()['notes'], '새 첫 줄\n\n셋째 줄')
        self.press('card_undo_')
        self.assertEqual(self.row(), before)

    def test_add_then_delete(self):
        self.press('card_edit_41')
        self.field('new').set_value('독립 구현')
        self.press('_more')
        self.assertEqual(self.items()[-1], ('독립 구현', '미진행'))
        self.assertEqual(self.field('new').value or '', '')  # still open, ready for the next one
        self.press('_drop_0')
        self.assertEqual([t for t, _ in self.items()], ['메모리', '면접', '독립 구현'])
        self.press('card_undo_')  # the open form shows what was restored
        self.assertEqual([t for t, _ in self.items()], ['1. C++ 문법', '메모리', '면접', '독립 구현'])
        self.assertEqual(self.field('0').value, '1. C++ 문법')
        self.assertEqual(self.field('3').value, '독립 구현')

    def test_blank_or_repeated_name_is_refused_and_kept_in_the_form(self):
        before = self.row()
        self.press('card_edit_41')
        for name in ('  ', '면접'):
            self.field('1').set_value(name)
            self.press('_save')
            self.assertEqual(self.row(), before)
            self.assertTrue(self.app.error)
            self.assertEqual(self.field('1').value, name)

    def test_a_change_made_elsewhere(self):
        self.press('card_edit_41')
        with db:
            db.execute("UPDATE todo SET notes='다른 곳에서 바꿈' WHERE id=41")
        self.field('notes').set_value('덮어쓰기')
        self.press('_save')
        self.assertEqual(self.row()['notes'], '다른 곳에서 바꿈')
        with self.assertRaises(AgentError):
            todo_editor.prepare_tick(41, 0, '없는 이름', True)


if __name__ == '__main__':
    unittest.main()
