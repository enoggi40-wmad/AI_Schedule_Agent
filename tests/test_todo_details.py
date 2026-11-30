"""Existing-schema copy, real controller turns, SQLite transactions and reopen."""
from contextlib import ExitStack, closing
from datetime import date, timedelta
from hashlib import sha256
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="schedule-details-") as directory, ExitStack() as stack:
        original = Path(directory) / "legacy.sqlite"
        copy = Path(directory) / "copy.sqlite"
        day = (date.today() + timedelta(days=8)).isoformat()
        legacy = sqlite3.connect(original)
        legacy.executescript("""
            CREATE TABLE todo(id INTEGER PRIMARY KEY, title TEXT, content TEXT, domain TEXT,
                deadline TEXT, periodicity TEXT, rhythm TEXT, progress TEXT, complexity TEXT,
                detail INTEGER, subtasks TEXT, notes TEXT, energy TEXT, minutes INTEGER,
                project TEXT, storage TEXT, canceled INTEGER DEFAULT 0);
            CREATE TABLE work_sessions(id INTEGER PRIMARY KEY, todo_id INTEGER, work_date TEXT,
                start_time TEXT, minutes INTEGER, location TEXT DEFAULT '');
        """)
        legacy.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                           "VALUES(?,?,'Careers','미진행',30,?,?)",
                           [(17, "프로젝트 제출", None, "예전 메모"),
                            (28, "자료 확인", '[{"title":"원본","progress":"미진행","id":8}]', "보존")])
        legacy.execute("INSERT INTO work_sessions VALUES(62,17,?,'12:00',30,'')", (day,))
        legacy.commit()
        legacy.close()
        digest = sha256(original.read_bytes()).digest()
        shutil.copyfile(original, copy)
        os.environ.update(TODO_AGENT_DB_PATH=str(copy), TODO_AGENT_DEBUG="0")
        from agent.actions import AgentContextV26
        from agent.controller import agent_turn_v26
        from database.connection import db
        stack.callback(db.close)
        from services.todo_details import checklist, progress_label

        ctx = AgentContextV26()

        def turn(text, client=None):
            def no_model(_messages):
                raise AssertionError(f"Unexpected model call for {text}")
            return agent_turn_v26(text, ctx, client=client or no_model)

        def state():
            return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in ("todo", "work_sessions", "selected_pattern_dates", "travel_times")}

        def approve(text, field, expected, *, client=None):
            before = state()
            result = turn(text, client)
            assert result["status"] == "awaiting_user_approval", result
            assert ctx.pending["args"].get(field) == expected
            assert state() == before
            assert turn("응")["status"] == "committed"
            after = state()
            assert before != after and after["todo"][1] == before["todo"][1]
            return before, after

        baseline = state()
        assert progress_label(checklist(baseline["todo"][0])) == "세부 할 일 없음"
        assert "예전 메모" in turn("프로젝트 제출 노트 보여줘")["message"]
        approve("프로젝트 제출에 기획, 개발, 테스트, 보고서 작성 추가해줘", "todo_id", 17)
        before, after = approve("그중 기획이랑 개발 완료해줘", "todo_id", 17)
        assert before["work_sessions"] == after["work_sessions"] == baseline["work_sessions"]
        todo = after["todo"][0]
        assert todo["progress"] == "진행 중" and todo["notes"] == "예전 메모"
        assert [s["progress"] for s in checklist(todo)] == ["완료", "완료", "미진행", "미진행"]
        assert "2/4 · 50%" in turn("프로젝트 제출 진행률 보여줘")["message"]
        assert turn("응")["status"] == "no_pending" and state() == after

        note = "링크 대신 초안을 먼저 확인.\n최종 제출은 메일로"
        approve("프로젝트 제출 노트: " + note, "todo_id", 17)
        expected = state()
        assert expected["todo"][0] == todo | {"notes": note}
        assert turn("프로젝트 제출 노트를 취소 검토로 수정해줘")["status"] == "awaiting_user_approval"
        assert turn("취소")["status"] == "cancelled" and state() == expected
        assert turn("응")["status"] == "no_pending" and state() == expected
        ctx = AgentContextV26()
        assert note in turn("TODO ID:17 노트 보여줘")["message"]
        with closing(sqlite3.connect(copy)) as reopened:
            assert reopened.execute("SELECT notes FROM todo WHERE id=17").fetchone() == (note,)

        turn(f"{day} 프로젝트 제출 몇 시야?")
        _, moved = approve("그거 저녁 8시로 옮겨줘", "session_id", 62)
        assert moved["todo"] == expected["todo"]
        assert moved["work_sessions"] == [baseline["work_sessions"][0] | {"start_time": "20:00"}]

        def propose_session(_messages):
            return {"tool_calls": [{"function": {"name": "create_session", "arguments":
                    {"todo_id": 17, "date": day, "time": "09:00", "minutes": 30}}}]}
        _, added = approve(f"TODO ID:17에 {day} 09:00 30분 수행 회차 추가해줘", "todo_id", 17,
                           client=propose_session)
        assert added["todo"] == moved["todo"] and len(added["work_sessions"]) == 2
        assert "2/4 · 50%" in turn("프로젝트 제출 진행률 보여줘")["message"]
        approve("그중 테스트랑 보고서 작성 완료해줘", "todo_id", 17)
        assert state()["todo"][0]["progress"] == "완료"
        approve("그중 테스트 미완료로 바꿔줘", "todo_id", 17)
        assert state()["todo"][0]["progress"] == "진행 중"
        assert progress_label(checklist(state()["todo"][0])) == "3/4 · 75%"

        # Another connection changes the same TODO before the approval.
        turn("프로젝트 제출 노트: 오래된 제안")
        with closing(sqlite3.connect(copy)) as concurrent, concurrent:
            concurrent.execute("UPDATE todo SET notes='별도 저장' WHERE id=17")
        latest = state()
        assert turn("응")["status"] == "error" and state() == latest
        assert not ctx.pending and sha256(original.read_bytes()).digest() == digest
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress) VALUES(76,'자료 확인','Lifestyle','미진행')")
        duplicate = state()
        result = turn("자료 확인 노트: 새 자료")
        assert result["status"] == "needs_information" and all(str(i) in result["message"] for i in (28, 76))
        assert turn("TODO ID:17")["status"] == "needs_information" and not ctx.pending
        assert turn("2번")["status"] == "awaiting_user_approval" and ctx.pending["args"]["todo_id"] == 76
        assert state() == duplicate and turn("응")["status"] == "committed"
        assert state()["todo"] == duplicate["todo"][:2] + [duplicate["todo"][2] | {"notes": "새 자료"}]
        assert state()["work_sessions"] == duplicate["work_sessions"]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        print("PASS: legacy copy unchanged, exact checklist+note writes, reopen, session move/add, "
              "parent policy, cancel, duplicate approval and stale proposal")


if __name__ == "__main__":
    main()
