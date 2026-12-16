"""Existing v26.1 TODO CRUD, legacy console flows and deterministic planner.

Preserved as a coherent legacy service during phase 1.
The phase-2 migration will separate CLI prompts from domain operations.
"""
import json
import re
import sqlite3
import os
from datetime import datetime, timezone, date, timedelta, time
from pathlib import Path
from services.todo_details import checklist_changes
import urllib.request
import urllib.error
from database.connection import db, DB_LOCK, DOMAINS, DOMAIN_PRIORITY, STATES, PATTERNS, WEEKDAY_NAMES, MODEL, OLLAMA_URL, korea_now, priority

def ask(question, default=''):
    answer = input(f"{question}{' [' + str(default) + ']' if default else ''}: ").strip()
    return answer or str(default)


def yes(question, default=False):
    result = ask(question + ' (y/n)', 'y' if default else 'n').strip().lower()
    return result in ('y', 'yes', '네', '응', '예')


def dateparse(value):
    if not value:
        return ''
    value = str(value).strip()
    today = korea_now().date()
    if '모레' in value:
        return str(today + timedelta(days=2))
    if '내일' in value:
        return str(today + timedelta(days=1))
    if '오늘' in value:
        return str(today)
    match = re.search(r'\d{4}-\d{2}-\d{2}', value)
    if match:
        try:
            return str(date.fromisoformat(match.group()))
        except ValueError:
            return ''
    for i, dayname in enumerate('월화수목금토일'):
        if dayname + '요일' in value:
            # 이번 주/다음 주는 달력의 주(월~일)로 센다. 요일만 말하면 오늘부터 가장 가까운 그 요일.
            monday = today - timedelta(days=today.weekday())
            if re.search(r'다음\s*주', value):
                return str(monday + timedelta(days=7 + i))
            if re.search(r'이번\s*주', value):
                return str(monday + timedelta(days=i))
            return str(today + timedelta(days=(i - today.weekday()) % 7))
    return ''


def timeparse(value):
    """자연어 시간을 HH:MM으로 변환. 잘못된 나머지 문자를 조용히 버리지 않는다."""
    value = str(value or '').strip()
    if not value:
        return ''
    # 자모 오타: '30ㅂ분' -> '30분'
    value = re.sub(r'(\d+)\s*[ㄱ-ㅎㅏ-ㅣ]+(?=분)', r'\1', value)
    value = re.sub(r'\s+', ' ', value).strip()
    m = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', value)
    if m:
        return f'{int(m.group(1)):02d}:{int(m.group(2)):02d}'
    m = re.fullmatch(r'(오전|오후|아침|저녁|밤)?\s*(2[0-3]|1\d|0?\d)시\s*(?:(\d{1,2})분?)?', value)
    if not m:
        return ''
    part, hour, minute = m.group(1), int(m.group(2)), int(m.group(3) or 0)
    if minute >= 60:
        return ''
    if part and hour > 12:
        return ''
    if part in ('오후', '저녁', '밤') and hour < 12:
        hour += 12
    elif part in ('오전', '아침') and hour == 12:
        hour = 0
    return f'{hour:02d}:{minute:02d}' if hour < 24 else ''


def ask_time_edit(question, default=''):
    """요일/반복 주기와 무관한 수행 시각 입력. 불확실하면 AI 보조 후 확인."""
    raw = ask(question + ' (예: 오전 10시 30분, 14:00)', default)
    parsed = timeparse(raw)
    if not parsed:
        result = ollama_json(
            '한국어 시각 표현만 분석하라. 모호하거나 날짜만 있으면 빈 문자열. JSON만 출력.',
            f'입력: {raw}\n반드시 {{"time": "HH:MM"}} 형태로 답하라. 알 수 없으면 time은 빈 문자열.'
        )
        parsed = timeparse(result.get('time', '')) if isinstance(result, dict) else ''
    if not parsed:
        print('시간을 인식하지 못했어. 예: 오전 10시 30분 / 10:30 / 오후 2시')
        return ''
    if not yes(f'{parsed}으로 이해했어. 이 시간으로 저장할까?', True):
        return ''
    return parsed


def weekday_label(value):
    if not value:
        return ''
    try:
        return '월화수목금토일'[date.fromisoformat(value).weekday()] + '요일'
    except ValueError:
        return ''


def valid_schedule(schedule_date, start_time, deadline, deadline_time):
    """선택한 수행 일시가 현재보다 과거이거나 마감 이후인지 검사."""
    if not schedule_date:
        return True, ''
    start = datetime.combine(date.fromisoformat(schedule_date),
                             datetime.strptime(start_time or '00:00', '%H:%M').time())
    if start < korea_now().replace(tzinfo=None):
        return False, '수행 일시가 현재보다 이전이야.'
    if deadline:
        cutoff = datetime.combine(date.fromisoformat(deadline),
                                  datetime.strptime(deadline_time or '23:59', '%H:%M').time())
        if start >= cutoff:
            return False, '수행 시작이 마감 시각 이후야.'
    return True, ''


def session_rows(todo_id):
    return db.execute('SELECT * FROM work_sessions WHERE todo_id=? ORDER BY work_date, start_time, id',
                      (todo_id,)).fetchall()


def session_valid(work_date, start_time, minutes, deadline, deadline_time):
    try:
        start = datetime.strptime(f'{work_date} {start_time}', '%Y-%m-%d %H:%M')
        end = start + timedelta(minutes=int(minutes))
    except (ValueError, TypeError):
        return False, '날짜·시간·소요 시간을 확인해줘.'
    if start < korea_now().replace(tzinfo=None):
        return False, '이미 지난 수행 시간이야.'
    if deadline:
        try:
            cutoff = datetime.strptime(f"{deadline} {deadline_time or '23:59'}", '%Y-%m-%d %H:%M')
        except (ValueError, TypeError):
            return False, 'TODO의 마감일과 마감 시각을 먼저 확인해줘.'
        if end > cutoff:
            return False, '수행 종료가 마감 시각을 넘어서.'
    return True, ''


TRAVEL_SHORT = '이동 시간 부족'


def travel_minutes(origin, destination):
    """Saved travel minutes from one place to another, or None (no place, same place or no saved time:
    nothing is guessed)."""
    if not origin or not destination or origin == destination:
        return None
    row = db.execute('SELECT minutes FROM travel_times WHERE origin=? AND destination=?',
                     (origin, destination)).fetchone()
    return int(row['minutes']) if row and int(row['minutes']) > 0 else None


def own_place(location, todo_id=None, session_id=None):
    """UI 8단계: where a schedule happens: its own place, else its TODO's 기본 장소 (empty = 어디서나)."""
    if location:
        return location
    if session_id is not None:
        row = db.execute('SELECT s.location, t.location AS todo_location FROM work_sessions s '
                         'JOIN todo t ON t.id=s.todo_id WHERE s.id=?', (session_id,)).fetchone()
        if row:
            return row['location'] or row['todo_location'] or ''
    if todo_id is not None:
        row = db.execute('SELECT location FROM todo WHERE id=?', (todo_id,)).fetchone()
        return (row and row['location']) or ''
    return ''


def travel_sentence(conflict):
    """'헬스장에서 학교까지 30분 걸리는데 사이가 10분뿐이에요.' for a travel-time conflict."""
    gap = conflict['travel_gap']
    room = f'사이가 {gap}분뿐이에요' if gap > 0 else '사이 시간이 없어요'
    return (f"{conflict['travel_from']}에서 {conflict['travel_to']}까지 {conflict['travel_need']}분 "
            f"걸리는데 {room}.")


def session_collision(work_date, work_time, minutes, location, todo_id, exclude_session_id=None,
                      *, planned_times=None, exclude_session_ids=(), travel=True):
    """확정된 수행 회차와의 겹침/등록된 이동 시간 충돌 검사.

    UI 8단계: a schedule's place is its own place or its TODO's 기본 장소. A travel conflict is returned
    as a dict with travel_from, travel_to, travel_need and travel_gap (minutes); travel=False checks
    overlaps only (the user chose to keep a short gap).
    """
    start = datetime.fromisoformat(f'{work_date}T{work_time}')
    end = start + timedelta(minutes=int(minutes))
    previous = (start.date() - timedelta(days=1)).isoformat()
    location = own_place(location, todo_id, exclude_session_id) if travel else location
    short = None
    for row in db.execute("""SELECT s.*, t.title, t.location AS todo_location FROM work_sessions s
        JOIN todo t ON s.todo_id=t.id
        WHERE (s.work_date BETWEEN ? AND ? OR (s.work_date<? AND s.minutes>1440))
        AND t.canceled=0 AND COALESCE(t.progress,'')!='완료' """, (previous, end.date().isoformat(), previous)).fetchall():
        if row['id'] == exclude_session_id or row['id'] in exclude_session_ids:
            continue
        other_time = (planned_times or {}).get(row['id'], row['start_time'])
        try:
            other_start = datetime.fromisoformat(f"{row['work_date']}T{other_time}")
            other_end = other_start + timedelta(minutes=int(row['minutes']))
        except (ValueError, TypeError):
            return row, '기존 일정의 시각이나 소요 시간을 확인해야 해'
        if start < other_end and other_start < end:
            return row, '수행 시간 겹침'
        if not travel or short or row['work_date'] != work_date:
            continue
        other_loc = row['location'] or row['todo_location'] or ''
        if end <= other_start:
            need, gap, path = travel_minutes(location, other_loc), other_start - end, (location, other_loc)
        else:
            need, gap, path = travel_minutes(other_loc, location), start - other_end, (other_loc, location)
        if need and gap < timedelta(minutes=need):
            short = dict(row) | {'travel_from': path[0], 'travel_to': path[1], 'travel_need': need,
                                 'travel_gap': int(gap.total_seconds() // 60)}
    # An overlap anywhere that day comes first; a short gap only when nothing overlaps.
    return (short, TRAVEL_SHORT) if short else (None, '')


def add_session(todo_id, deadline='', deadline_time='', default_date='', default_time='20:00',
                default_minutes=30, default_location=''):
    while True:
        work_date = dateparse(ask('수행 날짜 (오늘/내일/YYYY-MM-DD)', default_date or str(date.today())))
        work_time = ask_time_edit('시작 시간', default_time or '20:00')
        try:
            minutes = int(ask('이날 수행할 시간(분)', str(default_minutes)))
        except ValueError:
            minutes = 0
        location = location_value(ask('이날 수행 장소', default_location))
        fixed = int(yes('이 수행 회차는 변경할 수 없는 고정 일정인가?'))
        if not work_date or not work_time or minutes < 1:
            print('날짜, 시작 시간, 1분 이상의 소요 시간을 입력해줘.')
            continue
        ok, reason = session_valid(work_date, work_time, minutes, deadline, deadline_time)
        if not ok:
            print('등록 불가:', reason)
            if not yes('다시 입력할까?', True):
                return False
            continue
        conflict, reason = session_collision(work_date, work_time, minutes, location, todo_id)
        if conflict:
            print(f"기존 일정 '{conflict['title']}'과 충돌해: {reason}")
            if not yes('다른 시간을 입력할까?', True):
                return False
            continue
        db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                   (todo_id, work_date, work_time, minutes, location, fixed))
        db.commit()
        print(f'추가 완료: {work_date} {weekday_label(work_date)} {work_time} ({minutes}분)')
        return True


def add_exact_pattern_sessions(todo_id, selected_dates, start_time, minutes, location='', fixed=0):
    """선택된 실제 날짜/시각을 DB에 원자적으로 저장한다. 충돌 시 일부만 저장하지 않는다."""
    todo = db.execute('SELECT * FROM todo WHERE id=?', (todo_id,)).fetchone()
    if not todo or not selected_dates or not start_time or minutes < 1:
        print('수행 날짜·시작 시간·소요 시간이 필요해.')
        return False
    for work_date in sorted(selected_dates):
        ok, reason = session_valid(work_date, start_time, minutes, todo['deadline'], todo['deadline_time'])
        if not ok:
            print(f'{work_date} 등록 불가: {reason}')
            return False
        conflict, reason = session_collision(work_date, start_time, minutes, location, todo_id)
        if conflict:
            print(f"{work_date} 충돌: {conflict['title']} ({reason})")
            return False
    with db:
        for work_date in sorted(selected_dates):
            db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                       (todo_id,work_date,start_time,minutes,location,int(fixed)))
        if todo['work_pattern'] == '특정 요일':
            db.execute('DELETE FROM selected_pattern_dates WHERE todo_id=?', (todo_id,))
            for work_date in sorted(selected_dates):
                db.execute('INSERT INTO selected_pattern_dates(todo_id,work_date) VALUES(?,?)',(todo_id,work_date))
    print(f'✅ {len(selected_dates)}개 날짜의 {start_time} 수행 회차를 DB에 저장했어. 해당 날짜 Quest Log에서 확인할 수 있어.')
    return True


