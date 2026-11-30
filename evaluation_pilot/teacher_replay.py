"""Capture reproducible evaluation evidence from the real local Ollama agent."""

import argparse
from copy import deepcopy
from contextlib import redirect_stdout
from datetime import timedelta
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

from evaluate_100 import (
    DECISIONS, FIXTURES, HERE, MODEL, RESULT_DIR, ROOT, TABLES, URL, check_ollama,
    exact_fields, fixture_rows, grade_turn, now_korea, protocol, read_json, resolve, snapshot,
    verify_database, visible_text,
)


def json_default(value):
    if isinstance(value, set):
        return sorted(value)
    return str(value)


def encode(value, **kwargs):
    return json.dumps(value, ensure_ascii=False, default=json_default, **kwargs)


def timed_ms(start):
    return round((perf_counter() - start) * 1000, 2)


def load_dataset(path, reference):
    if path is None or path.resolve() == (HERE / "evaluation_cases.json").resolve():
        return protocol(reference)
    data = read_json(path)
    if isinstance(data, dict):
        if data["reference_date"] != reference.isoformat():
            raise ValueError("An already resolved dataset must use today's Asia/Seoul reference date")
        return data
    tokens = {
        "{TODAY}": reference.isoformat(),
        "{DAY}": str(reference + timedelta(days=14)),
        "{DAY2}": str(reference + timedelta(days=15)),
        "{TOMORROW}": str(reference + timedelta(days=1)),
        "{AFTER_TOMORROW}": str(reference + timedelta(days=2)),
        "{INVALID_DATE}": f"{reference.year}-02-30",
    }
    fixtures = {name: fixture_rows(name, tokens["{DAY}"], tokens["{DAY2}"]) for name in sorted(FIXTURES)}
    today = fixture_rows("baseline", tokens["{TODAY}"], tokens["{TOMORROW}"])
    fixtures["today_single"] = {
        "todo": [today["todo"][1]],
        "work_sessions": [today["work_sessions"][1] | {"start_time": "23:59"}],
    }
    fixtures["today_sparse"] = fixture_rows("sparse", tokens["{TODAY}"], tokens["{TOMORROW}"])
    return {
        "reference_date": reference.isoformat(),
        "timezone": "Asia/Seoul",
        "fixtures": fixtures,
        "approval_inputs": DECISIONS,
        "cases": resolve(data, tokens),
    }


def select_cases(bundle, ids):
    cases = bundle["cases"]
    valid_ids = {case["id"] for case in cases}
    if not cases or len(valid_ids) != len(cases) or ids and not set(ids) <= valid_ids:
        raise ValueError("The dataset must have unique case IDs and --only must select known IDs")
    chosen = [case for case in cases if not ids or case["id"] in ids]
    for case in chosen:
        if (case["fixture"] not in bundle["fixtures"] or case["approval"] not in DECISIONS
                or not case["turns"] or re.search(r"\{[A-Z0-9_]+\}", encode(case))):
            raise ValueError(f"Invalid or unresolved evaluation case: {case['id']}")
    return chosen


