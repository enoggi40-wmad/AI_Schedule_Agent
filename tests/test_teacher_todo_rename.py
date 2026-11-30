"""Regression for renaming one of several TODOs with the same title."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from database.connection import db


def snapshot():
    return [dict(row) for row in db.execute("SELECT * FROM todo ORDER BY id")]


def turn(text, ctx):
    def unexpected_model(_messages):
        raise AssertionError("Explicit duplicate rename should use the verified candidate list")

    return agent_turn_v26(text, ctx, client=unexpected_model)


def main():
    with db:
        db.executemany("INSERT INTO todo (id,title,domain,project,progress) VALUES (?,?,?,?,'미진행')",
                       [(11, "기획 회의", "Careers", "같은 프로젝트"), (38, "기획 회의", "Relationship", "같은 프로젝트")])
    before = snapshot()
    for selection in ("TODO ID:38", "2번"):
        ctx = AgentContextV26()
        ask = turn("기획 회의 TODO 제목을 '자료 검토'로 바꿔줘", ctx)
        assert ask["status"] == "needs_information"
        assert all(term in ask["message"] for term in ("11", "38", "Careers", "Relationship", "자료 검토"))
        assert ctx.pending is None and snapshot() == before
        assert turn("ID:99", ctx)["status"] == "needs_information"
        assert ctx.pending is None and snapshot() == before
        assert turn(selection, ctx)["status"] == "awaiting_user_approval"
        assert ctx.pending["args"] == {"todo_id": 38, "changes": {"title": "자료 검토"}}
        assert snapshot() == before
        assert turn("응", ctx)["status"] == "committed"
        after = snapshot()
        assert after == [before[0], before[1] | {"title": "자료 검토"}]
        assert turn("응", ctx)["status"] == "no_pending" and snapshot() == after
        with db:
            db.execute("UPDATE todo SET title=? WHERE id=38", (before[1]["title"],))

    stale = AgentContextV26()
    turn("기획 회의 TODO 제목을 '자료 검토'로 바꿔줘", stale)
    with db:
        db.execute("UPDATE todo SET project='별도 변경' WHERE id=38")
    changed = snapshot()
    assert turn("TODO ID:38", stale)["status"] == "needs_information"
    assert stale.pending is None and snapshot() == changed
    print("PASS: distinguish duplicate TODOs, keep rename value, reject stale selection, commit once")


if __name__ == "__main__":
    main()
