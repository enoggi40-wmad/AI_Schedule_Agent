"""4단계: the three things to do first today. Points are added, never multiplied; reading only.

A fixed clock (10:00 on a seeded day) makes every case exact. The chat answer for '뭐부터 할까?' must be
the same three as the 일정 screen.
"""
from contextlib import closing
from datetime import datetime, timedelta
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="priorities-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0")
        from agent import controller
        from agent.actions import AgentContextV26
        from database.connection import db, korea_now
        from services import priorities as p

        day = korea_now().date() + timedelta(days=30)
        now = datetime.combine(day, datetime.min.time()).replace(hour=10)
        iso = lambda n: (day + timedelta(days=n)).isoformat()  # noqa: E731
        with db:
            db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline,fixed) "
                           "VALUES(?,?,?,?,?,?,?,?,?)", [
                (1, '보고서 제출', 'Careers', '진행 중', 60,
                 '[{"title": "자료 조사", "progress": "완료"}, {"title": "초안", "progress": "미진행"}]', '', iso(1), '0'),
                (2, '교수님 면담', 'Class Study', '미진행', 60, '[]', '', '', '0'),
                (3, '졸업 작품 제작', 'Careers', '미진행', 180, '[]', '', '', '0'),
                (4, '운동', 'Lifestyle', '미진행', 30, '[]', '', '', '0'),          # session already over
                (5, '세금 신고', 'Lifestyle', '미진행', 30, '[]', '', iso(-1), '0'),  # overdue
                (6, '여행 계획', 'Lifestyle', '미진행', 30, '[]', '', iso(20), '0'),  # far away: not today
                (7, '끝난 일', 'Careers', '완료', 30, '[]', '', iso(0), '0')])
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)", [
                (21, 2, iso(0), '11:00', 60), (22, 3, iso(0), '20:00', 180), (23, 4, iso(0), '07:00', 30)])

        def stored():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT * FROM todo ORDER BY id").fetchall(), \
                    conn.execute("SELECT * FROM work_sessions ORDER BY id").fetchall()

        before = stored()
        items = p.top_three(now)
        titles = [item['todo']['title'] for item in items]
        points = {item['todo']['title']: item['points'] for item in items}
        # 세금 신고: overdue 50. 보고서: tomorrow 30 + 중요 10 + 진행 중 5 + one sub-task left 5 = 50.
        # 교수님 면담: 11:00 today, within 2 hours 30 + 중요 10 = 40. 졸업 작품: 20:00 today 20 + 중요 10 = 30.
        assert points['세금 신고'] == 50 and points['보고서 제출'] == 50 and points['교수님 면담'] == 40, items
        # 12-15 시간표: nothing on now, so the best job with no time booked (equal points: the earlier
        # deadline), then the next session, then the rest by points.
        assert titles == ['세금 신고', '교수님 면담', '보고서 제출'], titles
        assert all(title not in titles for title in ('운동', '여행 계획', '끝난 일'))
        due = day - timedelta(days=1)
        assert items[0]['reasons'][0] == f'마감이 지났는데({due.month}월 {due.day}일) 아직 시간을 안 잡았어요', items[0]
        assert items[1]['reasons'][0] == '오늘 11:00에 잡혀 있어요 (1시간 뒤)', items[1]
        assert items[2]['reasons'][0] == '마감이 내일인데 아직 시간을 안 잡았어요', items[2]
        assert p.top_three(now) == items, 'the same data gives the same three'
        # During the session: '지금 할 시간이에요' outranks a session later today.
        during = p.top_three(now.replace(hour=11, minute=30), limit=10)
        meeting = next(item for item in during if item['todo']['title'] == '교수님 면담')
        assert meeting['reasons'][0] == '지금 할 시간이에요 (~12:00)' and meeting['points'] == 35, meeting

        text = p.recommend_text(now)
        assert text.startswith('지금은 비어 있어요. 다음 일정은 11:00 ‘교수님 면담’이에요 (1시간 뒤). '
                               '그 전까지 ‘세금 신고’를 하면 좋아요.'), text
        # UI 5단계: one sentence in order; the reasons are on the 일정 screen's card.
        assert text.endswith('먼저 할 일은 ‘세금 신고’, ‘교수님 면담’, ‘보고서 제출’ 순서예요.'), text
        assert not re.search(r'ID|[A-Za-z]', text), text
        # During the meeting the answer starts with it; the order follows the clock.
        text = p.recommend_text(now.replace(hour=11, minute=30))
        assert text.startswith('지금은 ‘교수님 면담’ 할 시간이에요 (~12:00).'), text
        assert [i['todo']['title'] for i in p.top_three(now.replace(hour=11, minute=30))][0] == '교수님 면담'
        # After the last session of the day.
        text = p.recommend_text(now.replace(hour=23, minute=30))
        assert text.startswith('지금은 비어 있어요. 오늘 남은 일정은 없어요. 지금 ‘세금 신고’를 하면 좋아요.'), text

        # Ten days later only the two overdue ones are left (no sessions that day, 여행 still 10 days away).
        late = now.replace(hour=23, minute=50) + timedelta(days=10)
        assert {item['todo']['title'] for item in p.top_three(late)} == {'세금 신고', '보고서 제출'}
        assert '오늘 먼저 할 일이 없어요' in p.empty_message(late)
        assert '오늘 할 일은 다 했어요' in p.empty_message(now)  # there were sessions that day

        # The chat gives the same three as the screen (today's real clock, so compare with the same call).
        ctx = AgentContextV26(ui_mode='streamlit')
        same = lambda text: re.sub(r'\(\d+(?:시간)?(?: ?\d+분)? 뒤\)', '', text)  # noqa: E731 (the clock moves)
        result = controller.agent_turn_v26('지금 뭐부터 하면 좋을까?', ctx)
        assert result['status'] == 'answered' and same(result['message']) == same(p.recommend_text()), result
        result = controller.agent_turn_v26('오늘 급한 거 뭐야?', ctx)
        assert same(result['message']) == same(p.recommend_text()) and not ctx.pending, result
        # 12-15: more ways to ask, all answered from the same data without the model.
        for ask in ('오늘 뭐 해야 하지?', '지금 할 거 추천해줘', '우선순위 알려줘', '지금 뭐 할까'):
            result = controller.agent_turn_v26(ask, AgentContextV26(ui_mode='streamlit'))
            assert same(result['message']) == same(p.recommend_text()), (ask, result)
        assert stored() == before, 'recommending writes nothing'

        # 12-08 대화: a TODO already booked on later days before its deadline is not today's job.
        with db:
            db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline,fixed) "
                           "VALUES(?,?,?,?,?,?,?,?,?)", [
                (8, '포트폴리오', 'Careers', '진행 중', 180, '[]', '', iso(5), '0'),  # booked iso(3)~iso(5)
                (9, '발표 준비', 'Lifestyle', '미진행', 30, '[]', '', iso(4), '0'),   # not booked at all
                (10, '과제 제출', 'Lifestyle', '미진행', 30, '[]', '', iso(1), '0')])  # due tomorrow, booked
            db.executemany("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)", [
                (31, 8, iso(3), '20:00', 180), (32, 8, iso(4), '20:00', 180), (33, 8, iso(5), '20:00', 180),
                (34, 10, iso(1), '09:00', 30)])
        every = {item['todo']['title']: item for item in p.top_three(now, limit=20)}
        assert '포트폴리오' not in every, every.get('포트폴리오')
        unbooked = every['발표 준비']
        due = day + timedelta(days=4)  # noqa
        expected = f"마감이 {due.month}월 {due.day}일({'월화수목금토일'[due.weekday()]})인데 아직 시간을 안 잡았어요"
        assert unbooked['reasons'][0] == expected, unbooked
        assert every['과제 제출']['reasons'][0] == '마감이 내일이에요', every['과제 제출']
        # A session from 23:00 to 01:00 is still 'now' at 00:30 the next day.
        with db:
            db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline,fixed) "
                       "VALUES(11,'밤 공부','Class Study','미진행',120,'[]','','','0')")
            db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(41,11,?,'23:00',120)",
                       (iso(10),))
        night = datetime.combine(day + timedelta(days=11), datetime.min.time()).replace(minute=30)
        assert p.recommend_text(night).startswith('지금은 ‘밤 공부’ 할 시간이에요 (~01:00).'), p.recommend_text(night)
    print('stage 4 priorities: all checks passed')


if __name__ == '__main__':
    main()
