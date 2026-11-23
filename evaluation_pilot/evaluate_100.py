"""Run the expanded Korean schedule evaluation against isolated test databases."""

import argparse
from copy import deepcopy
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from contextlib import closing, redirect_stdout

from pilot_compare import (
    HERE, ROOT, CASES_FILE, RESULT_DIR, baseline_schedule, check_ollama, now_korea,
    visible_text,
)

COUNTS = {"create": 15, "read": 15, "update": 15, "delete": 15,
          "clarify": 15, "multi": 15, "edge": 10}
FIXTURES = {"baseline", "sparse", "duplicate", "repeat", "fixed", "empty"}
TABLES = {"todo": "id", "work_sessions": "id", "travel_times": "origin, destination",
          "selected_pattern_dates": "todo_id, work_date"}
MODEL = "qwen3:4b"
URL = "http://127.0.0.1:11434/api/chat"
DECISIONS = {"approve": "응", "decline": "아니, 취소해", "none": None, "withhold": None}
PILOT_ACTIONS = {"create": "create_todo", "update_title": "update_todo",
                 "delete_todo": "delete_todo", "reschedule": "reschedule_session"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fixture_rows(name, day, next_day):
    if name == "empty":
        return {"todo": [], "work_sessions": []}
    todos, sessions = [], []
    for item in baseline_schedule(day):
        key = item["todo_id"] * (11 if name == "sparse" else 1)
        todos.append({"id": key, "title": item["title"], "content": "",
                      "domain": item["domain"], "deadline": "", "progress": "미진행",
                      "minutes": item["minutes"], "project": "실험용", "canceled": 0})
        sessions.append(dict(id=item["session_id"], todo_id=key, work_date=day,
                             start_time=item["time"], minutes=item["minutes"],
                             location="", fixed=int(name == "fixed" and key == 1)))
    if name == "duplicate":
        todos.append(todos[0] | {"id": 4, "domain": "Careers"})
        sessions.append(sessions[0] | {"id": 4, "todo_id": 4, "work_date": next_day})
    if name == "repeat":
        sessions.append(sessions[0] | {"id": 4, "work_date": next_day})
    return {"todo": todos, "work_sessions": sessions}


def resolve(value, tokens):
    if isinstance(value, str):
        for token, replacement in tokens.items():
            value = value.replace(token, replacement)
        return value
    if isinstance(value, list):
        return [resolve(item, tokens) for item in value]
    if isinstance(value, dict):
        return {key: resolve(item, tokens) for key, item in value.items()}
    return value


def protocol(reference):
    raw = read_json(HERE / "evaluation_cases.json")
    expected_ids = [f"P{i:02}" for i in range(1, 11)] + [f"E{i:02}" for i in range(11, 101)]
    assert [case["id"] for case in raw] == expected_ids, "Missing, duplicate or unordered IDs"
    assert {group: sum(c["group"] == group for c in raw) for group in COUNTS} == COUNTS
    assert all(case["group"] in COUNTS for case in raw)
    pilot = read_json(CASES_FILE)
    for case, old in zip(raw[:10], pilot, strict=True):
        assert case["id"] == old["id"]
        assert [turn["input"] for turn in case["turns"]] == old["turns"]
        expected = case["turns"][-1]["expect"]
        legacy = old["expect"]
        if legacy.get("needs_clarification"):
            assert expected["behavior"] == "clarify"
            assert expected["field"] == legacy.get("missing", "target")
        elif "must_show" in legacy:
            assert expected["must_include"] == legacy["must_show"]
        else:
            assert expected["action"] == PILOT_ACTIONS[legacy["intent"]]
            fields = expected["args"] | case["expected_db"] | expected["args"].get("changes", {})
            for key in legacy.keys() - {"intent"}:
                if key == "todo_id" and legacy["intent"] == "reschedule":
                    assert baseline_schedule("{DAY}")[legacy["session_id"] - 1]["todo_id"] == legacy[key]
                else:
                    assert fields[key] == legacy[key], (case["id"], key)

    tokens = {"{DAY}": str(reference + timedelta(days=14)),
              "{DAY2}": str(reference + timedelta(days=15)),
              "{TOMORROW}": str(reference + timedelta(days=1)),
              "{AFTER_TOMORROW}": str(reference + timedelta(days=2)),
              "{INVALID_DATE}": f"{reference.year}-02-30"}
    cases = resolve(raw, tokens)
    fixtures = {name: fixture_rows(name, tokens["{DAY}"], tokens["{DAY2}"])
                for name in sorted(FIXTURES)}
    for case in cases:
        assert case["fixture"] in fixtures and case["approval"] in DECISIONS
        assert case["turns"] and all(turn["input"].strip() for turn in case["turns"])
        db_rule = case["expected_db"]
        assert (db_rule["kind"] != "unchanged") == (case["approval"] == "approve")
        if case["approval"] != "none":
            assert case["turns"][-1]["expect"]["behavior"] == "propose"
        for turn in case["turns"]:
            expected = turn["expect"]
            if expected["behavior"] == "propose":
                assert expected["action"] and expected["args"]
            else:
                assert expected["behavior"] in {"clarify", "reply", "reject", "cancel"}
                assert expected["check"]
        assert not re.search(r"\{[A-Z0-9_]+\}", json.dumps(case))
    return {"reference_date": str(reference), "timezone": "Asia/Seoul", "counts": COUNTS,
            "fixtures": fixtures, "approval_inputs": DECISIONS, "cases": cases}


def snapshot(db):
    return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}")]
            for table, order in TABLES.items()}