def update_future_sessions(todo_id, *, start_time=None, minutes=None, location=None):
    """TODO의 앞으로 남은 수행 회차를 일괄 수정하고 Quest Log와 동기화한다.

    모든 대상 회차가 유효할 때만 한꺼번에 저장한다. 실패하면 기존 회차 유지.
    """
    todo = db.execute('SELECT * FROM todo WHERE id=?', (todo_id,)).fetchone()
    now = korea_now().replace(tzinfo=None)
    sessions = [r for r in session_rows(todo_id)
                if datetime.strptime(r['work_date'] + ' ' + r['start_time'], '%Y-%m-%d %H:%M') >= now]
    if not sessions:
        print('변경할 미래 수행 회차가 없어. 수행 날짜·시간을 등록해야 Quest Log에 표시돼.')
        return False
    for row in sessions:
        new_time = start_time if start_time is not None else row['start_time']
        new_minutes = minutes if minutes is not None else row['minutes']
        new_location = location if location is not None else row['location']
        ok, reason = session_valid(row['work_date'], new_time, new_minutes, todo['deadline'], todo['deadline_time'])
        if not ok:
            print(f"{row['work_date']} {new_time}: {reason} 일괄 변경을 취소했어.")
            return False
        conflict, reason = session_collision(row['work_date'], new_time, new_minutes, new_location, todo_id,
                                              exclude_session_id=row['id'])
        if conflict:
            # 같은 TODO에서 함께 이동할 회차의 원래 시각을 비교하지 않는다.
            if conflict['todo_id'] != todo_id or conflict['id'] not in {r['id'] for r in sessions}:
                print(f"{row['work_date']}: '{conflict['title']}'과 {reason}. 일괄 변경을 취소했어.")
                return False
    with db:
        for row in sessions:
            db.execute('UPDATE work_sessions SET start_time=?,minutes=?,location=? WHERE id=?',
                       (start_time if start_time is not None else row['start_time'],
                        minutes if minutes is not None else row['minutes'],
                        location if location is not None else row['location'], row['id']))
    print(f'완료: 미래 수행 회차 {len(sessions)}개를 실제 DB에 수정했어. Quest Log에도 반영돼.')
    return True


def choose_pattern_dates(todo):
    """시작일~마감일의 실제 요일 날짜를 표시하고 사용자에게 선택받는다."""
    now = korea_now().replace(tzinfo=None)
    end_date = todo['deadline'] or str(now.date()+timedelta(days=30))
    cutoff = datetime.strptime(end_date+' '+(todo['deadline_time'] or '23:59'), '%Y-%m-%d %H:%M')
    available = scheduling_days(todo, now, cutoff)
    if not available:
        print('수행 기간에 선택 가능한 날짜가 없어.')
        return None
    for i, d in enumerate(available,1):
        print(f' {i}. {d} {weekday_label(str(d))}')
    while True:
        raw=ask('실제 수행 날짜 번호 (예: 1,3 / 전체 / 0 취소)', '전체').strip()
        if raw=='0': return None
        if raw in ('전체','all','*'):
            return {str(d) for d in available}
        try:
            indexes={int(x) for x in re.split(r'[,\s]+',raw) if x}
        except ValueError:
            indexes=set()
        if indexes and all(1<=n<=len(available) for n in indexes):
            return {str(available[n-1]) for n in indexes}
        print('목록의 번호를 선택해줘.')


def register_repeating_sessions(todo_id, suggested_date='', suggested_time=''):
    """매일/주 N회: 시작일~마감일의 실제 날짜마다 승인된 수행 회차 저장."""
    todo = db.execute('SELECT * FROM todo WHERE id=?', (todo_id,)).fetchone()
    pattern = todo['work_pattern']
    if pattern not in ('매일', '주 N회'):
        return False
    today = korea_now().date()
    # 매일/주 N회는 반복 규칙이다. 단일 수행 날짜를 다시 묻지 않는다.
    # 사용자가 시작일을 별도로 설정한 경우에만 그 날짜부터 적용한다.
    start_date = dateparse(suggested_date) or todo['schedule_date'] or str(today)
    print(f'반복 시작: {start_date} | 마감: {todo["deadline"] or "미정"} | 패턴: {pattern}')
    if start_date < str(today):
        print('지난 날짜는 등록할 수 없어. 오늘부터 시작할게.')
        start_date = str(today)
    deadline = todo['deadline'] or str(today + timedelta(days=29))
    if not todo['deadline']:
        print(f'마감일이 없어 우선 {deadline}까지 30일 이내의 회차만 생성해.')
    if start_date > deadline:
        print('시작일이 마감일보다 늦어.'); return False
    start_time = ask_time_edit('모든 반복 회차의 시작 시간', suggested_time or timeparse(todo['rhythm']) or '10:00')
    if not start_time: return False
    try:
        minutes = int(ask('회차별 수행 시간(분)', str(target_minutes(todo))))
    except ValueError:
        minutes = 0
    if minutes < 1:
        print('수행 시간은 1분 이상이어야 해.'); return False
    location = location_value(ask('회차별 수행 장소', todo['location'] or ''))
    fixed = int(yes('이 반복 회차들을 고정 일정으로 등록할까?', bool(todo['fixed'])))
    # 사용자가 입력한 수행 시작일은 반복 일정의 시작 기준으로 보존한다.
    with db:
        db.execute('UPDATE todo SET schedule_date=? WHERE id=?', (start_date, todo_id))
    todo = db.execute('SELECT * FROM todo WHERE id=?', (todo_id,)).fetchone()
    cutoff = datetime.strptime(deadline + ' ' + (todo['deadline_time'] or '23:59'), '%Y-%m-%d %H:%M')
    now = korea_now().replace(tzinfo=None)
    dates = scheduling_days(todo, now, cutoff)
    valid, skipped = [], []
    for d in dates:
        ds = str(d)
        if ds < start_date: continue
        ok, reason = session_valid(ds, start_time, minutes, deadline, todo['deadline_time'])
        if not ok:
            skipped.append((ds, reason)); continue
        exists = db.execute("SELECT id FROM work_sessions WHERE todo_id=? AND work_date=? AND start_time=?", (todo_id, ds, start_time)).fetchone()
        if exists:
            skipped.append((ds, '동일 수행 회차가 이미 존재함')); continue
        conflict, reason = session_collision(ds, start_time, minutes, location, todo_id)
        if conflict:
            skipped.append((ds, f"'{conflict['title']}'과 {reason}")); continue
        valid.append(ds)
    print(f'\n[반복 수행 일정 확인] {pattern} | {start_date} ~ {deadline}')
    print(f'시작 {start_time} | 회차별 {minutes}분 | 등록 가능 {len(valid)}회 | 제외 {len(skipped)}회')
    if valid:
        print(f'  대상 기간: {valid[0]} ~ {valid[-1]} | {pattern} {start_time} | {len(valid)}회')
    for ds, reason in skipped[:12]: print(f'  ⚠️ {ds}: {reason}')
    if len(skipped)>12: print(f'  ... 외 {len(skipped)-12}개 제외')
    if not valid:
        print('등록 가능한 회차가 없어. 시간 또는 기존 일정을 확인해줘.'); return False
    if not yes('위 수행 회차를 실제 DB에 저장하고 Quest Log에 반영할까?', True):
        return False
    # 재검증과 저장을 한 트랜잭션으로 묶는다. 기존 확정 회차는 수정하지 않는다.
    with db:
        for ds in valid:
            db.execute("INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)", (todo_id, ds, start_time, minutes, location, fixed))
    print(f'✅ {len(valid)}개 수행 회차를 저장했어. 각 날짜의 Quest Log에서 확인할 수 있어.')
    if skipped: print(f'⚠️ {len(skipped)}개 날짜는 등록되지 않았어. 위 제외 사유를 확인해줘.')
    return True


def register_actual_schedule(todo_id, suggested_date='', suggested_time=''):
    """등록/수정에서 확정한 수행 날짜와 시간을 work_sessions로 직접 저장한다."""
    todo=db.execute('SELECT * FROM todo WHERE id=?',(todo_id,)).fetchone()
    if todo['work_pattern'] in ('매일', '주 N회'):
        return register_repeating_sessions(todo_id, suggested_date, suggested_time)
    if todo['work_pattern']=='특정 요일':
        selected=choose_pattern_dates(todo)
        if not selected: return False
        work_time=ask_time_edit('선택한 날짜에 적용할 실제 시작 시간', suggested_time or timeparse(todo['rhythm']) or '10:00')
        if not work_time: return False
        try: minutes=int(ask('날짜별 수행 시간(분)',str(target_minutes(todo))))
        except ValueError: minutes=0
        return add_exact_pattern_sessions(todo_id,selected,work_time,minutes,todo['location'],todo['fixed'])
    return add_session(todo_id,todo['deadline'],todo['deadline_time'],
                       default_date=suggested_date,default_time=suggested_time or '10:00',
                       default_minutes=target_minutes(todo),default_location=todo['location'])


