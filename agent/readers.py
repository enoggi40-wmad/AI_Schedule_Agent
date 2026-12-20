"""Read-only agent tools, parsing, verification and session queries."""
import re
import difflib
from datetime import datetime, date, timedelta, time
from dataclasses import dataclass, field
from database.connection import db, DB_LOCK, DOMAINS, STATES, korea_now, priority
from services.legacy import active_todos, dateparse, session_collision, session_rows, timeparse
from services.calendar import agent_open_calendar
from services.todo_details import checklist, progress_label

MAX_TOOL_ROUNDS = 7
MAX_HISTORY_MESSAGES = 36
MAX_RANGE_DAYS = 366
MAX_BULK_DELETE = 250
YES_WORDS = {'응', '네', '예', '좋아', '확인', '승인', '승인할게', '승인할게요', '승인합니다',
             'y', 'yes', '그래', '진행해'}
NO_WORDS = {'아니', '취소', '아니요', '안돼', 'n', 'no', '그만', '하지마', '중단'}


class AgentError(Exception):
    """검증/도구 오류. 오류가 발생하면 DB를 변경하지 않는다."""


def _now_date():
    return korea_now().date()


def year_for(month, day):
    """12-20: the year of a month and day said without one. Said in December, '1월 3일' is the coming January:
    a day about nine months or more in the past means next year; anything nearer stays this year."""
    today = _now_date()
    try:
        past = (today - date(today.year, month, day)).days
    except ValueError:
        return today.year
    return today.year + (past > 270)


def end_after(start, month, day):
    """The end of '12월 30일부터 1월 2일까지' or '12월 30일부터 2일까지' (month None), as 'YYYY-MM-DD'.
    It rolls over the month or year only for a range of up to three months; else it is returned as said."""
    first = date.fromisoformat(_date(start))
    said = f'{first.year:04d}-{month or first.month:02d}-{day:02d}'
    if (month or first.month, day) >= (first.month, first.day):
        return said
    nxt = (first.replace(day=1) + timedelta(days=32)).replace(day=1)
    try:
        rolled = date(first.year + 1, month, day) if month else nxt.replace(day=day)
    except ValueError:
        return said
    return rolled.isoformat() if 0 <= (rolled - first).days <= 92 else said


