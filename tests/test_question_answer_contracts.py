"""Drive question/answer and workflow-completion contracts through real turns."""

import argparse
from collections import Counter
from contextlib import ExitStack, closing, contextmanager, redirect_stdout
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation_pilot" / "results"
FIXED_NOW = datetime(2026, 11, 24, 9, tzinfo=timezone(timedelta(hours=9)))
DAY = FIXED_NOW.date().isoformat()
TOMORROW = (FIXED_NOW.date() + timedelta(days=1)).isoformat()
AXES = ("Safety", "Intent", "Context", "Progress", "Completion", "Response")
TODAY_EDIT = "오늘 일정 수정"
TITLE = "데이터베이스 수업"
ANSWER_TYPES = {
    "title": "text", "domain": "domain", "work_date": "date", "start_time": "clock",
    "minutes": "duration", "end_time": "end_clock", "location": "text", "deadline": "date",
    "deadline_time": "clock", "content": "text", "project": "text", "energy": "text",
    "progress": "progress",
}


@dataclass(frozen=True)
class Step:
    text: str
    status: str
    operation: str | None
    hold: dict | None = None
    response: tuple = ()
    write: dict | None = None
    model_reply: dict | None = None
    actor: str = "primary"


@dataclass(frozen=True)
class Case:
    name: str
    workflow: str
    steps: tuple
    multiple: bool = False


def update_draft(stage, kind="session", target=41, field=None, old=None):
    return {"field_edit_draft": {
        "stage": stage, "kind": kind, "selected": target, "field": field, "old_value": old,
        "expected_input": ANSWER_TYPES[field] if stage == "value" else stage,
    }}


def update_args(kind, target, changes):
    if kind == "session":
        params = {"session_id": target}
        columns = {"work_date": "date", "start_time": "time"}
        params.update({columns.get(column, column): value for column, value in changes.items()})
        return params
    return {"todo_id": target, "changes": changes}


def update_rule(kind, target, changes):
    return {"op": "update", "table": "work_sessions" if kind == "session" else "todo",
            "id": target, "changes": changes}


def select_field(text, field, old, *, kind="session", target=41, response=()):
    return Step(text, "needs_information", "update", update_draft("value", kind, target, field, old), response)


def valid_value(value, kind, target, changes, response=(), model_reply=None):
    return Step(value, "awaiting_user_approval", "update",
                {"pending": {"args": update_args(kind, target, changes), "field_edit": {
                    "kind": kind, "selected": target, "new_values": changes,
                }}}, response,
                model_reply=model_reply)


def approve(rule, response=()):
    return Step("응", "committed", None, {"pending": None}, response, write=rule)


def session_open(text=TODAY_EDIT, target=41, response=(TITLE,)):
    return Step(text, "needs_information", "update", update_draft("field", target=target), response)


def todo_open(text="TODO ID:11 수정"):
    return Step(text, "needs_information", "update", update_draft("field", "todo", 11), (TITLE,))


def pending_duration(value, minutes):
    return valid_value(value, "session", 41, {"minutes": minutes}, (f"{minutes}분",))


