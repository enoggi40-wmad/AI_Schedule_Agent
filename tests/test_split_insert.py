"""12-18: [사이에 끼워 넣기]. A new schedule inside a longer one cuts the longer one in two; its start and end stay.

13:00–21:00 공부 + 19:00–20:00 저녁 → 공부 13:00–19:00, 저녁 19:00–20:00, 공부 20:00–21:00. Temp DB only.
"""
from datetime import timedelta
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'split.sqlite'), TODO_AGENT_DEBUG='0')

from agent import undo  # noqa: E402
from agent.actions import AgentContextV26  # noqa: E402
from agent.controller import agent_turn_v26  # noqa: E402
from database.connection import db, korea_now  # noqa: E402

DAY = korea_now().date() + timedelta(days=2)
WHEN = f'{DAY.month}월 {DAY.day}일'


def seed(fixed=0):
    with db:
        db.execute('DELETE FROM work_sessions')
        db.execute('DELETE FROM todo')
        db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,work_pattern,fixed) "
                   "VALUES(1,'인간관계론 공부','Class Study','미진행',480,'[]','','직접 지정',0)")
        db.execute('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes,location,fixed) '
                   "VALUES(11,1,?,'13:00',480,'카페',?)", (DAY.isoformat(), fixed))


def sessions():
    return [tuple(r) for r in db.execute(
        'SELECT t.title, s.work_date, s.start_time, s.minutes FROM work_sessions s JOIN todo t ON t.id=s.todo_id '
        'ORDER BY s.start_time, s.id')]


def ask(ctx):
    r = agent_turn_v26(f'{WHEN} 저녁 7시에 저녁식사 1시간 추가해줘', ctx)
    assert r['status'] == 'needs_information', r
    return r


def split_then_undo():
    seed()
    before = undo.snapshot()
    c = AgentContextV26(ui_mode='streamlit', undo_mode=True)
    r = ask(c)
    assert '사이에 끼워 넣을 수도' in r['question'] and c.draft['conflict']['split'], r
    r = agent_turn_v26('사이에 끼워 넣기', c)
    assert r['status'] == 'committed' and r.get('undo'), r
    assert '13:00–19:00, 20:00–21:00로 나누고' in r['message'] and '7시간으로 줄었어요' in r['message'], r
    d = DAY.isoformat()
    assert sessions() == [('인간관계론 공부', d, '13:00', 360), ('저녁식사', d, '19:00', 60),
                          ('인간관계론 공부', d, '20:00', 60)], sessions()
    after = db.execute("SELECT location, fixed FROM work_sessions WHERE start_time='20:00'").fetchone()
    assert tuple(after) == ('카페', 0), tuple(after)  # the second part keeps the place
    r = agent_turn_v26('되돌려줘', c)
    assert r['status'] == 'undone', r
    assert undo.snapshot() == before, 'undo must restore the exact rows'


def chat_words_with_approval():
    seed()
    c = AgentContextV26(ui_mode='streamlit')
    ask(c)
    r = agent_turn_v26('사이에 넣어줘', c)
    assert r['status'] == 'awaiting_user_approval' and len(sessions()) == 1, r  # nothing saved before 승인
    r = agent_turn_v26('응', c)
    assert r['status'] == 'committed', r
    assert [s[2:] for s in sessions()] == [('13:00', 360), ('19:00', 60), ('20:00', 60)], sessions()


def fixed_is_not_split():
    seed(fixed=1)
    c = AgentContextV26(ui_mode='streamlit', undo_mode=True)
    r = ask(c)
    assert '사이에' not in r['question'] and not c.draft['conflict']['split'], r
    r = agent_turn_v26('사이에 끼워 넣기', c)
    assert r['status'] != 'committed' and len(sessions()) == 1, r


def edge_is_not_split():
    seed()
    c = AgentContextV26(ui_mode='streamlit', undo_mode=True)
    r = agent_turn_v26(f'{WHEN} 저녁 8시 반에 산책 1시간 추가해줘', c)  # 20:30–21:30 runs past 21:00
    assert r['status'] == 'needs_information' and not c.draft['conflict']['split'], r
    assert '사이에' not in r['question'], r


def main():
    split_then_undo()
    chat_words_with_approval()
    fixed_is_not_split()
    edge_is_not_split()
    print('PASS: split insert, undo, approval, fixed and edge cases')


if __name__ == '__main__':
    main()
