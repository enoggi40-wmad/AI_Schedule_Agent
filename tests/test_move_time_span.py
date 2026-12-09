"""12-09 대화: '데이터 베이스 공부 시간 변경할거야 오후 3시 ~ 오후 5시 30분 까지로'.

Before: the AI asked which session (offering yesterday's), asked the time again, dropped '5시반'
(15:00~17:00), answered '5시 30분 이라고' with a proposal-looking text and no real proposal, so
'좋아' found nothing to save. The proposal also showed ISO dates and '(120분)'.
Now: a time range sets the start and the length, a session that already happened is not chosen
unless a date names it, a correction re-makes the real proposal, and '좋아' saves it.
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
    with tempfile.TemporaryDirectory(prefix="move-span-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent.actions import AgentContextV26
        from agent.controller import agent_turn_v26
        from agent.understand import time_span
        from database.connection import db, korea_now

        for text, expected in (('오후 3시 ~ 오후 5시 30분 까지로', ('15:00', 150)), ('오후 3시 ~ 5시반', ('15:00', 150)),
                               ('3시부터 5시 반까지', ('15:00', 150)), ('15:00-17:30', ('15:00', 150)),
                               ('오전 10시부터 1시까지', ('10:00', 180)), ('10시~12시', ('10:00', 120)),
                               ('오후 3시에', None)):
            assert time_span(text) == expected, (text, time_span(text))

        today = korea_now().date()
        iso = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731

        def reset():
            with db:
                db.execute('DELETE FROM work_sessions')
                db.execute('DELETE FROM todo')
                db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                           "VALUES(1,'데이터 베이스 공부','Class Study','미진행',120,'[]','')")
                db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(1,1,?,'14:00',120)",
                           (iso(-1),))
                db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(2,1,?,'20:15',120)",
                           (iso(1),))

        def stored():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT id,work_date,start_time,minutes FROM work_sessions ORDER BY id").fetchall()

        def check_plain(summary):
            for bad in ('회차', 'ID', '&#39;', '(120분)', iso(1), iso(-1)):
                assert bad not in summary, (bad, summary)

        # The owner's dialogue.
        reset()
        before = stored()
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('데이터 베이스 공부 시간 변경할거야 오후 3시 ~ 오후 5시 30분 까지로', ctx)
        assert result['status'] == 'awaiting_user_approval', result  # no question: yesterday's session is not offered
        args = ctx.pending['args']
        assert (args['session_id'], args['date'], args['time'], args['minutes']) == (2, iso(1), '15:00', 150), args
        summary = ctx.pending['summary']
        assert summary == '‘데이터 베이스 공부’를 내일 20:15–22:15에서 내일 15:00–17:30(2시간 30분)으로 바꿀까요?', summary
        check_plain(summary)
        result = agent_turn_v26('5시 30분 이라고', ctx)
        assert result['status'] == 'awaiting_user_approval' and ctx.pending['args']['minutes'] == 150, result
        result = agent_turn_v26('6시까지라고', ctx)
        assert result['status'] == 'awaiting_user_approval' and ctx.pending['args']['minutes'] == 180, result
        assert '15:00–18:00(3시간)' in ctx.pending['summary'], ctx.pending['summary']
        assert stored() == before, 'a proposal wrote to the database'
        result = agent_turn_v26('좋아', ctx)
        assert result['status'] == 'committed', result
        assert result['message'] == '‘데이터 베이스 공부’를 내일 15:00~18:00으로 바꿨어요.', result
        assert stored() == [(1, iso(-1), '14:00', 120), (2, iso(1), '15:00', 180)], stored()

        # Asked for the time first, then answered with a range.
        reset()
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('데이터 베이스 공부 옮길래', ctx)
        assert result['status'] == 'needs_information' and '어제' not in result['question'], result
        result = agent_turn_v26('오후 3시 ~ 5시반', ctx)
        assert result['status'] == 'awaiting_user_approval', result
        assert (ctx.pending['args']['time'], ctx.pending['args']['minutes']) == ('15:00', 150), ctx.pending
        check_plain(ctx.pending['summary'])

        # With a date: the rule path (no model) also takes the range.
        reset()
        ctx = AgentContextV26(ui_mode='streamlit')
        day = today + timedelta(days=1)
        result = agent_turn_v26(f'{day.month}월 {day.day}일 데이터 베이스 공부 오후 3시부터 5시 반까지로 옮겨줘', ctx)
        assert result['status'] == 'awaiting_user_approval', result
        assert (ctx.pending['args']['date'], ctx.pending['args']['time'], ctx.pending['args']['minutes']) == (
            iso(1), '15:00', 150), ctx.pending
    print('move with a time range: ok')


if __name__ == '__main__':
    main()
