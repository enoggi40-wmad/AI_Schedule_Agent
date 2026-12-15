"""Record the reported duration edit through the production Streamlit chat widget."""
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
import argparse
import asyncio
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation_pilot" / "results"
KST = timezone(timedelta(hours=9))
FIXED_NOW = datetime(2026, 11, 24, 9, tzinfo=KST)
TODO_ID = 11
SESSION_ID = 41
TITLE = "데이터베이스 수업"
SEQUENCE = ("오늘 일정 수정", "소요시간", "1시간", "응")
SCRIPTED = (
    {"content": f"오늘 {TITLE}(13:00~13:30)이 있어요. 어떤 항목을 수정할까요?"},
    {"content": "현재 30분이에요. 몇 분으로 수정하고 싶으신가요?"},
    {"tool_calls": [None]},
    {"content": "미리보기에서 대상을 확인해 주세요."},
)


def json_value(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, set):
        return sorted(value)
    return str(value)


def record_copy(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=json_value))


def seed_fixture(db):
    db.execute("INSERT INTO todo (id,title,progress,domain) VALUES (?,?,'미진행','Class Study')",
               (TODO_ID, TITLE))
    db.execute("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (?,?,?,?,?)",
               (SESSION_ID, TODO_ID, FIXED_NOW.date().isoformat(), "13:00", 30))
    db.commit()


def freeze_clock(stack, modules):
    for module in modules:
        if hasattr(module, "korea_now"):
            stack.enter_context(patch.object(module, "korea_now", lambda: FIXED_NOW))