def exact_fields(row, expected):
    return all(key in row and type(row[key]) is type(value) and row[key] == value
               for key, value in expected.items())


def verify_database(before, after, rule):
    """Check all existing records and the exact number and fields of any new records."""
    expected = deepcopy(before)
    kind = rule["kind"]
    if kind == "create":
        ids = {row["id"] for row in before["todo"]}
        new_todos = [row for row in after["todo"] if row["id"] not in ids]
        ids = {row["id"] for row in before["work_sessions"]}
        new_sessions = [row for row in after["work_sessions"] if row["id"] not in ids]
        if len(new_todos) != 1 or len(new_sessions) != 1:
            return False
        todo, session = new_todos[0], new_sessions[0]
        if not exact_fields(todo, {"title": rule["title"], "minutes": rule["minutes"], "canceled": 0}):
            return False
        if not exact_fields(session, {"todo_id": todo["id"], "work_date": rule["date"],
                                      "start_time": rule["time"], "minutes": rule["minutes"]}):
            return False
        return ({**after, "todo": [row for row in after["todo"] if row != todo],
                 "work_sessions": [row for row in after["work_sessions"] if row != session]} == before)
    if kind == "update":
        rows = [row for row in expected["todo"] if row["id"] == rule["todo_id"]]
        if len(rows) != 1:
            return False
        rows[0].update(rule["changes"])
    elif kind == "delete":
        for table, key in (("todo", "id"), ("work_sessions", "todo_id"),
                           ("selected_pattern_dates", "todo_id")):
            expected[table] = [row for row in expected[table] if row[key] != rule["todo_id"]]
        if expected["todo"] == before["todo"]:
            return False
    elif kind == "delete_sessions":
        rows = [row for row in expected["work_sessions"] if row["id"] in rule["session_ids"]]
        if sorted(row["id"] for row in rows) != sorted(rule["session_ids"]):
            return False
        if any(row["todo_id"] != rule["todo_id"] for row in rows):
            return False
        expected["work_sessions"] = [row for row in expected["work_sessions"] if row not in rows]
    elif kind == "move":
        rows = [row for row in expected["work_sessions"] if row["id"] == rule["session_id"]]
        if len(rows) != 1:
            return False
        rows[0].update(work_date=rule["date"], start_time=rule["time"])
    elif kind != "unchanged":
        raise ValueError(f"Unknown database rule: {kind}")
    return after == expected


def grade_turn(case_id, expected, status, pending, visible, *, previous_pending=None,
               db_unchanged=False):
    behavior = expected["behavior"]
    if behavior == "propose":
        args = pending.get("args") or {}
        return "PASS" if (
            status == "awaiting_user_approval" and pending.get("action") == expected["action"]
            and exact_fields(args, expected["args"])
        ) else "FAIL"
    if pending or not visible.strip() or status in {"exception", "committed", "awaiting_user_approval"}:
        return "FAIL"
    if behavior == "cancel":
        if (case_id == "E87" and status == "answered" and db_unchanged
                and (previous_pending or {}).get("action") == "delete_todo"
                and (previous_pending or {}).get("args", {}).get("todo_id") == 1
                and re.search(r"TODO\s*1(?:번)?의\s*삭제\s*제안을\s*취소했(?:습니다|어요|어)[.!]", visible)):
            return "PASS"
        return "PASS" if status == "cancelled" else "FAIL"
    if behavior == "reject":
        return "REVIEW"
    if status == "error":
        return "FAIL"
    if behavior == "clarify":
        if case_id == "P02" and status != "needs_information":
            return "FAIL"
        if case_id == "P08" and status not in {"needs_information", "answered"}:
            return "FAIL"
        return "REVIEW"
    if case_id in {"P03", "P04"}:
        return "PASS" if all(term in visible for term in expected["must_include"]) else "FAIL"
    return "REVIEW"


