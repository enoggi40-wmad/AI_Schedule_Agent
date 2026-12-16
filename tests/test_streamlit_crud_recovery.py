"""Exercise CRUD transitions through the real app WebSocket and a fixture DB."""
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
import asyncio
from contextlib import closing
from datetime import datetime, timedelta
import json
import sqlite3

from test_streamlit_system import Client, KST, RESULTS, run, snapshot


async def verify_recovery(port, database, report):
    from websockets.asyncio.client import connect

    url = f"ws://127.0.0.1:{port}/_stcore/stream"
    edit = "TODO ID:11 수정"
    failed_create = "2099-02-30 연습 계획 일정 추가"
    starts = {
        "initial": (),
        "editing": (edit, "제목"),
        "edit_failure": (edit, "분류", "존재하지 않는 분류값"),
        "edit_approval": ("TODO ID:11 제목을 미승인 제목으로 변경해줘",),
        "deleting": ("데이터베이스 수업 삭제해줘",),
        "delete_failure": ("데이터베이스 수업 삭제해줘", "TODO ID:999999 삭제해줘"),
        "create_failure": (failed_create,),
        "cancelled": (edit, "취소"),
        "new_chat": (edit,),
        "rerun": (edit, "제목"),
    }
    checks = report["checks"]
    next_day = datetime.now(KST).date() + timedelta(days=1)
    for index, (start, prefix) in enumerate(starts.items()):
        for offset, operation in enumerate(("create", "read", "update", "delete")):
            name = f"{start}/{operation}"
            target = 100 + index * 40 + offset * 10
            original, renamed = f"검증 항목 {target}", f"검증 수정 {target}"
            with closing(sqlite3.connect(database)) as fixture:
                fixture.execute("INSERT INTO todo (id,title,domain,progress) VALUES (?,?,?,'미진행')",
                                (target, original, "Lifestyle"))
                fixture.commit()
            before = snapshot(database)
            try:
                async with connect(url, subprotocols=["streamlit"]) as websocket:
                    client = Client(websocket, report["turns"], database, name)
                    await client.run()

                    async def send(text):
                        await client.run(text=text)
                        return client.markdown[-1]

                    for text in prefix:
                        response = await send(text)
                    if start in {"editing", "rerun"}:
                        assert "새 제목" in response, response
                    if start == "edit_failure":
                        assert "분류에 맞는 값" in response and "변경 제안" not in response, response
                    if start == "deleting":
                        assert "어느 날짜 일정을 삭제" in response, response
                    if start == "cancelled":
                        assert "취소했어" in response, response
                    if start == "delete_failure":
                        assert "찾지 못했어" in response or "찾지 못했거나" in response, response
                    if start == "edit_approval":
                        assert "미승인 제목" in response and "변경 제안" in response, response
                    if start == "create_failure":
                        assert "잘못된 날짜" in response, response
                    if start == "new_chat":
                        await client.run(button="새 채팅")
                        assert edit not in client.markdown
                    if start == "rerun":
                        session = client.session_id
                        await client.run()
                        assert client.session_id == session and edit in client.markdown

                    if operation == "create":
                        title = "동아리" if index == 0 else f"연습 계획 {target}"
                        request = f"{title} 일정 추가"
                        if start == "create_failure":
                            assert "잘못된 날짜" in await send(failed_create)
                            await send(request)
                        response = await send(request)
                        # A단계: free slots are offered instead of asking for date, time and length.
                        assert "언제가 좋을까요" in response and "1시간 기준" in response, response
                        assert "변경 제안" not in await send("응")
                        assert snapshot(database) == before, "Old approval changed the DB"
                        day = (next_day + timedelta(days=index)).isoformat()
                        if index % 2:
                            await send("분류는 Relationship")
                            response = await send(f"{day} 오후 2시에 45분")
                        else:
                            response = await send(f"{day} 오후 2시에 45분")
                            assert "어느 분류" in response and "변경 제안" not in response, response
                            response = await send("Relationship")
                        assert "변경 제안" in response and title in response and "사람·관계" in response, response  # Relationship, in plain words
                    elif operation == "read":
                        response = await send("TODO 목록 보여줘")
                        # UI 5단계: a count and a button to the list screen, not every title.
                        assert "할 일이" in response and "개 있어요" in response and "변경 제안" not in response, response
                        response = await send("응")
                        assert "아직 저장되지 않음" not in response, response
                    elif operation == "update":
                        response = await send(f"TODO ID:{target} 제목을 {renamed}로 변경해줘")
                        assert "변경 제안" in response and renamed in response, response
                    else:
                        response = await send(f"TODO ID:{target} 삭제해줘")
                        assert "변경 제안" in response and original in response, response
                    assert snapshot(database) == before, "DB changed before approval"
                    if operation != "read":
                        await send("응")
                        after = snapshot(database)
                        if operation == "create":
                            added = [row for row in after["todo"] if row not in before["todo"]]
                            assert len(added) == 1 and added[0]["title"] == title
                            assert added[0]["domain"] == "Relationship"
                            sessions = [row for row in after["work_sessions"] if row not in before["work_sessions"]]
                            assert len(sessions) == 1 and [
                                sessions[0][key] for key in ("todo_id", "work_date", "start_time", "minutes")
                            ] == [added[0]["id"], day, "14:00", 45]
                            expected = before | {"todo": sorted(before["todo"] + added, key=lambda row: row["id"]),
                                                 "work_sessions": before["work_sessions"] + sessions}
                        elif operation == "update":
                            expected = before | {"todo": [row | {"title": renamed} if row["id"] == target else row
                                                           for row in before["todo"]]}
                        else:
                            expected = before | {"todo": [row for row in before["todo"] if row["id"] != target]}
                        assert after == expected, "Unexpected approved DB change"
                        await send("응")
                        assert snapshot(database) == after, "Duplicate approval changed the DB"
                checks.append({"check": name, "verdict": "PASS"})
            except Exception as exc:
                checks.append({"check": name, "verdict": "FAIL", "reason": str(exc)})

    name = "live Ollama registration and approval"
    audit_log = database.parent / "agent_debug_v27.jsonl"
    try:
        async with connect(url, subprotocols=["streamlit"]) as websocket:
            client = Client(websocket, report["turns"], database, "ollama")
            before = await client.run()
            audit_offset = len(audit_log.read_text(encoding="utf-8").splitlines())
            day = (next_day + timedelta(days=15)).isoformat()
            await client.run(text=f"{day} 오후 4시에 합창 연습 35분 일정 추가해줘")
            events = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines()[audit_offset:]]
            report["live_model_events"] = events
            assert any(event["event"] == "turn_intent" and event["intent"] == "create" for event in events)
            # A fully specified request is now drafted without the model (registration draft step);
            # the model is still used for open-ended requests. Record which path ran.
            report["live_model_used"] = any(event["event"] in {"tool_call", "model_no_tool"} for event in events)
            assert "변경 제안" in client.markdown[-1] and "합창 연습" in client.markdown[-1], client.markdown[-1]
            assert snapshot(database) == before
            after = await client.run(text="응")
            added = [row for row in after["todo"] if row not in before["todo"]]
            sessions = [row for row in after["work_sessions"] if row not in before["work_sessions"]]
            assert len(added) == len(sessions) == 1 and added[0]["title"] == "합창 연습"
            assert [sessions[0][key] for key in ("todo_id", "work_date", "start_time", "minutes")] == [
                added[0]["id"], day, "16:00", 35
            ]
            assert after == before | {"todo": before["todo"] + added,
                                      "work_sessions": before["work_sessions"] + sessions}
        checks.append({"check": name, "verdict": "PASS"})
    except Exception as exc:
        checks.append({"check": name, "verdict": "FAIL", "reason": str(exc)})


def main():
    RESULTS.mkdir(exist_ok=True)
    report = {"checks": [], "turns": []}
    try:
        asyncio.run(run(report, verify_recovery, audit=True))
    except Exception as exc:
        report["checks"].append({"check": "server", "verdict": "ERROR", "reason": repr(exc)})
    trace = RESULTS / f"streamlit_crud_recovery_{datetime.now(KST):%Y%m%d_%H%M%S_%f}.json"
    trace.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for item in report["checks"]:
        print(item["verdict"], item["check"], item.get("reason", ""))
    print(trace)
    return int(any(item["verdict"] != "PASS" for item in report["checks"]))


if __name__ == "__main__":
    raise SystemExit(main())
