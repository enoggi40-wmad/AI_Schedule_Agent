"""Conversation regressions for approval, stale targets and corrected proposals."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from agent.controller import AgentContextV26, agent_turn_v26
from database.connection import db


def missing_model(_messages):
    raise AssertionError("This request has all the information needed for the local handler")


def turn(ctx, text):
    return agent_turn_v26(text, ctx, client=missing_model)


def snapshot():
    return [[tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("todo", "work_sessions")]


def main():
    with db:
        db.executemany("INSERT INTO todo(id,title,domain,progress) VALUES(?,?,?,'미진행')",
                       [(9, "물주기", "Lifestyle"), (25, "물주기", "Careers")])
        db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,30)",
                       [(41, 9, "2099-09-10", "10:00"), (51, 25, "2099-09-11", "09:00")])
    before = snapshot()
    ctx = AgentContextV26()
    assert turn(ctx, "승인할게요")["status"] == "no_pending"
    turn(ctx, "2099-09-11 저녁 일곱 시에 악기 연습 삼십오 분 일정 등록해줘")
    assert ctx.pending["args"]["minutes"] == 35
    assert turn(ctx, "길이는 35분 말고 10분으로 변경해 줘")["action"] == "create_todo"
    assert ctx.pending["args"]["time"] == "19:00" and snapshot() == before
    assert turn(ctx, "승인할게요")["status"] == "committed"
    after = snapshot()
    assert [tuple(r) for r in db.execute("SELECT title,minutes FROM todo WHERE id>25")] == [("악기 연습", 10)]
    # Creation ends with an optional checklist question. Another affirmative
    # should prompt for details without replaying the committed proposal.
    result = turn(ctx, "승인할게요")
    assert result["status"] == "needs_information" and "세부 할 일" in result["message"]
    assert ctx.pending is None and snapshot() == after

    ctx = AgentContextV26()
    turn(ctx, "물주기 TODO를 통째로 지우고 싶어")
    with db:
        db.execute("UPDATE todo SET title='정원 물주기' WHERE id=25")
    after = snapshot()
    assert turn(ctx, "TODO ID:25만 삭제해 줘")["status"] == "needs_information"
    assert not ctx.pending and snapshot() == after

    ctx = AgentContextV26()
    turn(ctx, "2099-09-10 물주기를 15:00에 옮겨 줘")
    assert ctx.pending["args"]["session_id"] == 41
    with db:
        db.execute("UPDATE work_sessions SET minutes=45 WHERE id=41")
    after = snapshot()
    assert turn(ctx, "15시 말고 14:30으로 변경해 줘")["status"] == "needs_information"
    assert not ctx.pending and turn(ctx, "승인합니다")["status"] == "no_pending" and snapshot() == after

    ctx = AgentContextV26()
    assert turn(ctx, "일정 등룍 부탁해. 제목은 음악회야")["status"] == "needs_information"
    assert ctx.draft["fields"]["title"] == "음악회" and ctx.pending is None
    assert turn(ctx, "2099-09-13 오전 11시, 40분")["action"] == "create_todo"
    assert ctx.pending["args"]["title"] == "음악회" and ctx.pending["args"]["minutes"] == 40
    assert turn(ctx, "취소")["status"] == "cancelled" and snapshot() == after
    assert turn(ctx, "일정 삭제해 줘")["status"] == "needs_information"
    listing = turn(ctx, "2099-09-10 회차 목록부터 먼저 보여 줘")
    assert listing["status"] == "answered" and "10:00~10:45" in listing["message"]
    assert turn(ctx, "승인합니다")["status"] == "no_pending" and snapshot() == after
    print("PASS: Korean duration, proposal corrections, stale targets, duplicate approval, intake and read switches")


if __name__ == "__main__":
    main()