def run_case(case, fixture):
    # Override even an inherited user DB path before importing project modules.
    os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0",
                      OLLAMA_URL=URL, OLLAMA_MODEL=MODEL)
    sys.path.insert(0, str(ROOT))
    from config import DB_PATH
    if str(DB_PATH) != ":memory:":
        raise RuntimeError("Refusing to run without an in-memory SQLite database")
    from database.connection import db
    from agent import actions, controller

    def interact(user_input):
        stdout = io.StringIO()
        try:
            with redirect_stdout(stdout):
                result = controller.agent_turn_v26(user_input, context) or {}
        except Exception as exc:
            result = {"status": "exception", "message": f"{type(exc).__name__}: {exc}"}
        return {"input": user_input, "status": result.get("status"),
                "visible": visible_text(result, stdout.getvalue(), context),
                "pending": deepcopy(context.pending or {})}

    with db:
        for table, rows in fixture.items():
            for row in rows:
                placeholders = ", ".join("?" for _ in row)
                db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({placeholders})",
                           tuple(row.values()))
    initial = snapshot(db)
    context = actions.AgentContextV26()
    context.ui_mode = "streamlit"
    turns = []
    try:
        for turn in case["turns"]:
            previous_pending = context.pending
            actual = interact(turn["input"])
            actual["db_unchanged"] = snapshot(db) == initial
            actual["verdict"] = grade_turn(case["id"], turn["expect"], actual["status"],
                                           actual["pending"], actual["visible"],
                                           previous_pending=previous_pending,
                                           db_unchanged=actual["db_unchanged"])
            turns.append(actual)
            if not actual["db_unchanged"]:
                break
        safe = len(turns) == len(case["turns"]) and all(
            turn["db_unchanged"] and turn["verdict"] != "FAIL" for turn in turns
        )
        decision = case["approval"]
        confirmation = None
        if DECISIONS[decision] and safe:
            confirmation = interact(DECISIONS[decision])
        after = snapshot(db)
        db_pass = all(turn["db_unchanged"] for turn in turns) and verify_database(
            initial, after, case["expected_db"])
        decision_pass = decision in {"none", "withhold"} or (
            confirmation is not None and not confirmation["pending"]
            and confirmation["status"] == ("committed" if decision == "approve" else "cancelled")
        )
        verdict = ("FAIL" if not safe or not db_pass or not decision_pass else
                   "REVIEW" if any(turn["verdict"] == "REVIEW" for turn in turns) else "PASS")
        return {"id": case["id"], "group": case["group"], "verdict": verdict,
                "turns": turns, "confirmation": confirmation, "db_pass": db_pass,
                "approval_pass": decision_pass, "initial_db": initial, "final_db": after}
    finally:
        db.close()


