"""Verify natural-language proposals and exact writes against an isolated SQLite DB."""
from datetime import timedelta
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from database.connection import db, korea_now


def state():
    return {table: [dict(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("todo", "work_sessions")}


def turn(ctx, text):
    def unexpected(_):
        raise AssertionError(f"Unexpected model call for {text}")
    return agent_turn_v26(text, ctx, client=unexpected)


def verify(ctx, before, table, target, changes):
    assert state() == before and ctx.pending, ctx.pending
    assert turn(ctx, "응")["status"] == "committed"
    expected = dict(before)
    expected[table] = [row | changes if row["id"] == target else row for row in before[table]]
    assert state() == expected
    assert turn(ctx, "응")["status"] == "no_pending" and state() == expected


def main():
    day = (korea_now().date() + timedelta(days=1)).isoformat()
    with db:
        db.executemany("INSERT INTO todo(id,title,domain,progress) VALUES(?,?,'Lifestyle','미진행')",
                       [(11, "운동"), (40, "그림")])
        db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,30)",
                       [(71, 11, day, "15:00"), (20, 40, day, "10:00")])
    for new, value in [("‘계정 삭제 신청’", "계정 삭제 신청"), ("자료 등록 취소 검토", "자료 등록 취소 검토")]:
        ctx = AgentContextV26()
        before = state()
        assert turn(ctx, f"운동 일정 제목을 {new}으로 바꿔줘")["action"] == "update_todo"
        verify(ctx, before, "todo", 11, {"title": value})
        with db:
            db.execute("UPDATE todo SET title='운동' WHERE id=11")
    ctx = AgentContextV26()
    before = state()
    for text in ("TODO ID:11 수정", "제목", "달리기 기록 삭제 검토"):
        turn(ctx, text)
    verify(ctx, before, "todo", 11, {"title": "달리기 기록 삭제 검토"})
    with db:
        db.execute("UPDATE todo SET title='운동' WHERE id=11")
    for inquiry, request, time in [
        ("내일 운동 몇 시야?", "그거 저녁 8시로 옮겨줘", "20:00"),
        (f"{day} 운동 시작 시각이 언제야?", "그 회차만 40분 앞당겨 줘", "19:20"),
        (f"{day} 운동 시작 시각 확인해 줘", "그 운동은 오후 4시 40분으로 미뤄 줘", "16:40"),
    ]:
        ctx = AgentContextV26()
        before = state()
        assert turn(ctx, inquiry)["status"] == "answered"
        assert turn(ctx, request)["action"] == "reschedule_session"
        assert ctx.pending["args"]["session_id"] == 71
        verify(ctx, before, "work_sessions", 71, {"start_time": time})
    ctx = AgentContextV26()
    before = state()
    turn(ctx, "내일 일정 보여줘")
    assert turn(ctx, "그거 저녁 8시로 옮겨줘")["status"] == "needs_information"
    assert turn(ctx, "TODO ID:11")["status"] == "needs_information" and not ctx.pending
    assert turn(ctx, "2번")["action"] == "reschedule_session"
    verify(ctx, before, "work_sessions", 71, {"start_time": "20:00"})
    before = state()
    ctx = AgentContextV26()
    turn(ctx, "TODO ID:11 수정")
    turn(ctx, "제목")
    assert turn(ctx, "TODO ID:40 삭제해줘")["action"] == "delete_todo"
    assert ctx.pending["args"]["todo_id"] == 40
    assert turn(ctx, "취소")["status"] == "cancelled" and state() == before
    for session_args in ({}, {"todo_id": 11}):
        ctx = AgentContextV26()
        fields = {"date": day, "time": "09:10", "minutes": 15}
        def ambiguous_tools(_messages):
            return {"tool_calls": [{"function": {"name": name, "arguments": args}} for name, args in (
                ("search_todos", {"query": "운동"}),
                ("create_session", fields | session_args),
                ("create_todo", fields | {"title": "우산 찾기", "domain": "Lifestyle"}))]}
        agent_turn_v26(f"{day} 09:10에 우산 찾기 15분 일정 추가", ctx, client=ambiguous_tools)
        assert ctx.pending["action"] == "create_todo" and ctx.pending["args"]["title"] == "우산 찾기"
        assert state() == before and turn(ctx, "취소")["status"] == "cancelled"
    print("PASS: rename, actual delete, absolute/relative move, ambiguity, ordinal, exact commit, duplicate approval")


if __name__ == "__main__":
    main()