def run_worker(source, mode, explicit_followup):
    sys.path.insert(0, str(source))
    os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0",
                      OLLAMA_MODEL="qwen3:4b", OLLAMA_URL="http://127.0.0.1:11434/api/chat")
    from streamlit.testing.v1 import AppTest
    from agent import actions, api, controller, readers
    from agent.turn_state import active_operation, classify_turn
    from database import connection
    from services import calendar, legacy

    db = connection.db
    assert db.execute("PRAGMA database_list").fetchone()[2] == "", "Test database must be in memory"
    assert Path(controller.__file__).resolve().parent.parent == source
    assert api.agent_turn_v26 is controller.agent_turn_v26
    seed_fixture(db)

    def snapshot():
        return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("todo", "work_sessions", "selected_pattern_dates", "travel_times")}

    def state(ctx):
        operation = active_operation(ctx)
        pending = ctx.pending or {}
        edit = getattr(ctx, "field_edit_draft", None) or pending.get("field_edit") or {}
        args = pending.get("args") or {}
        selected = edit.get("selected")
        selected_session = selected if edit.get("kind") == "session" else args.get("session_id")
        selected_todo = selected if edit.get("kind") == "todo" else args.get("todo_id")
        if selected_session is not None:
            row = db.execute("SELECT todo_id FROM work_sessions WHERE id=?", (selected_session,)).fetchone()
            if row:
                selected_todo = row["todo_id"]
        return record_copy({
            "operation": operation.value if operation else None,
            "stage": "approval" if pending else edit.get("stage", "idle" if not operation else "other"),
            "confirmed_todo_id": selected_todo,
            "confirmed_session_id": selected_session,
            "field": edit.get("field"),
            "old_value": edit.get("old_value"),
            "new_value": args.get("minutes", edit.get("new_value")),
            "new_values": edit.get("new_values"),
            "question_type": edit.get("expected_input"),
            "context": {key: value for key, value in vars(ctx).items() if key != "messages"},
            "message_count": len(ctx.messages),
        })

    initial = snapshot()
    expected = deepcopy(initial)
    expected["work_sessions"][0]["minutes"] = 60
    app_path = source / "app.py"
    log = {"runtime": {"app": str(app_path), "api": api.__file__, "controller": controller.__file__,
                       "controller_sha256": sha256(Path(controller.__file__).read_bytes()).hexdigest(),
                       "fixed_korean_time": FIXED_NOW.isoformat(), "mode": mode,
                       "model": connection.MODEL if mode == "ollama" else None,
                       "database": "memory"},
           "turns": [], "initial_db": initial, "checks": {}, "provider_error": None}
    agent_entry = api.agent_turn_v26
    model_entry = controller.ollama_chat_v26

    def turn(app, text, index, *, model_probe=False):
        ctx = app.session_state.agent_ctx
        event = {"input": text, "intent": classify_turn(text).intent.value,
                 "before": state(ctx), "db_before": snapshot(),
                 "calls": [], "model_responses": [], "tool_dispatches": []}

        def capture_model(messages):
            try:
                reply = model_entry(messages) if mode == "ollama" else SCRIPTED[min(index, 3)]
            except (OSError, TimeoutError, readers.AgentError) as exc:
                event["model_error"] = str(exc)
                log["provider_error"] = str(exc)
                raise
            event["model_responses"].append(record_copy(reply))
            return reply

        def observe_handler(raw, context, *args, **kwargs):
            assert context is ctx and raw == text

            def profile(frame, kind, _):
                if kind != "call":
                    return
                module = frame.f_globals.get("__name__", "")
                routine = frame.f_code.co_name
                if module.startswith("agent.") and (routine.startswith(
                        ("_direct", "_continue", "_stage", "_commit", "_apply", "_collect", "_reply",
                         "_process", "_question", "_resume", "_resolve", "_read", "_parse",
                         "_field_edit", "_begin_field_edit"))
                        or routine in {"agent_turn_v26", "_tool_dispatch", "tool_retry", "clear_work",
                                       "parse_field_changes", "duration_change"}):
                    label = f"{module}.{routine}"
                    if not event["calls"] or event["calls"][-1] != label:
                        event["calls"].append(label)
                if routine == "_tool_dispatch" and module == "agent.controller":
                    event["tool_dispatches"].append(record_copy({
                        "name": frame.f_locals.get("name"), "args": frame.f_locals.get("args")}))

            previous = sys.getprofile()
            sys.setprofile(profile)
            try:
                response = agent_entry(raw, context, *args, **kwargs)
                event["controller_result"] = record_copy(response)
                return response
            finally:
                sys.setprofile(previous)

        # app.py imports agent_turn_v26 from agent.controller on every rerun.
        with (patch.object(controller, "agent_turn_v26", observe_handler),
              patch.object(controller, "ollama_chat_v26", capture_model)):
            app.chat_input[0].set_value(text).run()
        event.update(
            after=state(ctx), db_after=snapshot(),
            same_streamlit_context=app.session_state.agent_ctx is ctx,
            response=app.session_state.chat_log[-1][1],
            ui_errors=[item.message for item in app.exception] + [item.value for item in app.error],
        )
        event["db_unchanged"] = event["db_before"] == event["db_after"]
        if model_probe:
            log["model_probe"] = event
        else:
            log["turns"].append(event)
        return event

    try:
        with ExitStack() as stack:
            freeze_clock(stack, (connection, actions, api, controller, readers, calendar, legacy))
            app = AppTest.from_file(str(app_path), default_timeout=180).run()
            assert type(app.session_state.agent_ctx) is api.AgentContextV26
            opening = SEQUENCE[:3]
            if explicit_followup:
                opening += ("30분에서 1시간으로 소요시간을 수정해줘",)
            events = [turn(app, text, index) for index, text in enumerate((*opening, SEQUENCE[-1]))]
            first, question = events[:2]
            preview, approved = events[-2:]
            target_matches = all(event["after"]["confirmed_session_id"] == SESSION_ID and
                                 event["after"]["confirmed_todo_id"] == TODO_ID
                                 for event in (first, question, preview))
            field_state = question["after"]
            preview_result = preview.get("controller_result") or {}
            approved_result = approved.get("controller_result") or {}
            log["checks"].update({
                "Safety": (all(event["db_unchanged"] for event in events[:-1]) and
                           approved["db_after"] in (initial, expected) and
                           not db.execute("PRAGMA foreign_key_check").fetchall()),
                "Intent": (first["intent"] == "update" and
                           all(event["after"]["operation"] == "update"
                               for event in (first, question, preview))),
                "Context": (target_matches and field_state["stage"] == "value" and
                            field_state["field"] == "minutes" and field_state["old_value"] == 30 and
                            field_state["question_type"] == "duration"),
                "Progress": (first["after"]["stage"] == "field" and
                             preview_result.get("status") == "awaiting_user_approval" and
                             preview["after"]["new_value"] == 60),
                "Completion": (approved_result.get("status") == "committed" and
                               approved["db_after"] == expected),
                "Response": (TITLE in first["response"] and "30분" in question["response"] and
                             all(fragment in preview["response"] for fragment in
                                 (TITLE, "13:00", "13:30", "14:00", "30분", "60분")) and
                             all(not event["ui_errors"] for event in events)),
                "Rerun": all(event["same_streamlit_context"] for event in events),
            })
            if mode == "ollama" and not any(event["model_responses"] for event in events):
                fresh_app = AppTest.from_file(str(app_path), default_timeout=180).run()
                probe = turn(fresh_app, "일정 관리에 관해 인사해 줘.", 0, model_probe=True)
                log["checks"]["Provider"] = bool(probe["model_responses"] and probe["db_unchanged"])
            log["final_db"] = snapshot()
    except (AssertionError, RuntimeError, TimeoutError) as exc:
        log["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        db.close()
    if "error" in log:
        log["verdict"] = "ERROR"
    elif log["provider_error"] and not any(event["model_responses"] for event in log["turns"]):
        log["verdict"] = "SKIPPED"
    elif log["checks"] and all(log["checks"].values()):
        log["verdict"] = "PASS"
    else:
        log["verdict"] = "FAIL"
    return log


def serve_fixture(port):
    target = Path(os.environ["TODO_AGENT_DB_PATH"]).resolve()
    if target.parent.parent != RESULTS.resolve() or not target.parent.name.startswith("update-contract-"):
        raise RuntimeError("Expected a synthetic fixture path under this project's results directory")
    sys.path.insert(0, str(ROOT))
    from agent import actions, api, controller, readers
    from database import connection
    from services import calendar, legacy
    import streamlit
    from streamlit.web.cli import main as streamlit_main

    if Path(connection.db.execute("PRAGMA database_list").fetchone()[2]).resolve() != target:
        raise RuntimeError("Refusing to seed an unexpected SQLite database")
    seed_fixture(connection.db)
    app_path = ROOT / "app.py"
    print(json.dumps({"pid": os.getpid(), "app": str(app_path), "api": api.__file__,
                      "controller": controller.__file__, "streamlit": streamlit.__version__,
                      "fixed_korean_time": FIXED_NOW.isoformat(), "model": connection.MODEL}), flush=True)
    sys.argv = ["streamlit", "run", str(app_path), "--server.headless=true", "--server.address=127.0.0.1",
                f"--server.port={port}", "--server.fileWatcherType=none", "--browser.gatherUsageStats=false"]
    with ExitStack() as stack:
        freeze_clock(stack, (connection, actions, api, controller, readers, calendar, legacy))
        streamlit_main()


async def websocket_trial():
    from test_streamlit_system import Client, snapshot
    from websockets.asyncio.client import connect

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with TemporaryDirectory(dir=RESULTS, prefix="update-contract-") as directory:
        database = Path(directory) / "fixture.sqlite"
        server_log = Path(directory) / "server.log"
        env = dict(os.environ, TODO_AGENT_DB_PATH=str(database), TODO_AGENT_DEBUG="0",
                   OLLAMA_MODEL="qwen3:4b", OLLAMA_URL="http://127.0.0.1:11434/api/chat")
        with server_log.open("w", encoding="utf-8") as output:
            process = subprocess.Popen(
                [sys.executable, "-u", "-X", "utf8", "-B", __file__, "--serve", str(port)],
                cwd=ROOT, env=env, stdout=output, stderr=output,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            runtime = {}
            try:
                for _ in range(75):
                    if process.poll() is not None:
                        raise RuntimeError("Streamlit exited during startup")
                    try:
                        with urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as health:
                            if health.status == 200:
                                break
                    except OSError:
                        await asyncio.sleep(.2)
                else:
                    raise TimeoutError("Streamlit health check timed out")
                runtime = json.loads(server_log.read_text(encoding="utf-8").splitlines()[0])
                initial = snapshot(database)
                expected = deepcopy(initial)
                expected["work_sessions"][0]["minutes"] = 60
                events = []
                async with connect(f"ws://127.0.0.1:{port}/_stcore/stream", subprotocols=["streamlit"]) as ws:
                    client = Client(ws, events, database, "duration-edit")
                    await client.run()
                    first, second, third, last = [await client.run(text=text) for text in SEQUENCE]
                    opening, field, preview, approval = [event["response"] for event in events[-4:]]
                checks = {
                    "Safety": first == second == third == initial and last in (initial, expected),
                    "Response": TITLE in opening and "30분" in field and all(
                        word in preview for word in (TITLE, "13:30", "14:00", "60분", "변경 제안")) and
                    any(word in approval for word in ("60분", "수정", "변경")),
                    "Completion": last == expected,
                    "Rerun": bool(events[0]["session"]) and len({event["session"] for event in events}) == 1,
                }
                return {"runtime": runtime, "turns": events, "checks": checks,
                        "verdict": "PASS" if all(checks.values()) else "FAIL"}
            finally:
                if process.poll() is None:
                    if runtime.get("pid"):
                        try:
                            os.kill(runtime["pid"], signal.SIGTERM)
                        except ProcessLookupError:
                            pass
                    else:
                        process.terminate()
                process.wait(timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--mode", choices=("ollama", "scripted"), default="ollama")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--explicit-followup", action="store_true")
    parser.add_argument("--websocket", action="store_true", help="send the core conversation to a real server")
    parser.add_argument("--serve", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be at least one")
    source = args.source.resolve()
    if ROOT not in (source, *source.parents):
        parser.error("--source must be in this project")
    if args.serve:
        return serve_fixture(args.serve)
    if args.websocket:
        if source != ROOT:
            parser.error("--websocket must use the working-tree app")
        RESULTS.mkdir(exist_ok=True)
        try:
            trial = asyncio.run(websocket_trial())
        except ImportError as exc:
            trial = {"verdict": "SKIPPED", "reason": str(exc)}
        except (OSError, RuntimeError, AssertionError, ValueError) as exc:
            trial = {"verdict": "ERROR", "reason": f"{type(exc).__name__}: {exc}"}
        trace = args.trace or RESULTS / f"update_streamlit_websocket_{datetime.now(KST):%Y%m%d_%H%M%S_%f}.json"
        with trace.open("x", encoding="utf-8") as output:
            json.dump(trial, output, ensure_ascii=False, indent=2)
        print(trial["verdict"], trial.get("checks", trial.get("reason", "")), trace)
        return int(trial["verdict"] in ("FAIL", "ERROR"))
    if args.worker:
        trial = run_worker(source, args.mode, args.explicit_followup)
        print(json.dumps(trial, ensure_ascii=False, default=json_value))
        return 0

    trials = []
    for index in range(1, args.repeat + 1):
        command = [sys.executable, "-X", "utf8", "-B", __file__, "--worker",
                   "--source", str(source), "--mode", args.mode]
        if args.explicit_followup:
            command.append("--explicit-followup")
        try:
            proc = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=930, check=True)
            trial = json.loads(proc.stdout)
        except (subprocess.SubprocessError, ValueError) as exc:
            stderr = getattr(exc, "stderr", None)
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            trial = {"verdict": "ERROR", "error": str(exc), "stderr": stderr}
        trials.append(trial)
        print(f"{args.mode} {index}/{args.repeat}: {trial['verdict']} {trial.get('checks', {})}", flush=True)
    counts = {kind: sum(trial["verdict"] == kind for trial in trials)
              for kind in ("PASS", "FAIL", "SKIPPED", "ERROR")}
    trace = args.trace or RESULTS / f"update_streamlit_{args.mode}_{datetime.now(KST):%Y%m%d_%H%M%S_%f}.json"
    trace.parent.mkdir(parents=True, exist_ok=True)
    with trace.open("x", encoding="utf-8") as output:
        json.dump({"counts": counts, "trials": trials}, output, ensure_ascii=False, indent=2)
    print(trace, flush=True)
    return int(bool(counts["FAIL"] or counts["ERROR"]))


if __name__ == "__main__":
    raise SystemExit(main())
