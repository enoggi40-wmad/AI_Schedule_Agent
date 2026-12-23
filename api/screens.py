"""Reading for the 일정, 캘린더, 할 일 and place screens, and direct edits. Call these with the device active.

Edits go through agent/todo_editor.py like the Streamlit screens: a small one is saved at once and can be undone,
a large one comes back as a proposal that waits for 승인.
"""
from datetime import date, datetime, timedelta
import hashlib
import json
import secrets

from agent import todo_editor
from agent.actions import DETAIL_OFFER, AgentContextV26, _stage, stage_single_creation
from agent.controller import _clock_choices
from agent.creation_conflict import conflict_state, creation_collision, suggested_times
from agent.daily_range import is_daily
from agent.navigation import day_label, screen_title
from agent.readers import AgentError, _date, _int, _read_quest_log, _session_query, _time, editable_todos_on
from database.connection import DOMAINS, db, korea_now
from services import places, priority_reasons
from services.calendar import format_session_interval, quest_date_label, quest_todos_with_dates
from services.legacy import session_collision, session_valid
from services.overlaps import overlap_pairs, overlap_text, travel_notes
from services.plain_text import domain_label, plain
from services.priorities import empty_message, top_three
from services.todo_details import checklist, progress_label

MAX_DAYS = 62


class Changed(Exception):
    """The row is not what the client last saw."""