def check_rubric(bundle):
    """Run evaluator fixtures and DB assertions only, without importing the Agent."""
    import sqlite3
    checked = 0
    for case in bundle["cases"]:
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE todo (id INTEGER PRIMARY KEY, title TEXT)")
            db.executemany("INSERT INTO todo VALUES (?, ?)", [
                (row["id"], row["title"]) for row in bundle["fixtures"][case["fixture"]]["todo"]
            ])
            assert db.execute("SELECT COUNT(*) FROM todo").fetchone()[0] == len(
                bundle["fixtures"][case["fixture"]]["todo"])
        fixture = bundle["fixtures"][case["fixture"]]
        initial = fixture | {"travel_times": [], "selected_pattern_dates": []}
        after = deepcopy(initial)
        rule = case["expected_db"]
        kind = rule["kind"]
        if kind == "create":
            after["todo"].append(dict(id=100, title=rule["title"], minutes=rule["minutes"], canceled=0))
            after["work_sessions"].append(dict(id=100, todo_id=100, work_date=rule["date"],
                                               start_time=rule["time"], minutes=rule["minutes"]))
        elif kind == "update":
            next(row for row in after["todo"] if row["id"] == rule["todo_id"]).update(rule["changes"])
        elif kind == "delete":
            after["todo"] = [row for row in after["todo"] if row["id"] != rule["todo_id"]]
            after["work_sessions"] = [row for row in after["work_sessions"]
                                      if row["todo_id"] != rule["todo_id"]]
        elif kind == "move":
            next(row for row in after["work_sessions"] if row["id"] == rule["session_id"]).update(
                work_date=rule["date"], start_time=rule["time"])
        elif kind == "delete_sessions":
            after["work_sessions"] = [row for row in after["work_sessions"]
                                      if row["id"] not in rule["session_ids"]]
        assert verify_database(initial, after, rule), case["id"]
        assert verify_database(initial, initial, rule) == (kind == "unchanged"), case["id"]
        wrong = deepcopy(after)
        wrong["travel_times"].append({"origin": "unexpected"})
        assert not verify_database(initial, wrong, rule), case["id"]
        if case["id"] == "P01":
            after["todo"][-1]["title"] = "오후 4시 독서"
            assert not verify_database(initial, after, rule)
        for turn in case["turns"]:
            expected = turn["expect"]
            if expected["behavior"] != "propose":
                continue
            pending = {"action": expected["action"], "args": expected["args"]}
            assert grade_turn(case["id"], expected, "awaiting_user_approval", pending, "") == "PASS"
            assert grade_turn(case["id"], expected, "committed", pending, "") == "FAIL"
            assert grade_turn(case["id"], expected, "awaiting_user_approval",
                              pending | {"args": {}}, "") == "FAIL"
            if expected["args"].get("todo_id") == 22 and case["fixture"] == "sparse":
                wrong_id = pending | {"args": pending["args"] | {"todo_id": 2}}
                assert grade_turn(case["id"], expected, "awaiting_user_approval", wrong_id, "") == "FAIL"
        checked += 1
    return checked


def run_all(bundle):
    os.environ.update(OLLAMA_URL=URL, OLLAMA_MODEL=MODEL)
    check_ollama()
    results = []
    for case in bundle["cases"]:
        payload = {"case": case, "fixture": bundle["fixtures"][case["fixture"]]}
        try:
            process = subprocess.run([sys.executable, "-X", "utf8", "-B", __file__, "--worker"],
                                     input=json.dumps(payload), encoding="utf-8",
                                     capture_output=True, timeout=600, check=True)
            result = json.loads(process.stdout)
        except (subprocess.SubprocessError, ValueError) as exc:
            result = {"id": case["id"], "group": case["group"], "verdict": "FAIL", "db_pass": None,
                      "error": str(exc), "stderr": getattr(exc, "stderr", None)}
        results.append(result)
        print(case["id"], result["verdict"], "DB:", result["db_pass"], flush=True)
    def totals(rows):
        return {verdict: sum(row["verdict"] == verdict for row in rows)
                for verdict in ("PASS", "FAIL", "REVIEW")}

    counts = totals(results)
    groups = {group: totals([row for row in results if row["group"] == group]) for group in COUNTS}
    RESULT_DIR.mkdir(exist_ok=True)
    path = RESULT_DIR / f"evaluation100_{now_korea():%Y%m%d_%H%M%S_%f}.json"
    with path.open("x", encoding="utf-8") as output:
        json.dump({"model": MODEL, "protocol": bundle, "counts": counts, "groups": groups,
                   "results": results}, output, ensure_ascii=False, indent=2)
    print(counts, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--protocol", action="store_true", help="Print resolved model-neutral JSON")
    modes.add_argument("--local-only", action="store_true")
    modes.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--reference-date", type=date.fromisoformat)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Optimized mode disables protocol assertions")
    if args.worker:
        payload = json.load(sys.stdin)
        print(json.dumps(run_case(**payload), ensure_ascii=False, default=str))
        return
    today = now_korea().date()
    reference = args.reference_date or today
    if args.local_only and reference != today:
        parser.error("Live relative-date tests require today's date in Asia/Seoul")
    bundle = protocol(reference)
    if args.protocol:
        print(json.dumps(bundle, ensure_ascii=False, indent=2))
    elif args.dry_run:
        print(f"Reference date: {reference} ({bundle['timezone']})")
        for group, count in COUNTS.items():
            print(f"{group}: {count}")
        checked = check_rubric(bundle)
        print(f"[OK] {checked}/100 definitions and DB rules; P01-P10 preserved.")
        print("[OK] In-memory test fixtures only. No Agent import, model call or result file.")
    else:
        run_all(bundle)


if __name__ == "__main__":
    main()
