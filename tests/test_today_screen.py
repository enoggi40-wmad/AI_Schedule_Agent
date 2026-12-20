"""The 오늘 screen: remaining work first, finished work folded, chat at the bottom, no internal IDs."""
import os
os.environ['TODO_AGENT_UNDO'] = '0'  # 6단계: this test checks the 승인 path; test_undo_screens.py checks 되돌리기
os.environ['TODO_AGENT_FULL_LIST'] = '1'  # the app hides the list since 12-20; its table is checked here
from contextlib import closing
from datetime import time, timedelta
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TODAY = "🎯 일정"


def main():
    with tempfile.TemporaryDirectory(prefix="today-screen-") as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0", AI_SCHEDULE_NO_LOGIN="1")
        from streamlit.testing.v1 import AppTest
        from agent import controller
        from database.connection import db, korea_now

        day = korea_now().date() + timedelta(days=20)
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                       "VALUES(31,'보고서 마무리','Careers','미진행',60,'[]','')")
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                       "VALUES(32,'아침 운동','Lifestyle','완료',30,'[]','')")
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline) "
                       "VALUES(33,'서류 제출','Careers','미진행',10,'[]','',?)", ((day + timedelta(days=3)).isoformat(),))
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline) "
                       "VALUES(34,'서류 제출','Careers','미진행',10,'[]','',?)", ((day + timedelta(days=5)).isoformat(),))
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(41,31,?,'14:00',60)",
                       (day.isoformat(),))
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(42,32,?,'07:00',30)",
                       (day.isoformat(),))

        def rows(table):
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute(f"SELECT * FROM {table}").fetchall()

        def no_model(_messages):
            raise AssertionError("a fully specified registration must not need the model")

        with patch.object(controller, "ollama_chat_v26", no_model):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            assert not app.exception, app.exception
            # 1. 오늘 is the default and only screen with the chat; the old pages are gone.
            assert app.sidebar.radio[0].value == TODAY
            assert app.sidebar.radio[0].options == [TODAY, "🗓️ 캘린더", "📋 할 일 목록"]
            assert len(app.chat_input) == 1

            # 2. Remaining work is shown, finished work is folded under "완료 N개".
            next(d for d in app.date_input if d.label == "날짜").set_value(day).run()
            main_text = "\n".join(m.value for m in app.main.markdown)
            assert "보고서 마무리" in main_text, main_text
            [done] = [e for e in app.expander if e.label.startswith("완료")]
            assert done.label == "완료 1개"
            assert "아침 운동" in "\n".join(m.value for m in done.markdown)
            assert "아침 운동" not in main_text.replace("\n".join(m.value for m in done.markdown), "")

            # 3. No internal IDs on screen; same titles are told apart by date.
            assert not [s for s in app.selectbox if s.label == "다른 할 일 보기"], "hidden since 12-20"
            os.environ["TODO_AGENT_OTHER_TODOS"] = "1"  # the feature itself is kept
            app.run()
            [other] = [s for s in app.selectbox if s.label == "다른 할 일 보기"]
            labels = list(other.options)  # AppTest gives the shown labels
            assert not any("ID" in label for label in labels), labels
            assert len({label for label in labels if "서류 제출" in label}) == 2, labels
            os.environ.pop("TODO_AGENT_OTHER_TODOS")
            app.run()
            assert "TODO ID" not in main_text and "회차 ID" not in main_text

            # 4. Talk at the bottom, approve, and the card appears above on the next run.
            before = rows("todo"), rows("work_sessions")
            app.chat_input[0].set_value(f"{day.isoformat()} 오후 4시에 합창 연습 35분 일정 추가해줘").run()
            assert not app.exception, app.exception
            assert (rows("todo"), rows("work_sessions")) == before, "nothing is saved before approval"
            assert "합창 연습" not in "\n".join(m.value for m in app.main.markdown if "quest-card" in m.value)
            [approve] = [b for b in app.button if b.label == "승인"]
            approve.click().run()
            assert not app.exception, app.exception
            cards = "\n".join(m.value for m in app.main.markdown if "quest-card" in m.value)
            assert "합창 연습" in cards and "16:00" in cards, cards
            assert len(rows("todo")) == len(before[0]) + 1
            assert any("등록했어" in message for role, message in app.session_state.chat_log if role == "assistant")

            # 4b. The card's menu: 수정 → 날짜·시간·길이 opens a window with just that. With TODO_AGENT_UNDO=0 the change waits for 승인; the button reads 저장.
            before = rows("todo"), rows("work_sessions")
            assert not any(s.label == "분류" for s in app.selectbox), "no 분류 field inside the card"
            assert not any(b.label == "변경 제안 보기" for b in app.button)
            assert not app.time_input, "no edit boxes inside the card since 12-20"
            app.button(key="card_pick_time_31").click().run()
            assert not app.exception, app.exception
            start_box = next(t for t in app.time_input if t.label == "시작")
            start_box.set_value(time(6, 5))
            next(b for b in app.button if b.label == "저장").click().run()
            assert not app.exception, app.exception
            assert any("변경 제안" in m.value for m in app.main.markdown)
            assert (rows("todo"), rows("work_sessions")) == before, "nothing is saved before approval"
            next(b for b in app.button if b.label == "승인").click().run()
            assert not app.exception, app.exception
            assert rows("work_sessions") != before[1] and any(r[3] == "06:05" for r in rows("work_sessions")), rows("work_sessions")
            before = rows("todo"), rows("work_sessions")
            # Removing one session asks once more; 취소 keeps it.
            app.button(key="card_delete_31_0").click().run()
            assert not app.exception, app.exception
            assert any("삭제" in m.value and "변경 제안" in m.value for m in app.main.markdown)
            next(b for b in app.button if b.label == "취소" and b.key and b.key.startswith("home_no_")).click().run()
            assert len(rows("work_sessions")) == len(before[1])

            # 4c. The screen date: the title follows it; the chat can move it, and asks before moving it.
            from agent.navigation import screen_title
            today = korea_now().date()
            assert app.title[0].value == screen_title(day) and app.title[0].value != "오늘"
            before = rows("todo"), rows("work_sessions")
            app.chat_input[0].set_value("오늘 일정 보여줘").run()
            assert not app.exception, app.exception
            assert "화면도 오늘로 이동할까요?" in app.session_state.chat_log[-1][1], app.session_state.chat_log[-1]
            assert app.session_state["quest_date"] == day, "the screen moves only when asked"
            next(b for b in app.button if b.label == "이동").click().run()
            assert not app.exception, app.exception
            assert app.session_state["quest_date"] == today and app.title[0].value.startswith("오늘 · ")
            # Already on that day: no question.
            app.chat_input[0].set_value("오늘 일정 보여줘").run()
            assert "이동할까요" not in app.session_state.chat_log[-1][1]
            # '응' answers the question too.
            next(d for d in app.date_input if d.label == "날짜").set_value(day).run()
            app.chat_input[0].set_value("오늘 일정 보여줘").run()
            app.chat_input[0].set_value("응").run()
            assert not app.exception, app.exception
            assert app.session_state["quest_date"] == today, app.session_state.chat_log[-2:]
            # '… 이동해' / '… 화면 보여줘' move the screen at once; nothing is rescheduled.
            app.chat_input[0].set_value("내일 화면 보여줘").run()
            assert app.session_state["quest_date"] == today + timedelta(days=1)
            app.chat_input[0].set_value("오늘 날짜 홈으로 이동해").run()
            assert not app.exception, app.exception
            assert app.session_state["quest_date"] == today
            assert app.session_state.chat_log[-1][1] == "화면을 오늘로 바꿨어요.", app.session_state.chat_log[-1]
            assert (rows("todo"), rows("work_sessions")) == before, "moving the screen changes nothing"

            # 4d. 먼저 할 일 is shown only for today, and the chat gives the same answer without the model.
            assert any(m.value.startswith("**먼저 할 일") for m in app.main.markdown)
            app.chat_input[0].set_value("지금 뭐부터 하면 좋을까?").run()
            assert not app.exception, app.exception
            from services.priorities import recommend_text
            assert app.session_state.chat_log[-1][1] == recommend_text(), app.session_state.chat_log[-1]
            next(d for d in app.date_input if d.label == "날짜").set_value(day).run()
            assert not any(m.value.startswith("**먼저 할 일") for m in app.main.markdown)
            assert (rows("todo"), rows("work_sessions")) == before

            # 5. The TODO list shows titles without the ID column.
            app.sidebar.radio[0].set_value("📋 할 일 목록").run()
            assert not app.exception, app.exception
            app.button(key="todo_table").click().run()  # 12-14: the table opens from 표 보기
            assert not app.exception, app.exception
            assert "ID" not in list(app.dataframe[0].value.columns)
            assert not any("TODO ID" in e.label for e in app.expander)
        db.close()
    print("PASS: 오늘 screen is default, folds finished work, hides IDs, and shows an approved registration")


if __name__ == "__main__":
    main()
