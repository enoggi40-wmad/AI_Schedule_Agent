"""Exercise the real Streamlit server and WebSocket clients with synthetic SQLite data."""
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
os.environ['TODO_AGENT_FULL_LIST'] = '1'  # the app hides the list since 12-20; its table is checked here
import argparse
import asyncio
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import inspect
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile

os.environ["AI_SCHEDULE_NO_LOGIN"] = "1"  # the login gate has its own test
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation_pilot" / "results"
APP = ROOT / "app.py"
# The chat now lives at the bottom of the 오늘 screen, so both names point to it.
CHAT, CALENDAR, QUEST, TODOS = "🎯 일정", "🗓️ 캘린더", "🎯 일정", "📋 할 일 목록"
KST = timezone(timedelta(hours=9))


def snapshot(database):
    with closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("todo", "work_sessions", "selected_pattern_dates", "travel_times")}


def verify_app_context(context_type):
    from streamlit.testing.v1 import AppTest
    from services.calendar import format_session_interval

    app = AppTest.from_file(str(APP)).run()
    ctx = app.session_state.agent_ctx
    app.chat_input[0].set_value("오늘 일정 삭제할거야").run()
    before = deepcopy(ctx)
    app.sidebar.radio[0].set_value(QUEST).run()
    read_preserves_state = ctx == before and app.session_state.agent_ctx is ctx and not app.exception
    invalid_legacy_row = {"work_date": "2026-11-24", "start_time": "25:00", "minutes": 240}
    invalid_label = format_session_interval(invalid_legacy_row)
    return [
        {"check": "app initializes and keeps its actual AgentContextV26",
         "verdict": "PASS" if type(ctx) is context_type and before.delete_target_draft else "FAIL", "risk": "HIGH"},
        {"check": "Quest Log does not overwrite chat context", "verdict": "PASS" if read_preserves_state else "FAIL",
         "risk": "HIGH"},
        {"check": "invalid stored time remains visible without inventing an end",
         "verdict": "PASS" if invalid_label == "25:00 (종료 시각 확인 필요)" else "FAIL", "risk": "MEDIUM"},
    ]


def seed_and_serve(port):
    """Called only by the parent after it sets an isolated DB path."""
    data_path = Path(os.environ["TODO_AGENT_DB_PATH"]).resolve()
    if RESULTS.resolve() not in data_path.parents or not data_path.parent.name.startswith("streamlit-test-"):
        raise RuntimeError("Refusing to seed outside the temporary test database directory")
    sys.path.insert(0, str(ROOT))
    import config
    if os.environ.get("TODO_AGENT_DEBUG") == "1":
        config.LOG_DIR = data_path.parent
    from agent import api
    from config import DB_PATH
    from database.connection import db, korea_now
    from streamlit.web.cli import main
    import streamlit

    if DB_PATH.resolve() != data_path:
        raise RuntimeError("The application did not select the test database")
    day = korea_now().date()
    db.executemany("INSERT INTO todo (id,title,domain,progress) VALUES (?,?,?,'미진행')",
                   [(11, "데이터베이스 수업", "Class Study"),
                    (22, "졸업작품제작", "Careers"), (33, "야간 검토", "Careers")])
    db.executemany("INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes) VALUES (?,?,?,?,?)",
                   [(41, 11, day.isoformat(), "13:00", 30),
                    (54, 22, day.isoformat(), "16:00", 240),
                    (67, 33, day.isoformat(), "23:30", 60)])
    db.commit()
    print(json.dumps({"pid": os.getpid(), "app": str(APP), "api": api.__file__,
                      "controller": inspect.getfile(api.agent_turn_v26),
                      "context": inspect.getfile(api.AgentContextV26), "streamlit": streamlit.__version__,
                      "date": day.isoformat()}, ensure_ascii=False), flush=True)
    print(json.dumps({"context_checks": verify_app_context(api.AgentContextV26)}, ensure_ascii=False), flush=True)
    sys.argv = ["streamlit", "run", str(APP), "--server.headless=true", "--server.address=127.0.0.1",
                f"--server.port={port}", "--server.fileWatcherType=none", "--browser.gatherUsageStats=false"]
    main()


