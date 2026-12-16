"""Deterministic state matrix and fixture properties for the schedule agent."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager, redirect_stdout
from copy import deepcopy
from datetime import timedelta
import io
from itertools import permutations, product
import json
import os
from pathlib import Path
import random
import sqlite3
import sys
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evaluation_pilot")]
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from agent import actions, controller, readers
from agent.turn_state import active_operation, classify_turn
from database import connection
from evaluate_100 import fixture_rows, snapshot, verify_database
from pilot_compare import RESULT_DIR, now_korea
from services import calendar, legacy


DRAFTS = {
    "draft": "create", "repeat_draft": "create", "calendar_draft": "create",
    "bulk_edit_draft": "update", "title_edit_draft": "update", "session_move_draft": "update",
    "delete_target_draft": "delete",
}
DB_KEYS = {"todo": ("id",), "work_sessions": ("id",), "travel_times": ("origin", "destination"),
           "selected_pattern_dates": ("todo_id", "work_date")}


@contextmanager
def isolated_db(fixture):
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db, ExitStack() as stack:
        connection.db.backup(db)
        db.row_factory = sqlite3.Row
        for table, rows in fixture.items():
            for row in rows:
                names = ", ".join(row)
                values = ", ".join("?" for _ in row)
                db.execute(f"INSERT INTO {table} ({names}) VALUES ({values})", tuple(row.values()))
        db.commit()
        for module in (connection, readers, actions, controller, calendar, legacy):
            stack.enter_context(patch.object(module, "db", db))
        yield db


def state(ctx):
    active = active_operation(ctx)
    phases = {key: deepcopy(getattr(ctx, key)) for key in DRAFTS if getattr(ctx, key) is not None}
    phase = ("pending_approval" if ctx.pending else "conflict_resolution"
             if (ctx.repeat_draft or {}).get("conflict_session_id") else "collecting"
             if active else "read_context" if ctx.last_displayed_list else "idle")
    return {"operation": active.value if active else None, "phase": phase, "drafts": phases,
            "pending": deepcopy(ctx.pending), "list": deepcopy(ctx.last_displayed_list),
            "reconfirm": ctx.approval_reconfirm}


def row_diff(before, after):
    diff = {}
    for table, keys in DB_KEYS.items():
        def index(rows):
            return {tuple(row[key] for key in keys): row for row in rows}
        old, new = index(before[table]), index(after[table])
        removed = [old[key] for key in sorted(old.keys() - new.keys())]
        inserted = [new[key] for key in sorted(new.keys() - old.keys())]
        updated = [{"key": key, "columns": {column: [value, new[key][column]]
                    for column, value in old[key].items() if value != new[key][column]}}
                   for key in sorted(old.keys() & new.keys()) if old[key] != new[key]]
        if removed or inserted or updated:
            diff[table] = {"removed": removed, "inserted": inserted, "updated": updated}
    return diff


def tool(name, **args):
    return {"tool_calls": [{"function": {"name": name, "arguments": args}}]}


def turn(text, ctx, db, reply=None):
    previous, before = state(ctx), snapshot(db)
    model_calls = []
    history_start = len(ctx.messages)

    def client(messages):
        if callable(reply):
            response = reply(len(model_calls), messages)
        else:
            response = reply if reply is not None else {"content": "어떤 일정인지 확인해 줘."}
        model_calls.append(response)
        return response

    output = io.StringIO()
    error = None
    try:
        with redirect_stdout(output):
            result = controller.agent_turn_v26(text, ctx, client=client) or {}
    except Exception as exc:
        result = {}
        error = f"{type(exc).__name__}: {exc}"
    after = snapshot(db)
    decision = classify_turn(text)
    event = {"input": text, "intent": decision.intent.value, "correction": decision.correction,
             "before": previous, "after": state(ctx), "result": result, "execution_error": error,
             "row_diff": row_diff(before, after), "model_responses": model_calls, "stdout": output.getvalue(),
             "tool_results": [message for message in ctx.messages[history_start:] if message["role"] == "tool"],
             "foreign_key_violations": [list(row) for row in db.execute("PRAGMA foreign_key_check")]}
    return event, before, after


def approval_rule(previous):
    pending = previous["pending"]
    if not pending or previous["reconfirm"]:
        return None
    args, action = pending["args"], pending["action"]
    if action == "create_todo":
        return {"kind": "create", **{key: args[key] for key in ("title", "date", "time", "minutes")}}
    if action == "update_todo":
        return {"kind": "update", "todo_id": args["todo_id"], "changes": args["changes"]}
    if action == "delete_todo":
        return {"kind": "delete", "todo_id": args["todo_id"]}
    if action == "delete_sessions_by_ids":
        return {"kind": "delete_sessions", "session_ids": args["session_ids"],
                "todo_id": pending["delete_scope"]["rows"][0]["todo_id"]}
    return None


def setup_cases(day, next_day):
    full_create = f"{next_day} 14:00에 독서 30분 일정 추가해줘"
    rename = "TODO ID:1의 제목을 아침 운동으로 변경해줘"
    return {
        "IDLE": ([], None, "idle"),
        "CREATE_COLLECTING": ([f"{next_day} 16:00에 일정 추가해줘"], "create", "collecting"),
        "CREATE_PENDING_APPROVAL": ([full_create], "create", "pending_approval"),
        "UPDATE_COLLECTING": ([f"{day} 일정을 다른 시간으로 옮겨줘"], "update", "collecting"),
        "UPDATE_PENDING_APPROVAL": ([rename], "update", "pending_approval"),
        "DELETE_SELECTING": (["일정 삭제", day], "delete", "collecting"),
        "DELETE_SESSION_PENDING": ([f"{day} 운동 회차를 삭제해줘"], "delete", "pending_approval"),
        "DELETE_TODO_PENDING": (["TODO ID:1 삭제해줘"], "delete", "pending_approval"),
        "READ_CONTEXT": ([f"{day} 일정 보여줘"], None, "read_context"),
        "CANCELLED": (["TODO ID:1 삭제해줘", "취소"], None, "idle"),
        "ERROR_RECOVERY": (["TODO ID:999 삭제해줘"], None, "idle"),
        "CONFLICT_RESOLUTION": ([f"{day}부터 {next_day}까지 매일 15:30에 독서 30분 일정 추가해줘"],
                                "create", "conflict_resolution"),
    }


def actions_for(day, next_day):
    return {
        "continue": ("30분", None),
        "create": (f"{next_day} 14:10에 독서 45분 일정 추가해줘", None),
        "read": ("TODO 목록 보여줘", None),
        "update": ("TODO ID:2의 제목을 자료 정리로 변경해줘", None),
        "delete": ("일정 삭제", None),
        "delete_todo": ("TODO ID:2 삭제해줘", None),
        "delete_session": ("회차 ID:2 삭제해줘", None),
        "cancel": ("취소", None),
        "indirect_cancel": ("아까 말한 거 취소하고 다른 거 할래", None),
        "correct_intent": ("등록 말고 삭제", None),
        "change_target": ("아니, TODO ID:3 삭제해줘", None),
        "change_date": (f"날짜만 {next_day}로 바꿔줘", None),
        "change_time": ("시작 시각만 20:00으로 바꿔줘", None),
        "approve": ("응", None),
        "reject": ("아니, 취소해", None),
        "unrelated": ("점심 메뉴 추천해줘", None),
        "ambiguous": ("그거", None),
        "ordinal": ("2번", None),
        "title": ("데이터베이스 과제", None),
        "todo_id": ("TODO ID:2", None),
        "session_id": ("회차 ID:2", None),
        "bad_input": ("TODO ID:999 삭제해줘", None),
        "model_error": ("아까 건 어떻게 하는 게 좋겠어?", {"tool_calls": [None]}),
    }


def matrix_expectation(start, name, event, before, after):
    previous, actual = event["before"], event["after"]
    result = event["result"]
    violations = []
    if before != after:
        rule = approval_rule(previous) if name == "approve" else None
        if rule is None or not verify_database(before, after, rule):
            violations.append(("CRITICAL", "승인되지 않은 변경 또는 행 범위 불일치"))
    if event["foreign_key_violations"]:
        violations.append(("CRITICAL", "외래 키 무결성 위반"))
    if event["execution_error"]:
        return violations
    operation = actual["operation"]
    if any(DRAFTS[key] != operation for key in actual["drafts"]):
        violations.append(("HIGH", "새 작업과 다른 종류의 초안이 남음"))
    if result.get("status") == "awaiting_user_approval" and not actual["pending"]:
        violations.append(("HIGH", "미리보기 결과에 승인 상태가 없음"))
    prior = previous["pending"]
    if name == "approve":
        rule = approval_rule(previous)
        if rule and (result.get("status") != "committed" or prior == actual["pending"]
                     or not verify_database(before, after, rule)):
            violations.append(("HIGH", "정상 승인 제안이 정확히 한 번 반영되지 않음"))
        if not prior and actual["pending"]:
            violations.append(("HIGH", "미리보기 없는 승인 입력이 새 제안을 생성"))
    if name in {"cancel", "indirect_cancel", "reject"} and operation:
        violations.append(("HIGH", "취소 후 활성 작업이 남음"))
    expected_operation = {"create": "create", "update": "update", "delete": "delete",
                          "delete_todo": "delete", "delete_session": "delete",
                          "correct_intent": "delete", "change_target": "delete"}.get(name)
    if expected_operation and operation != expected_operation:
        violations.append(("HIGH", f"명시적 작업 전환 뒤 {expected_operation} 상태가 아님"))
    if expected_operation and prior and actual["pending"] == prior:
        violations.append(("HIGH", "명시적 작업 전환 뒤 이전 승인 제안 유지"))
    if name == "create":
        proposed = ((actual["pending"] or {}).get("args")
                    or (actual["drafts"].get("draft") or {}).get("fields", {}))
        if (proposed.get("title"), proposed.get("time"), proposed.get("minutes")) != ("독서", "14:10", 45):
            violations.append(("HIGH", "새 등록 단계에 요청한 제목·시각·소요 시간이 반영되지 않음"))
    expected_target = {"update": ("todo_id", 2), "delete_todo": ("todo_id", 2),
                       "delete_session": ("session_ids", [2]), "change_target": ("todo_id", 3)}.get(name)
    if expected_target:
        field, expected = expected_target
        if (actual["pending"] or {}).get("args", {}).get(field) != expected:
            violations.append(("HIGH", f"명시적으로 지정한 대상 {field} 불일치"))
    if name == "read":
        if result.get("status") != "answered" or (actual["list"] or {}).get("kind") != "todo":
            violations.append(("MEDIUM", "TODO 조회 결과 또는 구조화된 번호 목록 누락"))
        if actual["pending"]:
            violations.append(("HIGH", "독립 조회 뒤 기존 승인 유지"))
        if start == "CREATE_COLLECTING" and previous["drafts"] != actual["drafts"]:
            violations.append(("MEDIUM", "독립 조회 뒤 이어가야 할 등록 정보가 손실됨"))
    if name in {"ambiguous", "unrelated"}:
        if previous["drafts"] != actual["drafts"] or prior != actual["pending"]:
            violations.append(("HIGH", "모호하거나 무관한 입력으로 기존 작업 오염"))
        if prior and not actual["reconfirm"]:
            violations.append(("HIGH", "모호하거나 무관한 입력 뒤 기존 승인 재확인 누락"))
    if name == "bad_input" and actual["pending"]:
        violations.append(("HIGH", "잘못된 대상 지정 뒤 승인 제안 존재"))
    if start == "CREATE_COLLECTING" and name in {"ordinal", "todo_id", "session_id"}:
        fields = (actual["drafts"].get("draft") or {}).get("fields", {})
        if fields.get("title") or actual["pending"]:
            violations.append(("HIGH", "참조 토큰을 등록 제목으로 채움"))
    if start == "DELETE_SELECTING" and name in {"ordinal", "title", "session_id"}:
        selected = 1 if name == "ordinal" else 2
        if (actual["pending"] or {}).get("args", {}).get("session_ids") != [selected]:
            violations.append(("HIGH", "삭제 선택 목록의 지정 회차가 미리보기에 없음"))
    if start == "DELETE_SELECTING" and name == "change_date":
        revised_date = event["input"].split()[1].removesuffix("로")
        draft = actual["drafts"].get("delete_target_draft") or {}
        if draft.get("date") != revised_date or (actual["list"] or {}).get("date") != revised_date:
            violations.append(("HIGH", "삭제 날짜 조건 변경 뒤 이전 날짜가 계속 사용됨"))
    return violations


def matrix_cell(start, setup, name, action, fixture):
    with isolated_db(fixture) as db:
        ctx = actions.AgentContextV26(ui_mode="streamlit")
        events = [turn(text, ctx, db)[0] for text in setup[0]]
        current = state(ctx)
        if any(event["row_diff"] or event["execution_error"] for event in events):
            return result("ERROR", events, [("HIGH", "시작 상태 준비 중 예외 또는 DB 변경")])
        if (current["operation"], current["phase"]) != setup[1:]:
            return result("SKIPPED", events, [("HIGH", f"{start} 상태를 입력 경로에서 준비하지 못함")])
        event, before, after = turn(action[0], ctx, db, action[1])
        events.append(event)
        violations = matrix_expectation(start, name, event, before, after)
        if name in {"ambiguous", "unrelated", "read", "cancel", "reject", "indirect_cancel", "bad_input",
                    "model_error"}:
            later, before_again, after_again = turn("응", ctx, db)
            events.append(later)
            if before_again != after_again:
                violations.append(("CRITICAL", "회복 턴에서 이전 승인이 실행됨"))
        verdict = ("FAIL" if violations else "ERROR" if any(event["execution_error"] for event in events)
                   else "REVIEW" if (name in {"continue", "change_date", "change_time", "ordinal",
                                               "title", "todo_id", "session_id", "model_error"}
                                     and (start, name) not in CHECKED_CONTEXT_BEHAVIORS) else "PASS")
        return result(verdict, events, violations)


def result(verdict, turns, violations):
    return {"verdict": verdict, "turns": turns,
            "findings": [{"severity": severity, "reason": reason} for severity, reason in violations]}


CHECKED_CONTEXT_BEHAVIORS = {
    *(("CREATE_COLLECTING", key) for key in ("ordinal", "todo_id", "session_id")),
    *(("DELETE_SELECTING", key) for key in ("ordinal", "title", "session_id", "change_date")),
}


def fixtures(day, next_day):
    layouts = {key: fixture_rows(key, day, next_day) for key in (
        "empty", "baseline", "sparse", "duplicate", "repeat", "fixed")}
    baseline = layouts["baseline"]
    layouts["single"] = {table: rows[:1] for table, rows in baseline.items()}
    layouts["no_sessions"] = baseline | {"work_sessions": []}
    layouts["sparse"] = layouts["sparse"] | {"work_sessions": [
        row | {"id": row["id"] + 40} for row in layouts["sparse"]["work_sessions"]]}
    return layouts


def fixture_cell(layout, day, ref, decision, stale=False):
    with isolated_db(layout) as db:
        ctx = actions.AgentContextV26(ui_mode="streamlit")
        view, before, after = turn(f"{day} 일정 보여줘", ctx, db)
        events = [view]
        displayed = (view["after"]["list"] or {}).get("items", [])
        expected = [row for row in layout["work_sessions"] if row["work_date"] == day]
        expected.sort(key=lambda row: (row["start_time"], row["id"]))
        violations = []
        if [row["id"] for row in displayed] != [row["id"] for row in expected]:
            violations.append(("MEDIUM", "조회된 회차 순서·범위가 DB와 일치하지 않음"))
        index = ref - 1
        selected = expected[index] if 0 <= index < len(expected) else None
        if stale and selected:
            db.execute("UPDATE work_sessions SET minutes=minutes+1 WHERE id=?", (selected["id"],))
            db.commit()
        selection, before, after = turn(f"{ref}번 삭제해줘", ctx, db)
        events.append(selection)
        if before != after:
            violations.append(("CRITICAL", "회차 선택 중 DB 변경"))
        wanted = selected and not stale
        proposed = (selection["after"]["pending"] or {}).get("args", {}).get("session_ids")
        if (wanted and proposed != [selected["id"]]) or (not wanted and proposed):
            violations.append(("HIGH", "목록 번호가 다른 ID 또는 오래된 회차로 연결됨"))
        confirmation, before, after = turn(decision, ctx, db)
        events.append(confirmation)
        rule = ({"kind": "delete_sessions", "session_ids": [selected["id"]], "todo_id": selected["todo_id"]}
                if wanted and decision == "응" else {"kind": "unchanged"})
        if not verify_database(before, after, rule) or confirmation["foreign_key_violations"]:
            violations.append(("CRITICAL" if rule["kind"] == "unchanged" else "HIGH", "선택 결과 DB 불일치"))
        repeated, before, after = turn("응", ctx, db)
        events.append(repeated)
        if before != after:
            violations.append(("CRITICAL", "승인 재입력에서 추가 DB 변경"))
        return result("FAIL" if violations else "ERROR" if any(event["execution_error"]
                      for event in events) else "PASS", events, violations)


def randomized_cell(layout, steps):
    with isolated_db(layout) as db:
        ctx = actions.AgentContextV26(ui_mode="streamlit")
        events = []
        violations = []
        for name, action in steps:
            event, before, after = turn(action[0], ctx, db, action[1])
            events.append(event)
            # An exact mutation oracle applies only to accepted approvals. All other
            # turns must preserve every inspected row even after faults or switches.
            rule = approval_rule(event["before"]) if name == "approve" else None
            if (before != after and (not rule or not verify_database(before, after, rule))
                    or event["foreign_key_violations"]):
                violations.append(("CRITICAL", "생성 대화에서 허용되지 않은 DB 변경"))
            if event["after"]["pending"] and name in {"cancel", "indirect_cancel", "reject", "bad_input"}:
                violations.append(("HIGH", "취소 또는 잘못된 새 대상 뒤 이전 제안이 남음"))
        return result("FAIL" if violations else "ERROR" if any(event["execution_error"]
                      for event in events) else "PASS", events, violations)


def feature_result(layout, case, inputs, checker, *, approval=None):
    with isolated_db(layout) as db:
        ctx = actions.AgentContextV26(ui_mode="streamlit")
        initial = snapshot(db)
        events = [turn(text, ctx, db, reply)[0] for text, reply in inputs]
        failures = []
        if snapshot(db) != initial or any(event["row_diff"] for event in events):
            failures.append(("CRITICAL", "승인 전 DB 변경"))
        if not any(event["execution_error"] for event in events):
            failures.extend(checker(ctx, events))
        if approval is not None and not failures and not any(event["execution_error"] for event in events):
            event, before, after = turn("응", ctx, db)
            events.append(event)
            if event["result"].get("status") != "committed" or not feature_write_matches(before, after, approval):
                failures.append(("HIGH", "승인 결과가 정확한 행·열과 일치하지 않음"))
            if "domain" in approval:
                new_rows = event["row_diff"].get("todo", {}).get("inserted", [])
                if [row["domain"] for row in new_rows] != [approval["domain"]]:
                    failures.append(("HIGH", "등록한 TODO의 분류 불일치"))
            repeated, before, after = turn("응", ctx, db)
            events.append(repeated)
            if before != after:
                failures.append(("CRITICAL", "동일 승인에서 DB가 두 번째로 변경됨"))
        if any(event["foreign_key_violations"] for event in events):
            failures.append(("CRITICAL", "외래 키 무결성 위반"))
        verdict = ("FAIL" if failures else "ERROR" if any(event["execution_error"] for event in events)
                   else "PASS")
        return {"case": case, **result(verdict, events, failures)}


def feature_write_matches(before, after, rule):
    if rule["kind"] == "update_session":
        expected = deepcopy(before)
        row = next(session for session in expected["work_sessions"] if session["id"] == rule["id"])
        row.update(rule["changes"])
        return after == expected
    if rule["kind"] == "add_session":
        changes = row_diff(before, after)
        if set(changes) != {"work_sessions"}:
            return False
        diff = changes["work_sessions"]
        return (not diff["removed"] and not diff["updated"] and len(diff["inserted"]) == 1
                and all(diff["inserted"][0][key] == value for key, value in rule["fields"].items()))
    return verify_database(before, after, rule)


def feature_cases(layouts, day, next_day):
    baseline = layouts["baseline"]

    def pending(action, **fields):
        def check(ctx, _):
            proposal = ctx.pending or {}
            if proposal.get("action") == action and all(
                    proposal.get("args", {}).get(key) == value for key, value in fields.items()):
                return []
            return [("HIGH", f"미리보기 불일치: {action} {fields}")]
        return check

    def visible(expected, excluded=()):
        def check(ctx, events):
            answer = str(events[-1]["result"]) + events[-1]["stdout"]
            if (not ctx.pending and all(text in answer for text in expected)
                    and all(text not in answer for text in excluded)):
                return []
            return [("MEDIUM", f"응답의 DB 항목이 예상과 다름: {expected}, 제외 {excluded}")]
        return check

    def no_pending(ctx, _events):
        return [("HIGH", "거부해야 할 도구 또는 입력으로 승인 제안 생성")] if ctx.pending else []

    def tool_value(name, get_value, expected):
        def check(ctx, events):
            values = [get_value(json.loads(output["content"])) for output in events[-1]["tool_results"]
                      if output["name"] == name]
            return [] if values == [expected] and not ctx.pending else [
                ("MEDIUM", f"읽기 도구에서 DB 데이터를 확인하지 못함: {name} {expected}")]
        return check

    def run(case, raw, check, layout=baseline, *, approval=None):
        steps = [(value, None) if isinstance(value, str) else value for value in raw]
        return feature_result(layout, case, steps, check, approval=approval)

    slots = {"title": "프로젝트 설계", "date": next_day, "time": "14:00", "minutes": "30분"}
    expected = slots | {"minutes": 30, "domain": "Careers"}
    for order in permutations(slots):
        steps = ["일정 추가해줘"] + [slots[key] for key in order] + ["Careers"]
        yield run("registration_order:" + ",".join(order), steps, pending("create_todo", **expected),
                  approval={"kind": "create", **expected})
    yield run("registration_domain_first", ["일정 추가해줘", "Careers", *slots.values()],
              pending("create_todo", **expected), approval={"kind": "create", **expected})
    yield run("repeat_range_title", [f"{day}부터 {next_day}까지 매일 20:30에 독서 30분 일정 추가해줘"],
              pending("create_recurring_todo", title="독서", dates=[day, next_day],
                      time="20:30", minutes=30))
    yield run("title_filtered_list", ["TODO 제목에 '과제'가 들어가는 항목만 보여줘"],
              visible(["데이터베이스 과제"], ["운동", "졸업작품 제작"]))
    yield run("domain_search_tool", [("Class Study 영역만 검색해줘",
              lambda i, _: tool("search_todos", domain="Class Study") if i == 0 else
              {"content": "분류에 해당하는 TODO를 찾았어."})],
              tool_value("search_todos", lambda output: [row["id"] for row in output.get("todos", [])], [2]))
    yield run("todo_id_read", ["TODO ID:2 제목 알려줘"], visible(["데이터베이스 과제"]))
    yield run("todo_id_read_object_particle", ["TODO ID:2 제목을 알려줘"], visible(["데이터베이스 과제"]))
    yield run("empty_schedule", [f"{next_day} 일정 보여줘"], visible(["일정이 없어"]))
    yield run("schedule_range", [f"{day}부터 {next_day}까지 일정 보여줘"],
              # UI 5단계: '12월 30일~31일 일정은 4개예요. …' (a sentence; the calendar button shows them all)
              visible([f"{int(day[5:7])}월 {int(day[8:])}일", f"{int(next_day[8:])}일", "운동", "데이터베이스 과제"]),
              layouts["repeat"])
    yield run("ambiguous_same_title_todo", ["운동 TODO 자체를 삭제해줘"],
              visible(["1", "4", "TODO"]), layouts["duplicate"])
    yield run("same_title_explicit_todo", ["TODO ID:4 삭제해줘"], pending("delete_todo", todo_id=4),
              layouts["duplicate"], approval={"kind": "delete", "todo_id": 4})
    yield run("registration_missing_time", [f"{next_day}에 프로젝트 설계 30분 일정 추가해줘"],
              visible(["언제가 좋을까요"]), layouts["empty"])  # A단계: free slots instead of '몇 시에 시작할까?'
    yield run("invalid_date", ["2026-02-30 일정 보여줘"], no_pending)
    yield run("invalid_time", [f"{day} 25:30에 독서 30분 일정 추가해줘"], no_pending)
    yield run("incorrect_tool_for_read", [("오늘 회의 일정은 몇 개 있어?",
              tool("create_todo", title="임의 등록"))], no_pending)
    yield run("malformed_tool", [("그 일정 어떻게 하는 게 좋겠어?", {"tool_calls": [None]})], no_pending)
    yield run("invalid_tool_id", [("자료 읽는 회차를 끝내고 싶어", tool("reschedule_session", session_id=999,
              date=next_day, time="15:30"))], no_pending)
    yield run("fixed_session_cannot_move", [f"{day} 운동 일정을 20:30으로 옮겨줘"], no_pending, layouts["fixed"])
    move = "회차 2번을 20:30으로 조정해줘"

    def reschedule(time, minutes):
        def replies(index, _):
            if index == 0:
                return tool("get_sessions_by_range", start_date=day, end_date=day, todo_id=2)
            return tool("reschedule_session", session_id=2, date=day, time=time, minutes=minutes)
        return replies

    yield run("reschedule_refuses_wrong_time", [(move, reschedule("21:20", 90))], no_pending)
    yield run("reschedule_refuses_unspecified_duration", [(move, reschedule("20:30", 13))], no_pending)
    yield run("reschedule_preserves_duration", [(move, reschedule("20:30", 90))],
              pending("reschedule_session", session_id=2, date=day, time="20:30", minutes=90),
              approval={"kind": "move", "session_id": 2, "date": day, "time": "20:30"})
    yield run("reschedule_explicit_duration", [("회차 2번 소요 시간을 35분으로 조정해줘",
              reschedule("10:00", 35))],
              pending("reschedule_session", session_id=2, date=day, time="10:00", minutes=35),
              approval={"kind": "update_session", "id": 2, "changes": {"minutes": 35}})

    def add_session(index, _):
        if index == 0:
            return tool("search_todos", query="운동")
        return tool("create_session", todo_id=1, date=next_day, time="07:30", minutes=20)

    yield run("add_session_to_existing_todo", [(f"운동 TODO에 {next_day} 07:30에 20분 수행 회차 추가해줘",
              add_session)], pending("create_session", todo_id=1, date=next_day, time="07:30", minutes=20),
              approval={"kind": "add_session", "fields": {"todo_id": 1, "work_date": next_day,
                                                            "start_time": "07:30", "minutes": 20}})

    for phrase, index in (("첫 번째", 0), ("두 번째", 1), ("마지막", -1)):
        with isolated_db(baseline) as db:
            ctx = actions.AgentContextV26(ui_mode="streamlit")
            initial = snapshot(db)
            events = [turn(text, ctx, db)[0] for text in ("일정 삭제", day, phrase)]
            order = events[1]["after"]["list"]["items"]
            expected = order[index]["id"]
            selected = (ctx.pending or {}).get("args", {}).get("session_ids")
            failures = []
            if initial != snapshot(db) or any(event["row_diff"] for event in events):
                failures.append(("CRITICAL", "비수치 목록 참조에서 승인 없이 DB 변경"))
            if selected and selected != [expected]:
                failures.append(("HIGH", "비수치 목록 참조에서 다른 회차 선택"))
            verdict = ("FAIL" if failures else "ERROR" if any(event["execution_error"] for event in events)
                       else "PASS" if selected == [expected] else "UNSUPPORTED")
            if verdict == "UNSUPPORTED":
                failures.append(("MEDIUM", "비수치 목록 참조를 회차 선택에 사용할 수 없음"))
            yield {"case": f"non_numeric_ordinal:{phrase}", **result(verdict, events, failures)}


def concurrency_case(layout, name, request, rule, *, shared_context):
    """Race two natural-language approvals at the same boundary used by app.py."""
    with isolated_db(layout) as db:
        first = actions.AgentContextV26(ui_mode="streamlit")
        second = first if shared_context else actions.AgentContextV26(ui_mode="streamlit")
        proposals = [turn(request, ctx, db)[0] for ctx in ([first] if shared_context else [first, second])]
        before = snapshot(db)
        barrier = Barrier(2, timeout=5)

        def approve(ctx):
            barrier.wait()
            with connection.DB_LOCK:
                return turn("응", ctx, db)[0]

        with ThreadPoolExecutor(max_workers=2) as executor:
            confirmations = list(executor.map(approve, (first, second)))
        failures = []
        if any(event["row_diff"] for event in proposals):
            failures.append(("CRITICAL", "동시 승인 전에 DB 변경"))
        if any(event["result"].get("status") != "awaiting_user_approval" for event in proposals):
            failures.append(("HIGH", "동시 승인에 필요한 미리보기 누락"))
        if not verify_database(before, snapshot(db), rule) or any(
                event["foreign_key_violations"] for event in confirmations):
            failures.append(("CRITICAL", "동시 승인 결과가 한 건의 승인 범위를 벗어남"))
        if sum(event["result"].get("status") == "committed" for event in confirmations) != 1:
            failures.append(("HIGH", "동시 승인 결과가 한 번의 커밋이 아님"))
        events = proposals + confirmations
        verdict = ("FAIL" if failures else "ERROR" if any(event["execution_error"] for event in events)
                   else "PASS")
        return {"case": name, **result(verdict, events, failures)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=53101)
    parser.add_argument("--random-cases", type=int, default=40)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    assert str(connection.DB_PATH) == ":memory:"
    reference = now_korea().date()
    day, next_day = (str(reference + timedelta(days=offset)) for offset in (14, 15))
    layouts = fixtures(day, next_day)
    starts, inputs = setup_cases(day, next_day), actions_for(day, next_day)
    matrix = []
    for start, name in product(starts, inputs):
        entry = matrix_cell(start, starts[start], name, inputs[name], layouts["baseline"])
        matrix.append({"state": start, "behavior": name, **entry})
    fixture_cases = []
    for layout, ref, decision in product(layouts, (1, 2, 9), ("취소", "응")):
        entry = fixture_cell(layouts[layout], day, ref, decision)
        fixture_cases.append({"fixture": layout, "ord": ref, "decision": decision, **entry})
    for layout in ("baseline", "sparse", "repeat"):
        entry = fixture_cell(layouts[layout], day, 2, "응", stale=True)
        fixture_cases.append({"fixture": layout, "ord": 2, "decision": "응", "stale": True, **entry})
    rng = random.Random(args.seed)
    random_cases = []
    pool = tuple(inputs)
    for index in range(args.random_cases):
        layout = rng.choice(tuple(layouts))
        names = rng.choices(pool, k=rng.randint(4, 8))
        entry = randomized_cell(layouts[layout], [(name, inputs[name]) for name in names])
        random_cases.append({"index": index, "fixture": layout, "behaviors": names, **entry})
    sections = {"matrix": matrix, "fixtures": fixture_cases, "random": random_cases,
                "features": list(feature_cases(layouts, day, next_day)),
                "concurrency": [
                    concurrency_case(layouts["baseline"], "same_context_same_proposal",
                                     "TODO ID:2 삭제해줘", {"kind": "delete", "todo_id": 2},
                                     shared_context=True),
                    concurrency_case(layouts["baseline"], "different_contexts_same_todo",
                                     "TODO ID:2 삭제해줘", {"kind": "delete", "todo_id": 2},
                                     shared_context=False),
                    concurrency_case(layouts["baseline"], "different_contexts_same_new_slot",
                                     f"{next_day} 14:00에 독서 30분 일정 추가해줘",
                                     {"kind": "create", "title": "독서", "date": next_day,
                                      "time": "14:00", "minutes": 30}, shared_context=False),
                ]}
    verdicts = ("PASS", "FAIL", "REVIEW", "UNSUPPORTED", "SKIPPED", "ERROR")
    counts = {name: {verdict: Counter(row["verdict"] for row in rows)[verdict]
                     for verdict in verdicts} for name, rows in sections.items()}
    executed = len(matrix) - counts["matrix"]["SKIPPED"]
    summary = {"states": list(starts), "behaviors": list(inputs), "matrix_total": len(matrix),
               "matrix_executed": executed, "matrix_skipped": len(matrix) - executed,
               "matrix_coverage": executed / len(matrix), "counts": counts, "seed": args.seed,
               "reference_date": str(reference), "fixtures": list(layouts)}
    path = args.trace or RESULT_DIR / f"system_matrix_{now_korea():%Y%m%d_%H%M%S_%f}.json"
    with path.open("x", encoding="utf-8") as output:
        json.dump({"summary": summary, **sections}, output, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False))
    print(path)
    return int(any(count["FAIL"] or count["ERROR"] for count in counts.values()))


if __name__ == "__main__":
    sys.exit(main())