def _version(row):
    return hashlib.sha256(json.dumps(dict(row), ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _todo(row):
    """row: a plain todo row (its version covers every column)."""
    items = checklist(row)
    return {'id': row['id'], 'title': row['title'] or '', 'domain': row['domain'] or '',
            'domain_label': domain_label(row['domain']), 'progress': row['progress'] or '미진행',
            'deadline': row['deadline'] or '', 'deadline_time': row['deadline_time'] or '',
            'location': row['location'] or '', 'project': row['project'] or '', 'content': row['content'] or '',
            'notes': row['notes'] or '', 'minutes': row['minutes'] or 0, 'fixed': todo_editor.is_fixed(row['fixed']),
            'daily': is_daily(row), 'items': [{'title': i['title'], 'progress': i['progress']} for i in items],
            'items_label': progress_label(items), 'version': _version(row)}


def _session(row):
    return {'id': row['id'], 'todo_id': row['todo_id'], 'date': row['work_date'], 'start_time': row['start_time'],
            'minutes': row['minutes'], 'interval': format_session_interval(row), 'location': row['location'] or '',
            'fixed': todo_editor.is_fixed(row['fixed'])}


def _titled(row):
    return _session(row) | {'title': row['title'] or '', 'domain': row['domain'] or '',
                            'done': row['progress'] == '완료'}


def _rows():
    return {row['id']: row for row in db.execute('SELECT * FROM todo WHERE canceled=0 ORDER BY id')}


def day(value=None):
    today = korea_now().date().isoformat()
    value = _date(value) if value else today
    result = _read_quest_log({'date': value}, AgentContextV26())
    todos = _rows()
    open_ids = {s['id'] for s in result['sessions']}
    left = [s for s in result['sessions'] if s['todo_id'] in todos]
    done = [dict(s) for s in _session_query(value, value, include_completed=True)
            if s['id'] not in open_ids and not s['canceled'] and s['todo_id'] in todos]
    titles = {tid: row['title'] for tid, row in todos.items()}
    pairs = overlap_pairs(left)
    notes = travel_notes(left, lambda s: s.get('location') or todos[s['todo_id']]['location'] or '', titles)
    cards = {}
    for session in sorted([*left, *done], key=lambda s: (s['start_time'] or '', s['id'])):
        tid = session['todo_id']
        card = cards.setdefault(tid, {'todo': _todo(todos[tid]), 'sessions': [], 'travel_notes': notes.get(tid, [])})
        card['sessions'].append(_session(session) | {'done': session['id'] not in open_ids})
    later = {row[0] for row in db.execute('SELECT DISTINCT todo_id FROM work_sessions WHERE work_date>?', (value,))}
    for tid, card in cards.items():
        card['last_day'] = tid not in later  # [완료] on 지금 할 일 finishes the to-do, so only on its last day
    first = []
    if value == today:
        items = top_three()
        # The code's own reasons: the AI-worded ones are cached for the whole process, not per device.
        reasons = priority_reasons.reasons(items, today, ask=False)
        first = [{'todo_id': item['todo']['id'], 'title': item['todo']['title'], 'reason': reason}
                 for item, reason in zip(items, reasons)]
    return {'date': value, 'title': screen_title(value), 'now': korea_now().replace(tzinfo=None).isoformat(timespec='minutes'),
            'cards': list(cards.values()), 'first': first, 'has_todos': bool(todos),
            'first_empty': empty_message() if value == today and not first else '',
            'overlap': overlap_text(pairs, titles) if pairs else '',
            'overlaps': [[a['id'], b['id']] for a, b in pairs]}


def calendar(start, end):
    start, end = _date(start), _date(end)
    if not 0 <= (date.fromisoformat(end) - date.fromisoformat(start)).days < MAX_DAYS:
        raise AgentError(f'기간은 시작일부터 {MAX_DAYS}일 안으로 골라 주세요.')
    deadlines = db.execute("""SELECT id, title, domain, deadline, deadline_time FROM todo WHERE canceled=0
        AND COALESCE(progress,'')!='완료' AND deadline BETWEEN ? AND ? ORDER BY deadline, id""", (start, end))
    return {'start': start, 'end': end,
            'sessions': [_titled(s) for s in _session_query(start, end, include_overlaps=True)],
            'deadlines': [dict(row) for row in deadlines]}


def calendar_day(value):
    value = _date(value)
    todos = _rows()
    rows = editable_todos_on(value)
    sessions = [dict(s) for s in _session_query(value, value, include_overlaps=True)]
    assigned = {row[0] for row in db.execute('SELECT todo_id FROM selected_pattern_dates WHERE work_date=?', (value,))}
    notes = travel_notes(sessions, lambda s: s.get('location') or todos[s['todo_id']]['location'] or '',
                         {tid: row['title'] for tid, row in todos.items()})
    later = {row[0] for row in db.execute('SELECT DISTINCT todo_id FROM work_sessions WHERE work_date>?', (value,))}
    by_todo = {}
    for session in sessions:
        by_todo.setdefault(session['todo_id'], []).append(session)
    active, ongoing = [], []
    for row in sorted(rows, key=lambda r: list(by_todo).index(r['id']) if r['id'] in by_todo else len(by_todo)):
        shown = by_todo.get(row['id'], [])
        labels = [text for text, on in (('전날부터 이어지는 일정', any(s['work_date'] < value for s in shown)),
                                        ('마감', row['deadline'] == value), ('지정 수행일', row['id'] in assigned),
                                        ('시작일', not shown and row['schedule_date'] == value)) if on]
        card = {'todo': _todo(row), 'sessions': [_session(s) for s in shown], 'travel_notes': notes.get(row['id'], []),
                'label': ' · '.join(labels) or ('' if shown else '진행 기간'), 'last_day': row['id'] not in later}
        (active if shown or labels else ongoing).append(card)
    return {'date': value, 'title': day_label(date.fromisoformat(value)), 'cards': active, 'ongoing': ongoing,
            'overlaps': [[a['id'], b['id']] for a, b in overlap_pairs(sessions)]}


def quest():
    """The 할 일 screen: up to three urgent to-dos, and every to-do with its place and when it comes next."""
    now = korea_now().replace(tzinfo=None)
    rows, nexts = _rows(), {}
    for row in db.execute('SELECT * FROM work_sessions WHERE work_date>=? ORDER BY work_date, start_time',
                          ((now.date() - timedelta(days=1)).isoformat(),)):
        start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        if start + timedelta(minutes=int(row['minutes'] or 0)) > now:
            nexts.setdefault(row['todo_id'], (start, row))
    result, urgent = [], []
    for tid, row in rows.items():
        start, session = nexts.get(tid, (None, None))
        try:
            due = date.fromisoformat(str(row['deadline'] or '')[:10])
        except ValueError:
            due = None
        done = row['progress'] == '완료'
        moments = []
        if start:
            when, gap = f'{day_label(start.date())} {start:%H:%M}', max(0, (start.date() - now.date()).days)
            moments.append((start, f'{("오늘", "내일")[gap]} {start:%H:%M}' if gap < 2 else f'D-{gap}'))
        else:
            when = '언제든' if not due else '마감 지남' if due < now.date() else f'마감 {day_label(due)}'
        if due:
            gap = (due - now.date()).days
            moments.append((datetime.combine(due, datetime.max.time()),
                            '마감 지남' if gap < 0 else '오늘 마감' if gap == 0 else f'D-{gap}'))
        if moments and not done:
            moment, tag = min(moments)
            urgent.append((moment, tid, {'todo_id': tid, 'tag': tag,
                                         'soon': tag == '마감 지남' or moment - now < timedelta(days=1)}))
        result.append(_todo(row) | {'place': places.shown(row['location']), 'when': '끝냄' if done else when,
                                    'next_session': _session(session) if session else None})
    urgent.sort(key=lambda item: item[:2])
    return {'todos': result, 'urgent': [item[2] for item in urgent[:3]], 'left': sum(t['progress'] != '완료' for t in result),
            'places': [place['name'] for place in places.places()]}


def todo_list():
    labels = {row['id']: quest_date_label(row) for row in quest_todos_with_dates()}
    return [_todo(row) | {'date_label': labels[tid]} for tid, row in _rows().items()]


def _snapshot(tid, version=None):
    row = todo_editor.todo_snapshot(tid)
    if row is None:
        raise LookupError
    if version is not None and version != _version(row):
        raise Changed
    return row


def _occurrence(tid, sid):
    row = next((row for row in todo_editor.schedule_rows(tid) if row['id'] == sid), None)
    if row is None:
        raise LookupError
    return row


def todo(tid):
    row = _snapshot(tid)
    return _todo(row) | {'sessions': [_session(s) for s in todo_editor.schedule_rows(tid)]}


def _offer(device, proposal, *, chosen=False):
    """Save a small change now, or keep a large one until POST /proposals/{id}.
    chosen: the user has just picked exactly this from the overlap choices, so it is not asked a second time."""
    if chosen or todo_editor.is_small(proposal):
        message, record = todo_editor.save_now(proposal)
        device.ctx.last_change = record
        return {'status': 'saved', 'message': plain(message.replace('\n\n' + DETAIL_OFFER, '')), 'can_undo': bool(record)}
    device.proposal = (secrets.token_hex(8), proposal)
    return {'status': 'needs_approval', 'proposal_id': device.proposal[0], 'summary': plain(proposal.pending['summary'])}


def decide(device, proposal_id, approve):
    if not device.proposal or device.proposal[0] != proposal_id:
        raise Changed
    proposal, device.proposal = device.proposal[1], None
    if not approve:
        return {'status': 'cancelled', 'message': '바꾸지 않았어요.'}
    todo_editor.confirm(proposal)
    device.ctx.last_change = None  # as in the chat: only the very last change can be undone
    return {'status': 'saved', 'message': '저장했어요.', 'can_undo': False}


def undo(device):
    return {'status': 'undone', 'message': plain(todo_editor.undo(device.ctx))}


def create(device, data):
    """A new to-do, with its first schedule when a date is given (date, start time and minutes go together)."""
    title = ' '.join(data['title'].split())
    if not title:
        raise AgentError('제목을 적어 주세요.')
    if data['domain'] not in DOMAINS:
        raise AgentError('분류를 골라 주세요.')
    day_, clock = _date(data['date'], required=False), _time(data['start_time'], required=False)
    deadline, deadline_time = _date(data['deadline'], required=False), _time(data['deadline_time'], required=False)
    if bool(day_) != bool(clock) or (day_ and not data['minutes']):
        raise AgentError('일정으로 넣으려면 날짜, 시작 시각, 소요 시간을 모두 적어 주세요.')
    if deadline_time and not deadline:
        raise AgentError('마감 시각을 설정할 마감일을 골라 주세요.')
    minutes = _int(data['minutes'], '소요 시간', 1, 1440) if data['minutes'] else 0
    args = {'title': title, 'content': data['content'], 'domain': data['domain'], 'deadline': deadline,
            'deadline_time': deadline_time, 'date': day_, 'time': clock, 'minutes': minutes,
            'location': ' '.join(data['location'].split()), 'project': data['project'].strip(), 'fixed': data['fixed']}
    if day_:
        ok, reason = session_valid(day_, clock, minutes, deadline, deadline_time)
        if not ok:
            raise AgentError(reason)
        other, reason = creation_collision(args)
        if other:
            return _overlapping(device, args, other, reason, data)
    proposal = AgentContextV26(ui_mode='streamlit')
    _stage('create_todo', args, proposal)
    return _offer(device, proposal)


def _times(row, clocks):
    return [{'time': clock, 'interval': format_session_interval(dict(row) | {'start_time': clock})} for clock in clocks]


def _overlapping(device, args, other, reason, data):
    """The same choices as in the chat. Nothing is saved, and no other schedule moves, until one is picked."""
    state, question = conflict_state(args, other, reason)
    old, choice = state['original'], data['overlap']
    if not choice:
        new = {'work_date': args['date'], 'start_time': args['time'], 'minutes': args['minutes']}
        return {'status': 'overlap', 'message': plain(question), 'overlap': {
            'with': _session(old) | {'title': old['title']}, 'can_split': state['split'], 'travel': bool(state['travel']),
            'new_times': _times(new, suggested_times(args, state, moving=False)),
            'old_times': [] if state['blocked'] else _times(old, suggested_times(args, state, moving=True))}}
    if data['overlap_with'] != old['id']:
        raise Changed
    proposal = AgentContextV26(ui_mode='streamlit')
    if choice == 'keep':
        stage_single_creation(args, proposal, keep=old | {'travel': state['travel']})
    elif choice == 'split':
        stage_single_creation(args, proposal, split=old)
    else:
        stage_single_creation(args, proposal, move={'original': old, 'time': _time(data['move_to'])})
    return _offer(device, proposal, chosen=True)


def free_times(tid, sid, day_=''):
    """Up to three starts at which this schedule meets nothing else, nearest to its time now."""
    row, todo_ = _occurrence(tid, sid), _snapshot(tid)
    value, minutes = _date(day_) if day_ else row['work_date'], row['minutes']

    def free(clock):
        return (session_valid(value, clock, minutes, todo_['deadline'], todo_['deadline_time'])[0]
                and not session_collision(value, clock, minutes, row['location'] or '', tid, exclude_session_id=sid)[0])
    if todo_editor.is_fixed(row['fixed']) or todo_editor.is_fixed(todo_['fixed']):
        return {'times': []}
    return {'times': _times(row, _clock_choices(value, minutes, row['start_time'], free))}


def edit(device, tid, fields, items, notes, version):
    return _offer(device, todo_editor.prepare_edit(_snapshot(tid, version), fields, items=items, notes=notes))


def tick(device, tid, index, title, done):
    _snapshot(tid)
    return _offer(device, todo_editor.prepare_tick(tid, index, title, done))


def delete(device, tid, version):
    return _offer(device, todo_editor.propose_delete(_snapshot(tid, version)))


def add_session(device, tid, data):
    row = _snapshot(tid, data['version'])
    return _offer(device, todo_editor.prepare_schedule(
        row, None, data['date'], data['start_time'], data['minutes'], data['location'], data['fixed'],
        add_to=todo_editor.schedule_rows(tid)))


def edit_session(device, tid, sid, data):
    row, old = _snapshot(tid, data.pop('version')), _occurrence(tid, sid)
    new = {'date': old['work_date'], 'start_time': old['start_time'], 'minutes': old['minutes'],
           'location': old['location'] or '', 'fixed': todo_editor.is_fixed(old['fixed'])} | data
    return _offer(device, todo_editor.prepare_schedule(
        row, old, new['date'], new['start_time'], new['minutes'], new['location'], new['fixed']))


def delete_session(device, tid, sid):
    return _offer(device, todo_editor.propose_session_delete(_snapshot(tid), _occurrence(tid, sid)))


def set_period(device, tid, start, end, version):
    row = _snapshot(tid, version)
    return _offer(device, todo_editor.prepare_range(row, todo_editor.schedule_rows(tid), start, end))


def place_map():
    return {'places': places.places(), 'travel': places.links()}


def change_places(change, *args):
    """places.py says what is wrong in words for the user, as ValueError."""
    try:
        change(*args)
    except ValueError as exc:
        raise AgentError(str(exc).replace('이미 지도에 있어요', '이미 있어요')) from exc  # this app has a list, no map
    return place_map()


def set_travel(a, b, minutes):
    known = {place['name'] for place in places.places()}
    if not {a, b} <= known:
        raise AgentError('목록에 있는 장소를 골라 주세요.')
    return change_places(places.set_travel, a, b, minutes)