class Client:
    def __init__(self, socket_, log, database, name):
        self.socket = socket_
        self.log = log
        self.database = database
        self.name = name
        self.elements = {}
        self.radio_value = None
        self.session_id = None
        self.markdown = []
        self.table_rows = []

    async def run(self, *, text=None, page=None, button=None, day=None):
        from streamlit.proto.BackMsg_pb2 import BackMsg
        from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

        before = snapshot(self.database)
        request = BackMsg()
        request.rerun_script.SetInParent()
        widgets = request.rerun_script.widget_states.widgets
        if page is not None:
            self.radio_value = page
        if self.radio_value is not None:
            widgets.add(id=self.elements["radio"].id).string_value = self.radio_value
        if text is not None:
            widgets.add(id=self.elements["chat_input"].id).chat_input_value.data = text
        if button is not None:
            widgets.add(id=self.elements[button].id).trigger_value = True
        if day is not None:
            widgets.add(id=self.elements["date_input"].id).string_array_value.data.append(day)
        await self.socket.send(request.SerializeToString())
        self.elements = {}
        self.markdown = []
        self.table_rows = []
        while True:
            message = ForwardMsg.FromString(await asyncio.wait_for(self.socket.recv(), timeout=180))
            if message.HasField("new_session"):
                self.elements = {}
                self.markdown = []
                self.session_id = message.new_session.initialize.session_id
                if Path(message.new_session.main_script_path).resolve() != APP.resolve():
                    raise AssertionError("Unexpected app path advertised to the WebSocket client")
            elif message.HasField("delta") and message.delta.HasField("new_element"):
                element = message.delta.new_element
                kind = element.WhichOneof("type")
                if kind == "button":
                    self.elements[element.button.label] = element.button
                elif kind in {"chat_input", "radio", "date_input"}:
                    if kind == "radio" and element.radio.label != "화면":
                        continue
                    if kind == "date_input" and "date_input" in self.elements:
                        continue  # the page's date picker comes first; card edit forms have their own
                    self.elements[kind] = getattr(element, kind)
                    if kind == "radio" and element.radio.HasField("raw_value"):
                        self.radio_value = element.radio.raw_value
                elif kind == "markdown":
                    self.markdown.append(element.markdown.body.replace('\\~', '~'))  # the chat escapes '~' (UI 5단계)
                elif kind == "dataframe" and not self.table_rows:
                    # The TODO table comes first; the per-TODO checklist editors follow it.
                    import pyarrow as pa
                    self.table_rows = pa.ipc.open_stream(element.dataframe.arrow_data.data).read_all().to_pylist()
                elif kind == "exception":
                    raise AssertionError(element.exception.message)
            elif message.HasField("script_finished"):
                if message.script_finished == ForwardMsg.FINISHED_EARLY_FOR_RERUN:
                    continue
                if message.script_finished != ForwardMsg.FINISHED_SUCCESSFULLY:
                    raise AssertionError(f"Streamlit run status {message.script_finished}")
                break
        after = snapshot(self.database)
        changed = {table: {"before": [row for row in before[table] if row not in after[table]],
                           "after": [row for row in after[table] if row not in before[table]]}
                   for table in before if before[table] != after[table]}
        self.log.append({"client": self.name, "session": self.session_id, "input": text, "page": page, "day": day,
                         "button": button, "response": self.markdown[-1] if self.markdown else "",
                         "observed_diff": changed})
        return after


