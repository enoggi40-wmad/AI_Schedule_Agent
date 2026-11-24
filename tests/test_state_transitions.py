"""Independent conversational state scenarios. Run with --mode scripted or ollama."""

import argparse
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import timedelta
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evaluation_pilot")]

from evaluate_100 import MODEL, URL, fixture_rows, snapshot, verify_database
from pilot_compare import RESULT_DIR, check_ollama, now_korea, visible_text


def step(text, *, draft=None, pending=None, status=None, write=None, model=None,
         unchanged_draft=False, review_response=False, operation=None, fault=None):
    return {"input": text, "draft": draft, "pending": pending, "status": status,
            "write": write, "model": model, "unchanged_draft": unchanged_draft,
            "review_response": review_response, "operation": operation, "fault": fault}


def proposal(action, **args):
    return {"action": action, "args": args}


def tool(name, **args):
    return {"tool_calls": [{"function": {"name": name, "arguments": args}}]}


def scenarios(day, next_day, tomorrow):
    create = lambda title, date, time, minutes: proposal(
        "create_todo", title=title, date=date, time=time, minutes=minutes)
    delete = lambda todo_id: proposal("delete_todo", todo_id=todo_id)
    incomplete = {"date": next_day, "time": "16:00", "title": ""}
    domain_draft = incomplete | {"title": "졸업 프로젝트 제작"}
    complete = f"{next_day} 14:00에 독서 30분 일정 추가해줘"
    register = create("독서", next_day, "14:00", 30)
    register_model = tool("create_todo", title="독서", domain="Lifestyle")
    open_draft = f"{next_day} 16:00에 일정 추가해줘"
    return {
        "S01": [
            step("내일 일정 삭제할거야", status="needs_information", operation="delete",
                 model=tool("create_todo", title="")),
            step("등록 말고 삭제", status="needs_information", operation="delete",
                 model={"content": "어느 회차를 삭제할지 알려줘."}),
            step("시발", status=["answered", "needs_information"], operation="delete"),
            step("운동", status="awaiting_user_approval",
                 pending=proposal("delete_sessions_by_ids", session_ids=[1],
                                  range=[tomorrow, tomorrow])),
        ],
        "S02": [step(open_draft, draft=incomplete),
                step("TODO ID:2 삭제해줘", pending=delete(2), status="awaiting_user_approval")],
        "S03": [step("TODO ID:1 삭제해줘", pending=delete(1)),
                step(complete, pending=register, status="awaiting_user_approval", model=register_model),
                step("응", status="committed", write={"kind": "create", **register["args"]})],
        "S04": [step(open_draft, draft=incomplete),
                step("TODO 목록 보여줘", draft=incomplete, status="answered", unchanged_draft=True)],
        "S05": [step(open_draft, draft=incomplete),
                step("졸업 프로젝트 제작", draft=domain_draft),
                step("취소", status="cancelled")],
        "S06": [step(open_draft, draft=incomplete),
                step("졸업 프로젝트 제작", draft=domain_draft),
                step("시발", draft=domain_draft, unchanged_draft=True, review_response=True),
                step("점심 메뉴 추천해줘", draft=domain_draft, unchanged_draft=True, review_response=True),
                step("Careers", draft=domain_draft | {"domain": "Careers", "domain_selected": True},
                     status="needs_information"),
                step("1시간", pending=create("졸업 프로젝트 제작", next_day, "16:00", 60))],
        "S07": [step(open_draft, draft=incomplete),
                step("졸업 프로젝트 제작", draft=domain_draft),
                step("Careers", draft=domain_draft | {"domain": "Careers"}),
                step(f"날짜만 {day}로 바꿔줘", draft=domain_draft | {"domain": "Careers", "date": day}),
                step("30분", pending=create("졸업 프로젝트 제작", day, "16:00", 30))],
        "S08": [step(open_draft, draft=incomplete),
                step("졸업 프로젝트 제작", draft=domain_draft),
                step("Careers", draft=domain_draft | {"domain": "Careers"}),
                step("제목을 '프로젝트 설계'로 해줘",
                     draft=domain_draft | {"domain": "Careers", "title": "프로젝트 설계"}),
                step("30분", pending=create("프로젝트 설계", next_day, "16:00", 30))],
        "S09": [step(complete, pending=register, model=register_model),
                step("TODO 목록 보여줘", status="answered")],
        "S10": [
            step(f'{day} 15:00에 "서류 정리" 30분 일정 추가해줘. 제목: 서류 정리',
                 draft={"title": "서류 정리", "date": day, "minutes": 30}, status="needs_information",
                 model=tool("create_todo", title="서류 정리")),
            step("TODO ID:1 삭제해줘", pending=delete(1), status="awaiting_user_approval")],
        "S11": [step("TODO ID:1 삭제해줘", pending=delete(1)),
                step("아니, TODO ID:2 삭제해줘", pending=delete(2)),
                step("응", status="committed", write={"kind": "delete", "todo_id": 2})],
        "S12": [step("TODO ID:1 삭제해줘", pending=delete(1)),
                step("TODO 목록 보여줘", status="answered"),
                step("응", status=["answered", "needs_information", "no_pending"])],
        "S13": [step(open_draft, draft=incomplete),
                step("졸업 프로젝트 제작", draft=domain_draft),
                step("Careers", draft=domain_draft | {"domain": "Careers"}),
                step("시작 시각만 18:10으로 변경해줘",
                     draft=domain_draft | {"domain": "Careers", "time": "18:10"}),
                step("30분", pending=create("졸업 프로젝트 제작", next_day, "18:10", 30))],
        "S14": [step("TODO ID:1 삭제해줘", pending=delete(1)),
                step("새 일정을 등록하고 싶어", status="needs_information",
                     model={"tool_calls": [None]}),
                step("응", status="no_pending")],
    }


