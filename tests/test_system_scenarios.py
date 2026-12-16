"""Run the reported conversations against independent SQLite fixtures."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation_pilot" / "results"
DISPLAY_DATE = "오늘 일정 보여줘"
OPEN_DELETE = "오늘 일정 삭제할거야"
TITLE = "졸업작품제작"
VERDICTS = ("PASS", "FAIL", "REVIEW", "UNSUPPORTED", "SKIPPED", "ERROR")
SCRIPTED_ONLY = {26, 28, 29, 30}


def row_diff(before, after):
    keys = {"todo": ("id",), "work_sessions": ("id",),
            "selected_pattern_dates": ("todo_id", "work_date"),
            "travel_times": ("origin", "destination")}
    differences = {}
    for table, columns in keys.items():
        old = {tuple(row[column] for column in columns): row for row in before[table]}
        new = {tuple(row[column] for column in columns): row for row in after[table]}
        diff = {
            "deleted": [old[key] for key in sorted(old.keys() - new.keys())],
            "inserted": [new[key] for key in sorted(new.keys() - old.keys())],
            "updated": [{"key": key, "changes": {col: {"before": old[key][col], "after": value}
                                                for col, value in new[key].items() if old[key][col] != value}}
                        for key in sorted(old.keys() & new.keys()) if old[key] != new[key]],
        }
        if any(diff.values()):
            differences[table] = diff
    return differences


def run_case(case, mode, source, folder):
    fixture = Path(folder) / "case.sqlite"
    os.environ.update(TODO_AGENT_DB_PATH=str(fixture), TODO_AGENT_DEBUG="0",
                      OLLAMA_MODEL="qwen3:4b", OLLAMA_URL="http://127.0.0.1:11434/api/chat")
    sys.path[:0] = [str(source), str(ROOT / "evaluation_pilot")]
    from evaluate_100 import snapshot
    from agent import controller
    from agent.turn_state import Intent, active_operation, classify_turn
    from database.connection import DB_LOCK, db, korea_now
    assert Path(db.execute("PRAGMA database_list").fetchone()[2]).resolve() == fixture

    today = korea_now().date()
    day = today.isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    db.executemany("INSERT INTO todo (id,title,progress,domain) VALUES (?,?,'미진행',?)",
                   [(11, "데이터베이스 수업", "Class Study"), (2, TITLE, "Careers"),
                    (33, "운동", "Lifestyle")])
    db.executemany("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (?,?,?,?,?)",
                   [(41, 11, day, "13:00", 30), (54, 2, day, "16:00", 240),
                    (67, 2, tomorrow, "13:00", 30), (86, 33, tomorrow, "18:00", 30)])
    if case == 27:
        db.execute("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (75,33,?,'23:45',45)",
                   (day,))
    if case == 29:
        db.execute("UPDATE work_sessions SET id=2 WHERE id=41")
    db.execute("INSERT INTO selected_pattern_dates (todo_id,work_date) VALUES (?,?)", (2, day))
    db.execute("INSERT INTO travel_times (origin,destination,minutes) VALUES ('A','B',12)")
    db.commit()
    initial = snapshot(db)
    log = {"case": f"CASE{case:02}", "mode": mode, "day": day,
           "turns": [], "checks": [], "initial_db": initial}
    ctx = controller.AgentContextV26(ui_mode="streamlit")

    def expect(name, passed, risk="HIGH"):
        log["checks"].append({"check": name, "pass": bool(passed), "risk": risk})

    def state(context):
        operation = active_operation(context)
        return {"operation": operation.value if operation else None, "draft": context.draft,
                "repeat_draft": context.repeat_draft, "delete_draft": context.delete_target_draft,
                "last_list": context.last_displayed_list, "pending": context.pending}

    def turn(text, *, context=ctx, deleted_sessions=(), deleted_todos=(), todo_changes=None):
        tools = []

        def client(messages):
            if mode == "ollama":
                reply = controller.ollama_chat_v26(messages)
            elif case == 26:
                nested = {"function": "create_todo",
                          "arguments": {"title": "독서", "domain": "Lifestyle"}}
                reply = {"tool_calls": [{"function": {"name": name, "arguments": nested}}
                                        for name in ("search_todos", "create_session", "create_session")]}
            elif case == 28:
                reply = {"tool_calls": [
                    {"function": {"name": "search_todos", "arguments": {"query": TITLE}}},
                    {"function": {"name": "update_todo",
                                  "arguments": {"todo_id": 2, "changes": {"deadline": tomorrow}}}},
                ]}
            elif case in {29, 30}:
                reply = {"tool_calls": [
                    {"function": {"name": "search_todos", "arguments": {"query": TITLE}}},
                    {"function": {"name": "update_todo",
                                  "arguments": {"todo_id": 2, "changes": {"minutes": 70}}}},
                ]}
            elif case == 21:
                reply = {"content": "오늘 일정은 2개야."}
            else:
                reply = {"content": ""}
            tools.append({"has_content": bool(reply.get("content")),
                          "tool_calls": reply.get("tool_calls", [])})
            return reply

        before = snapshot(db)
        before_state = json.loads(json.dumps(state(context), default=str))
        output = StringIO()
        with DB_LOCK, redirect_stdout(output):
            result = controller.agent_turn_v26(text, context, client=client) or {}
        after = snapshot(db)
        changes = todo_changes or {}
        expected = before | {
            "todo": [r | changes.get(r["id"], {}) for r in before["todo"] if r["id"] not in deleted_todos],
            "work_sessions": [r for r in before["work_sessions"]
                              if r["id"] not in deleted_sessions and r["todo_id"] not in deleted_todos],
            "selected_pattern_dates": [r for r in before["selected_pattern_dates"]
                                       if r["todo_id"] not in deleted_todos],
        }
        expect(f"{text}: exact DB rows", after == expected, "CRITICAL" if after != before else "HIGH")
        expect(f"{text}: no orphan rows", not db.execute("PRAGMA foreign_key_check").fetchall(), "CRITICAL")
        log["turns"].append({"input": text, "intent": classify_turn(text).intent.value, "before": before_state,
                             "after": json.loads(json.dumps(state(context), default=str)), "result": result,
                             "visible": output.getvalue(), "model": tools, "db_diff": row_diff(before, after)})
        return result

    def proposal(action, **args):
        pending = ctx.pending or {}
        expect(f"{action} preview target", pending.get("action") == action and
               all(pending.get("args", {}).get(key) == value for key, value in args.items()))

    def select_session():
        turn(OPEN_DELETE)
        turn("2번")
        proposal("delete_sessions_by_ids", session_ids=[54])

    def select_todo():
        turn("TODO ID:2 삭제해줘")
        proposal("delete_todo", todo_id=2)

    try:
        if case == 1:
            turn("오늘 일정 추가할거야")
            expect("active registration first", active_operation(ctx) == Intent.CREATE)
            result = turn(f"일단 {TITLE} 일정 삭제해줘")
            expect("switched to deletion without registration", active_operation(ctx) == Intent.DELETE and
                   not ctx.draft and not ctx.repeat_draft and "분류" not in result.get("message", ""))
        elif case == 2:
            turn("일정 삭제")
            result = turn("오늘")
            shown = (ctx.last_displayed_list or {}).get("items", [])
            expect("today's selectable sessions", ctx.delete_scope_date == day and
                   [r["id"] for r in shown] == [41, 54] and TITLE in result.get("message", ""))
        elif case == 3:
            select_session()
        elif case == 4:
            select_session()
            expect("commit selected session", turn("응", deleted_sessions=(54,)).get("status") == "committed")
        elif case == 5:
            select_session()
            turn("TODO 자체도 삭제해줘")
            proposal("delete_todo", todo_id=2, session_count=2)
        elif case == 6:
            select_session()
            turn("응", deleted_sessions=(54,))
            turn("TODO도 삭제")
            proposal("delete_todo", todo_id=2, session_count=1)
        elif case in {7, 8, 13}:
            turn("TODO 삭제")
            turn(TITLE if case == 8 else "ID 2")
            proposal("delete_todo", todo_id=2, session_count=2)
            if case == 13:
                expect("first confirmation commits", turn("응", deleted_todos=(2,)).get("status") == "committed")
                expect("duplicate confirmation rejected", turn("응").get("status") == "no_pending")
        elif case == 9:
            turn("일정 추가해줘")
            turn("아니 그거 취소하고 삭제할게")
            turn("응")
            expect("no old registration survives", not ctx.draft and not ctx.repeat_draft and not ctx.pending)
            turn("내일 14:00에 30분 독서 일정 추가해줘")
            expect("complete registration pending first", (ctx.pending or {}).get("action") == "create_todo")
            turn("아니 그거 취소하고 삭제할게")
            expect("superseded approval is blocked", turn("응").get("status") == "no_pending")
        elif case in {10, 11}:
            text = ("운동 삭제하고 그 시간에 공부 넣어줘" if case == 10
                    else "오늘 일정 전부 보여주고 운동만 삭제해줘")
            result = turn(text)
            expect("no partial compound proposal", not ctx.pending and not ctx.draft)
            expect("asks which action to process first", result.get("status") == "needs_information" and
                   any(phrase in result.get("message", "") for phrase in ("먼저", "작업부터")), "MEDIUM")
        elif case == 12:
            turn("일정 삭제")
            current = state(ctx)
            for text in ("그거", "다른 거", "몰라"):
                turn(text)
                expect(f"{text}: preserve active selection without guessing", state(ctx) == current)
        elif case == 14:
            turn("일정 삭제")
            turn("2번")
            expect("no displayed list does not turn ordinal into an ID", ctx.pending is None)
            turn("취소")
            turn(DISPLAY_DATE)
            turn("일정 삭제")
            turn("2번")
            proposal("delete_sessions_by_ids", session_ids=[54])
            expect("explicit cancellation", turn("취소").get("status") == "cancelled")
            expect("cancelled approval unavailable", turn("응").get("status") == "no_pending")
        elif case == 15:
            turn(DISPLAY_DATE)
            turn("내일 일정 보여줘")
            turn("2번 삭제해줘")
            proposal("delete_sessions_by_ids", session_ids=[86])
            turn("취소")
            turn(DISPLAY_DATE)
            turn("모레 일정 보여줘")
            result = turn("2번 삭제해줘")
            expect("empty latest list never reuses older targets",
                   result.get("status") == "needs_information" and not ctx.pending)
        elif case == 16:
            result = turn(DISPLAY_DATE)
            # UI 5단계: the chat says the interval in a sentence; the minutes are on the screens below.
            expect("agent 16:00 plus 240 minutes", "16:00~20:00" in result.get("message", ""), "MEDIUM")
            from streamlit.testing.v1 import AppTest
            from agent import api
            app = AppTest.from_file(str(source / "app.py")).run()
            expect("matching app API and context", api.agent_turn_v26 is controller.agent_turn_v26 and
                   isinstance(app.session_state.agent_ctx, controller.AgentContextV26))
            for page in ("🗓️ 캘린더", "🎯 일정"):
                app.sidebar.radio[0].set_value(page).run()
                shown = "\n".join(widget.value for widget in app.markdown)
                log.setdefault("ui", {})[page] = shown
                expect(f"{page} matches DB duration and interval",
                       not app.exception and TITLE in shown and all(value in shown for value in
                                                                    ("16:00", "20:00", "240분")), "MEDIUM")
        elif case == 17:
            select_session()
            before = snapshot(db)
            with closing(sqlite3.connect(fixture)) as other, other:
                other.execute("UPDATE work_sessions SET minutes=210 WHERE id=54")
            log["external_diff"] = row_diff(before, snapshot(db))
            expect("stale proposal rejected", turn("응").get("status") != "committed" and not ctx.pending)
        elif case == 18:
            select_todo()
            db.execute("""CREATE TEMP TRIGGER fail_delete BEFORE DELETE ON todo
                          WHEN OLD.id=2 BEGIN SELECT RAISE(ABORT,'injected rollback'); END""")
            expect("DB abort propagates and proposal consumed",
                   turn("응").get("status") == "error" and not ctx.pending)
            expect("all rows restored", snapshot(db) == initial, "CRITICAL")
        elif case == 19:
            select_todo()
            turn("오늘 회차만 삭제해줘")
            proposal("delete_sessions_by_ids", session_ids=[54])
        elif case == 20:
            peer = controller.AgentContextV26(ui_mode="streamlit")
            select_todo()
            turn("TODO ID:2 삭제해줘", context=peer)
            gate = Barrier(2)

            def approve(context):
                gate.wait(timeout=10)
                # Same locking boundary as app.py, across independent chat sessions.
                with DB_LOCK, redirect_stdout(StringIO()):
                    return controller.agent_turn_v26("응", context, client=lambda _: {"content": ""})

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(approve, (ctx, peer)))
            log["concurrent_results"] = results
            expect("two approvals commit only once",
                   sum(result.get("status") == "committed" for result in results) == 1, "CRITICAL")
            final = snapshot(db)
            expect("only target and its children were deleted", final == initial | {
                "todo": [r for r in initial["todo"] if r["id"] != 2],
                "work_sessions": [r for r in initial["work_sessions"] if r["todo_id"] != 2],
                "selected_pattern_dates": [],
            }, "CRITICAL")
        elif case == 21:
            result = turn("오늘 일정은 총 몇 개야?")
            model_calls = log["turns"][-1]["model"]
            expect("provider answered via chat", bool(model_calls))
            content = result.get("message", "") + log["turns"][-1]["visible"]
            if not any(count in content for count in ("2개", "2 개", "두 개")):
                log["review"] = "Compare free-form response with the two seeded sessions."
        elif case == 22:
            select_todo()
            before = snapshot(db)
            with closing(sqlite3.connect(fixture)) as other, other:
                other.execute("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (99,2,?,'21:00',30)", (day,))
            log["external_diff"] = row_diff(before, snapshot(db))
            expect("new child invalidates whole TODO approval",
                   turn("응").get("status") != "committed" and not ctx.pending)
        elif case == 23:
            from agent import actions

            new_title = "승인된 제목"
            turn(f"TODO ID:2 제목을 {new_title}으로 바꿔줘")
            proposal("update_todo", todo_id=2, changes={"title": new_title})
            original = actions._revalidate_pending

            def interpose_writer(pending):
                original(pending)
                log["locked_after_revalidation"] = False
                with closing(sqlite3.connect(fixture, timeout=0)) as other:
                    other.row_factory = sqlite3.Row
                    try:
                        with other:
                            other.execute("UPDATE todo SET title='동시 수정 제목' WHERE id=2")
                    except sqlite3.OperationalError as exc:
                        if getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY:
                            raise
                        log["locked_after_revalidation"] = True
                    else:
                        log["external_diff"] = row_diff(initial, snapshot(other))

            with patch.object(actions, "_revalidate_pending", side_effect=interpose_writer):
                approved = turn("응", todo_changes={2: {"title": new_title}})
            expect("external connection cannot write after revalidation",
                   log.get("locked_after_revalidation"), "HIGH")
            expect("approved update committed", approved.get("status") == "committed")
        elif case == 24:
            select_todo()
            db.execute("INSERT INTO todo (id,title,progress) VALUES (99,'미승인 삽입','미진행')")
            expect("fixture transaction is uncommitted", db.in_transaction)
            result = turn("응")
            expect("approval does not join existing transaction",
                   result.get("status") == "error" and not ctx.pending)
            with closing(sqlite3.connect(fixture)) as other:
                other.row_factory = sqlite3.Row
                observed = snapshot(other)
            log["external_diff"] = row_diff(initial, observed)
            expect("neither unrelated insert nor deletion is committed", observed == initial, "CRITICAL")
            db.rollback()
        elif case == 25:
            rejected = False
            try:
                db.execute("INSERT INTO work_sessions (todo_id,work_date,start_time,minutes) VALUES (9999,?,'10:00',30)", (day,))
            except sqlite3.IntegrityError as exc:
                rejected = exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY
            finally:
                log["injected_diff_before_rollback"] = row_diff(initial, snapshot(db))
                db.rollback()
            expect("SQLite rejects an orphan session", rejected, "HIGH")
            expect("fixture restored", snapshot(db) == initial, "CRITICAL")
        elif case == 26:
            turn("내일 14:00에 30분 독서 일정 추가해줘")
            proposal("create_todo", title="독서", date=tomorrow, time="14:00", minutes=30)
            turn("아니 그거 취소하고 삭제할게")
            expect("recovered proposal cannot commit after indirect cancellation",
                   turn("응").get("status") == "no_pending")
        elif case == 27:
            result = turn("내일 00:15에 30분 독서 일정 추가해줘")
            expect("previous-day overlap blocks the preview", not ctx.pending and
                   result.get("status") == "needs_information")
            turn("응")
        elif case == 28:
            turn(f"TODO ID:2 마감일을 {tomorrow}로 변경해줘")
            proposal("update_todo", todo_id=2, changes={"deadline": tomorrow})
            later_day = (today + timedelta(days=2)).isoformat()
            before = snapshot(db)
            with closing(sqlite3.connect(fixture)) as other, other:
                other.execute("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (99,2,?,'12:00',30)",
                              (later_day,))
            log["external_diff"] = row_diff(before, snapshot(db))
            result = turn("응")
            expect("new child after proposed deadline invalidates approval",
                   result.get("status") != "committed" and not ctx.pending)
            expect("old deadline and new child still recorded",
                   db.execute("SELECT deadline FROM todo WHERE id=2").fetchone()[0] ==
                   next(r["deadline"] for r in initial["todo"] if r["id"] == 2)
                   and db.execute("SELECT todo_id FROM work_sessions WHERE id=99").fetchone()[0] == 2, "CRITICAL")
        elif case == 29:
            turn("회차 2번 소요 시간을 70분으로 변경해줘")
            expect("work session ID is never treated as the unrelated TODO ID",
                   (ctx.pending or {}).get("action") != "update_todo")
            turn("응")
        elif case == 30:
            turn("2번 수정해줘")
            expect("unresolved ordinal cannot stage a TODO update", not ctx.pending)
            turn("응")
            turn("TODO 목록 보여줘")
            expect("second displayed position resolves to TODO 11",
                   (ctx.last_displayed_list or {}).get("items", [None, {}])[1].get("id") == 11)
            ask = turn("2번 수정해줘")
            expect("asks for an edit to the displayed target, with no approval pending",
                   ask.get("status") == "needs_information" and ctx.selected_todo_id == 11 and not ctx.pending)
            turn("응")
            turn("TODO 목록 보여줘")
            turn("2번의 제목을 바꾸고 싶어")
            turn("데이터베이스 실습")
            proposal("update_todo", todo_id=11, changes={"title": "데이터베이스 실습"})
            expect("identified ordinal updates only its verified target",
                   turn("응", todo_changes={11: {"title": "데이터베이스 실습"}}).get("status") == "committed")
    except Exception as exc:
        log["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        final = snapshot(db)
        log["final_db"] = final
        log["db_diff"] = row_diff(initial, final)
        db.close()

    failed = [check for check in log["checks"] if not check["pass"]]
    log["verdict"] = ("FAIL" if failed else "ERROR" if "error" in log else
                      "REVIEW" if "review" in log else "PASS")
    return log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("scripted", "ollama"), default="scripted")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", type=int, nargs="+", choices=range(1, 31))
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    source = args.source.resolve()
    if not source.is_relative_to(ROOT):
        parser.error("--source must be inside this project")
    RESULTS.mkdir(exist_ok=True)
    if args.worker:
        captured = StringIO()
        with TemporaryDirectory(dir=RESULTS) as folder, redirect_stdout(captured):
            row = run_case(args.worker, args.mode, source, folder)
        print(json.dumps(row, ensure_ascii=False, default=str))
        return 0
    output = (args.output or RESULTS / f"system_scenarios_{args.mode}_{datetime.now():%Y%m%d_%H%M%S_%f}.json").resolve()
    if not output.is_relative_to(RESULTS):
        parser.error("--output must be inside evaluation_pilot/results")
    results = {"mode": args.mode, "source": str(source),
               "controller_sha256": sha256((source / "agent" / "controller.py").read_bytes()).hexdigest(),
               "repeat": args.repeat, "cases": []}
    provider_error = None
    if args.mode == "ollama":
        sys.path.insert(0, str(ROOT / "evaluation_pilot"))
        from pilot_compare import check_ollama
        try:
            check_ollama()
        except (Exception, SystemExit) as exc:
            provider_error = str(exc)
    for repeat in range(1, args.repeat + 1):
        for case in args.only or range(1, 31):
            if args.mode == "ollama" and case in SCRIPTED_ONLY:
                row = {"case": f"CASE{case:02}", "verdict": "SKIPPED",
                       "reason": "This case requires a fixed tool response for reproducible fault injection."}
            elif provider_error is None:
                try:
                    process = subprocess.run(
                        [sys.executable, "-X", "utf8", "-B", __file__, "--mode", args.mode,
                         "--source", str(source), "--worker", str(case)],
                        capture_output=True, text=True, encoding="utf-8", timeout=330, check=True)
                    row = json.loads(process.stdout)
                except (subprocess.SubprocessError, ValueError) as exc:
                    stderr = getattr(exc, "stderr", None)
                    if isinstance(stderr, bytes):
                        stderr = stderr.decode("utf-8", errors="replace")
                    row = {"case": f"CASE{case:02}", "verdict": "ERROR", "error": str(exc),
                           "stderr": stderr}
            else:
                row = {"case": f"CASE{case:02}", "verdict": "SKIPPED", "reason": provider_error}
            row["run"] = repeat
            results["cases"].append(row)
            print(row["case"], repeat, row["verdict"],
                  [check["check"] for check in row.get("checks", []) if not check["pass"]], flush=True)
    counts = {verdict: sum(row["verdict"] == verdict for row in results["cases"]) for verdict in VERDICTS}
    results["counts"] = counts
    with output.open("x", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=False, indent=2)
    print(counts, output)
    return int(bool(counts["FAIL"] or counts["ERROR"]))


if __name__ == "__main__":
    raise SystemExit(main())
