"""Check natural schedule titles and user-facing TODO status previews."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")

from agent.actions import AgentContextV26, _schedule_title
from agent.controller import agent_turn_v26
from database.connection import db


def main():
    examples = (
        ("2099-12-14 오전 8시 40분에 분리수거 15분으로 잡아 줘", "분리수거"),
        ("여권 사진 고르기 20분 할 거야. 2099-12-15 저녁 7시에 시작하는 일정으로 등록해 줘", "여권 사진 고르기"),
        ("자료 검토 45분 할 거야. 2099-12-16 오후 3시에 시작하도록 일정으로 등록", "자료 검토"),
        ('2099-12-17 14:20에 "30분으로 요약하기" 10분 일정 추가해줘', "30분으로 요약하기"),
    )
    for request, name in examples:
        assert _schedule_title(request) == name, request
        context = AgentContextV26()
        proposal = agent_turn_v26(request, context, client=lambda _: {"content": ""})
        assert proposal["status"] == "awaiting_user_approval", (request, proposal)
        assert context.pending["args"]["title"] == name
        assert db.execute("SELECT COUNT(*) FROM todo").fetchone()[0] == 0
    with db:
        db.execute("INSERT INTO todo (id,title,domain,progress) VALUES (7,'도서 반납','Lifestyle','미진행')")
        db.execute("INSERT INTO work_sessions (todo_id,work_date,start_time,minutes) VALUES (7,'2099-12-18','10:00',30)")
    for model in ({"content": "5개야."}, {"tool_calls": [None]}):
        context = AgentContextV26()
        result = agent_turn_v26("2099-12-18에 있는 일정 몇 개야? 총 개수만 알려 줘", context,
                                client=lambda _: model)
        assert result["status"] == "answered" and "총 1개" in result["message"]
        assert context.pending is None and db.execute("SELECT COUNT(*) FROM work_sessions").fetchone()[0] == 1
    for request, labels in (
        ("TODO ID:7 완료 처리해줘", ("도서 반납", "완료 처리", "Quest Log")),
        ("TODO ID:7 취소 상태로 바꿔줘", ("도서 반납", "취소 처리", "기록은 보존")),
    ):
        context = AgentContextV26()
        proposal = agent_turn_v26(request, context)
        assert proposal["status"] == "awaiting_user_approval"
        assert all(label in proposal["summary"] for label in labels), proposal
        assert db.execute("SELECT progress,canceled FROM todo WHERE id=7").fetchone()[:] == ("미진행", 0)
    print("PASS: schedule titles and TODO status previews")


if __name__ == "__main__":
    main()