def manage_sessions(todo, action):
    sessions = session_rows(todo['id'])
    if action == '16':
        add_session(todo['id'], todo['deadline'], todo['deadline_time'],
                    todo['schedule_date'], todo['start_time'], target_minutes(todo), todo['location'])
        return
    if not sessions:
        print('등록된 수행 회차가 없어.')
        return
    print('\n[수행 회차 관리]')
    print(compact_session_summary(todo, sessions))
    selected_date = dateparse(ask('수정/삭제할 수행 날짜 (YYYY-MM-DD)'))
    matching = [(i, r) for i, r in enumerate(sessions, 1) if r['work_date'] == selected_date]
    if not matching:
        print('해당 날짜에 확정된 수행 회차가 없어.')
        return
    for i, r in matching:
        print(f"{i}. {r['work_date']} {r['start_time']} / {r['minutes']}분")
    try:
        n = int(ask('수행 회차 번호', str(matching[0][0])))
        session = sessions[n-1] if any(i == n for i, _ in matching) else None
    except ValueError:
        session = None
    if session is None:
        print('잘못된 번호야.')
        return
    if action == '18':
        if yes('이 수행 회차를 삭제할까?'):
            db.execute('DELETE FROM work_sessions WHERE id=?', (session['id'],))
            db.commit()
            print('삭제 완료')
        return
    work_date = dateparse(ask('수행 날짜', session['work_date']))
    work_time = ask_time_edit('시작 시간', session['start_time'])
    if not work_time:
        return
    try:
        minutes = int(ask('수행 시간(분)', str(session['minutes'])))
    except ValueError:
        minutes = 0
    location = location_value(ask('장소', session['location']))
    fixed = int(yes('고정 일정인가?', bool(session['fixed'])))
    ok, reason = session_valid(work_date, work_time, minutes, todo['deadline'], todo['deadline_time'])
    if not ok:
        print('수정 불가:', reason)
        return
    conflict, conflict_reason = session_collision(work_date, work_time, minutes, location,
                                                   todo['id'], exclude_session_id=session['id'])
    if conflict:
        print(f"수정 불가: '{conflict['title']}'과 충돌해 ({conflict_reason}).")
        return
    db.execute('UPDATE work_sessions SET work_date=?,start_time=?,minutes=?,location=?,fixed=? WHERE id=?',
               (work_date, work_time, minutes, location, fixed, session['id']))
    db.commit()
    print('수행 회차 수정 완료')


def location_value(value):
    """장소 미상은 미정으로 통일한다. 좌표/거리 추정은 하지 않는다."""
    value = str(value or '').strip()
    return '' if value.lower() in ('미정', '없음', 'unknown', 'null', 'none') else value[:100]


def urgency(deadline):
    if not deadline:
        return '마감 없음'
    days = (date.fromisoformat(deadline) - korea_now().date()).days
    return '기한 지남' if days < 0 else '높음' if days <= 1 else '보통' if days <= 3 else '낮음'


def ollama_json(system_prompt, user_prompt):
    payload = {
        'model': MODEL,
        'stream': False,
        'format': 'json',
        'think': False,
        'options': {'temperature': 0},
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ],
    }
    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.load(response)
        return json.loads(result['message']['content'])
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f'AI 연결 실패: {exc}')
        print('Ollama가 실행 중인지, ollama run qwen3:4b가 되는지 확인해줘.')
    except (ValueError, KeyError, TypeError) as exc:
        print(f'AI 응답을 JSON으로 해석하지 못했어: {exc}')
    return None


def analyze(raw):
    today = korea_now().date()
    system = '''너는 한국어 TODO 관리 AI 에이전트다. 사용자의 요청을 TODO 데이터로 분석한다.
반드시 JSON 객체 하나만 반환하고 설명문/마크다운을 출력하지 마라.
필드: intent, title, content, domain, deadline, deadline_time, schedule_date, periodicity, rhythm, energy, minutes, notes, project, location, start_time, questions.
intent: create/update/complete/cancel/question 중 하나.
title: 짧고 구체적인 한국어 작업명.
content: 사용자 발언에서 확인된 작업 설명.
domain: Class Study(수업/과제), Careers(취업/포트폴리오/프로젝트), Lifestyle(생활), Relationship(인간관계) 중 하나.
deadline: 마감 날짜 YYYY-MM-DD 또는 빈 문자열.\ndeadline_time: 명시된 마감 시각 HH:MM 또는 빈 문자열.\nschedule_date: 사용자가 명시한 실제 수행 날짜 YYYY-MM-DD 또는 빈 문자열. 마감 날짜와 혼동하지 마라.
periodicity: TODO 자체의 반복 생성 규칙. 일회성/매일/매주/매년/비정기적 중 하나. "매일 작업", "매일 4시간"은 TODO 반복이 아니라 수행 패턴이므로 일회성으로 해석한다.
rhythm: 희망 수행 시간대/요일에 관한 자연어. "매일", "주 3회" 등의 수행 패턴도 여기에 기록하되 periodicity와 혼동하지 마라.
energy: 낮음/보통/높음, 확실하지 않으면 보통.
minutes: 사용자가 언급한 시간의 분 단위 숫자. "하루 4시간"은 240으로 추출하되 전체 시간이 아니라 하루 목표임을 rhythm에 기록한다. 없으면 0.
notes, project: 언급되지 않으면 빈 문자열.
location: 사용자가 명시한 실제 수행 장소 (예: 학교, 집, 도서관, 마트). 언급되지 않으면 빈 문자열. 절대 추측하지 마라.
start_time: 사용자가 명시한 수행 시작 시각을 HH:MM (24시간제)으로 반환. '오후 2시'는 14:00. 시간대만 있거나 언급되지 않으면 빈 문자열. 마감 시각과 수행 시각을 혼동하지 마라.
questions: 반드시 필요한 추가 정보가 있다면 한국어 질문 문자열 배열, 아니면 빈 배열.
복잡한 TODO인지 여부는 판단하지 않는다. 사용자가 세부사항을 설정할지 직접 선택한다.
실제 데이터베이스 수정/저장은 하지 않는다. 작업을 대신 수행하거나 해결책을 길게 설명하지 않는다.'''
    prompt = f'오늘 날짜: {today.isoformat()} ({"월화수목금토일"[today.weekday()]}요일)\n사용자 입력: {raw}'
    data = ollama_json(system, prompt)
    if not isinstance(data, dict):
        return None
    data['domain'] = data.get('domain') if data.get('domain') in DOMAINS else 'Lifestyle'
    data['periodicity'] = data.get('periodicity') if data.get('periodicity') in ('일회성', '매일', '매주', '매년', '비정기적') else '일회성'
    data['energy'] = data.get('energy') if data.get('energy') in ('낮음', '보통', '높음') else '보통'
    data['deadline'] = dateparse(data.get('deadline', ''))
    data['deadline_time'] = timeparse(data.get('deadline_time', ''))
    data['schedule_date'] = dateparse(data.get('schedule_date', ''))
    data['intent'] = data.get('intent') if data.get('intent') in ('create', 'update', 'complete', 'cancel', 'question') else 'create'
    try:
        data['minutes'] = max(0, int(data.get('minutes') or 0))
    except (ValueError, TypeError):
        data['minutes'] = 0
    for field in ('title', 'content', 'rhythm', 'notes', 'project', 'location'):
        data[field] = str(data.get(field) or '').strip()
    data['location'] = location_value(data['location'])
    data['start_time'] = timeparse(data.get('start_time', ''))
    return data


def compact_session_summary(todo, sessions):
    if not sessions:
        return '확정된 회차 없음'
    first, last = sessions[0]['work_date'], sessions[-1]['work_date']
    details = {(r['start_time'], int(r['minutes']), r['location'] or '', int(r['fixed'] or 0)) for r in sessions}
    if len(details) != 1:
        return f'{first} ~ {last} | 총 {len(sessions)}회 | 회차별 시간/장소 다름'
    st, mins, loc, fixed = next(iter(details))
    pattern = todo['work_pattern'] or '직접 지정'
    if pattern == '특정 요일':
        pattern = f"{todo['pattern_weekdays'] or '특정 요일'} 중 선택 날짜"
    elif pattern == '주 N회':
        pattern = f"주 {todo['weekly_count']}회"
    elif pattern not in ('매일',):
        pattern = '선택 날짜'
    return f'{first} ~ {last} | {pattern} {st} | {mins}분 | {loc or "장소 미정"} | 총 {len(sessions)}회 등록'


def show(todo, display_number=None):
    label = f'#{display_number}' if display_number is not None else f"ID:{todo['id']}"
    print(f"\n{label} {todo['title']} [{todo['progress']}]")
    deadline_display = f"{todo['deadline']} {todo['deadline_time'] or '23:59'}" if todo['deadline'] else '없음'
    print(f"  {todo['domain']} | {todo['storage']} | 마감: {deadline_display} | 긴급도: {urgency(todo['deadline'])}")
    print(f"  {todo['complexity']} | 세부관리: {'사용' if todo['detail'] else '미사용'} | 반복 주기: {todo['periodicity']}")
    print(f"  수행 패턴: {todo['work_pattern'] or 'AI 자동 분배'} | {duration_label(todo)}: {target_minutes(todo)}분")
    if todo['work_pattern']=='특정 요일': print(f"  수행 요일: {todo['pattern_weekdays'] or '미정'}")
    if todo['work_pattern']=='주 N회': print(f"  주간 횟수: {todo['weekly_count']}회")
    if todo['rhythm']: print(f"  희망 작업 시간대: {todo['rhythm']} (실제 수행 시간과 별도)")
    if not session_rows(todo['id']):
        print('  수행 일정: 확정된 회차 없음 (AI 추천 후 승인 필요)')
    print(f"  장소: {todo['location'] or '미정'} | 에너지: {todo['energy']} | Notes: {todo['notes']}")
    sessions = session_rows(todo['id'])
    if sessions:
        print(f'  수행 일정: {compact_session_summary(todo, sessions)}')
        print('  (각 날짜의 확정 회차는 DB에 저장되어 Quest Log에 반영됨)')
    for i, item in enumerate(json.loads(todo['subtasks'] or '[]'), 1):
        print(f"    {i}. {item['title']} [{item['progress']}]")


def active_todos(where='', params=()):
    query = 'SELECT * FROM todo WHERE canceled=0'
    if where:
        query += ' AND ' + where
    return db.execute(query + ' ORDER BY id', params).fetchall()


def select():
    rows = active_todos()
    if not rows:
        print('등록된 TODO 없음')
        return None
    print('\n[TODO 선택]')
    for index, todo in enumerate(rows, 1):
        print(f"{index}. {todo['title']} [{todo['progress']}]")
    try:
        number = int(ask('화면에 표시된 TODO 번호'))
    except ValueError:
        print('숫자를 입력해줘.')
        return None
    if not 1 <= number <= len(rows):
        print('존재하지 않는 번호야.')
        return None
    return rows[number - 1]


def save_subtasks(todo, subtasks):
    values = checklist_changes(todo, subtasks)
    db.execute("UPDATE todo SET subtasks=:subtasks, progress=:progress, detail=:detail, "
               "complexity=:complexity WHERE id=:id", values | {'id': todo['id']})
    db.commit()
    print(f"저장 완료! 전체 진행 상태: {values['progress']}")
    if not subtasks and todo['detail']:
        print('세부 작업이 0개야. 세부 관리 기능은 계속 활성화돼 있어.')


def choose_subtask(subtasks):
    if not subtasks:
        print('세부 작업이 없어.')
        return None
    for i, item in enumerate(subtasks, 1):
        print(f"{i}. {item['title']} [{item['progress']}]")
    try:
        index = int(ask('세부 작업 번호')) - 1
    except ValueError:
        print('숫자를 입력해줘.')
        return None
    if not 0 <= index < len(subtasks):
        print('존재하지 않는 번호야.')
        return None
    return index