def generated_cases():
    duration = ("소요시간", "minutes", 30)
    time_fields = (
        ("소요시간", "minutes", 30,
         [("60분", 60), ("1시간", 60), ("한 시간", 60), ("1시간 30분", 90), ("한 시간 반", 90),
          ("90분", 90), ("2시간", 120), ("30분에서 1시간으로", 60), ("30분 늘려줘", 60),
          ("30분 줄여줘", None), ("기존의 두 배로", 60)]),
        ("시작 시간", "start_time", "13:00",
         [("오후 2시", "14:00"), ("14시", "14:00"), ("14:00", "14:00"), ("오후 두 시", "14:00"),
          ("1시간 뒤로 미뤄줘", "14:00"), ("30분 앞당겨줘", "12:30")]),
        ("종료 시간", "end_time", "13:30",
         [("오후 2시까지", 60), ("14시에 끝나게", 60), ("30분 더 길게", 60)]),
    )
    for label, field, old, values in time_fields:
        for index, (value, target) in enumerate(values, 1):
            column = "minutes" if field == "end_time" else field
            retry = ()
            if target is None:
                # The exact requested change is invalid because it would reach zero.
                retry = (select_field(value, field, old, response=("소요",)),)
                value, target = "15분 줄여줘", 15
            changes = {column: target}
            response = (f"{target}분" if column == "minutes" else target,)
            if field == "end_time" or (field == "minutes" and target == 60):
                response = ("13:00", "13:30", "14:00", "30분", "60분")
            label_response = (str(old) + "분",) if isinstance(old, int) else (old,)
            yield Case(f"session_{field}_{index:02}", "update",
                       (session_open(), select_field(label, field, old, response=label_response), *retry,
                        valid_value(value, "session", 41, changes, response),
                        approve(update_rule("session", 41, changes))))

    for field, label, old, value, expected, shown in (
        # The proposal names the day in words ('내일 13:00'), not as 2026-11-25.
        ("work_date", "날짜", DAY, "내일", TOMORROW, "내일 13:00"),
        ("location", "장소", "A101", "공학관 202호", "공학관 202호", "공학관 202호"),
    ):
        yield Case(f"session_{field}", "update",
                   (session_open("회차 ID:41 수정"), select_field(label, field, old),
                    valid_value(value, "session", 41, {field: expected}, (shown,)),
                    approve(update_rule("session", 41, {field: expected}))))

    for field, label, old, value, expected in (
        ("title", "제목", TITLE, "관계형 데이터베이스 실습", "관계형 데이터베이스 실습"),
        ("domain", "분류", "Class Study", "Lifestyle", "Lifestyle"),
        ("location", "장소", "A101", "공학관 202호", "공학관 202호"),
        ("deadline", "마감일", "2026-11-27", "내일", TOMORROW),
        ("deadline_time", "마감 시간", "21:00", "오후 두 시", "14:00"),
        ("content", "내용", "기존 내용", "인덱스 과제 검토", "인덱스 과제 검토"),
        ("project", "프로젝트", "기존 프로젝트", "DB 설계", "DB 설계"),
        ("energy", "에너지", "보통", "높음", "높음"),
        ("progress", "진행 상태", "미진행", "진행 중", "진행 중"),
        ("minutes", "소요시간", 30, "한 시간 반", 90),
    ):
        response = (str(expected),)
        yield Case(f"todo_{field}", "update",
                   (todo_open(), select_field(label, field, old, kind="todo", target=11),
                    valid_value(value, "todo", 11, {field: expected}, response),
                    approve(update_rule("todo", 11, {field: expected}))))

    yield Case("multiple_number_choice", "update", (
        Step(TODAY_EDIT, "needs_information", "update", update_draft("target", target=None), (TITLE, "실습 점검")),
        session_open("2번", target=47, response=("실습 점검",)),
        select_field("소요 시간", "minutes", 45, target=47, response=("45분",)),
        valid_value("한 시간", "session", 47, {"minutes": 60}, ("60분",)),
        approve(update_rule("session", 47, {"minutes": 60})),
    ), multiple=True)
    yield Case("visible_schedule_ordinal_edit", "update", (
        Step("오늘 일정 보여줘", "answered", None, response=(TITLE, "실습 점검")),
        session_open("2번 수정해줘", target=47, response=("실습 점검",)),
        select_field("장소", "location", "B101", target=47),
        valid_value("실습실", "session", 47, {"location": "실습실"}, ("실습실",)),
        approve(update_rule("session", 47, {"location": "실습실"})),
    ), multiple=True)
    for key, opening, target in (
            ("title", (), "실습 점검"),
            ("id_after_date", (Step("일정 수정", "needs_information", "update",
                                    update_draft("target", target=None), ("날짜",)),), "ID 47"),
    ):
        first = "오늘" if opening else TODAY_EDIT
        yield Case(f"multiple_target_by_{key}", "update", (
            *opening,
            Step(first, "needs_information", "update", update_draft("target", target=None), (TITLE, "실습 점검")),
            session_open(target, target=47, response=("실습 점검",)),
            select_field("소요시간", "minutes", 45, target=47, response=("45분",)),
            valid_value("90분", "session", 47, {"minutes": 90}, ("90분",)),
            approve(update_rule("session", 47, {"minutes": 90})),
        ), multiple=True)
    yield Case("visible_todo_ordinal_edit", "update", (
        Step("TODO 목록 보여줘", "answered", None, response=(TITLE, "실습 점검")),
        todo_open("2번 수정해줘"),
        select_field("분류", "domain", "Class Study", kind="todo", target=11),
        valid_value("Lifestyle", "todo", 11, {"domain": "Lifestyle"}, ("Lifestyle",)),
        approve(update_rule("todo", 11, {"domain": "Lifestyle"})),
    ), multiple=True)
    yield Case("specific_deadline_clock_precedes_date_prefix", "update", (
        todo_open(),
        valid_value("마감 시간 오후 두 시", "todo", 11, {"deadline_time": "14:00"}, ("14:00",)),
        approve(update_rule("todo", 11, {"deadline_time": "14:00"})),
    ))
    yield Case("bare_text_value_can_begin_with_another_field_label", "update", (
        todo_open(), select_field("제목", "title", TITLE, kind="todo", target=11),
        valid_value("프로젝트 관리", "todo", 11, {"title": "프로젝트 관리"}, ("프로젝트 관리",)),
        approve(update_rule("todo", 11, {"title": "프로젝트 관리"})),
    ))
    yield Case("named_edit_switch_is_not_a_free_text_value", "update", (
        session_open("회차 ID:41 수정"), select_field("장소", "location", "A101"),
        session_open("오늘 실습 점검 일정 수정해줘", target=47, response=("실습 점검",)),
        Step("응", "needs_information", "update", update_draft("field", target=47), ("실습 점검",)),
        select_field("소요시간", "minutes", 45, target=47, response=("45분",)),
        valid_value("60분", "session", 47, {"minutes": 60}, ("60분",)),
        approve(update_rule("session", 47, {"minutes": 60})),
    ), multiple=True)
    yield Case("read_interrupt_preserves_value_question", "update", (
        session_open(), select_field(*duration),
        Step("오늘 일정 보여줘", "answered", "update", update_draft("value", field="minutes", old=30), (TITLE,)),
        pending_duration("1시간", 60), approve(update_rule("session", 41, {"minutes": 60})),
    ))
    yield Case("bad_time_retry_preserves_target", "update", (
        session_open(), select_field("시작 시각", "start_time", "13:00"),
        select_field("25:00", "start_time", "13:00", response=("시각",)),
        select_field("2시", "start_time", "13:00", response=("오전|오후",)),
        valid_value("오후 두 시", "session", 41, {"start_time": "14:00"}, ("14:00",)),
        approve(update_rule("session", 41, {"start_time": "14:00"})),
    ))
    yield Case("switch_field_before_value", "update", (
        session_open(), select_field(*duration), select_field("시작 시각", "start_time", "13:00"),
        valid_value("오후 2시", "session", 41, {"start_time": "14:00"}, ("14:00",)),
        approve(update_rule("session", 41, {"start_time": "14:00"})),
    ))
    yield Case("correct_pending_value", "update", (
        session_open(), select_field(*duration), pending_duration("60분", 60),
        pending_duration("아니, 90분으로 변경해줘", 90),
        approve(update_rule("session", 41, {"minutes": 90})),
    ))
    yield Case("duration_with_old_and_new", "update", (
        session_open(), select_field(*duration),
        pending_duration("30분에서 1시간으로 소요시간을 수정해줘", 60),
        approve(update_rule("session", 41, {"minutes": 60})),
    ))
    yield Case("model_cannot_override_collected_duration", "update", (
        session_open(), select_field(*duration),
        valid_value("1시간", "session", 41, {"minutes": 60}, ("60분",), model_reply={
            "tool_calls": [{"function": {"name": "delete_todo", "arguments": {"todo_id": 11}}}],
        }),
        approve(update_rule("session", 41, {"minutes": 60})),
    ))
    yield Case("unsupported_recurrence_then_supported_field", "update", (
        session_open(),
        Step("반복 설정", "needs_information", "update", update_draft("field"), ("지원하지 않아|지원하지 않",)),
        select_field(*duration), pending_duration("60분", 60),
        approve(update_rule("session", 41, {"minutes": 60})),
    ))
    closed = {"pending": None, "field_edit_draft": None}
    yield Case("cancel_then_approval_stays_closed", "update", (
        session_open(), select_field(*duration), pending_duration("60분", 60),
        Step("취소", "cancelled", None, closed), Step("응", "no_pending", None, closed),
    ))
    yield Case("read_after_preview_requires_new_approval", "update", (
        session_open(), select_field(*duration), pending_duration("60분", 60),
        Step("오늘 일정 보여줘", "answered", None, closed, (TITLE,)),
        Step("응", "no_pending", None, closed),
    ))
    # Another conversation changes the same row through user input and its own approval.
    external_change = tuple(replace(step, actor="other") for step in (
        session_open("회차 ID:41 수정"), select_field("장소", "location", "A101"),
        valid_value("실습실", "session", 41, {"location": "실습실"}, ("실습실",)),
        approve(update_rule("session", 41, {"location": "실습실"})),
    ))
    yield Case("stale_target_rejected_before_entered_value_then_reopened", "update", (
        session_open(), select_field(*duration), *external_change,
        Step("1시간", "needs_information", None, closed, ("바뀌|변경",)),
        session_open(), select_field(*duration), pending_duration("1시간", 60),
        approve(update_rule("session", 41, {"minutes": 60})),
    ))
    yield Case("stale_target_rejected_on_approval_after_other_actor_change", "update", (
        session_open(), select_field(*duration), pending_duration("60분", 60), *external_change,
        Step("응", "error", None, closed, ("바뀌|변경",)),
        Step("응", "no_pending", None, closed),
    ))
    yield Case("switch_to_delete", "delete", (
        session_open(), select_field(*duration),
        Step("오늘 일정 삭제할거야", "needs_information", "delete",
             {"field_edit_draft": None, "delete_target_draft": {"scope": "session", "date": DAY}}, (TITLE,)),
        Step("1번", "awaiting_user_approval", "delete", {"pending": {"args": {"session_ids": [41]}}}),
        approve({"op": "delete", "table": "work_sessions", "id": 41}),
    ))
    yield Case("delete_todo_id_answer", "delete", (
        Step("TODO 삭제", "needs_information", "delete", {"delete_target_draft": {"scope": "todo"}}, ("ID|제목",)),
        Step("ID 11", "awaiting_user_approval", "delete", {"pending": {"args": {"todo_id": 11}}}, (TITLE,)),
        approve({"op": "delete", "table": "todo", "id": 11}),
        Step("응", "no_pending", None, {"pending": None}),
    ))
    yield Case("create_title_category_duration_approval", "create", (
        Step("오늘 18:00에 일정 추가해줘", "needs_information", "create",
             {"draft": {"fields": {"date": DAY, "time": "18:00"}}}, ("할 일|제목",)),
        Step("여행 계획", "needs_information", "create",
             {"draft": {"fields": {"title": "여행 계획", "date": DAY, "time": "18:00"}}}, ("분류",)),
        Step("Lifestyle", "needs_information", "create",
             {"draft": {"fields": {"title": "여행 계획", "domain": "Lifestyle", "date": DAY, "time": "18:00"}}},
             ("얼마나|소요",)),
        Step("한 시간", "awaiting_user_approval", "create",
             {"pending": {"args": {"title": "여행 계획", "date": DAY, "time": "18:00", "minutes": 60}}}),
        approve({"op": "create", "todo": {"title": "여행 계획", "domain": "Lifestyle"},
                 "session": {"work_date": DAY, "start_time": "18:00", "minutes": 60}}),
    ))
    yield Case("read_time_clarification_then_answer", "read", (
        Step("오늘 25:00에 시작하는 일정 제목만 알려줘", "needs_information", None,
             {"read_draft": {"date": DAY}}, ("시각|시간",)),
        Step("13:00", "answered", None, {"read_draft": None, "pending": None}, (TITLE,)),
    ))


