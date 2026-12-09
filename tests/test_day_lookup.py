"""'목요일 일정 보여줘' (12-08 대화): one date reader, and the day's list read from the database in code.

The bug: the screen moved to 12월 10일(목), but the text answer came from the old model path, which
counted 목요일 as 12-09 and said there was nothing on a day that had sessions.
"""
from contextlib import closing
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="day-lookup-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent import controller, navigation
        from agent.actions import AgentContextV26, _user_evidence
        from database.connection import db, korea_now

        # The date reader on a fixed Tuesday (2026-12-08), the day of the real conversation.
        tuesday = korea_now().replace(year=2026, month=12, day=8, hour=10, minute=0)
        with mock.patch('services.legacy.korea_now', return_value=tuesday), \
                mock.patch('agent.readers.korea_now', return_value=tuesday):
            days = {text: _user_evidence(text)['date_value'] for text in (
                '목요일 일정 보여줘', '이번 주 목요일 일정 보여줘', '다음 주 월요일 일정 보여줘',
                '다음주 수요일 일정', '이번 주 월요일 일정 보여줘', '화요일 일정 보여줘',
                '12월 10일 일정 보여줘', '모레 일정 보여줘', '내일 일정 보여줘')}
        assert days == {
            '목요일 일정 보여줘': '2026-12-10', '이번 주 목요일 일정 보여줘': '2026-12-10',
            # 다음 주 = the next calendar week (월~일), as the reader's own prompt says; it used to give 12-21.
            '다음 주 월요일 일정 보여줘': '2026-12-14', '다음주 수요일 일정': '2026-12-16',
            '이번 주 월요일 일정 보여줘': '2026-12-07', '화요일 일정 보여줘': '2026-12-08',
            '12월 10일 일정 보여줘': '2026-12-10', '모레 일정 보여줘': '2026-12-10', '내일 일정 보여줘': '2026-12-09'}, days

        # Only plain look-ups take the code path; a title, a time or a change goes on as before.
        assert navigation.day_lookup('목요일 일정 보여줘')
        assert navigation.day_lookup('12월 10일에 뭐 있어?')
        assert navigation.day_lookup('내일 할 일 알려줘')
        for text in ('내일 시험 일정 보여줘', '내일 오후 3시에 일정 있어?', '목요일 일정 옮겨줘', '이번 주 일정 알려줘',
                     '목요일 화면 보여줘'):
            assert not navigation.day_lookup(text), text

        # Real answers from the database, relative to today so the test runs on any day.
        today = korea_now().date()
        thursday = today + timedelta(days=(3 - today.weekday()) % 7 or 7)  # a Thursday that is not today
        empty = thursday + timedelta(days=7)
        with db:
            db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline,fixed,location) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?)", [
                (1, '데이터베이스 공부', 'Class Study', '미진행', 60, '[]', '', '', '0', ''),
                (2, '교수님 면담', 'Class Study', '미진행', 60, '[]', '', '', '0', ''),
                (3, '운동', 'Lifestyle', '완료', 30, '[]', '', '', '0', '')])
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location) "
                           "VALUES(?,?,?,?,?,?)", [
                (11, 1, thursday.isoformat(), '22:15', 180, ''),
                (12, 2, thursday.isoformat(), '14:00', 60, '연구실'),
                (13, 3, thursday.isoformat(), '07:00', 30, '')])

        def stored():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT * FROM todo ORDER BY id").fetchall(), \
                    conn.execute("SELECT * FROM work_sessions ORDER BY id").fetchall()

        before = stored()
        label = f'{thursday.month}월 {thursday.day}일(목)'
        ctx = AgentContextV26()
        # The old model path must not be reached at all.
        with mock.patch('urllib.request.urlopen', side_effect=AssertionError('model called')):
            weekday_text = '목요일 일정 보여줘' if thursday - today < timedelta(days=7) else '다음 주 목요일 일정 보여줘'
            result = controller.agent_turn_v26(weekday_text, ctx)
            assert result['status'] == 'answered', result
            answer = result['message']
            # '내일 12월 10일(목) 일정이에요.' when Thursday is tomorrow.
            assert f'{label} 일정이에요.' in answer.splitlines()[0], answer
            assert '1. 14:00~15:00 교수님 면담 (60분) · 연구실' in answer, answer
            assert '2. 22:15~01:15(T) 데이터베이스 공부 (180분)' in answer, answer
            assert '끝낸 일정: 07:00~07:30 운동 (30분)' in answer, answer
            assert not re.search(r'습니다|\d{4}-\d{2}-\d{2}|ID', answer), answer
            # The numbers are the chat's list targets, so '1번 옮겨줘' can follow.
            assert [r["id"] for r in ctx.last_displayed_list["items"]] == [12, 11], ctx.last_displayed_list
            # The same answer for the date written out.
            same = controller.agent_turn_v26(f'{thursday.month}월 {thursday.day}일 일정 보여줘', AgentContextV26())
            assert same['message'] == answer, same

            nothing = controller.agent_turn_v26(f'{empty.month}월 {empty.day}일 일정 보여줘', AgentContextV26())
            assert nothing['message'] == f'{empty.month}월 {empty.day}일(목)에는 일정이 없어요.', nothing
        assert stored() == before, 'a look-up changed the database'

        print('day lookup test passed: one date reader, DB list in code, empty day, no writes')


if __name__ == "__main__":
    main()
