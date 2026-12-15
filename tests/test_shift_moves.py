"""3단계(12-15): '내일 말고 모레로', '30분 일찍', '30분 당겨줘', '한 시간 미뤄줘'는 바로 옮기기 제안이 된다.

'30분 당겨줘'를 길이를 30분으로 줄이는 것으로, '30분 늦춰줘'를 길이 질문으로 읽던 것도 확인한다.
임시 DB만 쓴다.
"""
from datetime import timedelta
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'shift.sqlite'), TODO_AGENT_DEBUG='0')

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from database.connection import db, korea_now

TODAY = korea_now().date()


def iso(n):
    return (TODAY + timedelta(days=n)).isoformat()


def seed():
    with db:
        db.execute('DELETE FROM work_sessions')
        db.execute('DELETE FROM todo')
        db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                       "VALUES(?,?,?,'미진행',60,'[]','')",
                       [(2, '교수님 면담', 'Class Study'), (3, '운동', 'Lifestyle'), (4, '스터디', 'Class Study')])
        db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)",
                       [(12, 2, iso(1), '14:00', 60), (13, 3, iso(1), '07:00', 30), (14, 4, iso(-1), '10:00', 60)])


def ask(text):
    seed()
    ctx = AgentContextV26(ui_mode='streamlit')
    return agent_turn_v26(text, ctx), ctx


def main():
    cases = {
        '운동 내일 말고 모레로 해줘': (13, iso(2), '07:00', 30),
        '교수님 면담 30분 일찍 시작하재': (12, iso(1), '13:30', 60),
        '교수님 면담 30분 당겨줘': (12, iso(1), '13:30', 60),
        '교수님 면담 1시간 당겨줘': (12, iso(1), '13:00', 60),
        '교수님 면담 한 시간 미뤄줘': (12, iso(1), '15:00', 60),
        '교수님 면담 30분 늦게 시작할래': (12, iso(1), '14:30', 60),
        '운동 30분 늦춰줘': (13, iso(1), '07:30', 30),
    }
    for text, expected in cases.items():
        for _ in range(3 if '말고' in text else 1):  # 12-15: '내일 말고 모레로' used to be flaky
            result, ctx = ask(text)
            assert result['status'] == 'awaiting_user_approval', (text, result)
            args = ctx.pending['args']
            assert (args['session_id'], args['date'], args['time'], args['minutes']) == expected, (text, args)
            assert '바꿀까요?' in ctx.pending['summary'], ctx.pending['summary']
    # The length still changes when the sentence says so.
    result, ctx = ask('운동 1시간으로 늘려줘')
    assert ctx.pending and ctx.pending['args']['minutes'] == 60 and ctx.pending['args']['time'] == '07:00', result
    # A session that already happened cannot be shifted by minutes: say so plainly, no odd proposal.
    result, ctx = ask('스터디 30분 일찍 시작하재')
    assert result['status'] == 'needs_information' and not ctx.pending, result
    assert '이미 시작했거나 지난 일정' in result['message'], result
    print('shift moves: ok')


if __name__ == '__main__':
    main()