def _date(value, *, required=True):
    """모델이 보낸 ISO 날짜 또는 대표적인 한국어 날짜를 검증/변환한다."""
    if value is None or str(value).strip() == '':
        if required:
            raise AgentError('날짜가 필요해. 예: 2026-11-09')
        return ''
    raw = str(value).strip()
    today = _now_date()
    if raw in ('오늘', 'today'):
        return today.isoformat()
    if raw in ('내일', 'tomorrow'):
        return (today + timedelta(days=1)).isoformat()
    if raw == '모레':
        return (today + timedelta(days=2)).isoformat()
    m = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})', raw)
    if m:
        try:
            return date(*(int(x) for x in m.groups())).isoformat()
        except ValueError:
            raise AgentError('존재하지 않는 날짜야.')
    m = re.fullmatch(r'(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일?', raw)
    if m:
        year = int(m.group(1) or year_for(int(m.group(2)), int(m.group(3))))
        try:
            return date(year, int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            raise AgentError('존재하지 않는 날짜야.')
    m = re.fullmatch(r'(\d{1,2})[/.](\d{1,2})', raw)
    if m:
        try:
            month, day = int(m.group(1)), int(m.group(2))
            return date(year_for(month, day), month, day).isoformat()
        except ValueError:
            raise AgentError('존재하지 않는 날짜야.')
    fallback = dateparse(raw)
    if fallback:
        return fallback
    raise AgentError(f'날짜를 해석하지 못했어: {raw}')


def editable_todos_on(day):
    """One editable TODO per row, including ongoing periods and overnight work.

    A daily repeating TODO shows only on its own days (a session, its start or its deadline): days left out
    of its period, such as before a later start, are not '진행 기간'.
    """
    return db.execute("""
        WITH planned_days AS (
            SELECT todo_id, work_date FROM work_sessions
            UNION ALL SELECT todo_id, work_date FROM selected_pattern_dates
        ), spans AS (
            SELECT todo_id, MIN(work_date) AS first_day, MAX(work_date=:day) AS on_day
            FROM planned_days GROUP BY todo_id
        )
        SELECT t.* FROM todo t LEFT JOIN spans p ON p.todo_id=t.id
        WHERE t.canceled=0 AND COALESCE(t.progress,'')!='완료' AND (
            t.schedule_date=:day OR t.deadline=:day OR p.on_day=1
            OR (:day BETWEEN COALESCE(NULLIF(t.schedule_date,''), p.first_day) AND t.deadline
                AND COALESCE(t.work_pattern,'')!='매일' AND COALESCE(t.periodicity,'')!='매일')
            OR t.id IN (SELECT todo_id FROM work_sessions
                        WHERE work_date<:day AND (work_date=date(:day,'-1 day') OR minutes>1440)
                        AND datetime(work_date || ' ' || start_time, minutes || ' minutes') > datetime(:day))
        )
        ORDER BY t.id
    """, {'day': day}).fetchall()


def _range(start, end):
    start = _date(start)
    end = _date(end)
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    if days < 0 or days > MAX_RANGE_DAYS:
        raise AgentError(f'기간은 시작일 이상 종료일, 최대 {MAX_RANGE_DAYS}일이어야 해.')
    return start, end


def _time(value, *, required=True):
    if value is None or str(value).strip() == '':
        if required:
            raise AgentError('HH:MM 형식의 시간이 필요해.')
        return ''
    parsed = timeparse(str(value))
    if not parsed:
        raise AgentError('시간 형식이 올바르지 않아. 예: 17:00')
    return parsed


def _int(value, label, minimum=1, maximum=None):
    try:
        if isinstance(value, bool) or str(value).strip() == '':
            raise ValueError
        n = int(value)
    except (ValueError, TypeError):
        raise AgentError(f'{label}은(는) 정수여야 해.')
    if n < minimum or (maximum is not None and n > maximum):
        raise AgentError(f'{label} 범위가 올바르지 않아.')
    return n


def _todo(todo_id, *, active=True):
    row = db.execute('SELECT * FROM todo WHERE id=?', (_int(todo_id, 'TODO ID'),)).fetchone()
    if row is None or (active and (row['canceled'] or row['progress'] == '완료')):
        raise AgentError('해당 TODO를 찾지 못했거나 이미 완료/취소되었어.')
    return row


def _session(session_id):
    row = db.execute('''SELECT s.*, t.title, t.deadline, t.deadline_time,
                         t.canceled, t.progress, t.fixed AS todo_fixed
                         FROM work_sessions s JOIN todo t ON t.id=s.todo_id
                         WHERE s.id=?''', (_int(session_id, '회차 ID'),)).fetchone()
    if not row or row['canceled'] or row['progress'] == '완료':
        raise AgentError('해당 수행 회차를 찾지 못했어.')
    return row


def _serialize_todo(row):
    keys = ('id','title','content','domain','deadline','deadline_time','progress',
            'minutes','location','project','work_pattern','periodicity','fixed','canceled')
    return {k: row[k] for k in keys}


def _serialize_session(row):
    d = {k: row[k] for k in ('id','todo_id','work_date','start_time','minutes','location','fixed')}
    if 'title' in row.keys():
        d['title'] = row['title']
    return d


def _snapshot(row):
    return (row['id'], row['todo_id'], row['work_date'], row['start_time'],
            row['minutes'], row['location'], row['fixed'])


def _session_query(start, end, *, todo_id=None, project=None, title=None, include_completed=False, include_overlaps=False):
    sql = '''SELECT s.*, t.title, t.domain, t.project, t.canceled, t.progress
             FROM work_sessions s JOIN todo t ON s.todo_id=t.id
             WHERE (s.work_date BETWEEN ? AND ?'''
    params = [start, end]
    if include_overlaps:
        sql += """ OR (s.work_date < ? AND datetime(s.work_date || ' ' || s.start_time,
                       s.minutes || ' minutes') > datetime(?))"""
        params.extend([start, start])
    sql += ')'
    if not include_completed:
        sql += " AND t.canceled=0 AND COALESCE(t.progress,'')!='완료'"
    if todo_id is not None:
        sql += ' AND s.todo_id=?'
        params.append(_int(todo_id, 'TODO ID'))
    if project:
        sql += ' AND LOWER(t.project) LIKE ?'
        params.append('%'+str(project).lower()+'%')
    if title:
        sql += ' AND LOWER(t.title) LIKE ?'
        params.append('%'+str(title).lower()+'%')
    sql += ' ORDER BY s.work_date, s.start_time, s.id'
    return db.execute(sql, params).fetchall()


def _read_search_todos(a, ctx):
    query = str(a.get('query') or '').strip().lower()
    project = str(a.get('project') or '').strip().lower()
    domain = str(a.get('domain') or '').strip()
    state = str(a.get('status') or '').strip()
    sql = 'SELECT * FROM todo WHERE 1=1'
    params = []
    if not a.get('include_canceled', False):
        sql += ' AND canceled=0'
    if project:
        sql += ' AND LOWER(project) LIKE ?'
        params.append('%'+project+'%')
    if domain:
        if domain not in DOMAINS:
            raise AgentError('알 수 없는 도메인이야.')
        sql += ' AND domain=?'
        params.append(domain)
    if state:
        if state not in STATES:
            raise AgentError('알 수 없는 진행 상태야.')
        sql += ' AND progress=?'
        params.append(state)
    if a.get('start_deadline'):
        sql += ' AND deadline>=?'
        params.append(_date(a['start_deadline']))
    if a.get('end_deadline'):
        sql += " AND deadline!='' AND deadline<=?"
        params.append(_date(a['end_deadline']))
    rows = db.execute(sql, params).fetchall()
    if query:
        tokens = [w for w in re.split(r'\s+', query) if len(w) >= 2]
        def score(r):
            text = ' '.join(str(r[k] or '') for k in ('title','content','project','notes')).lower()
            exact = query in text
            matches = sum(1 for w in tokens if w in text)
            fuzzy = difflib.SequenceMatcher(None, query, str(r['title']).lower()).ratio()
            return (3 if exact else 0) + matches + fuzzy
        rows = sorted((r for r in rows if score(r) >= 1.1), key=score, reverse=True)
    limit = _int(a.get('limit') or 30, '조회 개수', 1, 100)
    result = rows[:limit]
    ctx.last_todo_ids = [r['id'] for r in result]
    ctx.selected_todo_id = result[0]['id'] if len(result) == 1 else None
    if len(result) == 1:
        ctx.last_todo_id = result[0]['id']
    return {'total_matches':len(rows), 'truncated':len(rows)>limit,
            'todos':[_serialize_todo(r) for r in result]}


def _read_todo_details(a, ctx):
    row = _todo(a['todo_id'], active=False)
    if row['id'] not in ctx.last_todo_ids and not _user_explicit_id(ctx, row['id']):
        raise AgentError('먼저 search_todos로 실제 TODO를 검색해 줘.')
    if len(ctx.last_todo_ids) > 1 and not _user_explicit_id(ctx, row['id']):
        raise AgentError('후보 TODO가 여러 개야. 사용자에게 어떤 TODO인지 물어봐 줘.')
    ctx.last_todo_id = row['id']
    ctx.selected_todo_id = row['id']
    sessions = session_rows(row['id'])
    ctx.last_session_ids = {r['id'] for r in sessions}
    ctx.last_session_id = sessions[0]['id'] if len(sessions) == 1 else None
    details = _serialize_todo(row)
    details['notes'] = row['notes'] or ''
    try:
        items = checklist(row)
        details.update(subtasks=items, checklist_progress=progress_label(items))
    except ValueError as exc:
        details['checklist_error'] = str(exc)
    return {'todo':details, 'sessions':[_serialize_session(s) for s in sessions[:100]],
            'total_sessions':len(sessions), 'truncated':len(sessions)>100}


def _read_sessions(a, ctx):
    start, end = _range(a['start_date'], a['end_date'])
    rows = _session_query(start, end, todo_id=a.get('todo_id'),
                          project=a.get('project'), title=a.get('title'))
    ctx.last_range = (start,end)
    ctx.last_session_ids = {r['id'] for r in rows}
    ctx.last_session_id = rows[0]['id'] if len(rows) == 1 else None
    if len(rows) == 1:
        ctx.last_todo_id = rows[0]['todo_id']
    return {'start_date':start,'end_date':end,'count':len(rows),
            'truncated':len(rows)>MAX_BULK_DELETE,
            'sessions':[_serialize_session(r) | {'title':r['title']} for r in rows[:MAX_BULK_DELETE]]}


def _read_daily(a, ctx):
    d = _date(a.get('date') or '오늘')
    return _read_sessions({'start_date':d,'end_date':d}, ctx)


def _read_conflicts(a, ctx):
    d = _date(a['date'])
    t = _time(a['time'])
    minutes = _int(a['minutes'],'소요 시간',1,1440)
    conflict, reason = session_collision(d,t,minutes,str(a.get('location') or ''),None,
                                         exclude_session_id=a.get('exclude_session_id'))
    return {'conflict':bool(conflict),'reason':reason,
            'session':_serialize_session(conflict) if conflict else None}


def _read_quest_log(a, ctx):
    start = _date(a.get('date') or '오늘')
    result = _read_sessions({'start_date':start,'end_date':start},ctx)
    for s in result['sessions']:
        t = db.execute('SELECT domain FROM todo WHERE id=?',(s['todo_id'],)).fetchone()
        s['quest_type'] = 'CORE' if s['fixed'] or (t and t['domain'] in ('Class Study','Careers') and s['minutes']>=60) else 'SUB'
    return result


def _read_calendar(a, ctx):
    focus = _date(a.get('date') or '오늘')
    todo_id = a.get('todo_id')
    if todo_id is not None:
        _todo(todo_id, active=False)
        todo_id = int(todo_id)
    success = agent_open_calendar(day=focus, todo_id=todo_id, search=str(a.get('search') or ''))
    return {'opened_or_saved':success,'focus_date':focus,'todo_id':todo_id,
            'note':'브라우저에서 파일이 열린 상태라면 변경 후 캘린더를 다시 열거나 새로고침해야 해.'}


def _read_recommend(a, ctx):
    start, end = _range(a.get('start_date') or '오늘', a.get('end_date') or '오늘')
    rows = [r for r in active_todos() if r['progress'] != '완료']
    rows.sort(key=lambda r:(r['deadline'] or '9999-12-31',priority(r),-int(r['minutes'] or 0)))
    sessions = _session_query(start,end)
    minutes_by_date = {}
    for s in sessions:
        minutes_by_date[s['work_date']] = minutes_by_date.get(s['work_date'],0)+int(s['minutes'])
    return {'range':[start,end], 'scheduled_minutes_by_date':minutes_by_date,
            'prioritized_todos':[_serialize_todo(r) for r in rows[:20]],
            'note':'조회 기반 우선순위 추천이야. 실제 자동 배치는 기존 메뉴 6번에서 승인 후 실행할 수 있어.'}

_ENTITY_ID = {
    'todo': re.compile(r'\bTODO\s*(?:ID\s*[:：#]?\s*)?(\d+)(?![\dA-Za-z_])', re.I),
    'session': re.compile(r'(?:회차|세션)\s*(?:ID\s*[:：#]?\s*)?(\d+)(?![\dA-Za-z_])', re.I),
}
_LEADING_LIST_POSITION = re.compile(
    r'^\s*(?:(?:방금|직전)(?:\s*(?:목록|리스트)(?:의|에서)?)?\s*|그\s*중\s*)?\d+\s*번')


def _explicit_ids(text, kind):
    return {int(value) for value in _ENTITY_ID[kind].findall(text)}


def _user_explicit_id(ctx, value):
    return _explicit_ids(ctx.last_user_text, 'todo') == {value}