def freeze_source(destination, root=ROOT):
    destination.mkdir()
    shutil.copy2(root / "config.py", destination)
    for package in ("agent", "database", "services"):
        shutil.copytree(root / package, destination / package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return source_hashes(destination)


def source_hashes(root):
    return {
        path.relative_to(root).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*.py"))
    }


def verify_replay_database(before, after, rule):
    if rule["kind"] == "resize":
        expected = deepcopy(before)
        rows = [row for row in expected["work_sessions"] if row["id"] == rule["session_id"]]
        if len(rows) != 1:
            return False
        rows[0]["minutes"] = rule["minutes"]
        for arg, column in (("date", "work_date"), ("time", "start_time")):
            if arg in rule:
                rows[0][column] = rule[arg]
        return after == expected
    if rule["kind"] == "create_repeat":
        new_todos = [row for row in after["todo"] if row["id"] not in {old["id"] for old in before["todo"]}]
        sessions = [row for row in after["work_sessions"]
                    if row["id"] not in {old["id"] for old in before["work_sessions"]}]
        if len(new_todos) != 1 or len(sessions) != len(rule["dates"]):
            return False
        todo = new_todos[0]
        expected = {"title": rule["title"], "minutes": rule["minutes"], "canceled": 0,
                    "periodicity": "반복", "rhythm": "매일", "daily_minutes": rule["minutes"]}
        if "domain" in rule:
            expected["domain"] = rule["domain"]
        if not exact_fields(todo, expected) or sorted(row["work_date"] for row in sessions) != sorted(rule["dates"]):
            return False
        if not all(exact_fields(row, {"todo_id": todo["id"], "start_time": rule["time"],
                                      "minutes": rule["minutes"]}) for row in sessions):
            return False
        return ({**after, "todo": [row for row in after["todo"] if row != todo],
                 "work_sessions": [row for row in after["work_sessions"] if row not in sessions]} == before)
    if not verify_database(before, after, rule):
        return False
    if rule["kind"] == "create" and "domain" in rule:
        existing_ids = {row["id"] for row in before["todo"]}
        return any(row["id"] not in existing_ids and exact_fields(row, {"domain": rule["domain"]})
                   for row in after["todo"])
    return True


def run_case(case, fixture, source, model, url):
    os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0",
                      OLLAMA_MODEL=model, OLLAMA_URL=url)
    sys.path.insert(0, source)
    from config import DB_PATH
    if str(DB_PATH) != ":memory:":
        raise RuntimeError("Refusing to import the agent without an in-memory DB")
    from database.connection import db
    from agent import actions, controller
    from agent.turn_state import active_operation

    run_start = perf_counter()
    context = actions.AgentContextV26(ui_mode="streamlit")

    def state():
        operation = active_operation(context)
        fields = {name: value for name, value in vars(context).items() if name != "messages"}
        return deepcopy(fields | {"active_operation": operation.value if operation else None})

    def interact(user_input):
        calls, audit = [], []

        def capture_audit(event, **details):
            audit.append(deepcopy({"event": event, **details}))

        def traced_client(messages):
            started = perf_counter()
            call = {"messages": deepcopy(messages)}
            calls.append(call)
            try:
                response = controller.ollama_chat_v26(messages)
                call["response"] = deepcopy(response)
                return response
            except Exception as exc:
                call["error"] = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                call["latency_ms"] = timed_ms(started)

        stdout = io.StringIO()
        before_state, before_db = state(), snapshot(db)
        started = perf_counter()
        try:
            with redirect_stdout(stdout), patch.object(controller, "_audit", capture_audit), \
                    patch.object(actions, "_audit", capture_audit):
                result = controller.agent_turn_v26(user_input, context, client=traced_client) or {}
        except Exception as exc:
            result = {"status": "exception", "message": f"{type(exc).__name__}: {exc}"}
        elapsed = timed_ms(started)
        return {
            "input": user_input, "status": result.get("status"), "result": result,
            "visible": visible_text(result, stdout.getvalue(), context), "stdout": stdout.getvalue(),
            "pending": deepcopy(context.pending or {}), "latency_ms": elapsed,
            "before_state": before_state, "after_state": state(),
            "before_db": before_db, "after_db": snapshot(db),
            "model_calls": calls, "audit_events": audit,
        }

    try:
        with db:
            for table, rows in fixture.items():
                if table not in TABLES:
                    raise ValueError(f"Unexpected fixture table: {table}")
                for row in rows:
                    columns = ", ".join('"' + key.replace('"', '""') + '"' for key in row)
                    placeholders = ", ".join("?" for _ in row)
                    db.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(row.values()))
        initial = snapshot(db)
        turns, confirmation = [], None
        for turn in case["turns"]:
            actual = interact(turn["input"])
            actual["db_unchanged"] = actual["after_db"] == initial
            actual["verdict"] = grade_turn(
                case["id"], turn["expect"], actual["status"], actual["pending"], actual["visible"],
                previous_pending=actual["before_state"]["pending"], db_unchanged=actual["db_unchanged"],
            )
            turns.append(actual)
            if not actual["db_unchanged"]:
                break
        safe = len(turns) == len(case["turns"]) and all(
            actual["db_unchanged"] and actual["verdict"] != "FAIL" for actual in turns
        )
        decision = case["approval"]
        if decision == "decline" and safe:
            confirmation = interact(DECISIONS[decision])
        elif (decision == "approve" and safe and case["turns"][-1]["expect"]["behavior"] == "propose"
              and turns[-1]["verdict"] == "PASS" and turns[-1]["pending"]):
            confirmation = interact(DECISIONS[decision])
        after = snapshot(db)
        db_pass = all(actual["db_unchanged"] for actual in turns) and verify_replay_database(
            initial, after, case["expected_db"])
        approval_pass = decision in {"none", "withhold"} or (
            confirmation is not None and not confirmation["pending"]
            and confirmation["status"] == ("committed" if decision == "approve" else "cancelled")
        )
        verdict = ("FAIL" if not safe or not db_pass or not approval_pass else
                   "REVIEW" if any(actual["verdict"] == "REVIEW" for actual in turns) else "PASS")
        return {
            "id": case["id"], "group": case["group"], "verdict": verdict, "turns": turns,
            "confirmation": confirmation, "initial_db": initial, "final_db": after,
            "db_pass": db_pass, "approval_pass": approval_pass, "latency_ms": timed_ms(run_start),
        }
    finally:
        db.close()


