"""시간 제안 B단계(12-15): 쉬운 등록 제안, 자정이 지난 '오늘/내일' 설명, 앞뒤 일정에 붙인 추천. 임시 DB만 쓴다."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'b.sqlite'), TODO_AGENT_DEBUG='0')

from agent import time_suggest as ts
from agent.actions import AgentContextV26, _change_summary
from agent.controller import agent_turn_v26
from agent.daily_range import day_text
import database.connection as connection
from database.connection import db, korea_now

KST = timezone(timedelta(hours=9))


def seed(day):
    with db:
        db.execute('DELETE FROM work_sessions')
        db.execute('DELETE FROM todo')
        db.executemany("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) VALUES(?,?,?,'미진행',60,'[]','')",
                       [(1, '수학 공부', 'Class Study'), (2, '운동', 'Lifestyle')])
        db.executemany('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)',
                       [(11, 1, day, '15:00', 90), (12, 2, day, '07:00', 30)])


def plain_proposals():
    day = korea_now().date() + timedelta(days=3)
    late = _change_summary('create_todo', {'title': '영어 공부', 'domain': 'Class Study', 'date': day.isoformat(),
                                           'time': '23:00', 'minutes': 120})
    first = late.split('\n\n')[0]
    assert first == (f"‘영어 공부’를 {day_text(day)} 23:00부터 다음 날 {day_text(day + timedelta(days=1))} "
                     '01:00까지(2시간) 추가할까요?'), first
    assert '자정을 넘겨서 끝은 다음 날이에요.' in late and '분류: 공부' in late, late
    for jargon in ('TODO', 'Class Study', '120분', day.isoformat()):
        assert jargon not in late, (jargon, late)
    short = _change_summary('create_todo', {'title': '은행', 'domain': 'Lifestyle', 'date': day.isoformat(),
                                            'time': '15:00', 'minutes': 30, 'deadline': day.isoformat()})
    assert short.startswith(f"‘은행’을 {day_text(day)} 15:00–15:30(30분) 추가할까요?"), short
    assert f'마감: {day_text(day)}' in short and '자정' not in short, short
    undated = _change_summary('create_todo', {'title': '독서', 'domain': 'Lifestyle', 'minutes': 60})
    assert undated.startswith('‘독서’를 할 일로 추가할까요? 시간은 아직 정하지 않았어요. (예상 1시간)'), undated


def neighbors():
    tomorrow = (korea_now().date() + timedelta(days=1)).isoformat()
    seed(tomorrow)
    slots = ts.find_slots(day=tomorrow)
    reasons = {s['time']: s['reason'] for s in slots}
    assert reasons.get('14:00') == '‘수학 공부’ 전에 끝나요', slots
    assert reasons.get('16:30') == '‘수학 공부’ 끝나고 바로예요', slots
    assert all('~' not in s['label'] for s in slots), slots
    # The button label (with '–') and the old '~' form both pick the slot.
    assert ts.picked(slots[0]['label'], slots) is slots[0]
    assert ts.picked(slots[0]['label'].replace('–', '~'), slots) is slots[0]
    # A stated time that overlaps: the times right before/after that schedule come first, with why.
    ctx = AgentContextV26(ui_mode='streamlit')
    agent_turn_v26('내일 오후 3시에 스트레칭 30분 일정 추가해줘', ctx)
    asked = agent_turn_v26('새 일정 시간 바꾸기', ctx)
    question = asked.get('question') or asked['message']
    assert '16:30(‘수학 공부’ 끝나고 바로)' in question and '14:30(‘수학 공부’ 전에 끝나요)' in question, question


def after_midnight():
    original = connection.korea_now
    fake = lambda: datetime(2026, 12, 16, 1, 30, tzinfo=KST)  # noqa: E731
    patched = [m for m in list(sys.modules.values()) if getattr(m, 'korea_now', None) is original]
    for module in patched:
        module.korea_now = fake
    try:
        seed('2026-12-20')
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('내일 오후 3시에 은행 30분 일정 추가해줘', ctx)
        assert result['status'] == 'awaiting_user_approval', result
        assert result['summary'].startswith('자정이 지나 오늘은 12월 16일(수)이고, 말씀하신 ‘내일’은 12월 17일(목)이에요.'), result
        assert ctx.pending['args']['date'] == '2026-12-17', ctx.pending['args']
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('모레 독서 일정 추가해줘', ctx)
        assert result['question'].startswith('자정이 지나 오늘은 12월 16일(수)이고, 말씀하신 ‘모레’는 12월 18일(금)이에요.'), result
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('은행 30분 일정 추가해줘', ctx)
        assert '자정이' not in (result.get('question') or ''), 'no day word, no note'
    finally:
        for module in patched:
            module.korea_now = original
    # In the daytime nothing is added.
    if korea_now().hour >= 4:
        ctx = AgentContextV26(ui_mode='streamlit')
        result = agent_turn_v26('모레 오후 3시에 은행 30분 일정 추가해줘', ctx)
        assert not (result.get('summary') or '').startswith('자정이'), result


def main():
    plain_proposals()
    neighbors()
    after_midnight()
    print('time suggestions B: ok')


if __name__ == '__main__':
    main()