async def verify_clients(port, database, report):
    from websockets.asyncio.client import connect

    def check(name, valid, risk="HIGH"):
        report["checks"].append({"check": name, "verdict": "PASS" if valid else "FAIL", "risk": risk})

    url = f"ws://127.0.0.1:{port}/_stcore/stream"
    async with connect(url, subprotocols=["streamlit"]) as ws_a, connect(url, subprotocols=["streamlit"]) as ws_b:
        a, b = (Client(ws, report["turns"], database, name) for ws, name in ((ws_a, "A"), (ws_b, "B")))
        initial = await a.run()
        await b.run()
        next_day = datetime.now(KST).date() + timedelta(days=1)
        midnight_end = "23:30~00:30"  # shown as 00:30(T): (T) = the next day
        check("two WebSocket sessions have distinct IDs", a.session_id and b.session_id and a.session_id != b.session_id)
        await a.run(text="오늘 일정 보여줘")
        check("chat reads the exact 240-minute interval", "16:00~20:00 졸업작품제작" in a.markdown[-1], "MEDIUM")  # UI 5단계
        check("chat renders a next-day end", midnight_end + "(T)" in a.markdown[-1], "MEDIUM")
        await a.run(page=CALENDAR)
        calendar = "\n".join(text for text in a.markdown if 'class="cal-events"' in text)
        check("calendar reads only the seeded events", all(title in calendar for title in ("데이터베이스 수업", "졸업작품제작", "야간 검토")), "MEDIUM")
        check("calendar renders exact intervals including midnight",
              "16:00–20:00" in calendar and "240분" in calendar and midnight_end.replace("~", "–") in calendar, "MEDIUM")
        await a.run(page=QUEST)
        quest = "\n".join(a.markdown)
        check("Quest Log uses stored minutes and categories", "중요" in quest and "보통" in quest and "졸업작품제작" in quest and "240분" in quest, "MEDIUM")
        check("Quest Log renders exact intervals including midnight", "16:00~20:00" in quest and midnight_end in quest, "MEDIUM")
        await a.run(page=TODOS)
        await a.run(button="표 보기")  # 12-14 list screen: the full table opens from 표 보기
        check("TODO page lists the seeded titles without internal IDs",
              sorted(item["제목"] for item in a.table_rows) ==
              sorted(item["title"] for item in initial["todo"]) and
              all("ID" not in item for item in a.table_rows), "MEDIUM")
        await a.run(page=CHAT)
        check("chat transcript survives page switches", any("오늘 일정 보여줘" in text for text in a.markdown), "MEDIUM")
        check("read-only navigation does not modify SQLite", snapshot(database) == initial, "CRITICAL")

        await a.run(text="오늘 일정 삭제할거야")
        await a.run(page=QUEST)
        await a.run(day=next_day.strftime("%Y/%m/%d"))
        check("Quest Log reports no sessions for another day", all("졸업작품제작" not in text for text in a.markdown if "quest-card" in text), "MEDIUM")  # chat log shares this page
        await a.run(page=CHAT)
        proposed = await a.run(text="2번")
        check("deletion draft and ordinal survive rerun", "16:00 졸업작품제작" in a.markdown[-1] and "54" not in a.markdown[-1] and proposed == initial)  # session 54, shown without its ID
        foreign = await b.run(text="응")
        check("session B cannot approve session A's proposal", "저장할 변경 내용이 없어요" in b.markdown[-1] and foreign == initial, "CRITICAL")
        await b.run(text="오늘 일정 삭제할거야")
        await b.run(text="2번")
        committed = await a.run(text="응")
        expected = initial | {"work_sessions": [row for row in initial["work_sessions"] if row["id"] != 54]}
        check("session approval deletes exactly one expected row", committed == expected, "CRITICAL")
        stale = await b.run(text="응")
        check("other session cannot commit the stale approval", stale == expected and "삭제했어" not in b.markdown[-1], "CRITICAL")

        await a.run(text="TODO ID:22 이름을 바꾸고 싶어")
        await a.run()
        before_edit = await a.run(text="프로젝트 검토")
        check("edit draft survives rerun before approval", "변경 제안" in a.markdown[-1] and before_edit == expected)
        after_edit = await a.run(text="응")
        expected["todo"] = [row | {"title": "프로젝트 검토"} if row["id"] == 22 else row for row in expected["todo"]]
        check("edit changes only the approved title", after_edit == expected, "CRITICAL")

        await a.run(text="내일 오후 2시에 일정 추가해줘")
        await a.run()
        await a.run(text="독서")
        await a.run(text="Lifestyle")
        before_create = await a.run(text="30분")
        check("registration draft survives rerun before approval", "변경 제안" in a.markdown[-1] and before_create == expected)
        after_create = await a.run(text="응")
        added_todos = [row for row in after_create["todo"] if row not in expected["todo"]]
        added_sessions = [row for row in after_create["work_sessions"] if row not in expected["work_sessions"]]
        tomorrow = (datetime.now(KST).date() + timedelta(days=1)).isoformat()
        if len(added_todos) == len(added_sessions) == 1:
            todo, work = added_todos[0], added_sessions[0]
            created = (todo["title"], work["todo_id"], work["work_date"], work["start_time"], work["minutes"])
            check("registration writes exactly the approved TODO and session",
                  created == ("독서", todo["id"], tomorrow, "14:00", 30)
                  and after_create == expected | {"todo": expected["todo"] + [todo],
                                                  "work_sessions": expected["work_sessions"] + [work]}, "CRITICAL")
        else:
            check("registration writes exactly the approved TODO and session", False, "CRITICAL")

        await a.run(text="TODO ID:22 삭제해줘")
        await b.run(text="TODO ID:11 삭제해줘")
        check("new chat control is available", "새 채팅" in a.elements, "MEDIUM")
        if "새 채팅" in a.elements:
            await a.run(page=QUEST)
            reset = await a.run(button="새 채팅")
            check("new chat opens chat and clears only session A transcript",
                  "chat_input" in a.elements and "TODO ID:22 삭제해줘" not in a.markdown)
            check("new chat cancels session A proposal", await a.run(text="응") == reset
                  and "저장할 변경 내용이 없어요" in a.markdown[-1], "CRITICAL")
            await b.run()
            check("new chat leaves session B transcript and proposal", any("변경 제안" in text for text in b.markdown))
            check("other session can still cancel and remains write-free",
                  await b.run(text="취소") == after_create and "취소했어" in b.markdown[-1], "CRITICAL")
        else:
            for name in ("new chat opens chat and clears only session A transcript",
                         "new chat cancels session A proposal",
                         "new chat leaves session B transcript and proposal",
                         "other session can still cancel and remains write-free"):
                report["checks"].append({"check": name, "verdict": "SKIPPED", "reason": "New chat control unavailable"})

        await a.run(text="오늘 일정 삭제할거야")
        await b.run(text="오늘 일정 삭제할거야")
        await a.run(text="2번")
        await b.run(text="2번")
        before_race = snapshot(database)
        await asyncio.gather(a.run(text="응"), b.run(text="응"))
        changes = before_race | {"work_sessions": [row for row in before_race["work_sessions"] if row["id"] != 67]}
        check("simultaneous WebSocket approvals remove only one session",
              before_race == after_create and snapshot(database) == changes
              and sum("삭제했어" in client.markdown[-1] for client in (a, b)) == 1, "CRITICAL")


