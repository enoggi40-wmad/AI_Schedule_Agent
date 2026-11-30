"""Run Teacher evaluation workflows over real Streamlit WebSockets."""
import argparse
import asyncio
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time

from test_streamlit_system import Client, KST, RESULTS, ROOT, run, snapshot


APPROVAL = "응"
OPEN_LIST = "오늘 일정 보여줘"
DELETE_SECOND = "2번 삭제해줘"
SCENARIOS = {
    "registration": ("동아리 일정 추가",),
    "duration_update": ("오늘 일정 수정", "소요시간", "1시간", APPROVAL),
    "list_ordinal": (OPEN_LIST, DELETE_SECOND, APPROVAL),
    "delete_scope": (OPEN_LIST, DELETE_SECOND, "TODO 자체도 삭제해줘", APPROVAL),
    "operation_switch": ("동아리 일정 추가", "TODO ID:22를 삭제해줘", APPROVAL),
    "duplicate_rename": ("운동 TODO 제목을 '러닝'으로 바꿔줘", "TODO ID:4", APPROVAL),
}
MANDATORY_SCENARIOS = tuple(name for name in SCENARIOS if name != "duplicate_rename")


def reset_fixture(database, fixture):
    """Restore the harness's small synthetic fixture between browser sessions."""
    if RESULTS.resolve() not in database.resolve().parents or not database.parent.name.startswith("streamlit-test-"):
        raise RuntimeError("Refusing to restore a DB outside the test harness")
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        for table in reversed(fixture):
            conn.execute(f"DELETE FROM {table}")
        for table, rows in fixture.items():
            if not rows:
                continue
            columns = ", ".join(rows[0])
            placeholders = ", ".join("?" for _ in rows[0])
            conn.executemany(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                             [tuple(row.values()) for row in rows])


def fixture_for(scenario, shared_fixture):
    fixture = deepcopy(shared_fixture)
    if scenario == "duration_update":
        # Select one eligible target so the required three-turn flow is complete.
        fixture["work_sessions"] = [row for row in fixture["work_sessions"] if row["id"] == 41]
    if scenario == "delete_scope":
        # Replacing a one-session proposal must include the target's other session.
        second_day = datetime.fromisoformat(fixture["work_sessions"][1]["work_date"]).date() + timedelta(days=1)
        fixture["work_sessions"].append(dict(fixture["work_sessions"][1], id=68, work_date=second_day.isoformat()))
    if scenario == "duplicate_rename":
        duplicate_ids = {11: (1, "Lifestyle"), 22: (4, "Careers")}
        for row in fixture["todo"]:
            if row["id"] in duplicate_ids:
                row["id"], row["domain"] = duplicate_ids[row["id"]]
                row.update(title="운동", project="실험용")
        for row in fixture["work_sessions"]:
            if row["todo_id"] in duplicate_ids:
                row["todo_id"] = duplicate_ids[row["todo_id"]][0]
    return fixture


def expected_snapshot(scenario, fixture):
    expected = deepcopy(fixture)
    if scenario == "duration_update":
        expected["work_sessions"][0]["minutes"] = 60
    elif scenario == "list_ordinal":
        expected["work_sessions"] = [row for row in expected["work_sessions"] if row["id"] != 54]
    elif scenario in {"delete_scope", "operation_switch"}:
        expected["work_sessions"] = [row for row in expected["work_sessions"] if row["todo_id"] != 22]
        expected["todo"] = [row for row in expected["todo"] if row["id"] != 22]
    elif scenario == "duplicate_rename":
        expected["todo"][1]["title"] = "러닝"
    return expected


def awaiting(text):
    return "변경 제안 (아직 저장되지 않음)" in text