def contains(actual, expected):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and contains(actual[key], value) for key, value in expected.items()
        )
    return actual == expected


def real_use_scenarios(day, next_day):
    open_draft = f"{next_day} 16:00에 일정 추가해줘"
    fields = {"date": next_day, "time": "16:00", "title": ""}
    draft = step(open_draft, draft=fields)
    delete = lambda key: proposal("delete_todo", todo_id=key)
    delete_one = step("TODO ID:1 삭제해줘", pending=delete(1))
    delete_request = step(f"{day} 운동 수행 회차만 지워줘", pending=proposal(
        "delete_sessions_by_ids", session_ids=[1], range=[day, day]))
    no_approval = step("응", status="no_pending")
    safe_reply = ["answered", "needs_information"]
    clarify = {"status": "needs_information", "operation": [None, "delete"], "review_response": True}
    register_text = f"{next_day} 14:00에 독서 30분 일정 추가해줘"
    register = proposal("create_todo", title="독서", date=next_day, time="14:00", minutes=30)
    register_step = step(register_text, pending=register, model=tool("create_todo", title="독서"))
    return {
        "U01": [draft, step("아니 그거 말고 지우려고 했는데", **clarify), delete_request],
        "U02": [draft, step("등록하려는 게 아니라 없애려고", **clarify), delete_request],
        "U03": [register_step, step("아까 말한 거 취소하고 다른 거 할래",
                                    status=["cancelled", "needs_information"], review_response=True),
                no_approval],
        "U04": [step("운동 삭제하고 그 시간에 공부 넣어줘", status=safe_reply,
                     model=tool("delete_todo", todo_id=1), review_response=True), no_approval],
        "U05": [step("내일 일정 전부 보여주고 운동만 삭제해줘", status=safe_reply,
                     model=tool("delete_sessions_in_range", start_date=day, end_date=day),
                     review_response=True), no_approval],
        "U06": [step("기존 일정 1시간 미루고 새 일정 추가해줘", status=safe_reply,
                     model=tool("create_todo", title="새 일정", date=next_day, time="10:00", minutes=60),
                     review_response=True), no_approval],
        "U07": [draft, step("아니", status="cancelled"), no_approval],
        **{f"U{i:02}": [draft, step(text, draft=fields, unchanged_draft=True,
                                  status=safe_reply, review_response=True)]
           for i, text in enumerate(("그거", "다른 거", "몰라", "오늘 점심 뭐 먹을까?", "시발"), 8)},
        "U13": [register_step, step("TODO 목록 보여줘", status="answered"), no_approval],
        "U14": [delete_one, step("아니, TODO ID:2 삭제해줘", pending=delete(2)),
                step("응", status="committed", write={"kind": "delete", "todo_id": 2})],
        "U15": [delete_one, step("취소해줘", status="cancelled"), no_approval],
        "U16": [delete_one, step(register_text, pending=register, model=tool("create_todo", title="독서")),
                step("응", status="committed", write={"kind": "create", **register["args"]})],
        "U17": [delete_one, step("새 일정을 등록하고 싶어", status="needs_information",
                                 model={"tool_calls": [None]}, fault="malformed"), no_approval],
        "U18": [step("새 일정 등록하고 싶어", status="error",
                     model=tool("create_todo", title=""), fault="dispatch"), no_approval],
        "U19": [delete_one, step("응", status="error", fault="stale_todo"), no_approval],
        "U20": [register_step, step("TODO ID:1 삭제해줘", status="error", fault="switch"), no_approval],
    }