def normalize_weekly_rhythm(value, previous=''):
    """주간 반복 일정의 요일을 유지하면서 시간 텍스트 오타를 수정한다."""
    value = (value or '').strip()
    # '월 오전 10시' 같은 축약 요일도 정규화한다.
    value = re.sub(r'(?<![가-힣])([월화수목금토일])(?=\s|,|$)', r'\1요일', value)
    # '30ㅂ분'처럼 숫자와 '분' 사이에 끼어든 자모 오타를 제거한다.
    value = re.sub(r'(\d+)\s*[ㄱ-ㅎㅏ-ㅣ]+(?=분)', r'\1', value)
    if any(day + '요일' in value for day in WEEKDAY_NAMES):
        return value
    previous_days = re.findall(r'[월화수목금토일]요일', previous or '')
    if previous_days:
        return ' '.join(dict.fromkeys(previous_days)) + ' ' + value
    return None


def update(todo):
    """단순 TODO에서는 세부 작업 메뉴를 숨기고 활성화만 제공."""
    while True:
        todo = db.execute('SELECT * FROM todo WHERE id=?', (todo['id'],)).fetchone()
        if todo['canceled']:
            return
        print(f"\n[TODO 수정] {todo['title']}")
        actions = [
            ('제목 수정', 'title'), ('마감 날짜 수정', 'deadline'),
            ('마감 시간 수정', 'deadline_time'), ('수행 회차 추가', 'session_add'),
            ('수행 회차 수정', 'session_edit'), ('수행 회차 삭제', 'session_delete'),
            ('장소 수정', 'location'), ('수행 시간 수정', 'duration_edit'),
            ('반복 주기 수정', 'periodicity'), ('수행 패턴 수정', 'pattern_edit'),
            ('희망 작업 시간대 수정', 'rhythm'), ('실제 수행 날짜·시작 시간 지정/수정', 'schedule_direct'),
            ('진행 상태 변경', 'progress'), ('Notes 수정', 'notes'),
            ('일정 고정/유동 변경', 'fixed'), ('AI 일정 다시 추천', 'replan'),
            ('TODO 취소', 'cancel')]
        if todo['detail']:
            actions += [('세부 작업 추가', 'sub_add'), ('세부 작업 수정', 'sub_edit'),
                        ('세부 작업 삭제', 'sub_delete'), ('세부 작업 완료/상태 변경', 'sub_status'),
                        ('세부 관리 비활성화', 'detail_off')]
        else:
            actions.append(('세부 관리 활성화', 'detail_on'))
        for index, (label, _) in enumerate(actions, 1):
            print(f'{index}. {label}')
        print('0. 돌아가기')
        answer = ask('수정 항목')
        if answer == '0':
            return
        if not answer.isdigit() or not 1 <= int(answer) <= len(actions):
            print('올바른 메뉴 번호를 선택해줘.')
            continue
        action = actions[int(answer)-1][1]
        if action == 'cancel':
            if yes('정말 TODO를 취소할까?'):
                db.execute('UPDATE todo SET canceled=1 WHERE id=?', (todo['id'],))
                db.commit()
                print('취소 완료')
                return
        elif action == 'detail_on':
            if yes('세부 관리를 활성화할까?', True):
                db.execute("UPDATE todo SET detail=1, complexity='복잡한 TODO' WHERE id=?", (todo['id'],))
                db.commit()
                print('세부 관리 활성화 완료')
        elif action == 'detail_off':
            if yes('세부 작업을 삭제하고 단순 TODO로 전환할까?'):
                db.execute("UPDATE todo SET detail=0, complexity='단순한 TODO', subtasks='[]' WHERE id=?", (todo['id'],))
                db.commit()
                print('단순 TODO로 전환 완료')
        elif action.startswith('sub_'):
            subtasks = json.loads(todo['subtasks'] or '[]')
            if action == 'sub_add':
                name = ask('새 세부 작업 이름')
                if name:
                    subtasks.append({'title':name, 'progress':'미진행'})
                    save_subtasks(todo, subtasks)
            else:
                index = choose_subtask(subtasks)
                if index is None:
                    continue
                if action == 'sub_delete':
                    if yes('이 세부 작업을 삭제할까?'):
                        subtasks.pop(index)
                        save_subtasks(todo, subtasks)
                elif action == 'sub_edit':
                    subtasks[index]['title'] = ask('새 이름', subtasks[index]['title'])
                    save_subtasks(todo, subtasks)
                elif action == 'sub_status':
                    state = ask('상태 (미진행/진행 중/완료)', '완료')
                    if state in STATES:
                        subtasks[index]['progress'] = state
                        save_subtasks(todo, subtasks)
                    else:
                        print('잘못된 상태')
        elif action.startswith('session_'):
            manage_sessions(todo, {'session_add':'16','session_edit':'17','session_delete':'18'}[action])
        elif action == 'schedule_direct':
            print('희망 시간대가 아니라 Quest Log에 표시될 실제 수행 회차를 수정해.')
            if todo['work_pattern'] in ('매일', '주 N회', '특정 요일') and yes('수행 패턴의 여러 날짜를 한 번에 등록할까?',True):
                register_actual_schedule(todo['id'])
            elif session_rows(todo['id']):
                manage_sessions(todo, '17')
            else:
                add_session(todo['id'], todo['deadline'], todo['deadline_time'],
                            todo['schedule_date'], todo['start_time'] or '10:00',
                            target_minutes(todo), todo['location'])
        elif action == 'replan':
            propose_schedule(todo['id'], replace=True)
        elif action == 'progress':
            state = ask('상태 (미진행/진행 중/완료)', todo['progress'])
            if state in STATES:
                db.execute('UPDATE todo SET progress=? WHERE id=?', (state, todo['id']))
                db.commit()
            else:
                print('잘못된 상태')
        elif action == 'fixed':
            fixed = yes('이 TODO를 고정 일정으로 설정할까?', bool(int(todo['fixed'] or 0)))
            db.execute('UPDATE todo SET fixed=? WHERE id=?', (int(fixed), todo['id']))
            db.commit()
            print('고정' if fixed else '유동', '일정으로 변경')
        elif action == 'pattern_edit':
            pattern, weekdays, count = configure_pattern(todo['work_pattern'], todo['pattern_weekdays'], todo['weekly_count'])
            mode, mins, daily = configure_duration(pattern, todo['minutes'], todo['daily_minutes'], todo['duration_mode'])
            with db:
                db.execute('UPDATE todo SET work_pattern=?,pattern_weekdays=?,weekly_count=?,duration_mode=?,minutes=?,daily_minutes=? WHERE id=?',
                           (pattern, weekdays, count, mode, mins, daily, todo['id']))
            # 패턴이 바뀌면 과거의 날짜 선택 규칙은 더 이상 유효하지 않다.
            if (pattern, weekdays) != (todo['work_pattern'], todo['pattern_weekdays']):
                db.execute('DELETE FROM selected_pattern_dates WHERE todo_id=?', (todo['id'],))
                db.commit()
            print('수행 패턴과 목표 시간이 변경됐어. 기존 확정 회차는 유지돼.')
            if yes('새 패턴에 해당하는 실제 수행 날짜·시각을 지금 등록할까?',True):
                register_actual_schedule(todo['id'])
        elif action == 'duration_edit':
            mode, mins, daily = configure_duration(todo['work_pattern'], todo['minutes'], todo['daily_minutes'], todo['duration_mode'])
            with db:
                db.execute('UPDATE todo SET minutes=?,daily_minutes=?,duration_mode=? WHERE id=?',
                           (mins,daily,mode,todo['id']))
            print('TODO의 수행 시간 목표를 수정했어.')
            if session_rows(todo['id']) and yes('이미 등록된 미래 수행 회차의 시간도 변경해서 Quest Log에 반영할까?', True):
                update_future_sessions(todo['id'], minutes=daily if mode=='daily' else mins)
            elif not session_rows(todo['id']) and todo['work_pattern'] in ('매일','주 N회','특정 요일'):
                if yes('Quest Log에 표시할 실제 수행 일정을 지금 생성할까?', True):
                    register_actual_schedule(todo['id'])
        elif action == 'periodicity':
            value = ask('반복 주기 (일회성/매일/매주/매년/비정기적)', todo['periodicity'])
            if value not in ('일회성','매일','매주','매년','비정기적'):
                print('지원하지 않는 반복 주기')
                continue
            db.execute('UPDATE todo SET periodicity=? WHERE id=?', (value, todo['id']))
            db.commit()
            print('반복 주기 변경 완료. 희망 작업 시간과 확정된 수행 회차는 유지했어.')
        elif action == 'rhythm':
            old = todo['rhythm'] or ''
            value = ask('희망 작업 시간대 (예: 오전 10시 30분 / 저녁 / 없음)', old)
            # 희망 시간대는 반복 주기나 요일과 독립. 정확한 시간 표현이면 정규화.
            parsed = timeparse(value)
            if parsed:
                if not yes(f'{parsed}을 희망 시간으로 저장할까?', True):
                    continue
                value = parsed
            elif value and value not in ('저녁', '오전', '오후', '아침', '밤', '없음'):
                result = ollama_json('희망 작업 시각을 HH:MM으로 해석해 JSON {"time":"HH:MM"}만 출력. 모호하면 빈 문자열.', value)
                ai_time = timeparse(result.get('time','')) if isinstance(result,dict) else ''
                if ai_time and yes(f'{ai_time}으로 해석했어. 저장할까?', True):
                    value = ai_time
                elif ai_time:
                    continue
                else:
                    print('희망 시간대를 텍스트로 저장할게. 확정된 수행 시간은 별도 메뉴에서 수정해.')
            if value == '없음':
                value = ''
            db.execute('UPDATE todo SET rhythm=? WHERE id=?', (value, todo['id']))
            db.commit()
            print(f'희망 작업 시간대 변경 완료: {value or "없음"}')
            if parsed_time := timeparse(value):
                if session_rows(todo['id']) and yes('미래 수행 회차의 실제 시작 시간도 이 시간으로 변경할까?', True):
                    update_future_sessions(todo['id'], start_time=parsed_time)
                elif not session_rows(todo['id']) and todo['work_pattern'] in ('매일','주 N회','특정 요일'):
                    if yes('이 시간으로 수행 일정을 생성해 Quest Log에 반영할까?', True):
                        register_actual_schedule(todo['id'], suggested_time=parsed_time)
        else:
            old = todo[action]
            value = ask('새 값', old or '')
            if action == 'deadline':
                value = dateparse(value)
                if not value:
                    print('날짜를 확인해줘.')
                    continue
            elif action == 'deadline_time':
                value = timeparse(value)
                if not value:
                    print('시간을 확인해줘.')
                    continue
            elif action == 'minutes':
                try:
                    value = int(value)
                    if value < 1: raise ValueError
                except ValueError:
                    print('1분 이상의 숫자를 입력해줘.')
                    continue
            elif action == 'location':
                value = location_value(value)
            if action in ('deadline','deadline_time'):
                deadline = value if action == 'deadline' else todo['deadline']
                cutoff = value if action == 'deadline_time' else todo['deadline_time']
                sessions = session_rows(todo['id'])
                invalid = [x for x in sessions if not session_valid(x['work_date'],x['start_time'],x['minutes'],deadline,cutoff)[0]]
                if invalid:
                    print('이미 등록된 수행 회차가 새 마감 시각을 넘어서 변경할 수 없어.')
                    continue
            db.execute(f'UPDATE todo SET {action}=? WHERE id=?',(value,todo['id']))
            db.commit()
            print(f'수정 완료: {old or "미정"} → {value or "미정"}')
            if action == 'location':
                if session_rows(todo['id']) and yes('이미 등록된 미래 수행 회차의 장소도 바꿔 Quest Log에 반영할까?', True):
                    update_future_sessions(todo['id'], location=value)
                elif not session_rows(todo['id']) and todo['work_pattern'] in ('매일','주 N회','특정 요일'):
                    if yes('아직 수행 회차가 없어. 지금 생성해서 Quest Log에 등록할까?', True):
                        register_actual_schedule(todo['id'])



