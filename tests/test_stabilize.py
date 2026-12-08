"""Stage 3 (안정화): the conversation of 2026-12-08 replayed offline, plus the screen words.

Two TODOs share the title '데이터 베이스 공부': one tomorrow at 13:00 filed under 생활, one today at 14:00
under 공부. The model is replaced by fixed readings, so this runs without Ollama. Nothing may be saved
before the user approves.
"""
from contextlib import closing
from datetime import timedelta
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="stabilize-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent import understand as u
        from agent import controller, todo_editor
        from agent.actions import AgentContextV26, _registration_domain
        from agent.creation_conflict import MOVE_EXISTING
        from database.connection import db, korea_now
        from services.calendar import format_session_interval
        from services.plain_text import plain

        today = korea_now().date()
        tomorrow = (today + timedelta(days=1)).isoformat()
        later = (today + timedelta(days=3)).isoformat()
        with db:
            db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline) VALUES(?,?,?,?,?,?,?,?)", [
                (8, '데이터 베이스 공부', 'Lifestyle', '미진행', 480, '[]', '', ''),
                (9, '데이터 베이스 공부', 'Class Study', '미진행', 480, '[]', '', ''),
                (1, '졸업 작품 제작', 'Careers', '미진행', 180, '[]', '', '')])
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)", [
                (24, 8, tomorrow, '13:00', 480), (25, 9, later, '14:00', 480), (11, 1, later, '20:00', 180)])

        def stored():
            with closing(sqlite3.connect(path)) as conn:
                return (conn.execute("SELECT id, title, domain, location, notes, subtasks FROM todo ORDER BY id").fetchall(),
                        conn.execute("SELECT * FROM work_sessions ORDER BY id").fetchall())

        before = stored()

        def turn(text, reading, ctx=None):
            ctx = ctx or AgentContextV26(ui_mode='streamlit')
            u.ask_model = lambda _messages: dict(reading)
            return u.understand_turn(text, ctx), ctx

        # 1. A study TODO is filed under 공부, not 생활.
        assert _registration_domain('데이터 베이스 공부', None) == 'Class Study'
        assert _registration_domain('엄마 생신 저녁 식사', None) == 'Relationship'

        # 2. '내일 … 분류도 바꾸고 싶어': tomorrow's TODO (not today's same-name one), then the value is asked.
        result, ctx = turn('내일 데이터 베이스 공부 분류도 바꾸고 싶어', {'kind': 'other', 'targets': []})
        assert result['status'] == 'needs_information', result
        assert '내일 13:00' in result['question'] and '생활' in result['question'], result
        assert '등록되지 않았' not in result['question']
        follow = u.continue_draft('공부', ctx)
        assert follow['status'] == 'awaiting_user_approval', follow
        assert ctx.pending['args'] == {'todo_id': 8, 'changes': {'domain': 'Class Study'}}, ctx.pending
        assert '생활 → 공부' in ctx.pending['summary'] and 'Class' not in ctx.pending['summary']
        assert stored() == before

        # 3. The value in the same sentence: a proposal at once.
        result, ctx = turn('내일 데이터 베이스 공부 분류 공부로 바꿔줘', {'kind': 'edit', 'targets': [], 'field': 'domain'})
        assert ctx.pending and ctx.pending['args']['changes'] == {'domain': 'Class Study'}, result

        # 4. '일정 말고 분류': a move question first, then the correction keeps the same item.
        result, ctx = turn('내일 데이터 베이스 공부 일정 수정하고 싶어', {'kind': 'move', 'targets': []})
        assert result['status'] == 'needs_information' and ctx.understand_draft['kind'] == 'move', result
        follow = u.continue_draft('일정말고 분류', ctx)
        assert follow['status'] == 'needs_information' and '분류를 무엇으로' in follow['question'], follow
        follow = u.continue_draft('공부로 해줘', ctx)
        assert ctx.pending['args'] == {'todo_id': 8, 'changes': {'domain': 'Class Study'}}, follow

        # 5. Title, place, note and sub-tasks are read from the sentence.
        result, ctx = turn('졸업 작품 제작 장소 도서관으로 바꿔줘', {'kind': 'edit', 'targets': [], 'field': 'location'})
        assert ctx.pending['args']['changes'] == {'location': '도서관'}, result
        result, ctx = turn('졸업 작품 제작 제목을 졸작 마무리로 바꿔줘', {'kind': 'edit', 'targets': [], 'field': 'title'})
        assert ctx.pending['args']['changes'] == {'title': '졸작 마무리'}, result
        result, ctx = turn('졸업 작품 제작 메모에 교수님 피드백 반영이라고 적어줘', {'kind': 'edit', 'targets': [], 'field': 'note'})
        assert ctx.pending['args']['changes'] == {'notes': '교수님 피드백 반영'}, result
        result, ctx = turn('졸업 작품 제작 세부 할 일에 자료 조사, 초안 작성 추가해줘',
                           {'kind': 'edit', 'targets': [], 'field': 'subtasks'})
        assert ctx.pending['action'] == 'update_todo_details' and '자료 조사, 초안 작성' in ctx.pending['summary'], result
        assert stored() == before

        # 6. The model's own yes/no question with no proposal behind it is not shown; '응' then gets plain words.
        ctx = AgentContextV26(ui_mode='streamlit')
        fake = lambda _messages: {'content': '내일 데이터 베이스 공부를 추가할까요? (예: "네", 아니면 "아니")'}
        result = controller.agent_turn_v26('데이터 베이스 공부 분류를 수정하고 싶어', ctx, client=fake)
        shown = result.get('message') or result.get('question') or ''
        assert '추가할까요' not in shown and not ctx.pending, result
        result = controller.agent_turn_v26('응', ctx)
        assert result['status'] == 'no_pending' and '저장할 변경 내용이 없어요' in result['message'], result
        assert stored() == before

        # 7. Screen words: next-day end time as (T), no 회차, no '(수행 시간 겹침)', right particles.
        row = {'work_date': later, 'start_time': '22:15', 'minutes': 180}
        assert format_session_interval(row) == '22:15~01:15(T)'
        assert '회차' not in MOVE_EXISTING
        text = plain("‘졸업 작품 제작’ 20:00~23:00 회차와 겹쳐 (수행 시간 겹침). 기존 일정로 둘까?")
        assert text == "‘졸업 작품 제작’ 20:00~23:00 일정과 겹쳐. 기존 일정으로 둘까?", text
        assert '승인할' not in plain('승인할 변경 제안이 없어.')

        # 7b. '오늘 날짜 홈으로 이동해' moves the screen, not a schedule; '졸업 작품 제작 내일로 이동해' is a move.
        ctx = AgentContextV26(ui_mode='streamlit')
        result = controller.agent_turn_v26('오늘 날짜 홈으로 이동해', ctx)
        assert result['status'] == 'navigate' and result['day'] == today.isoformat(), result
        assert result['message'] == '화면을 오늘로 바꿨어요.' and not ctx.pending, result
        from agent.navigation import navigation_day
        assert navigation_day('졸업 작품 제작 내일로 이동해') is None
        assert '(오늘 14:00)' in plain(f'1. 데이터 베이스 공부 ({today.isoformat()} 14:00)')
        assert '목록 번호' not in plain('목록 번호나 제목을 알려줘.')
        assert stored() == before

        # 8. Home card: deleting one session is a proposal first; nothing is removed before approval.
        with db:
            todo = dict(db.execute('SELECT * FROM todo WHERE id=1').fetchone())
            session = dict(db.execute('SELECT * FROM work_sessions WHERE id=11').fetchone())
        proposal = todo_editor.propose_session_delete(todo, session)
        assert proposal.pending['action'] == 'delete_sessions_by_ids' and proposal.pending['args']['session_ids'] == [11]
        assert stored() == before
        todo_editor.confirm(proposal)
        assert all(row[0] != 11 for row in stored()[1])
    print('stage 3 stabilize: all checks passed')


if __name__ == '__main__':
    main()
