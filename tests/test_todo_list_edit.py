"""Edit and delete TODOs from the TODO list screen on a synthetic SQLite DB (AppTest + editor)."""
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
from contextlib import closing
from datetime import date, timedelta
import json
import os
import re
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TODOS = "📋 할 일 목록"


def main():
    with tempfile.TemporaryDirectory(prefix="todo-list-edit-") as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0", AI_SCHEDULE_NO_LOGIN="1")
        from streamlit.testing.v1 import AppTest
        from agent import todo_editor
        from agent.readers import AgentError
        from database.connection import db, korea_now
        from services.todo_details import checklist
        from tests.todo_list_helpers import approve, cancel, open_todo, review_text

        day = (korea_now().date() + timedelta(days=2)).isoformat()
        later = lambda n: (korea_now().date() + timedelta(days=n)).isoformat()  # noqa: E731

        def short(value):
            value = date.fromisoformat(value)
            year = '' if value.year == korea_now().year else f'{value.year}년 '
            return f'{year}{value.month}월 {value.day}일'
        items = json.dumps([{"title": "기획", "progress": "완료", "id": 3},
                            {"title": "개발", "progress": "미진행"}], ensure_ascii=False)
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,detail) "
                       "VALUES(1,'보고서','Careers','진행 중',30,?,'초안 먼저',1)", (items,))
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                       "VALUES(2,'운동','Lifestyle','미진행',40,'[]','')")
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks) "
                       "VALUES(3,'깨진 항목','Lifestyle','미진행',10,'{oops')")
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(9,2,?,'07:00',40)", (day,))

        def rows():
            with closing(sqlite3.connect(path)) as conn:
                conn.row_factory = sqlite3.Row
                return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM todo")}

        def sessions():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT id,todo_id FROM work_sessions").fetchall()

        # --- editor: fields + checklist + notes in one validated write ---
        snap = rows()[1]
        result = todo_editor.edit_todo(snap, {"title": "주간 보고서", "domain": "Careers", "deadline": "",
                                              "progress": "진행 중"},
                                       items=[{"title": "기획", "progress": "완료"},
                                              {"title": "개발", "progress": "완료"},
                                              {"title": " ", "progress": "미진행"}],
                                       notes="초안 먼저\n메일 제출")
        saved = rows()[1]
        assert result["status"] == "committed" and saved["title"] == "주간 보고서", result
        assert checklist(saved) == [{"title": "기획", "progress": "완료", "id": 3},
                                    {"title": "개발", "progress": "완료"}]
        assert saved["progress"] == "완료" and saved["notes"] == "초안 먼저\n메일 제출"
        # The completed TODO is still editable (back to 진행 중 by a new item).
        todo_editor.edit_todo(saved, {}, items=checklist(saved) + [{"title": "검토", "progress": "미진행"}])
        assert rows()[1]["progress"] == "진행 중"

        before = rows()
        for snapshot, fields, kwargs, message in [
            (snap, {"title": "x"}, {}, "바뀌었어"),                       # stale form
            (rows()[2], {"title": "  "}, {}, "제목"),
            (rows()[2], {"domain": "Nope"}, {}, "domain"),
            (rows()[2], {"deadline": "2026-02-30"}, {}, "날짜"),
            (rows()[2], {"deadline": korea_now().date().isoformat()}, {}, "마감"),  # session after deadline
            (rows()[2], {}, {"items": [{"title": "a"}, {"title": "a"}]}, "겹쳐"),
            (rows()[2], {"title": "운동"}, {"notes": ""}, "바뀐 내용"),
        ]:
            try:
                todo_editor.edit_todo(snapshot, fields, **kwargs)
            except AgentError as exc:
                assert message in str(exc), (message, exc)
            else:
                raise AssertionError(f"accepted {fields} {kwargs}")
            assert rows() == before

        # --- editor: delete needs a staged proposal, then confirm ---
        ctx = todo_editor.propose_delete(rows()[2])
        assert "회차 1개" in ctx.pending["summary"] or "07:00" in ctx.pending["summary"], ctx.pending["summary"]
        assert rows() == before and len(sessions()) == 1
        todo_editor.confirm(ctx)
        assert 2 not in rows() and sessions() == []

        # --- AppTest: the real page, form submit and delete confirmation ---
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                       "VALUES(4,'독서','Lifestyle','미진행',20,'[]','')")
            # 기간 column: sessions give first ~ last day; a deadline alone gives '~ day'.
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline) "
                       "VALUES(5,'발표','Careers','미진행',30,'[]','',?)", (later(9),))
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                       "VALUES(6,'영어','Class Study','미진행',30,'[]','')")
            db.executemany("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(6,?,'09:00',30)",
                           [(later(3),), (later(5),)])
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        app.sidebar.radio[0].set_value(TODOS).run()
        assert not app.exception, app.exception
        # 12-14 list screen: a row opens on 보기; 수정 → '할 일 정보' shows the form, and every save is
        # shown for approval first (승인 / 취소), then the panel goes back to 보기.
        open_todo(app, 3, section="할 일 정보")
        assert any("읽을 수 없어" in w.value for w in app.warning)  # corrupted checklist is not editable
        open_todo(app, 4, section="할 일 정보")
        app.text_input(key="todo_4_title").set_value("독서 기록")
        app.text_area(key="todo_4_notes").set_value("한 장씩")
        app.button(key="FormSubmitter:todo_4_form-변경 확인").click().run()
        assert not app.exception, app.exception
        assert rows()[4]["title"] == "독서" and "아직 저장되지 않았어요" in review_text(app)
        approve(app, 4)
        assert not app.exception, app.exception
        assert rows()[4]["title"] == "독서 기록" and rows()[4]["notes"] == "한 장씩"
        assert app.success, "a saved edit says so"
        assert not any(re.search(r'ID|TODO|Lifestyle', s.value) for s in app.success), [s.value for s in app.success]
        app.button(key="todo_table").click().run()  # 표 보기 opens the table in a dialog
        table = app.dataframe[0].value
        assert any(row == "독서 기록" for row in table["제목"])
        period = dict(zip(table["제목"], table["기간"]))
        assert period["독서 기록"] == "미정", period
        assert period["발표"] == f"~ {short(later(9))}", period
        assert period["영어"] == f"{short(later(3))} ~ {short(later(5))}", period
        with db:  # only for the 기간 check; the steps below count TODOs
            db.execute("DELETE FROM work_sessions WHERE todo_id=6")
            db.execute("DELETE FROM todo WHERE id IN (5, 6)")
        app.run()
        open_todo(app, 4, section="할 일 정보")

        # A TODO without sub-tasks can get its first ones, and later ones are appended.
        assert checklist(rows()[4]) == []
        # Numbered rows (option B): fill row 1, press 추가, fill row 2, save.
        app.text_input(key="todo_4_new_item_1").set_value("기획")
        app.button(key="todo_4_more").click().run()
        assert checklist(rows()[4]) == [], "추가 only opens the next row"
        app.text_input(key="todo_4_new_item_2").set_value("개발")
        app.button(key="FormSubmitter:todo_4_form-변경 확인").click().run()
        assert checklist(rows()[4]) == [], "nothing is written before 승인"
        approve(app, 4)
        assert not app.exception, app.exception
        assert [(i["title"], i["progress"]) for i in checklist(rows()[4])] == [("기획", "미진행"), ("개발", "미진행")]
        open_todo(app, 4, section="할 일 정보")
        app.text_input(key="todo_4_new_item_1").set_value("기획")
        app.button(key="FormSubmitter:todo_4_form-변경 확인").click().run()
        assert any("겹쳐" in e.value for e in app.error) and len(checklist(rows()[4])) == 2
        app.text_input(key="todo_4_new_item_1").set_value("검토")
        app.button(key="FormSubmitter:todo_4_form-변경 확인").click().run()
        approve(app, 4)
        assert not app.exception and [i["title"] for i in checklist(rows()[4])] == ["기획", "개발", "검토"]

        # 보기 → 삭제 → 전체 삭제 내용 확인 → 삭제 확인 card (취소 keeps it, 삭제 승인 deletes it).
        app.button(key="todo_4_delete_ask").click().run()
        app.button(key="todo_4_remove_all").click().run()
        assert 4 in rows() and "영구 삭제" in review_text(app), review_text(app)
        cancel(app, 4)
        assert 4 in rows()
        app.button(key="todo_4_delete_ask").click().run()
        app.button(key="todo_4_remove_all").click().run()
        approve(app, 4)
        assert not app.exception and 4 not in rows()
        assert set(rows()) == {1, 3}
        db.close()
    print("PASS: TODO list edit/delete use the shared validated commit path, stale and invalid edits write nothing")


if __name__ == "__main__":
    main()
