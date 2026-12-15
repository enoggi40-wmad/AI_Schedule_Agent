"""Sub-task input: numbered rows with 추가 (option B), detail answers, registration details, fresh TODO forms."""
from contextlib import closing
from datetime import timedelta
import json
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="detail-input-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0", AI_SCHEDULE_NO_LOGIN="1")
        from streamlit.testing.v1 import AppTest
        from agent import controller
        from agent.actions import DETAIL_OFFER, AgentContextV26
        from database.connection import db, korea_now
        from services.todo_details import checklist, extract_details, split_items

        def no_model(_messages):
            raise AssertionError("this input must not need the model")

        def turn(ctx, text):
            return controller.agent_turn_v26(text, ctx, client=no_model)

        def todo(tid):
            with closing(sqlite3.connect(path)) as conn:
                conn.row_factory = sqlite3.Row
                return dict(conn.execute("SELECT * FROM todo WHERE id=?", (tid,)).fetchone())

        def table():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT * FROM todo ORDER BY id").fetchall()

        def titles(tid):
            return [item["title"] for item in checklist(todo(tid))]

        day = (korea_now().date() + timedelta(days=30)).isoformat()
        hour = iter(range(8, 22))

        def register(title):
            ctx = AgentContextV26(ui_mode="streamlit")
            assert turn(ctx, f"{day} 오후 {next(hour) - 7}시에 {title} 30분 일정 추가해줘")["status"] == "awaiting_user_approval"
            result = turn(ctx, "응")
            assert result["status"] == "committed" and result["message"].endswith(DETAIL_OFFER), result
            return ctx, max(row[0] for row in table())

        # 1. Splitting: numbered, newline, bullets, commas; digits inside a name stay.
        assert split_items("1. 기획 2. 개발") == ["기획", "개발"]
        assert split_items("자료 조사\n초안\n- 검토") == ["자료 조사", "초안", "검토"]
        assert split_items("3장 작성, 2.5 버전 정리") == ["3장 작성", "2.5 버전 정리"]
        assert extract_details("오늘 일정 보여줘") == ("오늘 일정 보여줘", [], "")

        with patch.object(controller, "ollama_chat_v26", no_model):
            # 2. Answers to the post-registration question that used to be dropped.
            for answer, expected in [("기획", ["기획"]), ("1. 기획 2. 개발", ["기획", "개발"]),
                                     ("자료 조사\n초안\n검토", ["자료 조사", "초안", "검토"]),
                                     ("3장 작성", ["3장 작성"]), ("2시간 복습, 3장 요약", ["2시간 복습", "3장 요약"])]:
                ctx, tid = register("발표 " + answer[:2])
                before = table()
                proposal = turn(ctx, answer)
                assert proposal["status"] == "awaiting_user_approval", (answer, proposal)
                assert table() == before, "nothing is saved before approval"
                assert turn(ctx, "응")["status"] == "committed"
                assert titles(tid) == expected, (answer, titles(tid))

            # A finished sentence or a schedule is not a sub-task list.
            ctx, tid = register("회의 준비")
            before = table()
            result = turn(ctx, f"{day} 회의 준비 몇 시야?")
            assert not (ctx.pending or {}).get("action") == "update_todo_details" and table() == before, result

            # 3. "TODO N번 세부할일 추가" without items asks for them, then takes a numbered answer.
            ctx = AgentContextV26(ui_mode="streamlit")
            asked = turn(ctx, f"TODO {tid}번 세부할일 추가")
            assert asked["status"] == "needs_information" and "추가할 세부 할 일" in asked["message"], asked
            assert ctx.detail_offer == tid and table() == before
            assert turn(ctx, "1. 안건 정리 2. 자료 인쇄")["status"] == "awaiting_user_approval"
            assert turn(ctx, "응")["status"] == "committed"
            assert titles(tid) == ["안건 정리", "자료 인쇄"]
            missing = turn(AgentContextV26(ui_mode="streamlit"), "TODO 999번 세부할일 추가")
            assert missing["status"] == "needs_information" and "찾지 못했어" in missing["message"], missing

            # 4. Sub-tasks and a note in the registration sentence are saved with the TODO.
            ctx = AgentContextV26(ui_mode="streamlit")
            before = table()
            proposal = turn(ctx, f"{day} 오후 9시에 보고서 작성 60분 일정 추가해줘. "
                                 "세부 할 일: 1. 기획 2. 3장 작성 / 노트: 교수님 피드백 반영")
            assert proposal["status"] == "awaiting_user_approval", proposal
            assert "세부 할 일 · 기획, 3장 작성" in proposal["summary"] and "노트 · 교수님 피드백 반영" in proposal["summary"]
            assert table() == before
            committed = turn(ctx, "응")
            assert committed["status"] == "committed" and DETAIL_OFFER not in committed["message"], committed
            new = max(row[0] for row in table())
            assert titles(new) == ["기획", "3장 작성"] and todo(new)["notes"] == "교수님 피드백 반영"
            assert todo(new)["detail"] == 1 and todo(new)["progress"] == "미진행"

            # 5. Streamlit: register, then fill row 1, press 추가, row 2 appears, propose, approve.
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            assert not app.exception, app.exception
            app.chat_input[0].set_value(f"{day} 오후 8시에 독서 30분 일정 추가해줘").run()
            [approve] = [b for b in app.button if b.label == "승인"]
            approve.click().run()
            assert not app.exception, app.exception
            tid = max(row[0] for row in table())
            key = f"offer_{tid}"
            assert [t.label for t in app.text_input if t.key.startswith(key + "_item")] == ["세부 할 일 1번"]
            app.text_input(key=f"{key}_item_1").input("1장 읽기")
            app.button(key=f"{key}_more").click().run()
            assert [t.label for t in app.text_input if t.key.startswith(key + "_item")] == ["세부 할 일 1번", "세부 할 일 2번"]
            assert app.text_input(key=f"{key}_item_1").value == "1장 읽기"
            app.text_input(key=f"{key}_item_2").input("감상 메모")
            app.text_area(key=f"{key}_notes").input("주말까지")
            before = table()
            app.button(key=f"{key}_send").click().run()
            assert not app.exception, app.exception
            assert table() == before, "the form only proposes; nothing is saved before approval"
            [approve] = [b for b in app.button if b.label == "승인"]
            approve.click().run()
            assert titles(tid) == ["1장 읽기", "감상 메모"] and todo(tid)["notes"] == "주말까지"

            # 6. TODO list: numbered rows with 추가 in the edit form (12-14 screen: 수정 → 할 일 정보,
            #    then 변경 확인 shows the change and 승인 saves it).
            from tests.todo_list_helpers import approve as approve_card, open_todo, review_text
            app.sidebar.radio[0].set_value("📋 할 일 목록").run()
            assert not app.exception, app.exception
            open_todo(app, tid, section="할 일 정보")
            new_key = f"todo_{tid}_new"
            app.text_input(key=f"{new_key}_item_1").input("독후감 초안")
            app.button(key=f"todo_{tid}_more").click().run()
            assert app.text_input(key=f"{new_key}_item_2").value == ""
            app.text_input(key=f"{new_key}_item_2").input("독후감 제출")
            app.button(key=f"FormSubmitter:todo_{tid}_form-변경 확인").click().run()
            assert not app.exception, app.exception
            assert titles(tid) == ["1장 읽기", "감상 메모"] and "아직 저장되지 않았어요" in review_text(app)
            approve_card(app, tid)
            assert not app.exception, app.exception
            assert titles(tid) == ["1장 읽기", "감상 메모", "독후감 초안", "독후감 제출"], titles(tid)

            # 7. The form follows a change saved elsewhere instead of keeping its first snapshot.
            open_todo(app, tid, section="할 일 정보")
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute("UPDATE todo SET title='독서 (개정)' WHERE id=?", (tid,))
            app.run()
            assert app.text_input(key=f"todo_{tid}_title").value == "독서 (개정)"
            assert any("바뀌었어" in e.value for e in app.error), "the screen says the TODO changed"
            # ...but a save made on an old form is still rejected rather than overwriting.
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute("UPDATE todo SET notes='다른 곳에서 수정' WHERE id=?", (tid,))
            before = table()
            app.text_input(key=f"todo_{tid}_title").input("덮어쓰기 시도")
            app.button(key=f"FormSubmitter:todo_{tid}_form-변경 확인").click().run()
            assert table() == before, "a stale form must not write"
            assert any("바뀌었어" in e.value for e in app.error), [e.value for e in app.error]
        db.close()
    print("PASS: numbered sub-task rows, detail answers (single/numbered/newline/digits), ask-for-items, "
          "registration details, fresh TODO form, stale save rejected")


if __name__ == "__main__":
    main()
