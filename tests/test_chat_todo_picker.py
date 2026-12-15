"""Date-scoped TODO editing through the controller and real Streamlit widgets."""
from contextlib import redirect_stdout
from datetime import date, datetime, time, timezone
from io import StringIO
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')
from agent.controller import AgentContextV26, agent_turn_v26
from agent.readers import editable_todos_on
from database.connection import db

DAY = '2026-12-11'


def snapshot():
    return [[tuple(r) for r in db.execute(f'SELECT * FROM {table} ORDER BY rowid')]
            for table in ('todo', 'work_sessions', 'selected_pattern_dates')]


class Picker(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.execute('PRAGMA database_list').fetchone()['file'], '')
        with db:
            for table in ('work_sessions', 'selected_pattern_dates', 'todo'):
                db.execute(f'DELETE FROM {table}')
            db.executemany("""INSERT INTO todo(id,title,schedule_date,deadline,progress,domain)
                           VALUES(?,?,?,?,'미진행','Careers')""", [
                (6, '졸업 작품 제작', '2026-12-08', '2026-12-15'), (9, '졸업 작품 제작', '', DAY),
                (17, '촬영', '', ''), (21, '초안', '', '2026-12-15'), (27, '철야', '', ''),
                (31, '전날 종료', '', ''), (33, '날짜 미정', '', ''), (40, '다음 주 제출', '', '2026-12-18'),
                (51, '종료됨', DAY, DAY), (53, '취소됨', DAY, DAY)])
            db.execute("UPDATE todo SET progress='완료' WHERE id=51")
            db.execute('UPDATE todo SET canceled=1 WHERE id=53')
            db.executemany('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)',
                           [(6, 21, '2026-12-09', '08:00', 25), (11, 9, DAY, '09:00', 40),
                            (12, 9, DAY, '10:00', 20), (13, 27, '2026-12-10', '23:30', 60),
                            (14, 31, '2026-12-10', '23:00', 60)])
            db.execute('INSERT INTO selected_pattern_dates VALUES(17,?)', (DAY,))
        self.ctx = AgentContextV26()
        self.before = snapshot()

    def turn(self, text):
        def no_model(_):
            self.fail(f'Unexpected model call on {text}')
        with redirect_stdout(StringIO()):
            return agent_turn_v26(text, self.ctx, client=no_model)

    def test_date_membership(self):
        self.assertEqual([r['id'] for r in editable_todos_on(DAY)], [6, 9, 17, 21, 27])
        self.assertIn(6, [r['id'] for r in editable_todos_on('2026-12-08')])
        self.assertIn(6, [r['id'] for r in editable_todos_on('2026-12-15')])
        self.assertNotIn(6, [r['id'] for r in editable_todos_on('2026-12-16')])

    def test_screenshot_and_approval(self):
        self.assertEqual(self.turn('아니 Todo목록 보여줘봐봐')['status'], 'answered')
        self.assertIn('날짜', self.turn('수정할거야')['message'])
        self.assertIn('TODO ID:9', self.turn(DAY)['message'])
        self.assertIn('TODO ID 9', self.turn('2번')['message'])
        self.turn('마감일')
        self.assertEqual(self.turn('2026-12-13')['status'], 'awaiting_user_approval')
        self.assertEqual(snapshot(), self.before)
        self.assertEqual(self.turn('승인')['status'], 'committed')
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=9').fetchone()[0], '2026-12-13')
        self.assertEqual(snapshot()[1:], self.before[1:])
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], '2026-12-15')

    def test_empty_invalid_and_repeat_date(self):
        self.turn('수정할 TODO 목록 보여줘')
        self.assertIn('존재하지', self.turn('2026-02-30')['message'])
        self.assertIn('없어', self.turn('2027-07-07')['message'])
        self.turn('TODO ID:6')
        self.assertIsNone(self.ctx.field_edit_draft['selected'])
        self.turn(DAY)
        self.turn('TODO ID:33')
        self.assertIsNone(self.ctx.field_edit_draft['selected'])
        self.turn('2026-12-18')
        self.assertEqual(list(self.ctx.field_edit_draft['candidates']), [40])
        self.assertIsNone(self.ctx.field_edit_draft['selected'])
        self.assertEqual(self.turn('취소')['status'], 'cancelled')
        self.assertEqual(snapshot(), self.before)

    def test_stale_membership(self):
        self.turn(DAY + ' TODO 수정')
        with db:
            db.execute('DELETE FROM selected_pattern_dates WHERE todo_id=17')
        result = self.turn('TODO ID:17')
        self.assertIn('바뀌어서', result['message'])
        self.assertNotIn(17, self.ctx.field_edit_draft['candidates'])
        self.assertIsNone(self.ctx.pending)

    def test_session_edit_stays_separate(self):
        self.turn(DAY + ' TODO 수정')
        self.turn('회차 ID:11 수정')
        self.assertEqual(self.ctx.field_edit_draft['kind'], 'session')
        self.assertEqual(self.ctx.field_edit_draft['selected'], 11)
        self.assertEqual(snapshot(), self.before)

    def app(self):
        from streamlit.testing.v1 import AppTest
        return AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30).run()

    def click(self, app, label):
        next(b for b in app.button if b.label == label).click().run()
        self.assertFalse(app.exception)

    def app_at_morning(self, day):
        now = datetime(2026, 12, day, 7, tzinfo=timezone.utc)
        for module in ('agent.readers', 'agent.navigation', 'agent.controller', 'services.legacy'):
            self.enterContext(patch(module + '.korea_now', return_value=now))
        return self.app()

    def test_switch_from_first_edit_to_plural_delete_preview_and_cancel(self):
        app = self.app_at_morning(11)
        app.chat_input[0].set_value('오늘 일정 수정할 거예요.').run()
        self.click(app, '1. 09:00–09:40 · 졸업 작품 제작')
        app.chat_input[0].set_value('오늘 일정들 삭제해줘.').run()
        ctx = app.session_state.agent_ctx
        self.assertIsNone(ctx.field_edit_draft)
        self.assertEqual(ctx.pending['args']['session_ids'], [11, 12])
        preview = app.session_state.chat_log[-1][1]
        for part in (DAY, '2건', '09:00–09:40', '10:00–10:20', '유지'):
            self.assertIn(part, preview)
        self.assertEqual(snapshot(), self.before)
        self.click(app, '취소')
        app.chat_input[0].set_value('응').run()
        self.assertEqual(snapshot(), self.before)

    def test_delete_only_approved_day_or_selection(self):
        for text in ('2026년 12월 11일 일정들을 전부 지워 주세요', DAY + ' 회차들 삭제해줘',
                     DAY + '의 모든 스케줄을 없애줘'):
            self.assertEqual(self.turn(text)['status'], 'awaiting_user_approval')
            self.assertEqual(self.ctx.pending['args']['session_ids'], [11, 12])
            self.turn('취소')
        self.turn(DAY + ' 일정 수정')
        self.turn('2번')
        self.turn('그 일정만 지워줘')
        self.assertEqual(self.ctx.pending['args']['session_ids'], [12])
        self.assertEqual(snapshot(), self.before)
        self.assertEqual(self.turn('승인')['status'], 'committed')
        remaining = [r for r in self.before[1] if r[0] != 12]
        self.assertEqual(snapshot(), [self.before[0], remaining, self.before[2]])

    def test_stale_selection_and_literal_plural_title(self):
        self.turn(DAY + ' 일정 수정')
        self.turn('1번')
        with db:
            db.execute("UPDATE work_sessions SET minutes=35 WHERE id=11")
            db.execute("UPDATE todo SET title='일정들' WHERE id=17")
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(73,17,?,'17:00',15)", (DAY,))
        changed = snapshot()
        self.assertEqual(self.turn('이 일정만 삭제해줘')['status'], 'needs_information')
        self.assertIsNone(self.ctx.pending)
        self.turn(DAY + ' “일정들” 삭제해줘')
        self.assertEqual(self.ctx.pending['args']['session_ids'], [73])
        self.assertEqual(snapshot(), changed)

    def test_day_delete_rechecks_membership_and_preserves_other_days(self):
        self.turn(DAY + ' 일정들 삭제해줘')
        with db:
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(70,17,?,'14:30',30)", (DAY,))
        after_insert = snapshot()
        self.assertEqual(self.turn('승인')['status'], 'error')
        self.assertEqual(snapshot(), after_insert)
        self.turn(DAY + ' 일정들 삭제해줘')
        self.assertEqual(self.ctx.pending['args']['session_ids'], [11, 12, 70])
        self.assertEqual(self.turn('승인')['status'], 'committed')
        remaining = [r for r in self.before[1] if r[0] not in (11, 12)]
        self.assertEqual(snapshot(), [self.before[0], remaining, self.before[2]])

    def test_delete_one_or_named_never_expands_to_day(self):
        self.assertEqual(self.turn(DAY + ' 일정들 중 하나 삭제해줘')['status'], 'needs_information')
        self.assertIsNone(self.ctx.pending)
        self.turn('2번')
        self.assertEqual(self.ctx.pending['args']['session_ids'], [12])
        self.turn('취소')
        self.assertEqual(self.turn(DAY + ' 졸업 작품 제작 일정들 삭제해줘')['status'], 'needs_information')
        self.assertIsNone(self.ctx.pending)
        self.turn('취소')
        self.assertEqual(self.turn('2026-12-16 일정들을 삭제해줘')['status'], 'no_changes')
        self.assertIsNone(self.ctx.pending)
        self.assertEqual(snapshot(), self.before)

    def test_streamlit_edit_today_keeps_date_and_changes_only_chosen_occurrence(self):
        app = self.app_at_morning(11)
        choices = ['1. 09:00–09:40 · 졸업 작품 제작', '2. 10:00–10:20 · 졸업 작품 제작']
        for message in ('오늘 일정 수정할 거예요.', '기존 일정 변경'):
            app.chat_input[0].set_value(message).run()
            self.assertFalse(app.exception)
            self.assertEqual([b.label for b in app.button if b.label in choices], choices)
        self.click(app, choices[1])
        self.click(app, '소요 시간')
        app.chat_input[0].set_value('1시간').run()
        self.assertEqual(snapshot(), self.before)
        self.click(app, '승인')
        self.assertEqual(db.execute('SELECT minutes FROM work_sessions WHERE id=12').fetchone()[0], 60)
        with db:
            db.execute('UPDATE work_sessions SET minutes=20 WHERE id=12')
        self.assertEqual(snapshot(), self.before)

    def test_invalid_new_day_cannot_approve_previous_proposal(self):
        app = self.app_at_morning(11)
        for text in ('오늘 스케줄 바꿔주세요', '2번', '소요 시간', '1시간'):
            app.chat_input[0].set_value(text).run()
        self.assertIn('승인', [b.label for b in app.button])
        app.chat_input[0].set_value('2026-02-30 일정 수정').run()
        self.assertNotIn('승인', [b.label for b in app.button])
        self.assertIn('일정을 찾을 날짜', [d.label for d in app.date_input])
        app.chat_input[0].set_value('응').run()
        self.assertEqual(snapshot(), self.before)

    def test_streamlit_empty_day_switch_to_single_session_cancel(self):
        app = self.app_at_morning(9)
        app.chat_input[0].set_value('2026-12-16 일정 좀 변경해 주세요').run()
        self.assertTrue(any('수정할 일정이 없어요' in m.value for m in app.markdown))
        app.chat_input[0].set_value('기존 일정 변경').run()
        chooser = next(d for d in app.date_input if d.label == '일정을 찾을 날짜')
        self.assertEqual(chooser.value, date(2026, 12, 16))
        chooser.set_value(date(2026, 12, 9))
        self.click(app, '이 날짜로 찾기')
        self.assertTrue(any('초안' in m.value and '08:00' in m.value for m in app.markdown))
        self.click(app, '소요 시간')
        app.chat_input[0].set_value('30분').run()
        self.click(app, '취소')
        self.assertEqual(snapshot(), self.before)

    def test_streamlit_tap_date_item_field_approve(self):
        app = self.app()
        self.assertFalse({'날짜로 TODO 수정', '날짜에서 선택', '전체 할 일에서 선택'} & {b.label for b in app.button})
        app.chat_input[0].set_value('Todo수정').run()
        self.assertEqual(app.sidebar.radio[0].value, '🎯 일정')
        self.assertIn('전체 할 일에서 선택', [b.label for b in app.button])
        self.click(app, '날짜에서 선택')
        self.assertEqual(app.sidebar.radio[0].value, '🗓️ 캘린더')
        self.assertEqual(app.radio(key='cal_scope').value, '날짜별')
        app.date_input(key='calendar_month').set_value(date(2026, 12, 1)).run()
        app.button(key='cal_day_2026-12-15').click().run()
        self.assertTrue(any('class="quest-dates">마감' in m.value for m in app.markdown))
        app.button(key='cal_todo_6').click().run()
        self.click(app, '마감일 수정')
        next(d for d in app.date_input if d.label == '새 마감일').set_value(date(2026, 12, 13))
        self.click(app, '변경 제안 보기')
        self.assertEqual(snapshot(), self.before)
        self.click(app, '승인')
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], '2026-12-13')
        self.assertEqual(snapshot()[1:], self.before[1:])

    def test_streamlit_many_and_cancel(self):
        with db:
            db.executemany("INSERT INTO todo(id,title,domain,progress) VALUES(?,?,'Careers','미진행')",
                           [(77, '자료 조사'), (78, '회의'), (79, '독서'), (80, '점심 식사'), (81, '정리')])
            db.executemany("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,30)",
                           [(77, DAY, '11:00'), (78, DAY, '12:00'), (79, DAY, '13:00'),
                            (80, DAY, '14:00'), (81, DAY, '15:00')])
        before = snapshot()
        app = self.app()
        app.chat_input[0].set_value(DAY + ' 수정할 TODO 목록 보여줘').run()
        self.click(app, '날짜에서 선택')
        app.button(key='cal_day_' + DAY).click().run()
        self.assertFalse(app.exception)
        cards = [m.value for m in app.markdown if 'class="quest-card' in m.value and 'class="sched-time"' in m.value]
        self.assertEqual(len(cards), 7)
        for card, title in zip(cards, ['철야', '졸업 작품 제작', '자료 조사', '회의', '독서', '점심 식사', '정리']):
            self.assertIn(f'<h3>{title}</h3>', card)
        self.assertIn('09:00~09:40', cards[1])
        self.assertIn('10:00~10:20', cards[1])
        self.assertIn('11:00–11:30', app.button(key='cal_day_' + DAY).proto.help)
        self.assertNotIn('~', app.button(key='cal_day_' + DAY).proto.help)
        self.assertEqual(snapshot(), before)
        app.button(key='cal_todo_77').click().run()
        self.click(app, '할 일 정보 수정')
        app.text_input(key='todo_77_title').set_value('새 자료 조사')
        self.click(app, '변경 제안 보기')
        self.click(app, '취소')
        self.assertEqual(snapshot(), before)
        self.click(app, '할 일 정보 수정')
        app.text_input(key='todo_77_title').set_value('새 자료 조사')
        self.click(app, '변경 제안 보기')
        self.click(app, '승인')
        self.assertEqual(tuple(db.execute('SELECT title,domain FROM todo WHERE id=77').fetchone()), ('새 자료 조사', 'Careers'))

    def test_calendar_single_occurrence(self):
        # session_valid checks the current date on both preview and approval.
        self.enterContext(patch('services.legacy.korea_now', return_value=datetime(2026, 12, 2, tzinfo=timezone.utc)))
        app = self.app()
        app.sidebar.radio[0].set_value('🗓️ 캘린더').run()
        app.date_input(key='calendar_month').set_value(date.fromisoformat(DAY)).run()
        self.assertTrue(any('class="quest-dates">진행 기간' in m.value for m in app.markdown))
        self.assertTrue(any('전날부터 이어지는 일정' in m.value for m in app.markdown))
        app.button(key='cal_todo_9').click().run()
        app.button(key='cal_session_12').click().run()
        app.time_input[0].set_value(time(14, 15))
        self.click(app, '변경 제안 보기')
        self.assertEqual(snapshot(), self.before)
        self.click(app, '승인')
        after = snapshot()
        self.assertEqual(after[0], self.before[0])
        self.assertEqual(after[2], self.before[2])
        self.assertEqual([s[0] for s in after[1] if s not in self.before[1]], [12])
        self.assertEqual(db.execute('SELECT start_time FROM work_sessions WHERE id=12').fetchone()[0], '14:15')

    def test_calendar_deadline_with_late_session(self):
        now = datetime(2026, 12, 2, tzinfo=timezone.utc)
        self.enterContext(patch('agent.deadlines.korea_now', return_value=now))
        with db:
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) "
                       "VALUES(55,6,'2026-12-15','09:00',30)")
        before = snapshot()
        app = self.app()
        app.chat_input[0].set_value('2026-12-15 TODO 수정').run()
        self.click(app, '날짜에서 선택')
        for approved in (False, True):
            app.button(key='cal_day_2026-12-15').click().run()
            app.button(key='cal_todo_6').click().run()
            self.click(app, '마감일 수정')
            next(d for d in app.date_input if d.label == '새 마감일').set_value(date(2026, 12, 13))
            self.click(app, '변경 제안 보기')
            self.assertTrue(any('회차 ID:55' in m.value and '2026-12-13 09:00' in m.value for m in app.markdown))
            self.assertEqual(snapshot(), before)
            if approved:
                self.click(app, '승인')
            else:
                app.button(key='cal_day_2026-12-10').click().run()
                self.assertNotIn('승인', [b.label for b in app.button])
        after = snapshot()
        self.assertEqual([r[0] for r in after[0] if r not in before[0]], [6])
        self.assertEqual([r[0] for r in after[1] if r not in before[1]], [55])
        self.assertEqual(after[2], before[2])
        self.assertEqual(db.execute('SELECT deadline FROM todo WHERE id=6').fetchone()[0], '2026-12-13')
        self.assertEqual(db.execute('SELECT work_date FROM work_sessions WHERE id=55').fetchone()[0], '2026-12-13')

    def test_calendar_undated_and_stale_approval(self):
        app = self.app()
        app.chat_input[0].set_value('투두 편집해줘').run()
        self.click(app, '전체 할 일에서 선택')
        self.assertEqual(app.radio(key='cal_scope').value, '전체 TODO 목록')
        self.assertEqual(snapshot(), self.before)
        app.selectbox(key='cal_pick').select(33).run()
        self.click(app, '마감일 수정')
        next(d for d in app.date_input if d.label == '새 마감일').set_value(date(2026, 12, 15))
        self.click(app, '변경 제안 보기')
        with db:
            db.execute("UPDATE todo SET notes='다른 화면에서 작성' WHERE id=33")
        before_approval = snapshot()
        self.click(app, '승인')
        self.assertEqual(snapshot(), before_approval)
        self.assertTrue(app.error)

    def test_ordinary_list_keeps_edit_controls_hidden(self):
        with db:
            db.execute('UPDATE todo SET canceled=1 WHERE id!=6')
        before = snapshot()
        app = self.app()
        app.chat_input[0].set_value('TODO 목록 보여줘').run()
        self.assertFalse({'날짜로 TODO 수정', '날짜에서 선택', '전체 할 일에서 선택', '1. 졸업 작품 제작'}
                         & {b.label for b in app.button})
        app.chat_input[0].set_value('1번 TODO 수정').run()
        self.assertIn('수정할 항목', [s.label for s in app.selectbox])  # 오늘 screen has its own selectbox
        self.assertEqual(snapshot(), before)

    def test_calendar_tab_without_legacy_api_export(self):
        from agent import api
        app = self.app()
        with patch.dict(vars(api)):
            vars(api).pop('editable_todos_on', None)
            app.sidebar.radio[0].set_value('🗓️ 캘린더').run()
            self.assertFalse(app.exception)
            app.date_input(key='calendar_month').set_value(date.fromisoformat(DAY)).run()
            self.assertTrue(any('class="quest-dates">진행 기간' in m.value for m in app.markdown))
            self.assertTrue(any('전날부터 이어지는 일정' in m.value for m in app.markdown))
        self.assertEqual(snapshot(), self.before)

    def test_scope_exits_on_cancel_read_or_reset(self):
        app = self.app()
        for action in ('취소', 'TODO 목록 보여줘', '새 채팅'):
            app.chat_input[0].set_value('할 일 수정해줘').run()
            self.assertIn('전체 할 일에서 선택', [b.label for b in app.button])
            if action == '새 채팅':
                self.click(app, action)
            else:
                app.chat_input[0].set_value(action).run()
            self.assertFalse(app.exception)
            self.assertFalse({'날짜에서 선택', '전체 할 일에서 선택'} & {b.label for b in app.button})
            self.assertEqual(app.sidebar.radio[0].value, '🎯 일정')
            self.assertEqual(snapshot(), self.before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