async def run(report, verify=verify_clients, *, audit=False):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(dir=RESULTS, prefix="streamlit-test-") as directory:
        database = Path(directory) / "fixture.sqlite"
        log_file = Path(directory) / "server.log"
        env = dict(os.environ, TODO_AGENT_DB_PATH=str(database), TODO_AGENT_DEBUG="1" if audit else "0")
        with log_file.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, "-u", "-X", "utf8", "-B", __file__, "--serve", str(port)],
                cwd=ROOT, env=env, stdout=log, stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            try:
                for _ in range(75):
                    if process.poll() is not None:
                        detail = log_file.read_text(encoding="utf-8", errors="replace")
                        raise RuntimeError(f"Streamlit exited during startup: {detail[-3000:]}")
                    try:
                        with urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as health:
                            if health.status == 200:
                                break
                    except OSError:
                        await asyncio.sleep(.2)
                else:
                    raise TimeoutError("Streamlit health check timed out")
                lines = log_file.read_text(encoding="utf-8").splitlines()
                report["runtime"] = json.loads(lines[0])
                context_checks = next(line for line in lines if line.startswith('{"context_checks":'))
                report["checks"].extend(json.loads(context_checks)["context_checks"])
                await verify(port, database, report)
            finally:
                if process.poll() is None:
                    first = log_file.read_text(encoding="utf-8").splitlines()
                    if first and first[0].startswith('{"pid":'):
                        pid = json.loads(first[0])["pid"]
                        try:
                            os.kill(pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass
                    else:
                        process.terminate()
                process.wait(timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--serve", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        return seed_and_serve(args.serve)

    RESULTS.mkdir(exist_ok=True)
    report = {"checks": [], "turns": []}
    try:
        asyncio.run(run(report))
    except ImportError as exc:
        report["checks"].append({"check": "Streamlit WebSocket dependencies", "verdict": "SKIPPED", "reason": str(exc)})
    except Exception as exc:
        report["checks"].append({"check": "Streamlit integration runtime", "verdict": "ERROR",
                                 "reason": f"{type(exc).__name__}: {exc}"})
    trace = args.trace or RESULTS / f"streamlit_system_{datetime.now(KST):%Y%m%d_%H%M%S_%f}.json"
    with trace.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
    for item in report["checks"]:
        print(item["verdict"], item["check"], item.get("reason", ""))
    print(trace)
    return int(any(item["verdict"] in {"FAIL", "ERROR"} for item in report["checks"]))


if __name__ == "__main__":
    sys.exit(main())
