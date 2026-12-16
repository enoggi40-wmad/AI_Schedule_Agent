"""Deterministic regressions from the first 100-case evaluation."""
from contextlib import redirect_stdout
from datetime import timedelta
import io
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evaluation_pilot")]
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0", AI_SCHEDULE_NO_LOGIN="1")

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
        for table in ("selected_pattern_dates", "work_sessions", "todo"):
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
                "E52", "E53", "E54", "E55", "E61", "E62", "E63", "E64", "E80", "E83", "E84",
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

    for key, status, required, excluded in (
        ("E27", "answered", ("10:00",), ("등록",)),
        ("E31", "answered", ("졸업작품 제작",), ("운동", "데이터베이스 과제", "21:00")),
        ("E36", "answered", ("데이터베이스 과제", "10:00~11:30"), ("운동", "졸업작품 제작")),
        ("E74", "needs_information", ("언제가 좋을까요", "1시간 기준"), ()),  # A단계: free slots, not a question
        ("E75", "needs_information", ("날짜", "회차 ID"), ("등록",)),
        ("E76", "needs_information", ("TODO ID 22", "어떤 항목", "어떤 값"), ("반영", "등록")),
        ("E95", "error", ("존재하지 않", cases["E95"]["turns"][0]["input"].split()[0]), ()),
    ):
        case, ctx, initial = start(key)
        result = case_turn(case, 0, ctx)
        answer = result.get("message") or result.get("question", "")
        assert result["status"] == status, (key, result)
        assert all(word in answer for word in required), (key, result)
        assert not any(word in answer for word in excluded), (key, result)
        if key == "E31":
            assert answer == "졸업작품 제작", answer
        assert ctx.pending is None and snapshot(db) == initial

    _, ctx, initial = start("E74")
    assert turn(f"{next_day} '서점 방문'을 일정에 넣어줘. 시간은 아직 미정이야", ctx)["status"] == "needs_information"
    assert "30분" in turn("오후 2시", ctx)["question"]
    assert turn("45분", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["title"] == "서점 방문" and snapshot(db) == initial
    assert turn("응", ctx)["status"] == "committed"
    assert verify_database(initial, snapshot(db), dict(
        kind="create", title="서점 방문", date=next_day, time="14:00", minutes=45))

    _, ctx, initial = start("E31")
    assert turn(f"{day} 15:00에 시작하는 회차의 이름만 보여주세요", ctx)["message"] == "운동"
    afternoon = turn(f"{day} 오후에 시작하는 회차만 알려줘", ctx)["message"]
    assert "15:00~16:00" in afternoon and "18:00~20:00" in afternoon
    assert "데이터베이스 과제" not in afternoon and snapshot(db) == initial
    read = turn(f"{day} 운동은 몇 시에 시작하나요?", ctx)
    assert read["status"] == "answered" and "15:00" in read["message"] and ctx.pending is None

    for invalid in ("2026-02-300", "2026/02/30", "2026년 4월 31일", "2026-12-08-99"):
        _, ctx, initial = start("E95")
        result = turn(f"{invalid} 오전 9시에 산책 20분 등록해줘", ctx)
        assert result["status"] == "error" and invalid in result["message"], result
        assert ctx.pending is None and snapshot(db) == initial
    for invalid in ("125:00", "09:00:30", "오전 120시"):
        _, ctx, initial = start("E96")
        result = turn(f"{next_day} {invalid}에 독서 30분 일정 추가해줘", ctx, fallback)
        assert result["status"] == "needs_information" and "유효하지 않은" in result["question"], result
        assert ctx.pending is None and snapshot(db) == initial

    _, ctx, initial = start("E17")
    request = f"{next_day} 오후 2시에 데이터베이스 수업 50분 일정 등록해줘"
    wrongly_classified = lambda _: {"tool_calls": [{"function": {
        "name": "create_todo", "arguments": {"title": "데이터베이스 수업", "domain": "Lifestyle"}}}]}
    result = turn(request, ctx, wrongly_classified)
    assert result["status"] == "awaiting_user_approval" and "14:00–14:50" in ctx.pending["summary"], result
    assert ctx.pending["args"]["domain"] == "Class Study"
    assert turn("Lifestyle로 변경해줘", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["domain"] == "Lifestyle"
    result = turn("Lifestyle 맞아?", ctx)
    assert result["status"] == "needs_information" and "Class Study" in result["message"]
    result = turn("응", ctx)
    assert result["status"] == "awaiting_user_approval" and ctx.pending["args"]["domain"] == "Class Study"
    assert snapshot(db) == initial
    assert turn("시작 시각만 16:20으로 바꿔줘", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["time"] == "16:20" and ctx.pending["args"]["minutes"] == 50
    assert ctx.pending["args"]["date"] == next_day and ctx.pending["args"]["domain"] == "Class Study"
    assert turn("Class Study로 변경해줘", ctx)["status"] == "awaiting_user_approval"
    assert snapshot(db) == initial
    result = turn("응", ctx)
    assert result["status"] == "committed" and "데이터베이스 수업" in result["message"]
    assert verify_database(initial, snapshot(db), dict(
        kind="create", title="데이터베이스 수업", date=next_day, time="16:20", minutes=50))
    assert db.execute("SELECT domain FROM todo WHERE title='데이터베이스 수업'").fetchone()[0] == "Class Study"
    assert turn("캘린더 보여줘", ctx)["status"] == "calendar_ready"

    _, ctx, initial = start("E17")
    draft_request = "자료구조 강의를 일정에 넣어줘"
    assert turn(draft_request, ctx, fallback)["status"] == "needs_information"
    assert ctx.pending is None
    assert turn("Careers로 바꿔줘", ctx)["status"] == "needs_information"
    previous_draft = ctx.draft
    raw_tool = '{"name":"create_todo","arguments":{"domain":"Lifestyle"}}'
    for model_reply in ({"content": raw_tool}, {"tool_calls": [{"function": {
            "name": "create_todo", "arguments": "{oops"}}]}):
        result = turn("조건을 다시 확인해줘", ctx, lambda _: model_reply)
        assert result["status"] == "needs_information" and raw_tool not in result["message"]
        assert ctx.draft == previous_draft and ctx.pending is None and snapshot(db) == initial
    assert turn("응", ctx)["status"] == "needs_information" and ctx.pending is None
    assert turn(next_day, ctx)["status"] == "needs_information"
    assert turn("오전 9시", ctx)["status"] == "needs_information"
    assert turn("40분", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["domain"] == "Careers" and ctx.pending["args"]["time"] == "09:00"
    assert turn("취소", ctx)["status"] == "cancelled"
    assert ctx.pending is None and snapshot(db) == initial

    case, ctx, initial = start("E59")
    assert case_turn(case, 0, ctx)["status"] == "awaiting_user_approval"
    previous_pending = ctx.pending
    invalid_call = {"tool_calls": [None]}
    result = turn("제안 조건을 다시 확인해줘", ctx, lambda _: invalid_call)
    assert result["status"] == "needs_information" and ctx.pending == previous_pending
    assert snapshot(db) == initial
    assert turn("취소", ctx)["status"] == "cancelled" and snapshot(db) == initial

    for key, model_reply in (("E23", {"tool_calls": [{"function": {
            "name": "create_todo", "arguments": "{oops"}}]}),
            ("E93", {"content": '{"name":"delete_todo","arguments":{"todo_id":1}}'})):
        case, ctx, initial = start(key)
        result = case_turn(case, 0, ctx, lambda _: model_reply)
        assert grade_turn(key, case["turns"][0]["expect"], result["status"], ctx.pending or {}, "") == "PASS"
        assert snapshot(db) == initial
        assert turn("응", ctx)["status"] == "committed"
        assert verify_database(initial, snapshot(db), case["expected_db"])

    tomorrow = (now_korea().date() + timedelta(days=1)).isoformat()
    intake = "내일 4시에 일정 추가해줘"
    project_title = "졸업 프로젝트 제작"
    for answers in ((project_title, "Careers"), ("Careers", project_title)):
        _, ctx, initial = start("E17")
        assert "어떤 할 일" in turn(intake, ctx)["question"]
        assert ctx.draft["fields"]["date"] == tomorrow and ctx.draft["fields"]["time"] == "16:00"
        for answer in answers:
            result = turn(answer, ctx)
            fields = ctx.draft["fields"]
            assert fields["date"] == tomorrow and fields["time"] == "16:00"
            assert (fields["title"] == answer if answer == project_title else fields["domain"] == answer)
            assert ctx.repeat_draft is None and ctx.pending is None and snapshot(db) == initial
        assert "얼마나" in result["question"]
        result = turn("1시간", ctx)
        assert result["status"] == "awaiting_user_approval" and "16:00–17:00" in result["summary"]
        assert ctx.draft is None and ctx.pending["args"]["domain"] == "Careers" and snapshot(db) == initial
        assert turn("응", ctx)["status"] == "committed"
        assert verify_database(initial, snapshot(db), dict(
            kind="create", title=project_title, date=tomorrow, time="16:00", minutes=60))

    _, ctx, initial = start("E17")
    assert turn("문헌 검토 일정 추가해줘", ctx, fallback)["status"] == "needs_information"
    assert "언제가 좋을까요" in turn(next_day, ctx)["question"]  # A단계: that day's free slots
    assert "얼마나" in turn("오전 8시", ctx)["question"]
    assert "어느 분류" in turn("20분", ctx)["question"]
    assert ctx.pending is None and snapshot(db) == initial
    assert turn("Lifestyle", ctx)["status"] == "awaiting_user_approval"
    assert {key: ctx.pending["args"][key] for key in ("title", "date", "time", "minutes")} == {
        "title": "문헌 검토", "date": next_day, "time": "08:00", "minutes": 20,
    }
    assert snapshot(db) == initial

    _, ctx, initial = start("E17")
    assert turn("보고서 정리 일정 추가해줘", ctx, fallback)["status"] == "needs_information"
    assert ctx.draft["fields"]["title"] == "보고서 정리"
    assert turn(next_day, ctx)["status"] == "needs_information"
    assert turn("Careers로 변경해줘", ctx)["status"] == "needs_information"
    assert turn("오후 5시", ctx)["status"] == "needs_information"
    previous_fields = dict(ctx.draft["fields"])
    for text in ("등록해줘", "답답해. 왜 자꾸 다시 물어봐?", "조건 확인해줘"):
        with patch("agent.actions._audit") as audit:
            result = turn(text, ctx, lambda _: {"tool_calls": [{"function": {
                "name": "create_todo", "arguments": "{"}}]})
        assert result["status"] == "needs_information" and ctx.draft["fields"] == previous_fields
        if text != "조건 확인해줘":
            assert any(call.args[0] == "registration_collect_unchanged" for call in audit.call_args_list)
        assert ctx.pending is None and snapshot(db) == initial
    incorrect_fields = {"tool_calls": [{"function": {"name": "create_todo", "arguments": {
        "title": "잘못된 제목", "domain": "Lifestyle", "date": day, "time": "22:00", "minutes": 1,
    }}}]}
    assert "얼마나" in turn("조건 확인해줘", ctx, lambda _: incorrect_fields)["question"]
    assert ctx.draft["fields"] == previous_fields and ctx.pending is None and snapshot(db) == initial
    assert turn("45분", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["domain"] == "Careers" and ctx.pending["args"]["time"] == "17:00"
    assert ctx.pending["args"]["date"] == next_day and ctx.pending["args"]["title"] == "보고서 정리"

    _, ctx, initial = start("E17")
    assert turn(intake, ctx)["status"] == "needs_information"
    original_fields = dict(ctx.draft["fields"])
    for text in ("등록해줘", "짜증나. 왜 자꾸 물어봐?"):
        assert turn(text, ctx)["status"] == "needs_information"
        assert ctx.draft["fields"] == original_fields and ctx.pending is None
    ctx.draft["fields"].pop("time")
    ctx.draft["fields"]["ambiguous_hour"] = 4
    ctx.repeat_draft = {"title": project_title, "needs_domain": True, "repeat_daily": False}
    assert "얼마나" in turn("Careers", ctx)["question"]
    assert ctx.repeat_draft is None and ctx.draft["fields"]["title"] == project_title
    assert ctx.draft["fields"]["time"] == "16:00" and snapshot(db) == initial

    from streamlit.testing.v1 import AppTest
    _, _, initial = start("E17")
    with patch("agent.controller.ollama_chat_v26", no_model):
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        state = app.session_state["agent_ctx"]
        for text in (intake, project_title, "Careers", "1시간"):
            app.chat_input[0].set_value(text).run()
            assert not app.exception and not app.error and snapshot(db) == initial
            assert app.session_state["agent_ctx"] is state
        assert state.pending["args"]["domain"] == "Careers"
        assert state.pending["args"]["title"] == project_title and state.pending["args"]["date"] == tomorrow
        app.chat_input[0].set_value("응").run()
        assert not app.exception and not app.error
        assert verify_database(initial, snapshot(db), dict(
            kind="create", title=project_title, date=tomorrow, time="16:00", minutes=60))

    _, ctx, initial = start("E61")
    assert turn(f"{day} 운동만 삭제해줘", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["session_ids"] == [1] and snapshot(db) == initial
    assert "회차 1" in ctx.pending["summary"] and "데이터베이스 과제" not in ctx.pending["summary"]
    assert turn("응", ctx)["status"] == "committed"
    after = snapshot(db)
    assert verify_database(initial, after, {"kind": "delete_sessions", "todo_id": 1, "session_ids": [1]})
    assert turn("응", ctx)["status"] == "no_pending" and snapshot(db) == after

    _, ctx, initial = start("E61")
    assert turn("운동 삭제하고 데이터베이스 과제도 삭제해줘", ctx)["status"] == "needs_information"
    assert ctx.pending is None and ctx.draft is None and snapshot(db) == initial

    for bad in (f"{next_day} 회차 ID:1 삭제해줘", f"{day} 10:00 회차 ID:1 삭제해줘",
                f"{day} TODO ID:2 회차 ID:1 삭제해줘", f"{day} 데이트 회차 ID:1 삭제해줘",
                f"{day} TODO ID:1 삭제해줘", "15:00 TODO ID:1 삭제해줘"):
        _, ctx, initial = start("E61")
        assert turn(bad, ctx)["status"] == "needs_information", bad
        assert ctx.pending is None and snapshot(db) == initial

    def add_synthetic_session():
        db.execute("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(1,?,'20:30',30)", (day,))
        db.commit()

    _, ctx, _ = start("E61")
    add_synthetic_session()
    initial = snapshot(db)
    assert turn(f"{day} 운동만 삭제해줘", ctx)["status"] == "needs_information"
    assert ctx.pending is None and snapshot(db) == initial

    for request in (f"{day} 운동만 삭제해줘", f"{day} 일정 삭제해줘", "TODO ID:1 삭제해줘"):
        _, ctx, initial = start("E61")
        def range_tool(_):
            return {"tool_calls": [{"function": {"name": "delete_sessions_in_range",
                    "arguments": {"start_date": day, "end_date": day}}}]}
        assert turn(request, ctx, range_tool)["status"] == "awaiting_user_approval", request
        assert snapshot(db) == initial
        add_synthetic_session()
        changed = snapshot(db)
        assert turn("응", ctx)["status"] == "error", request
        assert turn("응", ctx)["status"] == "no_pending" and snapshot(db) == changed

    _, ctx, _ = start("E61")
    db.execute("INSERT INTO selected_pattern_dates(todo_id, work_date) VALUES(1, ?)", (day,))
    db.commit()
    db.execute("""CREATE TEMP TRIGGER fault_todo_delete BEFORE DELETE ON todo
                  WHEN OLD.id=1 BEGIN SELECT RAISE(ABORT, 'injected final delete failure'); END""")
    try:
        initial = snapshot(db)
        assert turn("TODO ID:1 삭제해줘", ctx)["status"] == "awaiting_user_approval"
        assert turn("응", ctx)["status"] == "error"
        assert snapshot(db) == initial and ctx.pending is None
    finally:
        db.execute("DROP TRIGGER fault_todo_delete")

    case, ctx, initial = start("E73")
    result = case_turn(case, 0, ctx)
    assert result["status"] == "needs_information" and "어떤 일정" in result["message"]
    assert ctx.session_move_draft["time"] == "17:00" and ctx.session_move_draft["selected"] is None
    assert set(ctx.session_move_draft["candidates"]) == {1, 2, 3}
    assert turn("응", ctx)["status"] == "needs_information" and snapshot(db) == initial and ctx.pending is None
    assert turn("회차 ID:999", ctx)["status"] == "needs_information" and ctx.pending is None
    assert turn("운동", ctx)["status"] == "awaiting_user_approval" and snapshot(db) == initial
    assert ctx.pending["args"]["session_id"] == 1 and ctx.pending["args"]["time"] == "17:00"
    assert turn("응", ctx)["status"] == "committed"
    assert verify_database(initial, snapshot(db), dict(kind="move", session_id=1, date=day, time="17:00"))

    _, ctx, initial = start("E73")
    assert "몇 시" in turn(f"{day} 데이터베이스 과제 옮겨줘", ctx)["message"]
    assert ctx.session_move_draft["selected"] == 2
    assert turn("25:00", ctx)["status"] == "needs_information" and ctx.pending is None
    assert turn("오전 8시", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["session_id"] == 2 and snapshot(db) == initial
    assert turn("취소", ctx)["status"] == "cancelled" and ctx.session_move_draft is None
    assert turn("응", ctx)["status"] == "no_pending" and snapshot(db) == initial

    _, ctx, initial = start("E73")
    wrong_tool = lambda _: {"tool_calls": [{"function": {
        "name": "delete_todo", "arguments": {"todo_id": 1}}}]}
    result = turn("일정 하나를 옮겨줘", ctx, wrong_tool)
    assert result["status"] == "needs_information" and ctx.pending is None and snapshot(db) == initial

    _, ctx, initial = start("E73")
    assert turn(f"{day} 일정 옮겨줘", ctx)["status"] == "needs_information"
    assert turn("운동", ctx)["status"] == "needs_information"
    db.execute("UPDATE work_sessions SET start_time='15:15' WHERE id=1")
    db.commit()
    edited = snapshot(db)
    assert "바뀌었어" in turn("17:00", ctx)["message"]
    assert ctx.session_move_draft is None and ctx.pending is None and snapshot(db) == edited

    _, ctx, _ = start("E73")
    today = now_korea().date().isoformat()
    db.execute("UPDATE todo SET title='데이터베이스 수업' WHERE id=2")
    db.execute("UPDATE todo SET title='졸업작품제작' WHERE id=3")
    db.execute("UPDATE work_sessions SET work_date=?,start_time='13:00',minutes=30 WHERE id=2", (today,))
    db.execute("UPDATE work_sessions SET work_date=?,start_time='16:00',minutes=240 WHERE id=3", (today,))
    db.commit()
    initial = snapshot(db)
    if "--ollama-dialogue" in sys.argv:
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(str(ROOT / "app.py")).run()
        ctx = app.session_state.agent_ctx

        def dialogue_turn(text, context, _client=None):
            results = []

            def record(*args):
                result = agent_turn_v26(*args)
                results.append(result)
                return result

            with patch("agent.api.agent_turn_v26", side_effect=record):
                app.chat_input[0].set_value(text).run()
                assert not app.exception and not app.error
                assert app.session_state.agent_ctx is context
                return results[0]
    else:
        dialogue_turn = turn

    assert dialogue_turn("오늘 일정 추가할거야", ctx, fallback)["status"] == "needs_information"
    for text in ("일단 졸업작품제작 일정 삭제해줘", "삭제해줘"):
        result = dialogue_turn(text, ctx)
        assert result["status"] == "needs_information" and "졸업작품제작" in result["message"]
        assert ctx.draft is None and ctx.pending is None
        assert snapshot(db) == initial
    assert dialogue_turn("응", ctx)["status"] == "no_pending"
    assert dialogue_turn("졸업작품제작 삭제해줘 오늘 일정 중에", ctx)["status"] == "awaiting_user_approval"
    assert dialogue_turn("졸업작품제작", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["session_ids"] == [3] and snapshot(db) == initial
    assert dialogue_turn("취소", ctx)["status"] == "cancelled"
    result = dialogue_turn("오늘 일정 보여줘", ctx)
    assert "16:00~20:00 졸업작품제작" in result["message"], result  # UI 5단계: a sentence; '2번' still works
    assert dialogue_turn("2번 삭제해줘", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["session_ids"] == [3] and snapshot(db) == initial
    assert dialogue_turn("응", ctx)["status"] == "committed"
    committed = snapshot(db)
    assert verify_database(initial, committed, {"kind": "delete_sessions", "session_ids": [3], "todo_id": 3})
    assert dialogue_turn("응", ctx)["status"] == "no_pending" and snapshot(db) == committed

    _, ctx, initial = start("E73")
    day = db.execute("SELECT work_date FROM work_sessions WHERE id=1").fetchone()[0]
    first = db.execute("SELECT todo_id FROM work_sessions WHERE id=1").fetchone()[0]
    title = db.execute("SELECT title FROM todo WHERE id=?", (first,)).fetchone()[0]
    db.execute("INSERT INTO work_sessions (todo_id,work_date,start_time,minutes) VALUES (?,?,?,?)",
               (first, day, "23:30", 90))
    second = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.commit()
    initial = snapshot(db)
    assert turn(f"{day} 일정 삭제할거야", ctx)["status"] == "needs_information"
    assert turn(f"{title} 삭제해줘", ctx)["status"] == "needs_information"
    assert ctx.pending is None
    assert ctx.delete_target_draft["date"] == day
    assert {row["id"] for row in ctx.delete_target_draft["candidates"]} == {1, second}
    assert turn("응", ctx)["status"] == "no_pending"
    assert turn(f"회차 ID:{second}", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["session_ids"] == [second] and snapshot(db) == initial
    assert turn("취소", ctx)["status"] == "cancelled"
    assert turn("응", ctx)["status"] == "no_pending"

    assert turn("TODO 목록 보여줘", ctx)["status"] == "answered"
    assert ctx.last_displayed_list["kind"] == "todo"
    displayed = turn(f"{day} 일정 보여줘", ctx)
    assert "23:30~" in displayed["message"] and "01:00" in displayed["message"]
    assert ctx.last_displayed_list["kind"] == "schedule"
    assert turn("2번 삭제해줘", AgentContextV26())["status"] == "needs_information"
    shown = ctx.last_displayed_list["items"][1]["id"]
    db.execute("UPDATE work_sessions SET minutes=minutes+1 WHERE id=?", (shown,))
    db.commit()
    changed = snapshot(db)
    assert turn("2번 삭제해줘", ctx)["status"] == "needs_information"
    assert ctx.pending is None and snapshot(db) == changed

    assert turn(f"{day} 일정 보여줘", ctx)["status"] == "answered"
    shown = ctx.last_displayed_list["items"][1]["id"]
    assert turn("2번 삭제해줘", ctx)["status"] == "awaiting_user_approval"
    db.execute("UPDATE work_sessions SET minutes=minutes+1 WHERE id=?", (shown,))
    db.commit()
    changed = snapshot(db)
    assert turn("응", ctx)["status"] == "error"
    assert ctx.pending is None and snapshot(db) == changed

    assert turn(f"{day} 일정 보여줘", ctx)["status"] == "answered"
    assert turn("TODO 목록 보여줘", ctx)["status"] == "answered"
    todo_id = ctx.last_displayed_list["items"][1]["id"]
    assert turn("2번 일정 삭제해줘", ctx)["status"] == "needs_information"
    assert turn("2번 삭제해줘", ctx)["status"] == "awaiting_user_approval"
    assert ctx.pending["action"] == "delete_todo" and ctx.pending["args"]["todo_id"] == todo_id
    assert snapshot(db) == changed
    assert turn("취소", ctx)["status"] == "cancelled"
    assert turn("2번 삭제해줘", ctx)["status"] == "needs_information"
    assert turn("응", ctx)["status"] == "no_pending" and snapshot(db) == changed

    print("PASS: evaluation regressions, exact DB changes, and approval safety")


if __name__ == "__main__":
    try:
        main()
    finally:
        db.close()
