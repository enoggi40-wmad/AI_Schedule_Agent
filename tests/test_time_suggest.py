"""A단계 (교수님 피드백 6): the AI suggests free times instead of asking for them again.

Before, '졸업작품 면담 준비 일정 추가' got '날짜와 시작 시각과 소요 시간을 알려줘.' and
'언제 하면 좋을 것 같아?' got the same question back. Now code finds free slots (no overlap,
before the deadline, 09:00~22:00, meals in their own window, 1 hour unless said) and the
reply offers them; '1번', '더 늦게', '주말로', '다른 날' continue from there.
"""
from contextlib import closing
from datetime import date, timedelta
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def minute(value):
    hour, mins = map(int, value.split(':'))
    return hour * 60 + mins


def overlaps(slot, sessions):
    start, end = minute(slot['time']), minute(slot['time']) + slot['minutes']
    return any(day == slot['date'] and start < minute(t) + m and minute(t) < end for day, t, m in sessions)


def main():
    with tempfile.TemporaryDirectory(prefix="time-suggest-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent import time_suggest as ts
        from agent.actions import AgentContextV26
        from agent.controller import agent_turn_v26
        from database.connection import db, korea_now

        today = korea_now().date()
        iso = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
        sessions = [(iso(1), '09:00', 180), (iso(1), '13:30', 180), (iso(1), '18:00', 120), (iso(2), '19:00', 60)]
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline) "
                       "VALUES(1,'졸업 작품 제작','Careers','미진행',120,'[]','',?)", (iso(5),))
            db.executemany("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(1,?,?,?)", sessions)

        def stored():
            with closing(sqlite3.connect(path)) as conn:
                return (conn.execute("SELECT * FROM todo ORDER BY id").fetchall(),
                        conn.execute("SELECT * FROM work_sessions ORDER BY id").fetchall())

        # Rule: no overlap, 09:00~22:00, meal hours avoided, 1 hour by default.
        slots = ts.find_slots(day=iso(1))
        assert slots, slots
        for slot in slots:
            assert slot['minutes'] == 60 and not overlaps(slot, sessions), slot
            start = minute(slot['time'])
            assert 9 * 60 <= start and start + 60 <= 22 * 60, slot
            assert all(start + 60 <= s or start >= e for s, e in ts.MEALS.values()), slot
        assert ts.question(slots, minutes_given=False).startswith('이 중에 언제가 좋을까요? (1시간 기준)')

        # Rule: before the deadline, nearest days first, spread over days.
        slots = ts.find_slots(deadline=iso(3))
        assert slots and all(s['date'] <= iso(3) for s in slots), slots
        assert [s['date'] for s in slots] == sorted(s['date'] for s in slots), slots
        assert len({s['date'] for s in slots}) == len(slots), slots
        due = date.fromisoformat(iso(3))
        assert slots[0]['reason'] == f'마감({due.month}월 {due.day}일) 전 가장 빠른 빈 시간이에요', slots[0]

        # Meals: only inside the window; a full window gives the nearest time just outside.
        assert ts.meal_of('저녁 약속') == '저녁' and ts.meal_of('내일 저녁 언제 먹을까?') == '저녁'
        assert ts.meal_of('점심 식사') == '점심' and ts.meal_of('저녁에 운동') is None
        dinner = ts.find_slots(day=iso(2), meal='저녁')
        assert dinner and all(18 * 60 <= minute(s['time']) and minute(s['time']) + 60 <= 20 * 60 for s in dinner), dinner
        full = ts.find_slots(day=iso(1), meal='저녁')  # 18:00~20:00 is taken that day
        assert len(full) == 1 and full[0]['time'] == '20:00', full
        assert full[0]['reason'] == '저녁 시간대가 차 있어서 20:00은 어때요?', full

        # Follow-ups.
        first = ts.find_slots(day=iso(3))
        later = ts.find_slots(day=iso(3), mode='later', shown=first)
        assert later and all(minute(s['time']) >= minute(first[0]['time']) + 60 for s in later), later
        earlier = ts.find_slots(day=iso(3), mode='earlier', shown=later)
        assert earlier and all(minute(s['time']) <= minute(later[0]['time']) - 60 for s in earlier), earlier
        weekend = ts.find_slots(mode='weekend', shown=first)
        assert weekend and all(date.fromisoformat(s['date']).weekday() >= 5 for s in weekend), weekend
        other = ts.find_slots(mode='other_day', shown=first)
        assert other and all(s['date'] != iso(3) for s in other), other
        assert ts.picked('2번', first) is first[1] and ts.picked(first[0]['label'], first) is first[0]
        assert ts.picked('두 번째', first) is first[1] and ts.picked('내일 할게', first) is None

        # Dialogue 1 (우진님 휴대폰): a new schedule without a time.
        before = stored()
        ctx = AgentContextV26(ui_mode='streamlit')
        reply = agent_turn_v26('졸업작품 면담 준비 일정 추가', ctx)
        text = reply.get('question') or reply.get('message') or ''
        assert reply['status'] == 'needs_information' and text.startswith('이 중에 언제가 좋을까요?'), reply
        assert '알려줘' not in text.split('\n')[0], text
        shown = ctx.draft['fields']['suggest']['slots']
        assert shown and not any(overlaps(s, sessions) for s in shown), shown
        again = agent_turn_v26('언제 하면 좋을 것 같아?', ctx)
        assert again['status'] == 'needs_information' and again['question'].startswith('이 중에 언제가 좋을까요?'), again
        later = agent_turn_v26('더 늦게', ctx)
        assert later['status'] == 'needs_information' and '더 늦은 빈 시간' in later['question'], later
        chosen = ctx.draft['fields']['suggest']['slots'][0]
        picked = agent_turn_v26('1번', ctx)
        assert picked['status'] in ('needs_information', 'awaiting_user_approval'), picked
        if picked['status'] == 'needs_information':  # the usual 분류 question comes next
            assert '분류' in picked['question'], picked
            picked = agent_turn_v26('Careers', ctx)
        assert picked['status'] == 'awaiting_user_approval', picked
        args = ctx.pending['args']
        assert (args['date'], args['time'], args['minutes']) == (chosen['date'], chosen['time'], 60), args
        assert stored() == before, 'a suggestion wrote to the database'

        # Dialogue 2: a date without a time → slots on that date.
        ctx = AgentContextV26(ui_mode='streamlit')
        reply = agent_turn_v26(f'{iso(2)} 운동 일정 추가', ctx)
        assert reply['status'] == 'needs_information' and reply['question'].startswith('이 중에 언제가 좋을까요?'), reply
        assert {s['date'] for s in ctx.draft['fields']['suggest']['slots']} == {iso(2)}, ctx.draft

        # Dialogue 3: '언제 하면 좋을까?' about a saved TODO → a session proposal from the pick.
        ctx = AgentContextV26(ui_mode='streamlit')
        reply = agent_turn_v26('졸업 작품 제작 언제 하면 좋을까?', ctx)
        assert reply['status'] == 'needs_information' and '이 중에 언제가 좋을까요?' in reply['message'], reply
        held = ctx.slot_draft['slots']  # as long as its latest session (60분)
        assert held and all(s['minutes'] == 60 and s['date'] <= iso(5) for s in held), held
        staged = agent_turn_v26('1번', ctx)
        assert staged['status'] == 'awaiting_user_approval' and ctx.pending['action'] == 'create_session', staged
        assert (ctx.pending['args']['date'], ctx.pending['args']['time']) == (held[0]['date'], held[0]['time'])
        assert stored() == before, 'a suggestion wrote to the database'
    print('time suggestions: ok')


if __name__ == '__main__':
    main()