def infer_pattern(raw, rhythm=''):
    text = raw + ' ' + (rhythm or '')
    if '매일' in text or '하루' in text or '날마다' in text: return '매일'
    if re.search(r'주\s*\d+\s*회', text): return '주 N회'
    if re.search(r'[월화수목금토일]요일', text): return '특정 요일'
    return 'AI 자동 분배'


def is_pattern_only(text):
    return bool(re.fullmatch(r'\s*(매일|하루|주\s*\d+회|[월화수목금토일]요일)\s*', text or ''))


def parse_weekdays(value):
    """'토요일'을 토/일 두 요일로 오인하지 않도록 전체 요일 토큰을 우선 인식."""
    value = (value or '').strip()
    full = re.findall(r'[월화수목금토일]요일', value)
    remainder = re.sub(r'[월화수목금토일]요일', ' ', value)
    short = re.findall(r'[월화수목금토일]', remainder)
    chosen = {token[0] for token in full} | set(short)
    return ''.join(day for day in WEEKDAY_NAMES if day in chosen)


def configure_pattern(default='AI 자동 분배', old_weekdays='', old_count=0):
    print('\n[수행 패턴] 1 매일 | 2 특정 요일 | 3 주 N회 | 4 AI 자동 분배 | 5 직접 지정')
    default_number = str(PATTERNS.index(default)+1) if default in PATTERNS else '4'
    number = ask('패턴 선택', default_number)
    pattern = PATTERNS[int(number)-1] if number.isdigit() and 1 <= int(number) <= 5 else PATTERNS[int(default_number)-1]
    weekdays = old_weekdays or ''
    count = int(old_count or 0)
    if pattern == '특정 요일':
        while True:
            value = ask('요일 입력 (예: 월수금 또는 월요일 수요일)', weekdays or '월수금')
            parsed = parse_weekdays(value)
            if parsed:
                weekdays = parsed
                break
            print('요일을 하나 이상 선택해줘.')
    elif pattern == '주 N회':
        while True:
            value = ask('주당 수행 횟수 (1~7)', str(count or 3))
            if value.isdigit() and 1 <= int(value) <= 7:
                count = int(value)
                break
            print('1~7 사이 숫자를 입력해줘.')
    return pattern, weekdays if pattern == '특정 요일' else '', count if pattern == '주 N회' else 0


def configure_duration(pattern, minutes=60, daily_minutes=0, old_mode='total'):
    """패턴이 시간의 의미를 결정한다. 중복된 시간 유형 선택 메뉴는 사용하지 않는다."""
    if pattern in ('매일', '특정 요일', '주 N회'):
        current = max(1, int(daily_minutes or minutes or 60))
        while True:
            raw = ask('하루 목표 수행 시간(분)' if pattern != '주 N회' else '1회 목표 수행 시간(분)', str(current))
            if raw.isdigit() and int(raw) > 0:
                return 'daily', int(minutes or 60), int(raw)
            print('1분 이상 입력해줘.')
    if pattern == '직접 지정':
        print('직접 지정은 각 수행 회차를 등록할 때 시간을 입력해.')
        return 'session', int(minutes or 60), int(daily_minutes or 0)
    current = max(1, int(minutes or 60))
    while True:
        raw = ask('전체 예상 소요 시간(분)', str(current))
        if raw.isdigit() and int(raw) > 0:
            return 'total', int(raw), int(daily_minutes or 0)
        print('1분 이상 입력해줘.')


def target_minutes(todo):
    """등록·수정·추천·표시에서 공통으로 사용하는 수행 시간."""
    pattern = todo['work_pattern'] or 'AI 자동 분배'
    if pattern in ('매일', '특정 요일', '주 N회'):
        return max(1, int(todo['daily_minutes'] or todo['minutes'] or 60))
    return max(1, int(todo['minutes'] or 60))


def duration_label(todo):
    pattern = todo['work_pattern'] or 'AI 자동 분배'
    if pattern == '주 N회':
        return '1회 목표'
    if pattern in ('매일', '특정 요일'):
        return '하루 목표'
    if pattern == '직접 지정':
        return '회차별 직접 입력 (기본값)'
    return '전체 예상'