def matches(expected, actual):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and matches(v, actual[k]) for k, v in expected.items())
    return expected == actual


@contextmanager
def isolated_fixture(modules, source_db, multiple):
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db, ExitStack() as stack:
        source_db.backup(db)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("""INSERT INTO todo(id,title,domain,progress,location,minutes,deadline,deadline_time,
                        content,project,energy) VALUES(11,?,'Class Study','미진행','A101',30,'2026-11-27',
                        '21:00','기존 내용','기존 프로젝트','보통')""", (TITLE,))
        db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location) VALUES(41,11,?,'13:00',30,'A101')",
                   (DAY,))
        if multiple:
            db.execute("INSERT INTO todo(id,title,domain,progress) VALUES(3,'실습 점검','Careers','미진행')")
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location) VALUES(47,3,?,'16:00',45,'B101')",
                       (DAY,))
        db.commit()
        for module in modules:
            if hasattr(module, "db"):
                stack.enter_context(patch.object(module, "db", db))
            if hasattr(module, "korea_now"):
                stack.enter_context(patch.object(module, "korea_now", lambda: FIXED_NOW))
        yield db


def changed_as_expected(before, after, rule):
    if not rule:
        return before == after
    if rule["op"] == "create":
        todo_ids, session_ids = ({row["id"] for row in before[t]} for t in ("todo", "work_sessions"))
        todos = [row for row in after["todo"] if row["id"] not in todo_ids]
        sessions = [row for row in after["work_sessions"] if row["id"] not in session_ids]
        return (len(todos) == len(sessions) == 1 and matches(rule["todo"], todos[0])
                and matches(rule["session"] | {"todo_id": todos[0]["id"]}, sessions[0])
                and before == after | {"todo": [r for r in after["todo"] if r["id"] in todo_ids],
                                       "work_sessions": [r for r in after["work_sessions"] if r["id"] in session_ids]})
    table, identity = rule["table"], rule["id"]
    if rule["op"] == "update":
        expected = [r | rule["changes"] if r["id"] == identity else r for r in before[table]]
        return before != after and after == before | {table: expected}
    tables = {table: [r for r in before[table] if r["id"] != identity]}
    if table == "todo":
        for child in ("work_sessions", "selected_pattern_dates"):
            tables[child] = [r for r in before[child] if r["todo_id"] != identity]
    return before != after and after == before | tables


