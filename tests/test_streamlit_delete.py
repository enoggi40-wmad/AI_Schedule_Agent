"""Reproduce deletion through Streamlit chat reruns and an isolated SQLite DB."""
import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0", AI_SCHEDULE_NO_LOGIN="1")

from streamlit.testing.v1 import AppTest
from agent import api, controller
from agent.turn_state import active_operation, classify_turn
from database.connection import db, korea_now


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ollama", action="store_true")
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    day = korea_now().date().isoformat()
    db.executemany("INSERT INTO todo (id,title,progress) VALUES (?,?,'미진행')",
                   [(11, "데이터베이스 수업"), (22, "졸업작품제작")])
    db.executemany("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (?,?,?,?,?)",
                   [(41, 11, day, "13:00", 30), (54, 22, day, "16:00", 240)])
    db.commit()

    def rows():
        return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
                for table in ("todo", "work_sessions")}

    initial = rows()
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180).run()
    ctx = app.session_state.agent_ctx
    assert api.AgentContextV26 is type(ctx)
    assert api.agent_turn_v26 is controller.agent_turn_v26
    assert AppTest.from_file(str(ROOT / "app.py")).run().session_state.agent_ctx is not ctx
    trace = {"app": str(ROOT / "app.py"), "api": api.__file__, "controller": controller.__file__,
             "mode": "ollama" if args.ollama else "scripted", "turns": [],
             "model_calls": 0, "model_responses": 0}

    def client(messages):
        trace["model_calls"] += 1
        if args.ollama:
            result = controller.ollama_chat_v26(messages)
            trace["model_responses"] += 1
            return result
        return {"content": "삭제할 날짜 범위나 회차 ID를 알려주세요."}

    def state():
        operation = active_operation(ctx)
        pending = ctx.pending
        return {"operation": operation.value if operation else None,
                "phase": ("pending_approval" if pending else "waiting_target" if operation
                          and operation.value == "delete" else "idle"),
                "registration": ctx.draft, "repeat_registration": ctx.repeat_draft,
                "delete_target": ctx.delete_target_draft,
                "delete_date": ctx.delete_scope_date, "last_list": ctx.last_displayed_list,
                "pending": pending}

    real_turn = controller.agent_turn_v26

    def turn(text):
        event = {"input": text, "intent": classify_turn(text).intent.value,
                 "before": state(), "calls": []}

        def record(raw, context, **kwargs):
            assert context is ctx

            def profile(frame, kind, _):
                name = frame.f_code.co_name
                if (kind == "call" and frame.f_globals.get("__name__") in
                        {"agent.controller", "agent.actions", "agent.turn_state"} and
                        (name.startswith(("_direct_", "_continue_", "_stage", "_commit", "_display_"))
                         or name in {"_process_turn", "_registration_turn", "_start_named_work",
                                     "_wait_for_delete_target", "clear_work"})):
                    event["calls"].append(name)
            sys.setprofile(profile)
            try:
                result = real_turn(raw, context, client=client, **kwargs)
            finally:
                sys.setprofile(None)
            event["status"] = result["status"]
            return result

        before = rows()
        # app.py imports agent_turn_v26 from agent.controller on every rerun.
        with patch.object(controller, "agent_turn_v26", side_effect=record):
            app.chat_input[0].set_value(text).run()
        assert not app.exception and not app.error and app.session_state.agent_ctx is ctx
        event.update(after=state(), response=app.session_state.chat_log[-1][1],
                     db_unchanged=before == rows())
        trace["turns"].append(json.loads(json.dumps(event, default=str, ensure_ascii=False)))
        return event

    try:
        sequence = ["일정 삭제", "오늘", "오늘 일정중에 하나 삭제할거 있어", "2번", "졸업작품제작"]
        turns = [turn(text) for text in sequence]
        assert [item["status"] for item in turns] == [
            "needs_information", "needs_information", "needs_information",
            "awaiting_user_approval", "awaiting_user_approval"]
        assert turns[0]["after"]["operation"] == "delete"
        assert turns[1]["after"]["last_list"]["items"][1]["id"] == 54
        assert all(item["db_unchanged"] for item in turns) and rows() == initial
        assert ctx.pending["args"]["session_ids"] == [54] and ctx.draft is None
        assert turn("응")["status"] == "committed"
        expected = initial | {"work_sessions": initial["work_sessions"][:1]}
        assert rows() == expected and not active_operation(ctx)
        assert turn("응")["status"] == "no_pending" and rows() == expected

        db.execute("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (54,22,?,'16:00',240)", (day,))
        db.commit()
        initial = rows()
        assert turn("오늘 일정 추가할거야")["after"]["registration"]
        assert turn("일정 삭제")["after"]["registration"] is None
        assert turn("졸업작품제작")["after"]["delete_target"]["title"] == "졸업작품제작"
        assert turn("오늘")["status"] == "awaiting_user_approval"
        assert turn("취소")["status"] == "cancelled"
        assert turn("응")["status"] == "no_pending"
        assert turn("일정 삭제")["status"] == "needs_information"
        assert turn("오늘")["status"] == "needs_information"
        assert turn("날짜 바꿔줘")["after"]["operation"] == "delete"
        assert ctx.draft is None and ctx.pending is None and rows() == initial
        assert turn("졸업작품제작")["after"]["pending"]["args"]["session_ids"] == [54]
        assert turn("취소")["status"] == "cancelled"
        assert turn("일정 삭제")["status"] == "needs_information"
        assert turn("오늘")["status"] == "needs_information"
        assert turn("TODO 목록 보여줘")["after"]["last_list"]["kind"] == "todo"
        assert turn("2번 삭제해줘")["after"]["pending"]["args"]["todo_id"] == 22
        assert turn("취소")["status"] == "cancelled" and rows() == initial

        db.execute("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (67,22,?,'21:00',30)", (day,))
        db.commit()
        initial = rows()
        turn("일정 삭제")
        turn("오늘")
        item = turn("졸업작품제작")
        assert item["status"] == "needs_information" and not ctx.pending
        assert [row["id"] for row in item["after"]["last_list"]["items"]] == [54, 67]
        assert turn("2번")["after"]["pending"]["args"]["session_ids"] == [67]
        assert turn("취소")["status"] == "cancelled" and rows() == initial
        turn("일정 삭제")
        turn("오늘")
        db.execute("UPDATE work_sessions SET minutes=45 WHERE id=54")
        db.commit()
        changed = rows()
        assert turn("2번")["status"] == "needs_information" and not ctx.pending
        assert turn("응")["status"] == "no_pending" and rows() == changed
        assert turn("취소")["status"] == "cancelled"
        model_calls = trace["model_calls"]
        assert model_calls == 0
        if args.ollama:
            # Exercise the actual provider through the same chat endpoint as the
            # deterministic deletion flow, with a non-mutating request.
            assert turn("오늘 일정은 총 몇 개야?")["db_unchanged"]
            assert trace["model_responses"] > 0
        print("PASS: Streamlit deletion routing, reruns, and exact DB change")
    finally:
        if args.trace:
            with args.trace.open("x", encoding="utf-8") as output:
                json.dump(trace, output, ensure_ascii=False, indent=2)
        db.close()


if __name__ == "__main__":
    main()