def create():
    raw = ask('할 일을 자연어로 입력해줘')
    if not raw:
        return
    print('AI가 자연어를 분석하는 중...')
    data = analyze(raw)
    if data is None:
        print('AI 분석 실패. Ollama 상태를 확인해줘.')
        return
    if data['intent'] in ('update','complete','cancel'):
        print('기존 TODO 변경 요청이야. 수정할 TODO를 선택해줘.')
        todo = select()
        if todo: update(todo)
        return
    if data['intent'] == 'question' and not yes('TODO로 등록할까?'):
        return
    print(f"\nAI 분석: {data['title']} | {data['domain']} | 마감 {data['deadline'] or '없음'} {data['deadline_time'] or ''}")
    title = ask('제목 (AI 제안)', data['title'] or raw)
    content = ask('내용 (AI 제안)', data['content'])
    domain = ask('도메인 (Class Study/Careers/Relationship/Lifestyle)',data['domain'])
    if domain not in DOMAINS: domain=data['domain']
    deadline = dateparse(ask('마감 날짜 (없으면 비워둠)',data['deadline']))
    deadline_time = timeparse(ask('마감 시각',data['deadline_time'] or '23:59')) if deadline else ''
    periodicity = ask('반복 주기 (일회성/매일/매주/매년/비정기적)',data['periodicity'])
    if periodicity not in ('일회성','매일','매주','매년','비정기적'):
        periodicity='일회성'
    rhythm = data['rhythm']
    if periodicity == '매주':
        print('참고: 반복 주기 매주는 TODO 자체가 매주 반복된다는 뜻이야.')
    initial_pattern = infer_pattern(raw, rhythm)
    pattern, pattern_weekdays, weekly_count = configure_pattern(initial_pattern)
    rhythm = ask('선호 작업 시간대 (예: 저녁 7시, 없으면 Enter)', rhythm if not is_pattern_only(rhythm) else '')
    location = location_value(ask('수행 장소 (없으면 Enter)',data['location']))
    energy = ask('에너지 (낮음/보통/높음)',data['energy'])
    if energy not in ('낮음','보통','높음'): energy='보통'
    initial_mode = 'daily' if pattern in ('매일','특정 요일','주 N회') else 'total'
    minutes, daily_minutes = (int(data['minutes'] or 60), int(data['minutes'] or 60))
    duration_mode, minutes, daily_minutes = configure_duration(pattern, minutes, daily_minutes, initial_mode)
    fixed = int(yes('변경할 수 없는 고정 일정인가? (수업/예약 등)',False))
    start_time = data['start_time']
    if fixed:
        start_time = timeparse(ask('고정 시작 시간',start_time or '14:00'))
        if not start_time:
            print('시작 시간을 확인해줘.'); return
    detail = yes('이 TODO의 세부사항을 설정하시겠습니까?')
    subtasks=[]
    if detail:
        print('세부 작업을 입력해줘. 빈 줄이면 종료.')
        while True:
            name=ask('세부 작업')
            if not name: break
            subtasks.append({'title':name,'progress':'미진행'})
    notes=ask('Notes',data['notes'])
    project=ask('프로젝트 이름',data['project'])
    storage=f'Projects / {project}' if project else 'Portfolio / Careers' if domain=='Careers' else 'Weekly Timetable'
    print(f"\n[저장 전 확인] {title} | {domain} | 마감 {deadline or '없음'} {deadline_time}")
    print(f"장소: {location or '미정'} | 반복 주기: {periodicity} | 수행 패턴: {pattern} | {'고정' if fixed else '유동'} | 세부 관리: {'사용' if detail else '미사용'}")
    print(f"수행 시간: {'1회 목표' if pattern == '주 N회' else '하루 목표' if duration_mode == 'daily' else '전체 예상' if duration_mode == 'total' else '회차별 등록 시 지정'} {str(daily_minutes if duration_mode == 'daily' else minutes) + '분' if duration_mode != 'session' else ''}")
    if not yes('이 TODO를 등록할까?',True): return
    cur=db.execute("""INSERT INTO todo(title,content,domain,deadline,periodicity,rhythm,progress,complexity,detail,subtasks,notes,energy,minutes,project,storage,location,start_time,deadline_time,schedule_date,fixed)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
      (title,content,domain,deadline,periodicity,rhythm,'미진행',
       '복잡한 TODO' if detail else '단순한 TODO',int(detail),
       json.dumps(subtasks,ensure_ascii=False),notes,energy,minutes,project,storage,
       location,start_time,deadline_time,'',fixed))
    todo_id=cur.lastrowid
    db.execute('UPDATE todo SET work_pattern=?,daily_minutes=?,weekly_count=?,pattern_weekdays=?,duration_mode=? WHERE id=?',
               (pattern,daily_minutes,weekly_count,pattern_weekdays,duration_mode,todo_id))
    db.commit()
    print('TODO 저장 완료!')
    # 모든 TODO의 실제 수행 날짜·시각은 work_sessions에 저장해야 Quest Log에 반영된다.
    # AI가 자연어에서 수행 일시를 추출했다면 패턴/고정 여부와 관계없이 먼저 확인한다.
    extracted_date=data['schedule_date']
    extracted_time=data['start_time']
    if extracted_date and extracted_time:
        print(f'입력에서 실제 수행 일시를 찾았어: {extracted_date} {extracted_time}')
        if yes('이 수행 일시를 확정해서 Quest Log에 등록할까?',True):
            if pattern in ('특정 요일', '매일', '주 N회'):
                print('반복 수행 패턴에 맞춰 마감일까지의 실제 날짜들을 등록할게.')
                register_actual_schedule(todo_id,extracted_date,extracted_time)
            else:
                # AI가 추출한 일시는 저장 전에 사용자에게 한 번 더 확인받는다.
                add_session(todo_id,deadline,deadline_time,extracted_date,extracted_time,
                            target_minutes(db.execute('SELECT * FROM todo WHERE id=?',(todo_id,)).fetchone()),location)
    else:
        print('수행 패턴/희망 시간만으로는 실제 수행 시각이 확정되지 않아.')
        if yes('수행 패턴대로 실제 날짜·시간을 생성하고 Quest Log에 등록할까?', pattern in ('매일','주 N회','특정 요일','직접 지정') or bool(fixed)):
            register_actual_schedule(todo_id,extracted_date,extracted_time or start_time)
        elif pattern!='직접 지정' and not fixed and yes('AI가 수행 일정을 추천하도록 할까? (승인해야 DB에 저장)',True):
            propose_schedule(todo_id)
        else:
            print('수행 일정 미확정. 나중에 수정 메뉴에서 실제 수행 회차를 등록해줘.')
    print('등록 완료!')
    show(db.execute('SELECT * FROM todo WHERE id=?',(todo_id,)).fetchone(),len(active_todos()))


# ---------- AI 제안 + 결정론적 검증 스케줄러 ----------
def hhmm_to_int(value):
    return int(value[:2])*60+int(value[3:])


def int_to_hhmm(value):
    return f'{value//60:02d}:{value%60:02d}'


def get_travel_minutes(origin, destination):
    if not origin or not destination or origin==destination:
        return 0
    row=db.execute('SELECT minutes FROM travel_times WHERE origin=? AND destination=?',
                   (origin,destination)).fetchone()
    if row:
        return int(row['minutes'])
    print(f'이동 시간 미등록: {origin} → {destination}')
    raw=ask('예상 이동 시간(분, 모르면 Enter)')
    if raw.isdigit() and 0<=int(raw)<=1440:
        db.execute('INSERT OR REPLACE INTO travel_times VALUES (?,?,?)',(origin,destination,int(raw)))
        db.commit()
        return int(raw)
    print('이동 시간은 알 수 없으므로 0분으로 계산하되, 결과에 확인 필요 표시해.')
    return 0


def occupied_sessions(exclude_todo=None):
    rows=db.execute("""SELECT s.*, t.title, t.domain, t.deadline, t.deadline_time,
                      t.periodicity, t.rhythm, t.canceled, t.progress, t.fixed AS todo_fixed
                      FROM work_sessions s JOIN todo t ON s.todo_id=t.id
                      WHERE t.canceled=0 AND t.progress!='완료' """).fetchall()
    result=[]
    for row in rows:
        if exclude_todo is not None and row['todo_id']==exclude_todo:
            continue
        result.append({'date':row['work_date'],'start':hhmm_to_int(row['start_time']),
                       'end':hhmm_to_int(row['start_time'])+int(row['minutes']),
                       'location':row['location'] or '', 'domain':row['domain'],
                       'title':row['title'],'todo_id':row['todo_id'],
                       'fixed':bool(row['fixed'] or row['todo_fixed'])})
    # 반복 일정은 명시된 시작 시간이 있는 경우에만 해당 날짜의 예약 시간으로 취급한다.
    repeat_rows=active_todos()
    return result, repeat_rows


def recurring_blocks(day, repeat_rows, exclude_todo):
    blocks=[]
    for todo in repeat_rows:
        if todo['id']==exclude_todo or todo['progress']=='완료':
            continue
        if session_rows(todo['id']):
            continue  # 수행 회차가 존재하면 중복 가상 블록을 생성하지 않는다.
        period=todo['periodicity']
        if period=='매일' or (period=='매주' and any(
            name+'요일' in (todo['rhythm'] or '') and day.weekday()==i
            for i,name in enumerate('월화수목금토일'))):
            if todo['start_time']:
                st=hhmm_to_int(todo['start_time'])
                blocks.append({'date':str(day),'start':st,'end':st+int(todo['minutes'] or 30),
                               'location':todo['location'] or '', 'domain':todo['domain'],
                               'title':todo['title'],'todo_id':todo['id'],
                               'fixed':bool(todo['fixed'])})
    return blocks


def collision(candidate, occupied, include_lower=True):
    """같은 날 작업/이동 시간을 포함해 충돌 검출."""
    d, start, end, loc = candidate['date'],candidate['start'],candidate['end'],candidate['location']
    for other in occupied:
        if other['date']!=d: continue
        if not include_lower and DOMAIN_PRIORITY.get(other['domain'],4)>DOMAIN_PRIORITY.get(candidate['domain'],4) and not other['fixed']:
            continue
        before = end<=other['start']
        after = start>=other['end']
        if not before and not after:
            return other, '시간 겹침'
        if loc and other['location'] and loc!=other['location']:
            # 이미 등록된 이동 시간만 사용. 미등록 구간은 사용자에게 확인받는다.
            travel=get_travel_minutes(loc,other['location']) if before else get_travel_minutes(other['location'],loc)
            if before and end+travel>other['start']:
                return other, f'이동 {travel}분 부족'
            if after and other['end']+travel>start:
                return other, f'이동 {travel}분 부족'
    return None,None


def scheduling_days(todo, now, cutoff, horizon_days=None):
    """시작일~마감일의 수행 패턴 해당 날짜를 반환한다."""
    pattern = todo['work_pattern'] or 'AI 자동 분배'
    end = cutoff.date() if horizon_days is None else min(cutoff.date(), now.date()+timedelta(days=horizon_days-1))
    start = max(now.date(), date.fromisoformat(todo['schedule_date'])) if todo['schedule_date'] else now.date()
    days = [start+timedelta(days=i) for i in range(max(0,(end-start).days+1))]
    if pattern=='특정 요일':
        selected=todo['pattern_weekdays'] or ''
        days=[d for d in days if WEEKDAY_NAMES[d.weekday()] in selected]
    elif pattern=='주 N회':
        count=max(1,min(7,int(todo['weekly_count'] or 3)))
        # 주당 횟수는 월요일~일요일 ISO 주 단위로 배정한다.
        chosen=[]
        byweek={}
        for day in days:
            week=day.isocalendar()[:2]
            byweek.setdefault(week,[]).append(day)
        for week, group in byweek.items():
            if len(group)<=count:
                chosen.extend(group)
            else:
                indexes=[round(i*(len(group)-1)/(count-1)) for i in range(count)] if count>1 else [0]
                chosen.extend(group[i] for i in sorted(set(indexes)))
        days=chosen
    return days


def suggest_sessions(todo, preference='', replace=False, selected_dates=None):
    now=korea_now().replace(tzinfo=None)
    deadline=todo['deadline'] or str(now.date()+timedelta(days=7))
    cutoff=datetime.strptime(deadline+' '+(todo['deadline_time'] or '23:59'),'%Y-%m-%d %H:%M')
    if cutoff<=now:
        return [],['마감 시각이 이미 지났어.'],0
    pattern=todo['work_pattern'] or 'AI 자동 분배'
    if pattern=='직접 지정':
        return [],['직접 지정 패턴은 수행 회차를 직접 입력해야 해.'],0
    days=scheduling_days(todo,now,cutoff)
    if selected_dates is not None:
        days=[d for d in days if str(d) in selected_dates]
    if not days:
        return [],['선택한 기간에 수행 가능한 요일이 없어.'],0
    ai=ollama_json("""한국어 일정 선호를 분석한다. JSON만 출력:
    {"preferred_start":"19:00","preferred_end":"22:00","avoid_weekdays":[],"preferred_weekdays":[],"max_chunk_minutes":120}
    요일은 월/화/수/목/금/토/일. 기본값 19:00~22:00, 최대 단위 120분.""",
    f"사용자 선호: {preference or todo['rhythm'] or '별도 선호 없음'}")
    ai=ai if isinstance(ai,dict) else {}
    preferred_start=timeparse(ai.get('preferred_start')) or '19:00'
    preferred_end=timeparse(ai.get('preferred_end')) or '22:00'
    try: max_chunk=max(30,min(240,int(ai.get('max_chunk_minutes',120))))
    except (TypeError,ValueError): max_chunk=120
    avoid=ai.get('avoid_weekdays') if isinstance(ai.get('avoid_weekdays'),list) else []
    preferred=ai.get('preferred_weekdays') if isinstance(ai.get('preferred_weekdays'),list) else []
    occupied,repeats=occupied_sessions()
    if replace:
        occupied=[x for x in occupied if x['todo_id']!=todo['id'] or x['fixed'] or (selected_dates is not None and x['date'] not in selected_dates)]
    # 등록된 같은 TODO 회차가 있으면 하루 목표에서 이미 수행할 시간을 차감한다.
    same_fixed={}
    for s in session_rows(todo['id']):
        if replace and not s['fixed'] and (selected_dates is None or s['work_date'] in selected_dates): continue
        same_fixed[s['work_date']]=same_fixed.get(s['work_date'],0)+int(s['minutes'])
    plans=[];warnings=[]
    daily_mode=pattern in ('매일', '특정 요일', '주 N회')
    target=target_minutes(todo)
    if not daily_mode:
        already=sum(int(s['minutes']) for s in session_rows(todo['id']) if not replace or s['fixed'])
        target=max(0,target-already)
    if daily_mode:
        # 하루 목표는 매일(또는 선택 요일)마다 별도로 계산한다.
        targets={str(d):max(0,target-same_fixed.get(str(d),0)) for d in days}
    else:
        targets={str(d):0 for d in days}
        remaining=target
        # 일회성 작업은 마감 전 며칠에 나눠 배분하되 7일 창 안에서만 추천.
        for d in days:
            if remaining<=0:break
            part=min(remaining,max_chunk*2)
            targets[str(d)]=part
            remaining-=part
        if remaining:
            # 여유 있는 날짜에 나머지를 재분배
            for d in days:
                if remaining<=0:break
                add=min(remaining,max_chunk*2)
                targets[str(d)]+=add;remaining-=add
    days.sort(key=lambda d:(0 if WEEKDAY_NAMES[d.weekday()] in preferred else 1,d))
    for day in days:
        name=WEEKDAY_NAMES[day.weekday()]
        needed=targets[str(day)]
        if needed<=0:continue
        if name in avoid:
            warnings.append(f'{day}({name})은 제외 요청으로 {needed}분 미배정')
            continue
        pref_lo=hhmm_to_int(preferred_start);pref_hi=hhmm_to_int(preferred_end)
        windows=[(pref_lo,pref_hi),(9*60,12*60),(13*60,18*60),(18*60,23*60)]
        if pref_hi<=pref_lo: windows=windows[1:]
        blocks=occupied+recurring_blocks(day,repeats,todo['id'])+plans
        for lo,hi in windows:
            if needed<=0:break
            for st in range(max(9*60,lo),min(23*60,hi),15):
                if needed<=0:break
                if day==now.date() and st < now.hour*60+now.minute+15:continue
                length=min(max_chunk,needed,hi-st)
                if length<=0:continue
                end=st+length
                if datetime.combine(day,time(st//60,st%60))+timedelta(minutes=length)>cutoff:continue
                candidate={'date':str(day),'start':st,'end':end,'location':todo['location'] or '',
                           'domain':todo['domain'],'title':todo['title'],'todo_id':todo['id'],'fixed':False}
                other,reason=collision(candidate,blocks)
                if other:continue
                plans.append(candidate);blocks.append(candidate);needed-=length
        if needed:
            warnings.append(f'{day} 목표 중 {needed}분을 배정하지 못했어.')
    plans.sort(key=lambda x:(x['date'],x['start']))
    planned=sum(x['end']-x['start'] for x in plans)
    total_required=sum(targets.values())
    if planned<total_required and not warnings: warnings.append(f'{total_required-planned}분 미배정')
    return plans,warnings,total_required


def propose_schedule(todo_id, replace=False):
    todo=db.execute('SELECT * FROM todo WHERE id=?',(todo_id,)).fetchone()
    if not todo:return
    if todo['fixed']:
        print('고정 TODO는 AI가 임의로 재배치하지 않아. 수행 회차를 직접 등록해줘.')
        return
    if todo['work_pattern']=='직접 지정':
        print('직접 지정 패턴이야. 수행 회차를 직접 입력해줘.')
        add_session(todo_id,todo['deadline'],todo['deadline_time'],default_minutes=target_minutes(todo),default_location=todo['location'])
        return
    print('\n🤖 수행 패턴·기존 일정·우선순위를 반영해 마감일까지 추천할게.')
    selected_dates = None
    if todo['work_pattern'] == '특정 요일':
        now = korea_now().replace(tzinfo=None)
        deadline = todo['deadline'] or str(now.date()+timedelta(days=30))
        cutoff = datetime.strptime(deadline+' '+(todo['deadline_time'] or '23:59'), '%Y-%m-%d %H:%M')
        available = scheduling_days(todo, now, cutoff)
        if not available:
            print('시작일~마감일에 선택한 요일이 없어.'); return
        print('\n[Quest Log에 등록할 실제 수행 날짜 선택]')
        for i, d in enumerate(available, 1):
            print(f' {i}. {d} {weekday_label(str(d))}')
        while True:
            raw = ask('번호 선택 (예: 1,3 / 전체 / 0 취소)', '전체').strip()
            if raw == '0': return
            if raw in ('전체', 'all', '*'):
                selected_dates = {str(d) for d in available}
                break
            try:
                indexes = {int(x) for x in re.split(r'[,\s]+', raw) if x}
            except ValueError:
                indexes = set()
            if indexes and all(1 <= n <= len(available) for n in indexes):
                selected_dates = {str(available[n-1]) for n in indexes}
                break
            print('표시된 번호만 쉼표로 구분해 입력해줘.')
        print(f'선택한 {len(selected_dates)}개 날짜만 추천 및 승인 대상으로 사용할게.')
    preference=ask('선호 시간/피할 요일 (자연어, 없으면 Enter)',todo['rhythm'] or '')
    while True:
        plans,warnings,required=suggest_sessions(todo,preference,replace,selected_dates)
        print('\n[AI 보조 일정 추천 | 승인 전]')
        print(f"패턴: {todo['work_pattern']} | {duration_label(todo)}: {target_minutes(todo)}분")
        for i,x in enumerate(plans,1):
            print(f" {i}. {x['date']} {weekday_label(x['date'])} {int_to_hhmm(x['start'])}~{int_to_hhmm(x['end'])} | {x['end']-x['start']}분 | 📍 {x['location'] or '미정'}")
        for w in warnings:print('⚠️',w)
        if not plans:print('추천 가능한 시간이 없어. 기존 일정과 마감을 확인해줘.')
        print('1 승인 후 저장 | 2 자연어로 다시 추천 | 3 회차 직접 입력 | 4 후순위 일정 시간 재설정 | 0 취소')
        choice=ask('선택','1' if plans and not warnings else '2')
        if choice=='0':return
        if choice=='2':
            preference=ask('수정 요청 (예: 화요일 제외, 저녁 8시 이후)')
            if not preference:return
            continue
        if choice=='4':
            lower=[t for t in active_todos() if t['id']!=todo_id and priority(t)>priority(todo)
                   and t['progress']!='완료' and not int(t['fixed'] or 0)
                   and any(not ss['fixed'] for ss in session_rows(t['id']))]
            if not lower:
                print('수정 가능한 후순위 유동 일정이 없어.')
                continue
            for i,t in enumerate(lower,1):print(f" {i}. {t['title']} | {t['domain']}")
            n=ask('재설정할 TODO 번호 (0 취소)')
            if n.isdigit() and 1<=int(n)<=len(lower):manage_sessions(lower[int(n)-1],'17')
            continue
        if choice=='3':
            add_session(todo_id,todo['deadline'],todo['deadline_time'],default_minutes=min(120,required or 60),default_location=todo['location'])
            return
        if choice!='1':continue
        if not plans:
            print('저장할 수행 회차가 없어.')
            continue
        if warnings and not yes('목표 시간을 다 확보하지 못했어. 일부 일정만 저장할까?'):
            continue
        # 저장 직전 최신 일정과 다시 비교, 충돌 시 저장 거부
        now=korea_now().replace(tzinfo=None)
        occupied,repeats=occupied_sessions()
        if replace:occupied=[x for x in occupied if x['todo_id']!=todo_id or x['fixed'] or (selected_dates is not None and x['date'] not in selected_dates)]
        failed=False
        for x in plans:
            if datetime.strptime(x['date']+' '+int_to_hhmm(x['start']),'%Y-%m-%d %H:%M')<now:
                print('추천 시간이 이미 지났어. 다시 추천해줘.');failed=True;break
            other,reason=collision(x,occupied+recurring_blocks(date.fromisoformat(x['date']),repeats,todo_id))
            if other:
                print('기존 일정과 충돌:',other['title'],reason);failed=True;break
        if failed:continue
        with db:
            if replace:
                if selected_dates is None:
                    db.execute('DELETE FROM work_sessions WHERE todo_id=? AND fixed=0',(todo_id,))
                else:
                    for d in selected_dates:
                        db.execute('DELETE FROM work_sessions WHERE todo_id=? AND fixed=0 AND work_date=?',(todo_id,d))
            if selected_dates is not None:
                db.execute('DELETE FROM selected_pattern_dates WHERE todo_id=?',(todo_id,))
                for d in sorted(selected_dates):
                    db.execute('INSERT INTO selected_pattern_dates(todo_id,work_date) VALUES(?,?)',(todo_id,d))
            for x in plans:
                db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,0)',
                           (todo_id,x['date'],int_to_hhmm(x['start']),x['end']-x['start'],x['location']))
        print(f'✅ {len(plans)}개 수행 회차를 저장했어.')
        return

def quest():
    # 저장된 TODO를 Ollama에 전달해 하루 퀘스트 순서를 추천한다.
    target = dateparse(ask('퀘스트 날짜 (오늘/내일/YYYY-MM-DD)', '오늘'))
    if not target:
        print('날짜를 인식하지 못했어')
        return

    target_date = date.fromisoformat(target)
    rows = db.execute("SELECT * FROM todo WHERE canceled=0 AND progress!='완료' ORDER BY id").fetchall()
    if not rows:
        print('진행할 TODO가 없어. 먼저 TODO를 등록해줘.')
        return

    # 구버전에서 패턴만 저장하고 실제 수행 회차를 생성하지 않은 TODO 복구.
    # 등록 전 사용자 승인을 받고 work_sessions에 날짜별로 저장한다.
    for item in rows:
        if (item['work_pattern'] in ('매일', '주 N회', '특정 요일')
                and not session_rows(item['id'])
                and (not item['deadline'] or item['deadline'] >= str(korea_now().date()))):
            if yes(f"'{item['title']}'은 수행 패턴만 있고 확정 회차가 없어. 지금 Quest Log용 일정을 등록할까?", True):
                register_actual_schedule(item['id'])

    candidates = []
    pending = []  # 실제 수행 회차가 전혀 없는 미승인 TODO만 표시
    for todo in rows:
        deadline = todo['deadline'] or ''
        periodicity = todo['periodicity'] or '일회성'
        rhythm = todo['rhythm'] or ''
        daily = periodicity == '매일' or todo['work_pattern'] == '매일'
        pattern_weekly = (todo['work_pattern'] == '특정 요일' and
                          WEEKDAY_NAMES[target_date.weekday()] in (todo['pattern_weekdays'] or ''))
        pattern_nweekly = (todo['work_pattern'] == '주 N회')
        pattern_due = (todo['work_pattern'] == '매일' or pattern_weekly)
        # 날짜를 명시적으로 선택한 TODO는 선택하지 않은 요일에 대기 퀘스트를 표시하지 않는다.
        if todo['work_pattern'] == '특정 요일':
            chosen = db.execute('SELECT work_date FROM selected_pattern_dates WHERE todo_id=?', (todo['id'],)).fetchall()
            if chosen:
                pattern_due = pattern_due and target in {r['work_date'] for r in chosen}
        if todo['schedule_date'] and target < todo['schedule_date']:
            pattern_due = False
        if todo['deadline'] and todo['deadline'] < target:
            pattern_due = False
        weekly = periodicity == '매주' and any(
            day + '요일' in rhythm and target_date.weekday() == i
            for i, day in enumerate('월화수목금토일'))
        yearly = periodicity == '매년' and bool(deadline) and deadline[5:] == target[5:]
        sessions = session_rows(todo['id'])
        today_sessions = [session for session in sessions if session['work_date'] == target]
        # 승인 대기는 실제 수행 회차가 단 한 건도 없을 때만 표시한다.
        # 이미 미래 회차를 저장한 TODO의 제외된 날짜(예: 오늘 지난 시간)는 대기가 아니다.
        if pattern_due and not sessions and target_date >= korea_now().date():
            pending.append(todo)
        due = periodicity not in ('매일', '매주', '매년') and not sessions and not pattern_due and (
            todo['schedule_date'] == target if todo['schedule_date'] else bool(deadline) and deadline <= target)
        flexible = not deadline and not todo['schedule_date'] and not sessions and periodicity in ('일회성', '비정기적')
        # '주 N회'는 요일을 확정하지 않으므로 승인된 회차만 퀘스트에 포함한다.
        # 수행 패턴만으로 실제 시간을 확정하지 않는다. 승인된 회차만 퀘스트 시간표에 포함.
        if (periodicity == '매일' and todo['work_pattern'] not in ('매일','특정 요일','주 N회')) or weekly or yearly or due or flexible or today_sessions:
            selected_sessions = today_sessions if today_sessions else [None]
            if not today_sessions and not (weekly or yearly or due or flexible or periodicity == '매일'):
                continue
            for session in selected_sessions:
                # 세션별 고유 ID를 사용해 같은 TODO의 여러 수행 회차도 각각 취급한다.
                unique_id = f"s{session['id']}" if session else f"t{todo['id']}"
                candidates.append({
                    'id': unique_id, 'todo_id': todo['id'],
                    'session_id': session['id'] if session else None,
                    'fixed': int((session['fixed'] or todo['fixed']) if session else (todo['fixed'] or 0)),
                    'title': todo['title'],
                    'content': todo['content'] or '', 'domain': todo['domain'],
                    'deadline': deadline, 'deadline_time': todo['deadline_time'] or '',
                    'schedule_date': session['work_date'] if session else (todo['schedule_date'] or ''),
                    'periodicity': periodicity,
                    'rhythm': rhythm, 'energy': todo['energy'] or '보통',
                    'minutes': session['minutes'] if session else target_minutes(todo),
                    'approved': bool(session),
                    'progress': todo['progress'], 'notes': todo['notes'] or '',
                    'subtasks': json.loads(todo['subtasks'] or '[]'),
                    'project': todo['project'] or '',
                    'location': (session['location'] if session else todo['location']) or '',
                    'start_time': (session['start_time'] if session else ('' if todo['work_pattern'] in ('매일','특정 요일','주 N회') else todo['start_time'])) or ''
                })

    if pending:
        print(f'\n[수행 패턴 해당 · 일정 승인 대기 | {target}]')
        for item in pending:
            print(f"  ⏳ {item['title']} | {item['work_pattern']} | {duration_label(item)} {target_minutes(item)}분")
        print('  ※ 실제 시간은 미확정. 메뉴 6에서 AI 추천을 승인하면 Quest Route에 반영돼.')
    if not candidates:
        print(f'{target}에 확정된 수행 회차 또는 다른 퀘스트 후보가 없어.')
        # 선택한 날짜가 비어 있어도, 다른 날짜에 저장된 회차가 있으면 정확히 안내한다.
        upcoming = db.execute('''SELECT ws.work_date, ws.start_time, t.title
            FROM work_sessions ws JOIN todo t ON t.id=ws.todo_id
            WHERE t.canceled=0 AND t.progress!='완료' AND ws.work_date>?
            ORDER BY ws.work_date, ws.start_time LIMIT 1''', (target,)).fetchone()
        if upcoming:
            print(f"다음 확정 일정: {upcoming['work_date']} {upcoming['start_time']} | {upcoming['title']}")
            print('Quest Log에서 해당 날짜를 입력하면 저장된 수행 일정을 볼 수 있어.')
        return

    print(f'\nAI가 {len(candidates)}개 TODO를 바탕으로 퀘스트를 구성하는 중...')
    system = '''너는 한국어 AI 하루 동선 계획 도우미다.
반드시 JSON 객체 하나만 출력한다. 형식:
{"core": [{"id": "t1", "reason": "이유", "time": "14:00"}],
 "sub": [{"id": "s2", "reason": "이유", "time": "자유 시간"}],
 "summary": "한 줄 조언"}
규칙:
- 주어진 TODO ID를 각각 정확히 한 번만 사용하고 없는 작업은 만들지 마라.
- 고정된 start_time은 반드시 지키고, 없으면 시간대를 권고하되 확정된 약속처럼 쓰지 마라.
- 시간 제약과 마감을 먼저 고려한다. 일정이 겹치면 Class Study > Careers(Portfolio) > Relationship > Lifestyle 순으로 우선한다.
- 같은 장소의 작업은 가능한 한 연달아 묶는다.
- 장소가 명시되지 않은 작업의 장소를 만들어내지 않는다.
- 실제 거리, 이동 시간, 지도 경로를 계산했다고 주장하지 않는다.
- 긴급/고에너지/고정 시각 핵심 작업은 core, 가볍고 유연한 일은 sub.
- time은 고정 시각이 있으면 그 시각을 HH:MM으로 쓰고, 없으면 오전/오후/저녁/자유 시간 중 하나.
- reason은 마감, 장소 묶기, 에너지 중 실제 입력으로 뒷받침되는 이유만 짧게 적는다.
'''
    prompt = json.dumps({'date': target, 'weekday': '월화수목금토일'[target_date.weekday()],
                         'todos': candidates}, ensure_ascii=False)
    plan = ollama_json(system, prompt)

    by_id = {item['id']: item for item in candidates}
    core, sub, used = [], [], set()
    if isinstance(plan, dict):
        for key, output in (('core', core), ('sub', sub)):
            entries = plan.get(key, [])
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                try:
                    task_id = str(entry.get('id'))
                except (ValueError, TypeError):
                    continue
                if task_id not in by_id or task_id in used:
                    continue
                used.add(task_id)
                output.append((by_id[task_id], str(entry.get('time') or '자유 시간'),
                               str(entry.get('reason') or '')))

    # AI 응답이 누락되거나 실패하더라도 TODO를 빠뜨리지 않는다.
    for item in candidates:
        if item['id'] in used:
            continue
        important = (item['deadline'] and item['deadline'] <= target) or item['energy'] == '높음'
        (core if important else sub).append((item, item['rhythm'] or '자유 시간', '기본 규칙으로 배치'))

    # 시간 지정 작업은 시간순, 나머지는 시간대와 장소별로 묶는다.
    # 실제 이동거리 정보가 없으므로 최단 경로를 계산하지 않는다.
    all_entries = []
    for route_name, group in (('🔴 Core', core), ('🔵 Sub', sub)):
        for item, time_hint, reason in group:
            fixed = timeparse(item['start_time'])
            hint = timeparse(time_hint)
            final_time = fixed or hint or time_hint or '자유 시간'
            all_entries.append({'item': item, 'route': route_name, 'time': final_time,
                                'reason': reason, 'fixed': bool(fixed)})

    def time_rank(entry):
        t = timeparse(entry['time'])
        if t:
            return (int(t[:2])*60 + int(t[3:]), priority(entry['item']), entry['item']['location'] or 'zzzz', entry['item']['id'])
        part = str(entry['time'])
        period_minutes = (9*60 if '오전' in part or '아침' in part else
                          15*60 if '오후' in part else
                          19*60 if '저녁' in part or '밤' in part else
                          24*60)
        return (period_minutes, priority(entry['item']), entry['item']['location'] or 'zzzz', entry['item']['id'])

    all_entries.sort(key=time_rank)

    def to_minutes(hhmm):
        return int(hhmm[:2]) * 60 + int(hhmm[3:5])

    def clock(total):
        if total >= 24 * 60:
            return f'다음날 {total // 60 % 24:02d}:{total % 60:02d}'
        return f'{total // 60:02d}:{total % 60:02d}'

    def travel_minutes(origin, destination):
        if not origin or not destination or origin == destination:
            return 0
        saved = db.execute('SELECT minutes FROM travel_times WHERE origin=? AND destination=?',
                           (origin, destination)).fetchone()
        if saved:
            return int(saved['minutes'])
        while True:
            value = ask(f'🚶 {origin} → {destination} 예상 이동 시간(분, 모르면 Enter)')
            if not value:
                return None
            if value.isdigit() and 0 <= int(value) <= 1440:
                minutes = int(value)
                db.execute('INSERT OR REPLACE INTO travel_times VALUES (?, ?, ?)',
                           (origin, destination, minutes))
                db.commit()
                return minutes
            print('0~1440 사이의 숫자를 입력해줘.')

    # 높은 우선순위 작업의 시간을 먼저 확보한다.
    # 충돌한 후순위 작업은 사용자가 직접 시간을 다시 입력해야 한다.
    # 승인한 새 시간은 TODO DB에도 저장한다.
    scheduled = []
    skipped = []
    ordered = sorted(all_entries, key=lambda e: (
        priority(e['item']), time_rank(e)[0], e['item']['id']
    ))

    def overlap_reason(entry, proposed_start):
        item = entry['item']
        duration = max(1, int(item['minutes'] or 30))
        proposed_end = proposed_start + duration
        loc = item['location'] or ''
        for placed in sorted(scheduled, key=lambda x: x['start']):
            other = placed['entry']['item']
            other_loc = other['location'] or ''
            other_start, other_end = placed['start'], placed['end']
            if proposed_start < other_end and other_start < proposed_end:
                return f"'{other['title']}' ({clock(other_start)}~{clock(other_end)})과 시간이 겹쳐."
            if loc and other_loc and loc != other_loc:
                if proposed_end <= other_start:
                    travel = travel_minutes(loc, other_loc)
                    if travel is not None and proposed_end + travel > other_start:
                        return f"'{other['title']}'까지 이동 {travel}분이 부족해."
                elif other_end <= proposed_start:
                    travel = travel_minutes(other_loc, loc)
                    if travel is not None and other_end + travel > proposed_start:
                        return f"'{other['title']}'에서 이동 {travel}분이 부족해."
        return ''

    for entry in ordered:
        item = entry['item']
        fixed = timeparse(item['start_time'])
        hint = timeparse(entry['time'])
        suggested = fixed or hint or '09:00'
        proposed = to_minutes(suggested)
        was_skipped = False
        while True:
            reason = overlap_reason(entry, proposed)
            if not reason:
                break
            print(f"\n⚠️ 일정 충돌: {item['title']} | 우선순위 {priority(item)+1}")
            print(f"   {reason}")
            print(f"   기존/추천 시작: {clock(proposed)} | 수행 {item['minutes'] or 30}분")
            if item.get('fixed'):
                print('   ⚠️ 고정 일정이 충돌해. 변경하려면 TODO 수정 메뉴에서 직접 조정해줘.')
                skipped.append(item['title'])
                was_skipped = True
                break
            print('   후순위 TODO의 새 시작 시간을 직접 입력해줘.')
            print('   예: 16:30 / 오후 4시 30분 / s (오늘 퀘스트에서 제외)')
            answer = ask('새 시작 시간')
            if answer.lower() in ('s', 'skip', '건너뛰기'):
                skipped.append(item['title'])
                was_skipped = True
                break
            parsed = timeparse(answer)
            if not parsed:
                print('올바른 시간을 입력해줘. 예: 16:30')
                continue
            proposed = to_minutes(parsed)

        if was_skipped:
            continue
        duration = max(1, int(item['minutes'] or 30))
        if proposed != to_minutes(suggested):
            new_time = clock(proposed)
            if item.get('session_id'):
                db.execute('UPDATE work_sessions SET start_time=? WHERE id=?',
                           (new_time, item['session_id']))
            else:
                db.execute('UPDATE todo SET start_time=? WHERE id=?',
                           (new_time, item['todo_id']))
            db.commit()
            print(f"   ✅ '{item['title']}' 시작 시간 변경: {suggested} → {new_time} (DB 저장)")
        scheduled.append({'entry': entry, 'start': proposed, 'end': proposed + duration})

    scheduled.sort(key=lambda x: (x['start'], priority(x['entry']['item'])))
    print(f'\n⚔ QUEST LOG | {target} | 장소 + 시간 + 이동 퀘스트')
    print('※ 이동 시간은 사용자 입력값이며 지도/교통정보와 연동하지 않아.')
    previous = None
    for i, placed in enumerate(scheduled, 1):
        entry = placed['entry']
        item = entry['item']
        location = item['location'] or ''
        if previous:
            prev_loc = previous['entry']['item']['location'] or ''
            if prev_loc and location and prev_loc != location:
                travel = travel_minutes(prev_loc, location)
                if travel is None:
                    print(f'\n  🚶 {prev_loc} → {location} | 이동 시간 미정 ⚠️')
                else:
                    print(f'\n  🚶 {prev_loc} → {location} | 이동 {travel}분')
                    print(f"     {clock(previous['end'])}~{clock(previous['end'] + travel)}")
        print(f"\n  {i}. {entry['route']} | {clock(placed['start'])}~{clock(placed['end'])} | 📍 {location or '장소 미정'}")
        print(f"     {item['title']} | 수행 {item['minutes'] or 30}분 | 우선순위 {priority(item)+1}")
        if entry['reason']:
            print(f"     이유: {entry['reason']}")
        previous = placed

    if skipped:
        print('\n⏭️ 오늘 Quest Log에서 제외:', ', '.join(skipped))
    if isinstance(plan, dict) and plan.get('summary'):
        print('\n💡 AI 조언:', str(plan['summary']))
    print('※ 충돌 우선순위: Class Study > Careers(Portfolio) > Relationship > Lifestyle')
    print('※ 유동 일정 충돌 시 사용자에게 새 시간을 요청하고, 고정 일정은 변경하지 않아.')