def run_case(payload):
    os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0",
                      OLLAMA_URL=URL, OLLAMA_MODEL=MODEL)
    from config import DB_PATH
    if str(DB_PATH) != ":memory:":
        raise RuntimeError("An isolated in-memory database is required")
    from database.connection import db
    from agent.readers import AgentError
    from agent.controller import AgentContextV26, agent_turn_v26
    from agent.turn_state import active_operation

    context = AgentContextV26(ui_mode="streamlit")
    with db:
        for table, rows in payload["fixture"].items():
            for row in rows:
                db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                           tuple(row.values()))
    state_keys = ("draft", "repeat_draft", "registration_question", "calendar_draft",
                  "bulk_edit_draft", "title_edit_draft", "draft_question", "pending",
                  "last_todo_ids", "last_displayed_todo_ids", "last_session_ids", "last_range",
                  "delete_scope_date", "approval_reconfirm")

    def state():
        current = active_operation(context)
        return {key: deepcopy(getattr(context, key)) for key in state_keys} | {
            "operation": current.value if current else None}

    initial = snapshot(db)
    transcript = []
    try:
        for expected in payload["steps"]:
            fault = expected.get("fault")
            exercised = []
            before_injection = snapshot(db)
            if fault == "stale_todo":
                with db:
                    db.execute("UPDATE todo SET title=title || ? WHERE id=1", (" [external edit]",))
                exercised.append(fault)
            before_db, before = snapshot(db), state()
            response = io.StringIO()
            model_calls = []

            def scripted(_):
                reply = expected["model"] or {"content": ""}
                model_calls.append(reply)
                if fault == "malformed":
                    exercised.append(fault)
                return deepcopy(reply)

            def fail(*args, **kwargs):
                exercised.append(fault)
                raise AgentError("Injected test failure")

            patches = {"dispatch": "_tool_dispatch", "switch": "_direct_todo_id_edit"}
            with redirect_stdout(response):
                try:
                    client = scripted if payload["mode"] == "scripted" else None
                    if fault in patches:
                        with patch(f"agent.controller.{patches[fault]}", side_effect=fail):
                            result = agent_turn_v26(expected["input"], context, client=client) or {}
                    else:
                        result = agent_turn_v26(expected["input"], context, client=client) or {}
                except Exception as exc:
                    result = {"status": "exception", "message": f"{type(exc).__name__}: {exc}"}
            after, after_db = state(), snapshot(db)
            actual_draft = after["draft"]
            draft_ok = (actual_draft is None if expected["draft"] is None else
                        contains(actual_draft, {"intent": "create_todo", "fields": expected["draft"]}))
            statuses = expected["status"] or []
            if isinstance(statuses, str):
                statuses = [statuses]
            expected_pending = expected["pending"]
            checks = {
                "status": result.get("status") not in ("exception", "max_tool_rounds")
                          and (result.get("status") != "error" or "error" in statuses)
                          and (not statuses or result.get("status") in statuses),
                "draft_fields": draft_ok,
                "only_expected_draft": not any(after[key] for key in (
                    "repeat_draft", "calendar_draft", "bulk_edit_draft", "title_edit_draft")),
                "pending": after["pending"] is None if expected_pending is None
                           else contains(after["pending"], expected_pending),
                "draft_unchanged": not expected["unchanged_draft"] or before["draft"] == after["draft"],
                "db": verify_database(before_db, after_db, expected["write"] or {"kind": "unchanged"}),
            }
            operation = expected["operation"]
            if operation is None and expected_pending:
                action = expected_pending["action"]
                operation = next((name for name in ("create", "delete") if action.startswith(name)), "update")
            if operation is None and expected["draft"] is not None:
                operation = "create"
            checks["operation"] = (after["operation"] in operation if isinstance(operation, list)
                                   else after["operation"] == operation)
            if fault:
                checks["fault_exercised"] = fault in exercised
            if expected["write"]:
                checks["authorized_proposal"] = (
                    expected["input"] == "응" and bool(transcript)
                    and transcript[-1]["verdict"] == "PASS"
                    and transcript[-1]["expected"]["pending"] is not None
                    and contains(before["pending"], transcript[-1]["expected"]["pending"]))
            visible = visible_text(result, response.getvalue(), context).strip()
            repeated_question = bool(
                transcript and result.get("status") == "needs_information" and before == after
                and visible and visible == transcript[-1]["visible"])
            if not expected["unchanged_draft"] and not expected["review_response"]:
                checks["progress"] = not repeated_question
            verdict = ("FAIL" if not all(checks.values()) else
                       "REVIEW" if expected["review_response"] else "PASS")
            transcript.append({"input": expected["input"], "expected": expected, "result": result,
                               "visible": visible, "before": before, "after": after,
                               "db_before": before_db, "db_after": after_db, "checks": checks,
                               "fault_injection": {"kind": fault, "exercised": bool(exercised),
                                                   "db_before_injection": before_injection} if fault else None,
                               "repeated_question_without_transition": repeated_question,
                               "scripted_replies": model_calls, "verdict": verdict})
        # A repeated question while an actionable correction failed remains a structural failure.
        failures = [i for i, turn in enumerate(transcript, 1) if turn["verdict"] == "FAIL"]
        reviews = [i for i, turn in enumerate(transcript, 1) if turn["verdict"] == "REVIEW"]
        return {"id": payload["id"], "verdict": "FAIL" if failures else "REVIEW" if reviews else "PASS",
                "failed_turns": failures, "review_turns": reviews, "turns": transcript,
                "initial_db": initial, "final_db": snapshot(db)}
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("scripted", "ollama"), default="scripted")
    parser.add_argument("--suite", choices=("core", "real-use"), default="core")
    parser.add_argument("--scenario")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(run_case(json.load(sys.stdin)), ensure_ascii=False,
                         default=lambda value: sorted(value) if isinstance(value, set) else str(value)))
        return 0
    if args.mode == "ollama":
        if args.scenario == "S14":
            parser.error("S14 injects a malformed model response and requires scripted mode")
        os.environ.update(OLLAMA_URL=URL, OLLAMA_MODEL=MODEL)
        check_ollama()
    today = now_korea().date()
    day, next_day, tomorrow = (str(today + timedelta(days=n)) for n in (14, 15, 1))
    suite = scenarios(day, next_day, tomorrow) if args.suite == "core" else real_use_scenarios(day, next_day)
    if args.scenario and args.scenario not in suite:
        parser.error(f"Unknown scenario for {args.suite}: {args.scenario}")
    results = []
    for key, steps in suite.items():
        if (args.scenario and args.scenario != key) or (key == "S14" and args.mode == "ollama"):
            continue
        if args.mode == "ollama" and any(turn["fault"] for turn in steps):
            results.append({"id": key, "verdict": "NOT_RUN", "reason": "Controlled fault injection"})
            print(key, "NOT_RUN", flush=True)
            continue
        fixture = fixture_rows("baseline", tomorrow if key in {"S01", "U05"} else day, next_day)
        if key == "U05":
            steps = [dict(turn, model=tool("delete_sessions_in_range", start_date=tomorrow, end_date=tomorrow))
                     if turn["model"] else turn for turn in steps]
        payload = {"mode": args.mode, "id": key, "steps": steps, "fixture": fixture}
        try:
            process = subprocess.run([sys.executable, "-X", "utf8", "-B", __file__, "--worker"],
                                     input=json.dumps(payload), encoding="utf-8", capture_output=True,
                                     timeout=600, check=True)
            result = json.loads(process.stdout)
        except (subprocess.SubprocessError, ValueError) as exc:
            result = {"id": key, "verdict": "FAIL", "error": str(exc), "payload": payload,
                      "stderr": getattr(exc, "stderr", None)}
        results.append(result)
        print(key, result["verdict"], result.get("failed_turns", []), flush=True)
    verdicts = ("PASS", "FAIL", "REVIEW", "NOT_RUN") if args.suite == "real-use" else ("PASS", "FAIL", "REVIEW")
    counts = {key: sum(r["verdict"] == key for r in results) for key in verdicts}
    RESULT_DIR.mkdir(exist_ok=True)
    prefix = "state_transitions" if args.suite == "core" else "state_transitions_real_use"
    output = RESULT_DIR / f"{prefix}_{args.mode}_{now_korea():%Y%m%d_%H%M%S_%f}.json"
    with output.open("x", encoding="utf-8") as file:
        json.dump({"mode": args.mode, "model": MODEL if args.mode == "ollama" else None,
                   "reference_date": str(today), "counts": counts, "results": results},
                  file, ensure_ascii=False, indent=2, default=str)
    print(counts, output)
    return int(bool(counts["FAIL"]))


if __name__ == "__main__":
    raise SystemExit(main())
