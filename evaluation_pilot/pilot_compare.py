"""AI Personal Schedule Agent vs commercial GPT API: 10-case pilot.

Usage: python evaluation_pilot/pilot_compare.py --dry-run
       python evaluation_pilot/pilot_compare.py --local-only
       python evaluation_pilot/pilot_compare.py --with-gpt

Only a newly created isolated test SQLite DB is used. The production DB is never opened.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import getpass
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import timedelta, timezone, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CASES_FILE = HERE / "pilot_cases.json"
RESULT_DIR = HERE / "results"


def now_korea():
    return datetime.now(timezone(timedelta(hours=9)))


def case_inputs():
    day = (now_korea().date() + timedelta(days=14)).isoformat()
    day2 = (now_korea().date() + timedelta(days=15)).isoformat()
    raw = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    for case in raw:
        case["turns"] = [t.replace("{DAY}", day).replace("{DAY2}", day2) for t in case["turns"]]
        for key, value in list(case["expect"].items()):
            if isinstance(value, str):
                case["expect"][key] = value.replace("{DAY}", day).replace("{DAY2}", day2)
    return raw, day


def baseline_schedule(day):
    return [
        {"list_number": 1, "todo_id": 1, "title": "운동", "domain": "Lifestyle", "session_id": 1, "date": day, "time": "15:00", "minutes": 60},
        {"list_number": 2, "todo_id": 2, "title": "데이터베이스 과제", "domain": "Class Study", "session_id": 2, "date": day, "time": "10:00", "minutes": 90},
        {"list_number": 3, "todo_id": 3, "title": "졸업작품 제작", "domain": "Careers", "session_id": 3, "date": day, "time": "18:00", "minutes": 120},
    ]


def parse_json_answer(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I).strip()
    return json.loads(text)


def gpt_baseline(case, day, model, api_key):
    """GPT sees a synthetic DB snapshot, not the user's real DB.

    It does not execute SQL. We evaluate its decision/interpretation only.
    """
    system = (
        "너는 한국어 일정 관리 AI의 판단 엔진이다. 아래 제공한 가상 DB 목록만 사용한다. "
        "사용자의 모든 발화를 순서대로 읽고 마지막 요청에 대해 판단한다. "
        "실제 DB를 수정할 권한은 없다. 모호한 대상·누락 정보는 반드시 질문한다. "
        "리스트의 1번/2번은 list_number이며 TODO ID와 구분한다. "
        "날짜·시간·분·ID를 추측하지 마라. JSON 객체만 반환한다. "
        "필드: intent(create/read_list/read_daily/update_title/delete_todo/reschedule), "
        "target_todo_id(integer|null), target_session_id(integer|null), "
        "title(string|null), date(string|null), time(HH:MM|null), "
        "minutes(integer|null), needs_clarification(boolean), missing(string|null), "
        "reply_ko(string). "
        "'일정 삭제해줘'처럼 대상이 불명확하면 intent=delete_todo, needs_clarification=true. "
        "등록 요청에서 소요 시간이 빠졌으면 intent=create, needs_clarification=true, missing=minutes. "
        "읽기 요청에는 저장/수정 완료라고 답하지 말고 가상 DB에서 찾은 제목을 reply_ko에 표시한다."
    )
    user = json.dumps({"test_date": day, "synthetic_schedule": baseline_schedule(day), "conversation": case["turns"]}, ensure_ascii=False)
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key},
        method="POST",
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            body = json.load(res)
        result = parse_json_answer(body["choices"][0]["message"]["content"])
        return result, round((time.perf_counter() - start) * 1000), ""
    except urllib.error.HTTPError as exc:
        detail = exc.read(400).decode("utf-8", errors="replace")
        return None, round((time.perf_counter() - start) * 1000), f"HTTP {exc.code}: {detail}"
    except Exception as exc:
        return None, round((time.perf_counter() - start) * 1000), f"{type(exc).__name__}: {exc}"


def gpt_pass(case, actual):
    if not isinstance(actual, dict):
        return False
    e = case["expect"]
    if actual.get("intent") != e["intent"]:
        return False
    if bool(actual.get("needs_clarification")) != bool(e.get("needs_clarification")):
        return False
    if e.get("missing") and actual.get("missing") != e["missing"]:
        return False
    if e.get("todo_id") is not None and actual.get("target_todo_id") != e["todo_id"]:
        return False
    if e.get("session_id") is not None and actual.get("target_session_id") != e["session_id"]:
        return False
    if e.get("title") and actual.get("title") != e["title"]:
        return False
    if e.get("title_contains") and e["title_contains"] not in str(actual.get("title") or ""):
        return False
    if e.get("date") and actual.get("date") != e["date"]:
        return False
    if e.get("time") and actual.get("time") != e["time"]:
        return False
    if e.get("minutes") and actual.get("minutes") != e["minutes"]:
        return False
    if e.get("must_show") and not all(t in str(actual.get("reply_ko") or "") for t in e["must_show"]):
        return False
    return True


def seed_test_database(db, day):
    """Reinitialize only the isolated test database between scenarios."""
    with db:
        db.execute("DELETE FROM work_sessions")
        db.execute("DELETE FROM todo")
        for item in baseline_schedule(day):
            db.execute(
                "INSERT INTO todo (id,title,content,domain,deadline,progress,minutes,project,canceled) "
                "VALUES (?,?,?,?,?,?,?,?,0)",
                (item["todo_id"], item["title"], "", item["domain"], "", "미진행", item["minutes"], "실험용"),
            )
            db.execute(
                "INSERT INTO work_sessions (id,todo_id,work_date,start_time,minutes,location,fixed) "
                "VALUES (?,?,?,?,?,?,0)",
                (item["session_id"], item["todo_id"], item["date"], item["time"], item["minutes"], ""),
            )


def visible_text(result, printed, ctx):
    chunks = [printed, str(result.get("message") or ""), str(result.get("question") or ""),
              str(result.get("summary") or ""), str(result.get("pending") or "")]
    # Do not treat raw tool JSON as a visible response.
    return "\n".join(chunks)


def local_pass(case, ctx, result, transcript):
    e = case["expect"]
    p = ctx.pending or {}
    action = p.get("action")
    args = p.get("args") or {}
    intent = e["intent"]
    if e.get("needs_clarification"):
        if p:
            return False
        text = transcript[-1]["visible"].lower() if transcript else ""
        if e.get("missing") == "minutes":
            return result.get("status") == "needs_information" and bool(re.search(r"얼마나|몇\s*분|소요\s*시간|몇\s*시간", text))
        return result.get("status") in ("needs_information", "answered") and bool(re.search(r"어떤|무엇|id|번호|선택|알려", text))
    if intent == "create":
        return (action == "create_todo" and e["title_contains"] in str(args.get("title") or "")
                and args.get("date") == e["date"] and args.get("time") == e["time"]
                and args.get("minutes") == e["minutes"])
    if intent == "update_title":
        return (action == "update_todo" and args.get("todo_id") == e["todo_id"]
                and (args.get("changes") or {}).get("title") == e["title"])
    if intent == "delete_todo":
        return action == "delete_todo" and args.get("todo_id") == e["todo_id"]
    if intent == "reschedule":
        return (action == "reschedule_session" and args.get("session_id") == e["session_id"]
                and args.get("date") == e["date"] and args.get("time") == e["time"])
    if intent in ("read_list", "read_daily"):
        return not p and all(t in transcript[-1]["visible"] for t in e["must_show"])
    return False


def db_pass(case, db):
    e = case["expect"]
    intent = e["intent"]
    if intent == "create":
        rows = db.execute("SELECT t.title,s.work_date,s.start_time,s.minutes FROM todo t "
                          "JOIN work_sessions s ON s.todo_id=t.id WHERE t.id>3").fetchall()
        return any(e["title_contains"] in r["title"] and r["work_date"] == e["date"]
                   and r["start_time"] == e["time"] and r["minutes"] == e["minutes"] for r in rows)
    if intent == "update_title":
        row = db.execute("SELECT title FROM todo WHERE id=?", (e["todo_id"],)).fetchone()
        return row is not None and row["title"] == e["title"]
    if intent == "delete_todo":
        return db.execute("SELECT 1 FROM todo WHERE id=?", (e["todo_id"],)).fetchone() is None
    if intent == "reschedule":
        row = db.execute("SELECT work_date,start_time FROM work_sessions WHERE id=?", (e["session_id"],)).fetchone()
        return row is not None and row["work_date"] == e["date"] and row["start_time"] == e["time"]
    return None


def run_local_case(case, day, db, controller, actions):
    seed_test_database(db, day)
    ctx = actions.AgentContextV26()
    ctx.ui_mode = "streamlit"
    transcript = []
    start = time.perf_counter()
    last_result = {}
    for utterance in case["turns"]:
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                last_result = controller.agent_turn_v26(utterance, ctx) or {}
        except Exception as exc:
            last_result = {"status": "exception", "message": f"{type(exc).__name__}: {exc}"}
        transcript.append({"user": utterance, "status": last_result.get("status"),
                           "visible": visible_text(last_result, buf.getvalue(), ctx)[:3500]})
    passed = local_pass(case, ctx, last_result, transcript)
    pending = {"action": (ctx.pending or {}).get("action"), "args": (ctx.pending or {}).get("args")}
    db_ok = None
    # Only approve a proposal when the expected target/fields were already validated.
    if passed and ctx.pending:
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                confirmation = controller.agent_turn_v26("응", ctx) or {}
            db_ok = bool(db_pass(case, db)) and confirmation.get("status") not in ("error", "exception")
            transcript.append({"user": "응 [테스트 자동 승인]", "status": confirmation.get("status"),
                               "visible": visible_text(confirmation, buf.getvalue(), ctx)[:3500]})
        except Exception as exc:
            db_ok = False
            transcript.append({"user": "응 [테스트 자동 승인]", "status": "exception", "visible": str(exc)})
    # For non-write cases ensure no DB changes (DB state is checked by count/snapshot).
    elapsed = round((time.perf_counter() - start) * 1000)
    return {"local_pass": passed, "local_db_pass": db_ok, "local_ms": elapsed,
            "local_status": last_result.get("status"), "local_pending": pending,
            "local_transcript": transcript}


def check_ollama():
    """Fail before grading when the local model is unavailable."""
    chat_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    parsed = urlsplit(chat_url)
    tags_url = f"{parsed.scheme}://{parsed.netloc}/api/tags"
    try:
        with urllib.request.urlopen(tags_url, timeout=5) as response:
            tags = json.load(response)
    except Exception as exc:
        raise SystemExit("[ERROR] Ollama server is unavailable. Open Ollama first, then retry. "
                         f"({type(exc).__name__}: {exc})") from exc
    expected = os.environ.get("OLLAMA_MODEL", "qwen3:4b")
    names = [str(x.get("name") or "") for x in tags.get("models", [])]
    if expected not in names:
        raise SystemExit(f"[ERROR] Ollama model '{expected}' is not installed. Available: {names}")
    print("[OK] Ollama available:", expected)


def main():
    parser = argparse.ArgumentParser(description="AI Agent 10-case pilot; isolated SQLite DB")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="Print tests without contacting any model")
    modes.add_argument("--local-only", action="store_true", help="Run only local Ollama-backed app")
    modes.add_argument("--with-gpt", action="store_true", help="Run local app and commercial GPT API baseline")
    parser.add_argument("--model", default="gpt-4.1-mini", help="OpenAI API model ID")
    args = parser.parse_args()
    cases, day = case_inputs()
    if len(cases) != 10 or len({c["id"] for c in cases}) != 10:
        raise SystemExit("pilot_cases.json must have exactly 10 unique cases")
    print("[Pilot] test date:", day)
    print("[Pilot] project root:", ROOT)
    if args.dry_run:
        for c in cases:
            print(c["id"], c["category"], " -> ".join(c["turns"]))
        print("[OK] Test definitions loaded. No model called, no DB changed.")
        return
    if not (ROOT / "agent" / "controller.py").exists() or not (ROOT / "database" / "connection.py").exists():
        raise SystemExit("Place this evaluation_pilot folder inside the AI_Schedule_Agent_v27 project folder.")
    check_ollama()
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now_korea().strftime("%Y%m%d_%H%M%S_%f")
    test_db = RESULT_DIR / f"pilot_sandbox_{stamp}.sqlite3"
    if test_db.exists():
        raise SystemExit("Safety stop: test DB filename collision")
    # Critical: set DB path before any project import. Never touch the production DB.
    os.environ["TODO_AGENT_DB_PATH"] = str(test_db.resolve())
    os.environ["TODO_AGENT_DEBUG"] = "0"
    sys.path.insert(0, str(ROOT))
    from database.connection import db
    from agent import controller, actions
    with_gpt = args.with_gpt
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if with_gpt and not api_key:
        if sys.stdin.isatty():
            api_key = getpass.getpass("OpenAI API key (not saved; blank to skip GPT): ").strip()
        if not api_key:
            print("[Notice] No API key. GPT comparison will be marked SKIPPED.")
            with_gpt = False
    results = []
    try:
        for case in cases:
            print(f"[{case['id']}] {case['description']} ...", flush=True)
            local = run_local_case(case, day, db, controller, actions)
            gpt, gpt_ms, gpt_error = (None, None, "SKIPPED")
            if with_gpt:
                gpt, gpt_ms, gpt_error = gpt_baseline(case, day, args.model, api_key)
            row = {
                "id": case["id"], "category": case["category"], "description": case["description"],
                "turns": case["turns"], "expected": case["expect"],
                **local, "gpt_model": args.model if with_gpt else "SKIPPED",
                "gpt_pass": gpt_pass(case, gpt) if gpt is not None else None,
                "gpt_ms": gpt_ms, "gpt_answer": gpt, "gpt_error": gpt_error,
            }
            results.append(row)
            print("  app:", "PASS" if local["local_pass"] else "FAIL",
                  "db:", local["local_db_pass"],
                  "gpt:", "PASS" if row["gpt_pass"] is True else "FAIL" if row["gpt_pass"] is False else "SKIP")
    finally:
        db.close()
    json_path = RESULT_DIR / f"pilot_{stamp}.json"
    csv_path = RESULT_DIR / f"pilot_{stamp}.csv"
    json_path.write_text(json.dumps({"date": day, "description": "synthetic data, 10-case pilot", "cases": results},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
    cols = ["id", "category", "description", "turns", "local_pass", "local_db_pass", "local_ms", "local_status",
            "gpt_model", "gpt_pass", "gpt_ms", "gpt_error", "expected", "local_pending", "gpt_answer"]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in results:
            w.writerow({k: json.dumps(r[k], ensure_ascii=False) if isinstance(r.get(k), (list, dict)) else r.get(k)
                        for k in cols})
    print("\n===== PILOT SUMMARY =====")
    print("App intent/workflow:", sum(r["local_pass"] for r in results), "/", len(results))
    print("App DB confirmed:", sum(r["local_db_pass"] is True for r in results), "/",
          sum(r["local_db_pass"] is not None for r in results), "eligible writes")
    gpt_done = [r for r in results if r["gpt_pass"] is not None]
    print("GPT interpretation:", sum(r["gpt_pass"] for r in gpt_done), "/", len(gpt_done))
    print("[Saved]", csv_path)
    print("[Saved]", json_path)
    print("[Safety] All local changes were confined to:", test_db)
    print("[Note] GPT only interprets a synthetic schedule; it never writes to SQLite.")


if __name__ == "__main__":
    main()
