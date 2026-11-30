"""After a TODO is registered, the agent offers sub-tasks/notes and stores answers on that TODO."""
from datetime import timedelta
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from agent.actions import DETAIL_OFFER, AgentContextV26
from agent.controller import agent_turn_v26
from database.connection import db, korea_now
from services.todo_details import checklist, progress_label


def todos():
    return [dict(r) for r in db.execute("SELECT * FROM todo ORDER BY id")]


def register(ctx, title, request):
    def model(_messages):
        return {"tool_calls": [{"function": {"name": "create_todo",
                "arguments": {"title": title, "domain": "Careers"}}}]}
    assert agent_turn_v26(request, ctx, client=model)["status"] == "awaiting_user_approval"
    result = turn(ctx, "응")
    assert result["status"] == "committed" and result["message"].endswith(DETAIL_OFFER), result
    return todos()[-1]


def turn(ctx, text):
    def unexpected(_messages):
        raise AssertionError(f"Unexpected model call for {text}")
    return agent_turn_v26(text, ctx, client=unexpected)


def main():
    day = (korea_now().date() + timedelta(days=3)).isoformat()

    # 1. "응" -> list -> approve: items land on the new TODO only.
    with db:
        db.execute("INSERT INTO todo(id,title,domain,progress) VALUES(5,'운동','Lifestyle','미진행')")
    ctx = AgentContextV26(ui_mode="streamlit")
    todo = register(ctx, "보고서 제출", "보고서 제출 할 일 등록해줘")
    before = todos()
    assert turn(ctx, "응")["status"] == "needs_information" and todos() == before
    proposal = turn(ctx, "기획, 초안 작성, 검토")
    assert proposal["status"] == "awaiting_user_approval", proposal
    assert ctx.pending["args"]["todo_id"] == todo["id"] and todos() == before
    assert turn(ctx, "응")["status"] == "committed"
    saved = todos()[-1]
    assert [i["title"] for i in checklist(saved)] == ["기획", "초안 작성", "검토"]
    assert progress_label(checklist(saved)) == "0/3 · 0%"
    assert todos()[0] == before[0]

    # 2. Note answer right after the question.
    ctx = AgentContextV26(ui_mode="streamlit")
    todo = register(ctx, "발표 준비", "발표 준비 등록해줘")
    assert turn(ctx, "노트: 슬라이드 10장 이내")["status"] == "awaiting_user_approval"
    assert turn(ctx, "응")["status"] == "committed"
    assert todos()[-1]["notes"] == "슬라이드 10장 이내" and todos()[-1]["subtasks"] == "[]"

    # 3. Single item with a verb and "그 TODO" both work.
    ctx = AgentContextV26(ui_mode="streamlit")
    todo = register(ctx, "독서 기록", "독서 기록 등록해줘")
    assert turn(ctx, "요약 정리 추가해줘")["status"] == "awaiting_user_approval"
    assert turn(ctx, "응")["status"] == "committed"
    assert turn(ctx, "그 TODO에 감상문 추가해줘")["status"] == "awaiting_user_approval"
    assert ctx.pending["args"]["todo_id"] == todo["id"]
    assert turn(ctx, "응")["status"] == "committed"
    assert [i["title"] for i in checklist(todos()[-1])] == ["요약 정리", "감상문"]

    # 4. Declining or moving on writes nothing and the offer expires.
    for answer in ("아니", "괜찮아"):
        ctx = AgentContextV26(ui_mode="streamlit")
        register(ctx, f"정리 {answer}", "정리 등록해줘")
        before = todos()
        result = turn(ctx, answer)
        assert result["status"] == "answered" and not ctx.pending and todos() == before, result
        assert turn(ctx, "응")["status"] == "no_pending" and todos() == before
    ctx = AgentContextV26(ui_mode="streamlit")
    register(ctx, "회의록", "회의록 등록해줘")
    before = todos()
    result = turn(ctx, f"{day} 운동 몇 시야?")
    assert not ctx.pending and todos() == before and ctx.detail_offer is None, result
    for text in ("아니, 제목을 주간 회의록으로 바꿔줘", "회의록 삭제해줘"):
        ctx = AgentContextV26(ui_mode="streamlit")
        register(ctx, "메모 " + text[:2], "메모 등록해줘")
        result = turn(ctx, text)
        assert not (ctx.pending or {}).get("action") == "update_todo_details", result
    print("PASS: offer after registration, list/note/single/referential answers, decline and expiry")


if __name__ == "__main__":
    main()
