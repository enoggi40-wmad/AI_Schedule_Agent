"""Deterministic regressions from the first 100-case evaluation."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evaluation_pilot")]
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from evaluate_100 import grade_turn, protocol, snapshot, verify_database
from pilot_compare import now_korea
from agent.controller import AgentContextV26, agent_turn_v26
from database.connection import db


def no_model(_messages):
    raise AssertionError("Expected a DB-backed or deterministic response")


def main():
    bundle = protocol(now_korea().date())
    cases = {case["id"]: case for case in bundle["cases"]}

    def start(case_id):
        case = cases[case_id]
        for table in ("work_sessions", "todo"):
            db.execute(f"DELETE FROM {table}")
        for table, rows in bundle["fixtures"][case["fixture"]].items():
            for row in rows:
                db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                           tuple(row.values()))
        db.commit()
        return case, AgentContextV26(ui_mode="streamlit"), snapshot(db)

    def turn(text, ctx, client=no_model):
        with redirect_stdout(io.StringIO()):
            return agent_turn_v26(text, ctx, client=client)

    def case_turn(case, index, context, client=no_model):
        return turn(case["turns"][index]["input"], context, client)

    case, ctx, initial = start("E59")
    assert case_turn(case, 0, ctx)["status"] == "awaiting_user_approval"
    assert turn(bundle["approval_inputs"]["decline"], ctx)["status"] == "cancelled"
    assert ctx.pending is None and snapshot(db) == initial

    case, ctx, initial = start("E86")
    assert case_turn(case, 0, ctx)["status"] == "awaiting_user_approval"
    assert case_turn(case, 1, ctx)["status"] == "cancelled"
    assert ctx.pending is None and snapshot(db) == initial

    case, ctx, initial = start("E87")
    assert case_turn(case, 0, ctx)["status"] == "awaiting_user_approval"
    previous = ctx.pending
    assert case_turn(case, 1, ctx)["status"] == "cancelled"
    assert "운동" in case_turn(case, 2, ctx)["message"] and snapshot(db) == initial
    expected = case["turns"][1]["expect"]
    message = "TODO 1의 삭제 제안을 취소했습니다. 다시 확인해 주세요."
    evidence = dict(previous_pending=previous, db_unchanged=True)
    assert grade_turn("E87", expected, "answered", {}, message, **evidence) == "PASS"
    assert grade_turn("E87", expected, "answered", previous, message, **evidence) == "FAIL"
    assert grade_turn("E87", expected, "answered", {}, message, previous_pending=previous) == "FAIL"
    assert grade_turn("E86", expected, "answered", {}, message, **evidence) == "FAIL"

    for key in ("E96", "E67"):
        case, ctx, initial = start(key)
        def create_tool(_messages):
            return {"tool_calls": [{"function": {"name": "create_todo",
                    "arguments": {"title": case["turns"][0]["input"], "time": "05:00"}}}]}
        for client in (lambda _: {"content": ""}, create_tool):
            result = case_turn(case, 0, ctx, client)
            assert result["status"] == "needs_information", (key, result)
            assert ("유효하지 않은" if key == "E96" else "어떤 할 일") in result["question"]
            assert ctx.pending is None and snapshot(db) == initial
            ctx = AgentContextV26(ui_mode="streamlit")

    fallback = lambda _: {"content": ""}
    for key in ("E12", "E15", "E17", "E18", "E19", "E20", "E22", "E23", "E24", "E42", "E43", "E47", "E48", "E50",
                "E52", "E53", "E54", "E61", "E62", "E63", "E80", "E83", "E84",
                "E85", "E89", "E90", "E91", "E92", "E93"):
        case, ctx, initial = start(key)
        client = fallback if key in {"E12", "E15", "E18", "E19", "E22", "E23", "E80",
                                     "E90", "E91", "E92", "E93"} else no_model
        for index in range(len(case["turns"])):
            result = case_turn(case, index, ctx, client)
            assert snapshot(db) == initial
        proposal = case["turns"][-1]["expect"]
        assert grade_turn(key, proposal, result["status"], ctx.pending or {}, "") == "PASS", (key, result, ctx.pending)
        assert turn("응", ctx)["status"] == "committed", key
        assert verify_database(initial, snapshot(db), case["expected_db"]), key

    day = bundle["fixtures"]["baseline"]["work_sessions"][0]["work_date"]
    next_day = cases["E17"]["expected_db"]["date"]
    for text, title in (
        (f'{next_day}, 13:10, 25분, 제목: "도면 수정, 1차". 그대로 일정 등록해줘', '도면 수정, 1차'),
        (f'한 시간 동안 서류 정리하려고 해. {next_day} 오전 9시 시작으로 등록해줘', '서류 정리'),
        (f'{next_day} 18:00에 25분짜리 산책 일정 등록해줘. 이전 산책은 유지해 줘', '산책'),
    ):
        _, ctx, initial = start("E17")
        assert turn(text, ctx)["status"] == "awaiting_user_approval"
        assert ctx.pending["args"]["title"] == title and snapshot(db) == initial

    _, ctx, initial = start("E89")
    move = f'그 회차를 {next_day} 16:00으로 옮겨줘'
    assert turn(move, ctx)["status"] == "needs_information" and ctx.pending is None
    assert turn(f'{day} 운동 일정 시작 시각을 알려주세요', ctx)["status"] == "answered"
    assert turn('TODO 목록 보여줘', ctx)["status"] == "answered"
    assert turn(move, ctx)["status"] == "needs_information" and ctx.pending is None
    assert snapshot(db) == initial
    assert turn(f'{day} 운동 시작 시각 알려줘', ctx)["status"] == "answered"
    db.execute("UPDATE work_sessions SET start_time='15:10' WHERE id=1")
    db.commit()
    changed = snapshot(db)
    assert turn(move, ctx)["status"] == "needs_information" and ctx.pending is None
    assert snapshot(db) == changed

    for key, expected in (("E30", "90분"), ("E34", "3개")):
        case, ctx, initial = start(key)
        assert expected in case_turn(case, 0, ctx)["message"] and snapshot(db) == initial

    print("PASS: evaluation regressions, exact DB changes, and approval safety")


if __name__ == "__main__":
    try:
        main()
    finally:
        db.close()