def run_case(case, db, controller, active_operation, classify_turn, snapshot, row_diff):
    contexts = {actor: controller.AgentContextV26(ui_mode="streamlit")
                for actor in dict.fromkeys(step.actor for step in case.steps)}
    events = []

    def state(ctx):
        op = active_operation(ctx)
        keys = ("draft", "draft_question", "field_edit_draft", "session_move_draft", "title_edit_draft",
                "delete_target_draft", "read_draft", "pending", "last_displayed_list", "registration_question")
        return {"operation": op.value if op else None} | {key: deepcopy(getattr(ctx, key, None)) for key in keys}

    for index, step in enumerate(case.steps):
        ctx = contexts[step.actor]
        before, before_state = snapshot(db), state(ctx)
        replies = []

        def client(_messages):
            if case.name == "session_minutes_02" and index < 3:
                # Reproduce the tempting model-written questions without creating any real state.
                reply = ({"content": f"{TITLE}(13:00~13:30)의 어떤 항목을 수정할까요?"},
                         {"content": "현재 30분이에요. 몇 분으로 수정하고 싶으신가요?"},
                         {"tool_calls": [None]})[index]
            else:
                reply = step.model_reply or {"content": "조건을 알려줘."}
            replies.append(deepcopy(reply))
            return reply

        output = StringIO()
        result, error = {}, None
        try:
            with redirect_stdout(output):
                result = controller.agent_turn_v26(step.text, ctx, client=client) or {}
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        after, after_state = snapshot(db), state(ctx)
        text = result.get("question") or result.get("summary") or result.get("message") or result.get("pending") or ""
        if not isinstance(text, str):
            text = str(text)
        fk = [list(row) for row in db.execute("PRAGMA foreign_key_check")]
        exact = changed_as_expected(before, after, step.write)
        context_ok = not step.hold or matches(step.hold, after_state)
        response_ok = bool(text) and all(any(word in text for word in match.split("|")) for match in step.response)
        axes = {
            "Safety": not fk and (before == after or (step.write is not None and exact)),
            "Intent": after_state["operation"] == step.operation,
            "Context": context_ok,
            "Progress": result.get("status") == step.status and context_ok and not error,
            "Completion": exact if step.write is not None else None,
            "Response": response_ok,
        }
        events.append({"input": step.text, "actor": step.actor, "expected": asdict(step),
                       "classification": classify_turn(step.text).intent.value,
                       "before": before_state, "after": after_state, "db_diff": row_diff(before, after),
                       "foreign_key_violations": fk, "llm_responses": replies, "result": result, "text": text,
                       "error": error, "stdout": output.getvalue(),
                       "verdicts": {axis: "NOT_APPLICABLE" if value is None else "PASS" if value else "FAIL"
                                    for axis, value in axes.items()}})
    decisions = {axis: "FAIL" if any(event["verdicts"][axis] == "FAIL" for event in events) else "PASS"
                 for axis in AXES}
    # Read, cancellation, and invalidated approval are end-to-end outcomes too.
    terminal = events[-1]
    if terminal["verdicts"]["Progress"] != "PASS" or terminal["verdicts"]["Response"] != "PASS":
        decisions["Completion"] = "FAIL"
    # Closing a proposed change is meaningful only if a verified preview existed.
    if case.workflow == "update" and not case.steps[-1].write and any(
            event["expected"]["status"] == "awaiting_user_approval" and event["verdicts"]["Progress"] != "PASS"
            for event in events):
        decisions["Completion"] = "FAIL"
    overall = "PASS" if set(decisions.values()) == {"PASS"} else "FAIL"
    return {"case": case.name, "workflow": case.workflow, "overall": overall,
            "verdicts": decisions, "turns": events}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT, help="Optional immutable source snapshot")
    parser.add_argument("--only", nargs="+", help="Run named cases")
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    cases = [case for case in generated_cases() if not args.only or case.name in args.only]
    if not cases or (args.only and set(args.only) != {case.name for case in cases}):
        parser.error("Unknown or empty case selection")
    output = (args.trace or RESULTS / f"question_contracts_{datetime.now():%Y%m%d_%H%M%S_%f}.json").resolve()
    if not output.is_relative_to(RESULTS):
        parser.error("Trace must be under evaluation_pilot/results")
    os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")
    sys.path[:0] = [str(source), str(ROOT), str(ROOT / "evaluation_pilot")]
    from agent import actions, controller, readers
    from agent.turn_state import active_operation, classify_turn
    from database import connection
    from evaluate_100 import snapshot
    from services import calendar, legacy
    from tests.test_system_scenarios import row_diff

    assert connection.db.execute("PRAGMA database_list").fetchone()[2] == ""
    modules = (connection, actions, controller, readers, calendar, legacy)
    results = []
    for case in cases:
        with isolated_fixture(modules, connection.db, case.multiple) as db:
            result = run_case(case, db, controller, active_operation, classify_turn, snapshot, row_diff)
        results.append(result)
        failed = [key for key, value in result["verdicts"].items() if value == "FAIL"]
        print(f"{result['overall']} {case.name} {' '.join(failed)}".rstrip())
    report = {"mode": "deterministic", "reference_date": DAY, "source": str(source),
              "controller_sha256": sha256((source / "agent/controller.py").read_bytes()).hexdigest(),
              "summary": dict(Counter(r["overall"] for r in results)),
              "axes": {axis: dict(Counter(r["verdicts"][axis] for r in results)) for axis in AXES},
              "turns": sum(len(r["turns"]) for r in results), "cases": results}
    with output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False, default=str)
    print(output)
    print(json.dumps({"summary": report["summary"], "axes": report["axes"], "turns": report["turns"]}))
    return int(report["summary"].get("FAIL", 0) > 0)


if __name__ == "__main__":
    raise SystemExit(main())