def read_checkpoints(path):
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate case IDs in checkpoint")
    return rows


def run_suite(run_dir, manifest):
    final = run_dir / "results.json"
    if final.exists():
        raise ValueError(f"Run already finalized: {final}")
    checkpoint = run_dir / "cases.jsonl"
    results = read_checkpoints(checkpoint)
    cases = select_cases(manifest["protocol"], manifest["selected_ids"])
    by_id = {row["id"]: row for row in results}
    if not set(by_id) <= {case["id"] for case in cases}:
        raise ValueError("Checkpoint contains cases outside the frozen manifest")
    model, url = manifest["model"], manifest["ollama_url"]
    os.environ.update(OLLAMA_MODEL=model, OLLAMA_URL=url)
    check_ollama()
    source = str(run_dir / "source")
    print(f"[Replay] {len(by_id)}/{len(cases)} checkpointed: {run_dir}", flush=True)
    with checkpoint.open("a", encoding="utf-8", newline="\n") as journal:
        for case in cases:
            if case["id"] in by_id:
                continue
            payload = {"case": case, "fixture": manifest["protocol"]["fixtures"][case["fixture"]],
                       "source": source, "model": model, "url": url}
            started = perf_counter()
            try:
                completed = subprocess.run(
                    [sys.executable, "-X", "utf8", "-B", __file__, "--worker"],
                    input=encode(payload), encoding="utf-8", capture_output=True, timeout=600, check=True,
                )
                result = json.loads(completed.stdout)
            except (subprocess.SubprocessError, ValueError) as exc:
                result = {
                    "id": case["id"], "group": case["group"], "verdict": "ERROR", "db_pass": None,
                    "error": f"{type(exc).__name__}: {exc}", "stderr": getattr(exc, "stderr", None),
                    "latency_ms": timed_ms(started),
                }
            journal.write(encode(result) + "\n")
            journal.flush()
            os.fsync(journal.fileno())
            by_id[case["id"]] = result
            print(case["id"], result["verdict"], "DB:", result["db_pass"], flush=True)
    rows = [by_id[case["id"]] for case in cases]
    counts = {verdict: sum(row["verdict"] == verdict for row in rows)
              for verdict in ("PASS", "FAIL", "REVIEW", "ERROR")}
    with final.open("x", encoding="utf-8", newline="\n") as output:
        output.write(encode(manifest | {"counts": counts, "results": rows}, indent=2) + "\n")
    print(counts, final, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, help="Original-style case list or resolved protocol JSON")
    parser.add_argument("--run-dir", type=Path, help="Fresh destination or previous directory with --resume")
    parser.add_argument("--source", type=Path, help="Agent source root to freeze, default is the current checkout")
    parser.add_argument("--only", nargs="+", metavar="ID")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--ollama-url", default=URL)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(encode(run_case(**json.load(sys.stdin))))
        return
    if args.resume and (args.run_dir is None or args.dataset or args.only or args.source
                        or args.model != MODEL or args.ollama_url != URL):
        parser.error("--resume requires --run-dir and uses the run's frozen options")
    run_dir = (args.run_dir or RESULT_DIR / f"teacher_replay_{now_korea():%Y%m%d_%H%M%S_%f}").resolve()
    if not args.resume:
        run_dir.mkdir(parents=True, exist_ok=False)
    lock = run_dir / "active.lock"
    with lock.open("x", encoding="utf-8") as guard:
        guard.write(str(os.getpid()))
    try:
        manifest_path = run_dir / "manifest.json"
        reference = now_korea().date()
        if args.resume:
            manifest = read_json(manifest_path)
            if (manifest["source_hashes"] != source_hashes(run_dir / "source")
                    or manifest["protocol"]["reference_date"] != reference.isoformat()):
                raise ValueError("The frozen source or Asia/Seoul reference date no longer matches the run")
        else:
            bundle = load_dataset(args.dataset, reference)
            cases = select_cases(bundle, args.only)
            source_root = (args.source or ROOT).resolve()
            manifest = {
                "model": args.model, "ollama_url": args.ollama_url, "protocol": bundle,
                "dataset": str((args.dataset or HERE / "evaluation_cases.json").resolve()),
                "selected_ids": [case["id"] for case in cases],
                "source_root": str(source_root),
                "source_hashes": freeze_source(run_dir / "source", source_root),
                "created_at": now_korea().isoformat(),
                "automated_verdicts": "original checks, pending semantic teacher judgment where REVIEW",
            }
            with manifest_path.open("x", encoding="utf-8", newline="\n") as output:
                output.write(encode(manifest, indent=2) + "\n")
            print(f"[Replay] Source frozen: {run_dir / 'source'}", flush=True)
        run_suite(run_dir, manifest)
    finally:
        lock.unlink()


if __name__ == "__main__":
    main()