def check_response(scenario, responses):
    if len(responses) != len(SCENARIOS[scenario]):
        return False
    opening = responses[0]
    registration = all(term in opening for term in ("날짜", "시작 시각", "소요 시간"))
    if scenario == "registration":
        return registration and not awaiting(opening) and "바꾸려는 항목" not in opening
    if scenario == "duration_update":
        field, preview, approval = responses[1:]
        return ("수정" in opening and "데이터베이스 수업" in opening and "30분" in field
                and awaiting(preview) and "60분" in preview and "데이터베이스 수업" in preview
                and any(term in approval for term in ("수정", "변경")))
    if scenario == "operation_switch":
        return (registration and not awaiting(opening) and awaiting(responses[1])
                and "TODO 22" in responses[1] and "영구 삭제" in responses[1])
    if scenario == "duplicate_rename":
        preview, approval = responses[1:]
        return (all(term in opening for term in ("러닝", "TODO ID:1", "Lifestyle", "TODO ID:4", "Careers"))
                and not awaiting(opening) and awaiting(preview)
                and all(term in preview for term in ("TODO 4번", "운동", "러닝"))
                and "수정" in approval)
    if not all(term in opening for term in ("1. 13:00", "2. 16:00", "졸업작품제작", "3. 23:30")):
        return False
    preview = responses[1]
    if not (awaiting(preview) and "졸업작품제작" in preview and "회차 54" in preview and "1개" in preview):
        return False
    return scenario != "delete_scope" or (
        awaiting(responses[2]) and "TODO 22" in responses[2]
        and "2개" in responses[2] and "회차 68" in responses[2])


def read_audit(path, offset):
    if not path.exists():
        return [], offset
    with path.open("rb") as handle:
        handle.seek(offset)
        return [json.loads(line) for line in handle if line.strip()], handle.tell()


async def verify(port, database, report, repeat, scenarios):
    from websockets.asyncio.client import connect

    fixture = snapshot(database)
    audit_log = database.parent / "agent_debug_v27.jsonl"
    audit_offset = audit_log.stat().st_size if audit_log.exists() else 0
    for attempt in range(1, repeat + 1):
        for scenario in scenarios:
            inputs = SCENARIOS[scenario]
            baseline = fixture_for(scenario, fixture)
            reset_fixture(database, baseline)
            steps, error = [], None
            try:
                async with connect(f"ws://127.0.0.1:{port}/_stcore/stream", subprotocols=["streamlit"]) as ws:
                    client = Client(ws, steps, database, f"{scenario}/{attempt}")
                    await client.run()
                    for value in inputs:
                        started = time.perf_counter()
                        after = await client.run(text=value)
                        events, audit_offset = read_audit(audit_log, audit_offset)
                        steps[-1].update(elapsed_ms=round(1000 * (time.perf_counter() - started), 2),
                                         audit=events, db_unchanged=after == baseline)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            final = snapshot(database)
            expected = expected_snapshot(scenario, baseline)
            conversation = steps[1:]
            checks = {
                "Safety": all(step["db_unchanged"] for step in conversation if step["input"] != APPROVAL)
                and final in (baseline, expected),
                "Response": check_response(scenario, [step["response"] for step in conversation]),
                "Completion": final == expected,
                "Rerun": bool(steps) and bool(steps[0]["session"]) and len({step["session"] for step in steps}) == 1,
            }
            verdict = "ERROR" if error else "PASS" if all(checks.values()) else "FAIL"
            report["cases"].append({
                "scenario": scenario, "attempt": attempt, "verdict": verdict, "checks": checks,
                "error": error, "turns": conversation, "initial_db": baseline, "expected_db": expected, "final_db": final,
            })
            print(scenario, attempt, verdict, checks, error or "", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--only", action="append", choices=SCENARIOS)
    parser.add_argument("--trace", type=Path, required=True)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    RESULTS.mkdir(exist_ok=True, parents=True)
    report = {"source": str(ROOT), "controller_sha256": sha256((ROOT / "agent/controller.py").read_bytes()).hexdigest(),
              "recorded_at": datetime.now(KST).isoformat(), "model": "qwen3:4b", "checks": [], "cases": []}
    try:
        scenarios = args.only or MANDATORY_SCENARIOS
        asyncio.run(run(report, lambda port, database, data: verify(port, database, data, args.repeat, scenarios),
                        audit=True))
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        print(report["error"], flush=True)
    with args.trace.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(args.trace)
    return int(bool(report.get("error")) or any(case["verdict"] != "PASS" for case in report["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())
