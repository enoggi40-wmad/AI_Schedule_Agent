"""Conversation drafts, staging, approvals and atomic DB mutations."""
import os
import re
import json
import sqlite3
from pathlib import Path
from datetime import datetime, date, timedelta, time
from dataclasses import dataclass, field
from config import LOG_DIR
from database import device_scope
from database.connection import API_MODE, db, DB_LOCK, DOMAINS, STATES, korea_now
from services.legacy import (TRAVEL_SHORT, dateparse, session_collision, session_rows, session_valid, timeparse,
                             travel_sentence)
from services.calendar import format_session_interval
from agent.time_values import HOUR_NUMBER, MINUTE_NUMBER, clock_value, extract_duration
from agent.deadlines import overdue_sessions, plan_deadline
from agent.creation_conflict import conflict_state, creation_collision, validate_move
from agent.daily_range import apply_range, day_text
from agent.readers import (AgentError, MAX_BULK_DELETE, NO_WORDS, YES_WORDS, _date, _int, _range, _session, _session_query, _snapshot, _time, _todo, _explicit_ids, end_after, _LEADING_LIST_POSITION)

@dataclass
class AgentContextV26:
    messages: list = field(default_factory=list)
    pending: dict | None = None
    last_todo_id: int | None = None
    last_session_id: int | None = None
    last_todo_ids: list = field(default_factory=list)
    last_session_ids: set = field(default_factory=set)
    last_range: tuple | None = None
    draft: dict | None = None
    draft_question: str = ''
    last_user_text: str = ''
    selected_todo_id: int | None = None
    last_tool_error: str = ''
    repeat_draft: dict | None = None
    last_cancelled_repeat: dict | None = None
    ui_mode: str = 'cli'
    calendar_draft: dict | None = None
    bulk_edit_draft: dict | None = None
    title_edit_draft: dict | None = None
    last_displayed_todo_ids: list = field(default_factory=list)
    last_response_kind: str | None = None
    last_read_session: tuple | None = None
    registration_question: dict | None = None
    approval_reconfirm: bool = False
    session_move_draft: dict | None = None
    field_edit_draft: dict | None = None
    read_draft: dict | None = None
    last_displayed_list: dict | None = None
    delete_target_draft: dict | None = None
    last_deleted_session_todo: dict | None = None
    detail_todo_id: int | None = None
    detail_selection: dict | None = None
    detail_offer: int | None = None
    undo_mode: bool = False  # 6단계: small changes save at once and can be undone (the app's chat sets this)
    last_change: dict | None = None  # what the last instant save changed (agent/undo.py)
    # Sub-tasks and a note written into a registration sentence, kept until the TODO is proposed.
    creation_details: dict | None = None
    understand_draft: dict | None = None  # a question the stage-2 reader asked (agent/understand.py)
    understand_tried: bool = False
    talk: bool = False  # the web app's chat: everyday talk and follow-ups (agent/talk.py)
    focus: tuple | None = None  # ('session' or 'todo', id) just talked about, for a follow-up with no name in it
    focus_list: dict | None = None  # the list already looked at when focus was last set
    slot_draft: dict | None = None  # free-time suggestions for an existing TODO (agent/time_suggest.py)

    @property
    def delete_scope_date(self):
        return (self.delete_target_draft or {}).get('date')


# 12-18: shorter (the reply after an add is two lines and the buttons).
DETAIL_OFFER = '세부 할 일이나 노트도 적을까요? 예: ‘기획, 개발’ 또는 ‘노트: 내용’. 필요 없으면 ‘아니’라고 해 주세요.'


def creation_detail_lines(args):
    lines = []
    if args.get('subtasks'):
        lines.append('세부 할 일 · ' + ', '.join(args['subtasks']))
    if args.get('notes'):
        lines.append('노트 · ' + args['notes'])
    return lines


def _creation_detail_columns(args):
    """subtasks, notes, detail and complexity for a new TODO (same rule as checklist_changes)."""
    items = [{'title': title, 'progress': '미진행'} for title in args.get('subtasks') or []]
    return (json.dumps(items, ensure_ascii=False), args.get('notes') or '', int(bool(items)),
            '복잡한 TODO' if items else '단순한 TODO')


def _day_word(value):
    """'오늘', '내일', '어제', '모레' or '12월 11일(금)'."""
    gap = (date.fromisoformat(value) - korea_now().date()).days
    return {-1: '어제', 0: '오늘', 1: '내일', 2: '모레'}.get(gap) or day_text(value)


def _iso_day(value):
    try:
        date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


def crosses_midnight(args):
    start = datetime.fromisoformat(f"{args['date']}T{args['time']}")
    return (start + timedelta(minutes=int(args['minutes']))).date() != start.date()


def creation_sentence(args):
    """'‘영어 공부’를 오늘 12월 15일(화) 23:00부터 다음 날 12월 16일(수) 01:00까지(2시간) 추가할까요?'"""
    title = args['title']
    obj = f"‘{title}’{_object_particle(title)}"
    if not (args.get('date') and args.get('time') and args.get('minutes')):
        length = f" (예상 {length_text(args['minutes'])})" if args.get('minutes') else ''
        when = f" {_day_label(args['date'])}에" if args.get('date') else ''
        return f"{obj}{when} 할 일로 추가할까요? 시간은 아직 정하지 않았어요.{length}"
    start = datetime.fromisoformat(f"{args['date']}T{args['time']}")
    end = start + timedelta(minutes=int(args['minutes']))
    length = length_text(args['minutes'])
    if end.date() != start.date():
        return (f"{obj} {_day_label(args['date'])} {args['time']}부터 다음 날 {day_text(end.date())} "
                f"{end:%H:%M}까지({length}) 추가할까요?")
    return f"{obj} {_day_label(args['date'])} {args['time']}–{end:%H:%M}({length}) 추가할까요?"


def _day_label(value):
    """'오늘 12월 15일(화)', '내일 12월 16일(수)', '12월 18일(금)'."""
    word = _day_word(value)
    return f'{word} {day_text(value)}' if word in ('오늘', '내일', '모레', '어제') else word


def length_text(minutes):
    """150 -> '2시간 30분', 120 -> '2시간', 45 -> '45분'."""
    hours, rest = divmod(int(minutes), 60)
    return ' '.join(part for part in (f'{hours}시간' if hours else '', f'{rest}분' if rest else '') if part) or '0분'


def _final_consonant(word):
    code = ord(str(word or ' ').rstrip()[-1:] or ' ') - 0xAC00
    return code % 28 if 0 <= code < 11172 else 0


def _object_particle(word):
    return '을' if _final_consonant(word) else '를'


def _ro(word):
    """으로/로 after the last syllable; ')' looks at the word inside."""
    inner = str(word).rstrip(')').rstrip()
    if inner[-1:].isdigit():  # '17:30' is read 삼십: 0 3 6 take 으로
        return '으로' if inner[-1] in '036' else '로'
    last = _final_consonant(inner)
    return '으로' if last and last != 8 else '로'  # 8 = ㄹ takes 로


def _change_summary(action, args, rows=None):
    if action == 'delete_sessions_by_ids':
        preview = ', '.join(f"{r['work_date']} {r['start_time']} {r['title']} (회차 {r['id']})" for r in rows)
        return f'수행 회차 {len(rows)}개만 삭제 (TODO 자체 유지): {preview}'
    if action == 'delete_todo':
        preview = ', '.join(f"{r['work_date']} {r['start_time']} (회차 {r['id']})" for r in rows)
        return (f"TODO {args['todo_id']} '{args['title']}' 자체와 연결된 수행 회차 {len(rows)}개를 영구 삭제 "
                f"(복구 불가){': ' + preview if preview else ''}")
    if action in {'complete_todo', 'cancel_todo'} and rows:
        todo = rows[0]
        effect = ('완료 처리 · 향후 수행 회차는 Quest Log에서 제외'
                  if action == 'complete_todo' else '취소 처리 · TODO와 수행 기록은 보존')
        return f"TODO {todo['id']}번 '{todo['title']}' {effect}"
    if action == 'reschedule_plan' and any(e.get('date') for e in args['edits']):
        lines = []  # 12-18: moves to another day ('오늘 거 다 내일로 미뤄줘')
        for edit in args['edits']:
            s = _session(edit['session_id'])
            end = (datetime.fromisoformat(f"{edit.get('date') or s['work_date']}T{edit['time']}")
                   + timedelta(minutes=int(s['minutes']))).strftime('%H:%M')
            lines.append(f"‘{s['title']}’ {_day_word(s['work_date'])} {s['start_time']} → "
                         f"{_day_word(edit.get('date') or s['work_date'])} {edit['time']}–{end}")
        return '\n'.join(lines)
    if action == 'reschedule_plan':
        names = {}
        for edit in args['edits']:
            s = _session(edit['session_id'])
            names[(s['title'], edit['time'])] = names.get((s['title'], edit['time']), 0) + 1
        return ' / '.join(f"{title}: {n}회 → {time}" for (title, time), n in names.items())
    if action == 'reschedule_todo_sessions':
        return (f"TODO {args['todo_id']}번의 수행 회차 {len(args['session_ids'])}개를 "
                f"{args['start_date']}~{args['end_date']} 기간에 매일 {args['time']}로 변경")
    if action == 'reschedule_session':
        # "‘데이터 베이스 공부’를 오늘 20:15~22:15에서 오늘 15:00~17:30(2시간 30분)으로 바꿀까요?"
        old = _session(args['session_id'])
        new = {'work_date': args['date'], 'start_time': args['time'], 'minutes': args['minutes']}
        # '–', not '~': two '~' in one line are drawn as a strikethrough by the chat's markdown.
        before = f"{_day_word(old['work_date'])} {format_session_interval(old).replace('~', '–')}"
        after = (f"{_day_word(new['work_date'])} {format_session_interval(new).replace('~', '–')}"
                 f"({length_text(new['minutes'])})")
        moved = (args['date'], args['time']) != (old['work_date'], old['start_time'])
        if moved:
            lines = [f"‘{old['title']}’{_object_particle(old['title'])} {before}에서 {after}{_ro(after)} 바꿀까요?"]
        elif args['minutes'] != old['minutes']:
            verb = '늘릴까요' if args['minutes'] > old['minutes'] else '줄일까요'
            lines = [f"‘{old['title']}’ {before} 일정을 {old['minutes']}분에서 {args['minutes']}분으로 {verb}? "
                     f"바뀐 시간: {format_session_interval(new).replace('~', '–')}"]
        else:
            lines = [f"‘{old['title']}’ {before} 일정을 바꿀까요?"]
        if 'location' in args:
            lines.append(f"장소: {old['location'] or '미정'} → {args['location'] or '미정'}")
        if 'fixed' in args:
            lines.append('고정 여부: ' + ('고정' if args['fixed'] else '유동'))
        return '\n\n'.join(lines)
    if action in ('create_recurring_sessions', 'create_recurring_todo'):
        # '12월 17일(목)부터 12월 18일(금)까지 매일 13:00–23:00(10시간)': no ISO dates, no two '~'
        # on one line (the chat draws them as a strikethrough).
        first = {'work_date': args['start_date'], 'start_time': args['time'], 'minutes': args['minutes']}
        from agent.repeat_phrases import weekday_label
        days = (day_text(args['start_date']) if args['start_date'] == args['end_date']
                else f"{day_text(args['start_date'])}부터 {day_text(args['end_date'])}까지 "
                     f"{weekday_label(args.get('weekdays'))}")
        when = (f"{days} {format_session_interval(first).replace('~', '–')}"
                f"({length_text(args['minutes'])}), 총 {len(args['dates'])}번")
        if action == 'create_recurring_sessions':
            title = db.execute('SELECT title FROM todo WHERE id=?', (args['todo_id'],)).fetchone()[0]
            return f"‘{title}’에 {when} 일정을 더할까요?"
        from services.plain_text import domain_label
        if args.get('minutes_assumed'):
            note = '\n\n얼마나 할지 말하지 않아서 1시간으로 잡았어요. 다르면 "1시간 반으로 해줘"처럼 말해 주세요.'
        else:
            note = ''
        return (f"‘{args['title']}’{_object_particle(args['title'])} {when} 추가할까요?{note}"
                f"\n\n분류: {domain_label(args['domain'])}"
                + (f"\n\n장소: {args['location']}" if args.get('location') else '')
                + ''.join('\n\n' + line for line in creation_detail_lines(args)))
    if action == 'create_todo':
        from services.plain_text import domain_label
        title = args['title']
        details = [creation_sentence(args)]
        if args.get('date') and args.get('time') and args.get('minutes') and crosses_midnight(args):
            details.append('자정을 넘겨서 끝은 다음 날이에요.')
        details.append(f"분류: {domain_label(args['domain'])}")
        if args.get('deadline'):
            due = day_text(args['deadline']) if _iso_day(args['deadline']) else args['deadline']
            details.append(f"마감: {due}" + (f" {args['deadline_time']}" if args.get('deadline_time') else ''))
        for key, label in (('location', '장소'), ('project', '프로젝트'), ('content', '내용')):
            if args.get(key):
                details.append(f"{label}: {args[key]}")
        if args.get('fixed'):
            details.append('고정 일정 (다른 일정 때문에 옮기지 않아요)')
        details.extend(creation_detail_lines(args))
        return '\n\n'.join(details)
    if action == 'update_todo':
        old = db.execute('SELECT * FROM todo WHERE id=?',(args['todo_id'],)).fetchone()
        if old and args['changes'].keys() & {'deadline', 'deadline_time'}:
            labels = {'deadline': '마감일', 'deadline_time': '마감 시각'}
            return f"{old['title']} (TODO ID:{old['id']}) · " + ', '.join(
                f"{labels.get(k, k)} {old[k] or '없음'} → {v or '없음'}" for k, v in args['changes'].items())
        labels = {'title': '제목', 'domain': '분류', 'progress': '진행 상태', 'minutes': '소요 시간',
                  'location': '장소', 'project': '프로젝트', 'content': '내용', 'notes': '노트', 'fixed': '고정',
                  'start_time': '기본 시작 시각', 'schedule_date': '계획 시작일', 'daily_minutes': '하루 목표 시간'}
        diffs = [f"{labels.get(k, k)}: {(old[k] if old else '') or '없음'} → {v if v not in ('', None) else '없음'}"
                 for k, v in args['changes'].items()]
        name = f"‘{old['title']}’" if old else '이 할 일'
        return f"{name}의 " + ', '.join(diffs) + '로 바꿀까요?'
    return f'{action}: '+json.dumps(args,ensure_ascii=False)


def _stage(action, args, ctx, rows=None, snapshots=None, *, delete_scope=None, summary=None):
    summary = summary or _change_summary(action,args,rows)
    ctx.registration_question = None
    ctx.approval_reconfirm = False
    ctx.delete_target_draft = None
    ctx.pending = {'action':action,'args':args,'summary':summary,'snapshots':snapshots or {}}
    if delete_scope is not None:
        ctx.pending['delete_scope'] = delete_scope
    if ctx.ui_mode == 'cli':
        print('\nAI > 변경 제안: '+summary.replace('–', '~'))
        print('AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.')
    return {'status':'awaiting_user_approval','action':action,'summary':summary,
            'instruction':'DB는 아직 변경되지 않았음. 사용자 승인 또는 조건 변경을 기다려야 함.'}


def _delete_scope_rows(scope):
    rows = _session_query(scope['start'], scope['end'], todo_id=scope.get('todo_id'))
    return [row for row in rows
            if ('ids' not in scope or row['id'] in scope['ids'])
            and ('title' not in scope or row['title'] == scope['title'])
            and ('time' not in scope or row['start_time'] == scope['time'])
            and not any(term in row['title'].lower() for term in scope.get('excluded', []))]


def _stage_scoped_sessions(scope, ctx, expected_ids=None):
    rows = _delete_scope_rows(scope)
    ids = sorted(row['id'] for row in rows)
    if expected_ids is not None and ids != expected_ids:
        raise AgentError('요청에서 확인한 회차와 삭제 대상이 달라. 날짜, 제목 또는 회차 ID를 다시 알려줘.')
    if not rows:
        return {'status':'no_changes','message':'해당 조건에 맞는 삭제 대상 회차가 없어.'}
    if len(rows) > MAX_BULK_DELETE:
        raise AgentError(f'한 번에 최대 {MAX_BULK_DELETE}회차까지 삭제할 수 있어.')
    ctx.last_range = (scope['start'], scope['end'])
    ctx.last_session_ids = set(ids)
    summary = None
    if ctx.ui_mode == 'streamlit' and len(rows) > 1 and scope['start'] == scope['end']:
        lines = [f"{scope['start']}에 시작하는 아래 일정 {len(rows)}건을 삭제할까요?", '']
        for row in rows:
            interval = format_session_interval(row).replace('~', '–').replace('(T)', ' (다음 날)')
            lines.append(f"- {interval} · {row['title']} (회차 {row['id']})")
        lines += ['', '할 일 자체와 다른 날짜에 시작하는 일정은 유지돼요.']
        summary = '\n'.join(lines)
    return _stage('delete_sessions_by_ids',
                  {'session_ids': ids, 'range': list(ctx.last_range),
                   'excluded_title_terms': scope.get('excluded', [])},
                  ctx, rows, {row['id']: _snapshot(row) for row in rows},
                  delete_scope={**scope, 'rows': [dict(row) for row in rows]}, summary=summary)


def _stage_delete_ids(a, ctx, *, scoped_title=None, scoped_time=None, scoped_todo_id=None, verified=False):
    raw = a.get('session_ids')
    if not isinstance(raw,list) or not raw:
        raise AgentError('삭제할 회차 ID 목록이 필요해.')
    ids = sorted({_int(x,'회차 ID') for x in raw})
    if len(ids)>MAX_BULK_DELETE:
        raise AgentError(f'한 번에 최대 {MAX_BULK_DELETE}회차까지 삭제할 수 있어.')
    if not ctx.last_range or not set(ids).issubset(ctx.last_session_ids):
        raise AgentError('삭제 대상은 먼저 날짜 범위 조회 도구로 확인해야 해.')
    rows = [_session(sid) for sid in ids]
    if any(not(ctx.last_range[0] <= r['work_date'] <= ctx.last_range[1]) for r in rows):
        raise AgentError('조회한 날짜 범위를 벗어나는 회차가 있어.')
    if not verified:
        explicit = re.fullmatch(
            r'\s*(?:수행\s*)?회차\s*(?:ID\s*[:：]?\s*)?(\d+)(?:번)?(?:을|를|만)?\s*'
            r'(?:삭제|지워|없애)\s*(?:해)?\s*(?:줘|주세요)[.!?]?', ctx.last_user_text, re.I)
        if not explicit or ids != [int(explicit[1])]:
            raise AgentError('삭제할 회차 ID 또는 날짜와 정확한 제목을 알려줘.')
    scope = {'start': ctx.last_range[0], 'end': ctx.last_range[1]}
    if scoped_todo_id is not None:
        scope['todo_id'] = scoped_todo_id
    if scoped_title is None and scoped_todo_id is None:
        scope['ids'] = ids
    else:
        if scoped_title is not None:
            scope['title'] = scoped_title
        if scoped_time:
            scope['time'] = scoped_time
    return _stage_scoped_sessions(scope, ctx, ids)


def _stage_delete_range(a, ctx, *, revision=None):
    if revision is not None:
        scope = {k: v for k, v in revision.items() if k != 'rows'}
        return _stage_scoped_sessions(scope, ctx)
    start,end = _range(a['start_date'],a['end_date'])
    # 명시적인 날짜 범위와 모델이 제시한 범위가 다르면 삭제하지 않는다.
    text = ctx.last_user_text
    m = re.search(r'(\d{1,2})월\s*(\d{1,2})일?\s*부터\s*(?:(\d{1,2})월\s*)?(\d{1,2})일?\s*까지', text)
    iso = re.search(r'(\d{4}-\d{2}-\d{2})\s*(?:부터|[~～])\s*(\d{4}-\d{2}-\d{2})(?:\s*까지)?',text)
    todo = re.search(r'\bTODO\s*ID\s*[:：#]?\s*(\d+)(?![\dA-Za-z_])(?:의)?', text, re.I)
    todo_id = int(todo[1]) if todo else None
    if a.get('todo_id') is not None and _int(a['todo_id'], 'TODO ID') != todo_id:
        raise AgentError('사용자가 지정한 TODO ID와 삭제 대상이 달라.')
    remaining = text
    if todo:
        remaining = remaining.replace(todo[0], ' ', 1)
    if m:
        month1, day1, month2, day2 = m.groups()
        first = _date(f'{month1}월 {day1}일')
        expected = (first, _date(end_after(first, int(month2) if month2 else None, int(day2))))
        if (start,end) != expected:
            raise AgentError(f'사용자가 지정한 날짜 범위 {expected[0]}~{expected[1]}와 요청된 삭제 범위가 달라. 다시 확인해 줘.')
        remaining = remaining.replace(m[0], ' ', 1)
    elif iso and (start,end) != (iso.group(1),iso.group(2)):
        raise AgentError('사용자가 지정한 날짜 범위와 삭제 범위가 달라. 다시 확인해 줘.')
    elif iso:
        remaining = remaining.replace(iso[0], ' ', 1)
    else:
        day = re.search(r'(?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})(?:에|의)?', remaining)
        expected = _user_evidence(text)['date_value']
        if not day or not expected or start != expected or end != expected:
            raise AgentError('삭제할 날짜 또는 기간을 정확히 지정해 줘.')
        remaining = remaining.replace(day[0], ' ', 1)
    if not re.fullmatch(r'\s*(?:(?:전체|전부|모든)\s*)?(?:수행\s*)?(?:일정|회차)(?:만|을|를)?\s*'
                        r'(?:(?:전부|모두)\s*)?(?:삭제|지워|없애)\s*(?:해)?\s*(?:줘|주세요)[.!?]?\s*', remaining):
        raise AgentError('삭제 범위를 특정할 수 없어. 제목 또는 회차 ID를 알려줘.')
    if a.get('exclude_title_terms'):
        raise AgentError('삭제 제외 조건을 사용자 확인 없이 적용할 수 없어.')
    return _stage_scoped_sessions({'start': start, 'end': end, 'todo_id': todo_id}, ctx)


def _stage_reschedule(a, ctx, *, confirmed_move=None):
    sid = a.get('session_id') or ctx.last_session_id
    if sid is None:
        raise AgentError('이동할 수행 회차를 먼저 조회해 줘.')
    sid = _int(sid, '회차 ID')
    text = ctx.last_user_text
    explicit_sessions = _explicit_ids(text, 'session')
    if explicit_sessions and explicit_sessions != {sid}:
        raise AgentError('사용자가 지정한 회차 ID와 수정 대상이 달라.')
    if not confirmed_move and _LEADING_LIST_POSITION.match(text):
        raise AgentError('목록 번호로 변경할 회차를 확인할 수 없어. 회차 ID를 알려줘.')
    if sid not in ctx.last_session_ids and not explicit_sessions:
        raise AgentError('수정할 회차를 먼저 get_sessions_by_range로 조회해 줘.')
    if len(ctx.last_session_ids) > 1 and not explicit_sessions:
        raise AgentError('회차가 여러 개야. 어떤 날짜/회차를 변경할지 사용자에게 질문해 줘.')
    s = _session(sid)
    explicit_todos = _explicit_ids(text, 'todo')
    if explicit_todos and explicit_todos != {s['todo_id']}:
        raise AgentError('사용자가 지정한 TODO에 속한 회차만 수정할 수 있어.')
    if s['fixed'] or str(s['todo_fixed']) in ('1','True'):
        raise AgentError('고정 일정은 자동으로 이동할 수 없어.')
    d = _date(a.get('date') or s['work_date'])
    t = _time(a.get('time') or s['start_time'])
    # Only the Python clarification handler can supply previously collected choices.
    collected = confirmed_move == (sid, d, t)
    date_evidence=_user_evidence(text)
    dates = re.findall(r'\d{4}-\d{1,2}-\d{1,2}', text)
    stated_date = date_evidence['date_value']
    if len(dates) == 2 and _date(dates[0]) == s['work_date']:
        stated_date = _date(dates[1])
    if not collected and d != (stated_date or s['work_date']):
        raise AgentError('사용자가 지정하지 않은 날짜로 임의 변경할 수 없어. 날짜를 질문해 줘.')
    if date_evidence['invalid_time']:
        raise AgentError('유효하지 않은 시작 시각이야. 00:00~23:59 사이로 알려줘.')
    stated_time = date_evidence['time_value']
    if not collected and (date_evidence['ambiguous_hour']
                          or (stated_time and t != stated_time)
                          or (not stated_time and t != s['start_time'])):
        raise AgentError('사용자가 지정한 시작 시각과 일치하지 않아. 시작 시각을 확인해 줘.')
    offset = a.get('offset_minutes')
    if offset is not None:
        stated = date_evidence['minutes_value']
        offset = _int(offset, '시간 이동 분', -10080, 10080)
        earlier = bool(re.search(r'당겨|당기|앞으로', text))
        later = bool(re.search(r'늦춰|늦추|미뤄|미루|뒤로', text))
        if (not stated or abs(offset) != stated or stated_time or d != s['work_date']
                or earlier == later or (offset > 0) != later):
            raise AgentError('사용자가 지정하지 않은 시간 이동 폭은 적용할 수 없어. 얼마나 옮길지 질문해 줘.')
        shifted = datetime.strptime(d+' '+t,'%Y-%m-%d %H:%M')+timedelta(minutes=offset)
        d,t=shifted.strftime('%Y-%m-%d'),shifted.strftime('%H:%M')
    minutes = _int(a.get('minutes', s['minutes']), '소요 시간', 1, 1440)
    if minutes != s['minutes'] and (offset is not None or minutes != date_evidence['minutes_value']
                                    or not re.search(r'소요|지속|동안|길이', text)):
        raise AgentError('사용자가 지정한 소요 시간과 일치하지 않아. 필요한 소요 시간을 확인해 줘.')
    return _stage_session_fields(ctx, s, {'work_date': d, 'start_time': t, 'minutes': minutes})


def _stage_session_fields(ctx, row, changes):
    """Stage a Python-validated selection without widening the LLM tool schema."""
    if (row['fixed'] and changes.get('fixed') is not False) or str(row['todo_fixed']) in ('1', 'True'):
        raise AgentError('고정 일정은 자동으로 변경할 수 없어.')
    d = _date(changes.get('work_date', row['work_date']))
    t = _time(changes.get('start_time', row['start_time']))
    minutes = _int(changes.get('minutes', row['minutes']), '소요 시간', 1, 1440)
    location = changes.get('location', row['location'])
    ok, reason = session_valid(d,t,minutes,row['deadline'],row['deadline_time'])
    if not ok:
        raise AgentError(reason)
    conflict, reason = session_collision(d,t,minutes,location,row['todo_id'],exclude_session_id=row['id'])
    travel = travel_sentence(conflict) if reason == TRAVEL_SHORT else ''
    if conflict and not travel:
        raise AgentError(f'일정 충돌: {conflict["title"]} ({reason})')
    ctx.last_session_id = row['id']
    ctx.last_todo_id = row['todo_id']
    args = {'session_id':row['id'],'date':d,'time':t,'minutes':minutes}
    if 'location' in changes:
        args['location'] = location
    if 'fixed' in changes:
        args['fixed'] = changes['fixed']
    if travel:
        args['allow_travel'] = True  # UI 8단계: only the gap is short; say so and wait for 승인
    result = _stage('reschedule_session', args, ctx,
                    snapshots={row['id']:_snapshot(row), 'todo':dict(_todo(row['todo_id']))})
    if travel:
        ctx.pending['summary'] = result['summary'] = (
            result['summary'] + f"\n\n다만 앞뒤 일정 ‘{conflict['title']}’과 장소가 달라요. {travel}")
    return result




def _validate_reschedule_plan(edits):
    """가상 최종 일정 전체를 검사한다. DB는 변경하지 않는다."""
    if not edits or len(edits) > MAX_BULK_DELETE:
        raise AgentError('변경할 회차가 없거나 너무 많아.')
    by_id = {}
    for e in edits:
        sid = _int(e['session_id'], '회차 ID')
        if sid in by_id:
            raise AgentError('같은 회차가 중복으로 지정됐어.')
        s = _session(sid)
        if s['fixed'] or str(s['todo_fixed']) in ('1', 'True'):
            raise AgentError(f"'{s['title']}' 고정 일정은 변경할 수 없어.")
        new_time = _time(e['time'])
        new_date = _date(e['date']) if e.get('date') else s['work_date']
        ok, reason = session_valid(new_date, new_time, s['minutes'], s['deadline'], s['deadline_time'])
        if not ok:
            raise AgentError(f"{new_date} {s['title']}: {reason}")
        by_id[sid] = {'row': s, 'time': new_time, 'date': new_date}

    if any(v['date'] != v['row']['work_date'] for v in by_id.values()):
        # 12-18: sessions that change day are checked against the other sessions and against each other.
        spans = {}
        for sid, edit in by_id.items():
            start = datetime.fromisoformat(f"{edit['date']}T{edit['time']}")
            spans[sid] = (start, start + timedelta(minutes=int(edit['row']['minutes'])))
            conflict, reason = session_collision(edit['date'], edit['time'], edit['row']['minutes'],
                                                 edit['row']['location'], edit['row']['todo_id'],
                                                 exclude_session_id=sid, exclude_session_ids=tuple(by_id),
                                                 travel=False)
            if conflict:
                raise AgentError(f"‘{edit['row']['title']}’이(가) ‘{conflict['title']}’ 일정과 겹쳐요.")
        for a in spans:
            for b in spans:
                if a < b and spans[a][0] < spans[b][1] and spans[b][0] < spans[a][1]:
                    raise AgentError('옮길 일정끼리 시간이 겹쳐요.')
        return by_id
    planned_times = {sid: edit['time'] for sid, edit in by_id.items()}
    for sid, edit in by_id.items():
        row = edit['row']
        conflict, reason = session_collision(row['work_date'], edit['time'], row['minutes'], row['location'],
                                             row['todo_id'], exclude_session_id=sid,
                                             planned_times=planned_times)
        if conflict:
            raise AgentError(f"{row['work_date']}: '{row['title']}' / '{conflict['title']}' {reason}")
    return by_id


def _stage_reschedule_plan(a, ctx):
    edits = a['edits']
    checked = _validate_reschedule_plan(edits)
    snapshots = {sid: _snapshot(v['row']) for sid, v in checked.items()}
    return _stage('reschedule_plan', {'edits': [{'session_id': sid, 'time': v['time'],
                                                **({'date': v['date']} if v['date'] != v['row']['work_date'] else {})}
                                               for sid, v in checked.items()]},
                  ctx, snapshots=snapshots)


def _stage_bulk_reschedule(a, ctx):
    """하루에 회차가 하나씩 있는 반복 TODO의 시작 시간을 안전하게 일괄 수정."""
    todo = _todo(a['todo_id'])
    start, end = _range(a['start_date'], a['end_date'])
    new_time = _time(a['time'])
    rows = _session_query(start, end, todo_id=todo['id'])
    if not rows:
        raise AgentError('해당 기간에 수정할 수행 회차가 없어.')
    if len(rows) > MAX_BULK_DELETE:
        raise AgentError(f'한 번에 {MAX_BULK_DELETE}회차까지만 변경할 수 있어.')
    dates = [r['work_date'] for r in rows]
    if len(set(dates)) != len(dates):
        raise AgentError('같은 날짜에 회차가 여러 개라 일괄 수정할 수 없어. 개별 회차를 지정해 줘.')
    snapshots = {'todo': dict(todo)}
    planned_times = {row['id']: new_time for row in rows}
    for row in rows:
        s = _session(row['id'])
        if s['fixed'] or str(s['todo_fixed']) in ('1', 'True'):
            raise AgentError(f"{s['work_date']} 고정 일정은 변경할 수 없어.")
        ok, why = session_valid(s['work_date'], new_time, s['minutes'], s['deadline'], s['deadline_time'])
        if not ok:
            raise AgentError(f"{s['work_date']}: {why}")
        conflict, why = session_collision(s['work_date'], new_time, s['minutes'], s['location'],
                                          s['todo_id'], exclude_session_id=s['id'], planned_times=planned_times)
        if conflict:
            raise AgentError(f"{s['work_date']}: '{conflict['title']}' 일정과 충돌해 ({why})")
        snapshots[s['id']] = _snapshot(s)
    args = {'todo_id': todo['id'], 'session_ids': [r['id'] for r in rows],
            'start_date': start, 'end_date': end, 'time': new_time}
    return _stage('reschedule_todo_sessions', args, ctx, snapshots=snapshots)


def _verified_todo(a, ctx, *, active=True, verified_selection=False):
    tid = a.get('todo_id') or ctx.selected_todo_id
    if tid is None:
        raise AgentError('어떤 TODO인지 먼저 검색해 줘.')
    tid = _int(tid, 'TODO ID')
    text = ctx.last_user_text
    explicit_todos = _explicit_ids(text, 'todo')
    if not verified_selection:
        if _explicit_ids(text, 'session') or _LEADING_LIST_POSITION.match(text):
            raise AgentError('회차 ID나 목록 번호로 TODO ID를 대신할 수 없어. TODO ID를 확인해 줘.')
        if explicit_todos and explicit_todos != {tid}:
            raise AgentError('사용자가 지정한 TODO ID와 변경 대상이 달라.')
    if tid not in ctx.last_todo_ids and tid not in explicit_todos:
        raise AgentError('실제 DB에서 TODO를 먼저 검색해야 해.')
    if len(ctx.last_todo_ids) > 1 and ctx.selected_todo_id != tid and tid not in explicit_todos:
        raise AgentError('TODO 후보가 여러 개야. 사용자에게 번호를 확인해 줘.')
    return _todo(tid, active=active)


def _user_evidence(raw):
    raw = str(raw or '')
    raw = re.sub(r'"[^"]*"|“[^”]*”|\'[^\']*\'|‘[^’]*’', ' ', raw)
    date_mentioned = bool(re.search(r'오늘|내일|모레|이번\s*주|다음\s*주|[월화수목금토일]요일|\d{1,4}\s*[-/.년]\s*\d{1,2}|\d{1,2}월',raw))
    clock = r'(?<![\d:])\d+(?:\s*:\s*\d+)+(?![\d:])'
    invalid_time = any(not timeparse(re.sub(r'\s+', '', token)) for token in re.findall(clock, raw))
    tm = re.search(
        clock + r'|정오|자정|'
        r'(?<!\d)(?:(?:오전|오후|아침|저녁|밤|낮)\s*)?'
        rf'(?:\d+|(?<![가-힣]){HOUR_NUMBER})\s*시(?!간)(?:\s*(?:\d+\s*분|반))?', raw)
    # 시간 표현과 소요 시간(2시간)을 혼동하지 않는다.
    time_value = ''
    ambiguous_hour = None
    if tm:
        phrase = re.sub(r'\s+', ' ', tm.group()).strip()
        if '시' in phrase and not re.search(r'오전|오후|아침|저녁|밤|낮', phrase):
            hour_match = re.search(r'(\d{1,2})\s*시', phrase)
            if hour_match and 1 <= int(hour_match.group(1)) <= 12:
                ambiguous_hour = int(hour_match.group(1))
        if ambiguous_hour is None:
            normalized = re.sub(r'\s*시\s*반$', '시 30분', phrase.replace('낮', '오후'))
            normalized = re.sub(r'(\d)\s+시', r'\1시', normalized)
            normalized = re.sub(r'(\d)\s+분', r'\1분', normalized)
            if ':' in normalized:
                normalized = re.sub(r'\s+', '', normalized)
            time_value = clock_value(normalized) or timeparse(normalized)
            invalid_time = invalid_time or not time_value
    duration = extract_duration(raw[:tm.start()] + ' ' + raw[tm.end():] if tm else raw)
    # Capture complete numeric tokens, including malformed ones, before normalizing.
    tokens = re.finditer(
        r'(?<!\d)(?:\d{4}(?:[./-]\d+){2,}|(?:(?:\d{4})년\s*)?\d+월\s*\d+일)(?!\d)', raw)
    parsed_dates = []
    invalid_date = ''
    for token in tokens:
        value = token.group()
        if re.fullmatch(r'\d{4}([./-])\d+\1\d+', value):
            value = re.sub(r'[./]', '-', value)
        try:
            if not re.fullmatch(r'\d{4}-\d{1,2}-\d{1,2}|(?:(?:\d{4})년\s*)?\d{1,2}월\s*\d{1,2}일', value):
                raise AgentError('잘못된 날짜 형식')
            parsed_dates.append(_date(value))
        except AgentError:
            invalid_date = token.group()
            break
    date_value = '' if invalid_date else parsed_dates[0] if parsed_dates else dateparse(raw) if date_mentioned else ''
    return {'date':date_mentioned or bool(parsed_dates) or bool(invalid_date),
            'time':bool(tm),'minutes':duration is not None,'invalid_time':invalid_time,'invalid_date':invalid_date,
            'date_value':date_value,'time_value':time_value,'minutes_value':duration,'ambiguous_hour':ambiguous_hour}


def _need_info(ctx, intent, fields, question):
    if (intent == 'create_todo' and ctx.draft == {'intent': intent, 'fields': fields}
            and ctx.draft_question == question):
        _audit('registration_collect_unchanged', question=question,
               filled_fields=sorted(key for key, value in fields.items() if value))
    ctx.registration_question = None
    ctx.draft = {'intent':intent,'fields':fields}
    ctx.draft_question = question
    print('AI > '+question)
    return {'status':'needs_information','question':question,'draft':dict(fields)}


# 12-20: '일정 추가할래', '일정 추가할 거예요' name no activity: ask for it instead of registering '일정 추가'
_BARE_REQUEST = re.compile(r'\s*(?:새\s*|새로운\s*)?(?:일정|할\s*일)\s*(?:을|를|도|좀)?\s*(?:하나\s*)?(?:만\s*)?'
                           r'(?:(?:추가|등록)(?:\s*(?:하|할|해)[가-힣\s]{0,8})?|(?:만들|넣|잡)(?:고|어|아|을|래|자|려)[가-힣\s]{0,8}|만들래)[.!?~\s]*')


def _not_a_registration_title(raw):
    return bool(_BARE_REQUEST.fullmatch(raw) or re.fullmatch(r'\s*(?:일정\s*)?(?:등록|추가|저장|진행|해)(?:\s*해)?\s*(?:줘|주세요|해줘)?[.!?\s]*', raw)
                or re.fullmatch(r'(?:(?:TODO\s*|회차\s*)?ID\s*[:：#]?\s*\d+(?:번)?|\d+\s*번)[.!]?', raw, re.I)
                or re.search(r'왜\s*자꾸|또\s*물어|이미\s*말했|답답해|짜증\s*(?:나|난)|화가\s*나|그만\s*물어', raw))


def _audit_unchanged_registration(ctx):
    if ctx.draft:
        _audit('registration_collect_unchanged', question=ctx.draft_question,
               filled_fields=sorted(key for key, value in ctx.draft['fields'].items() if value))


PLACE_ANSWER = re.compile(
    r'^(?:(?:장소|위치)(?:는|은)?\s*(?P<place>[^?？]{1,30}?)|(?P<at>[가-힣A-Za-z0-9 ]{1,20}?)에서)'
    r'\s*(?:이야|야|예요|이에요|입니다|해|해요|할\s*거야|할게|(?:으로|로)\s*해\s*(?:줘|주세요)|(?:으로|로))?[.!]?$')


def place_answer(raw):
    """12-18: '장소는 학교 연구실', '카페에서' → the place, or None."""
    match = PLACE_ANSWER.match(raw.strip())
    if not match:
        return None
    place = (match['place'] or match['at'] or '').strip()
    if not place or re.search(r'\d|오늘|내일|모레|일정|시간', place):
        return None
    return place


def _with_note(result, note):
    for key in ('question', 'message'):
        if result and result.get(key):
            return {**result, key: note + ' ' + result[key]}
    return result


def _resume_draft(raw, ctx):
    """짧은 후속 답변은 Ollama를 거치지 않고 기존 슬롯에 정확히 결합."""
    if not ctx.draft or ctx.draft['intent'] != 'create_todo':
        return None
    if raw.lower().strip() in NO_WORDS:
        ctx.draft = None
        msg='등록을 취소했어. DB는 변경하지 않았어.'
        print('AI > '+msg)
        return {'status':'cancelled','message':msg}
    if raw.lower().strip().rstrip('.!') in YES_WORDS:
        return _need_info(ctx, 'create_todo', dict(ctx.draft['fields']), ctx.draft_question)
    evidence=_user_evidence(raw)
    fields=dict(ctx.draft['fields'])
    if _not_a_registration_title(raw) or raw.rstrip().endswith('?'):
        return _need_info(ctx, 'create_todo', fields, ctx.draft_question)
    if evidence['invalid_time']:
        return _stage_create(fields, ctx)
    if not fields.get('title') and not any(evidence[key] for key in ('date', 'time', 'minutes')):
        title = raw.strip(' "\'“”‘’').rstrip('.! ')
        if title:
            fields['title'] = title
            return _stage_create(fields, ctx)
    if fields.get('ambiguous_hour') and raw.strip() in ('오전','오후','아침','저녁','밤'):
        hour=int(fields.pop('ambiguous_hour'))
        if raw.strip() in ('오후','저녁','밤') and hour<12: hour+=12
        elif raw.strip() in ('오전','아침') and hour==12: hour=0
        fields['time']=f'{hour:02d}:00'
        ctx.draft={'intent':'create_todo','fields':fields}
        return _stage_create(fields,ctx)
    if evidence['date_value']: fields['date']=evidence['date_value']
    if evidence['time_value']: fields['time']=evidence['time_value']
    if evidence['minutes_value']: fields['minutes']=evidence['minutes_value']
    if re.search(r'시간\s*없이|시간\s*미정|할\s*일\s*로만|TODO\s*로만',raw,re.I):
        ctx.draft={'intent':'create_todo','fields':fields}
        return _stage_create(fields,ctx)
    place = place_answer(raw)
    if place:  # 12-18: '장소는 학교 연구실' while a question is open: keep it and ask the same question again
        fields['location'] = place
        ctx.draft = {'intent': 'create_todo', 'fields': fields}
        code = ord(place[-1]) - 0xAC00
        ro = '으로' if 0 <= code < 11172 and code % 28 not in (0, 8) else '로'
        return _with_note(_stage_create(fields, ctx), f'장소는 {place}{ro} 할게요.')
    old_time = fields.get('time')
    if evidence['ambiguous_hour'] and old_time and not evidence['time_value']:
        # 12-18: '아니 10시' for a 09:00 draft: the same half of the day as before, and say it changed
        hour = int(evidence['ambiguous_hour']) % 12 + (12 if int(old_time[:2]) >= 12 else 0)
        minute = 30 if re.search(r'\d\s*시\s*반', raw) else 0
        fields['time'] = f'{hour:02d}:{minute:02d}'
        fields.pop('ambiguous_hour', None)
        ctx.draft = {'intent': 'create_todo', 'fields': fields}
        return _with_note(_stage_create(fields, ctx), f"시작을 {fields['time']}로 바꿨어요.")
    if evidence['date_value'] or evidence['time_value'] or evidence['minutes_value'] or evidence['ambiguous_hour']:
        ctx.draft={'intent':'create_todo','fields':fields}
        result = _stage_create(fields,ctx)
        if evidence['time_value'] and old_time and evidence['time_value'] != old_time:
            result = _with_note(result, f"시작을 {evidence['time_value']}로 바꿨어요.")
        return result
    if (ctx.draft_question or '').startswith('어느 분류에 넣을까?') and len(raw) <= 20:
        # 12-20: '기타' went to the model, which answered as if it were an edit: ask the same question again
        return _with_note(_need_info(ctx, 'create_todo', fields, ctx.draft_question), '네 가지 중에서 골라 주세요.')
    # 일반 답변(예: 장소 변경)은 모델에게 맡기되 draft는 유지
    return None


def _audit(kind, **data):
    log_dir = LOG_DIR
    if API_MODE:
        # Beta: off unless asked for, in the device's own folder, and never what the user wrote.
        if os.environ.get('TODO_AGENT_DEBUG') != '1':
            return
        log_dir = device_scope.current().folder / 'logs'
        data = {key: data[key] for key in ('intent', 'correction', 'action', 'changed') if key in data}
    elif os.environ.get('TODO_AGENT_DEBUG','1') == '0':
        return
    entry={'timestamp':korea_now().isoformat(),'event':kind, **data}
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / 'agent_debug_v27.jsonl','a',encoding='utf-8') as f:
            f.write(json.dumps(entry,ensure_ascii=False,default=str)+'\n')
    except OSError:
        pass


_SCHEDULE_CREATE_SUFFIX = re.compile(
    r'\s*일정\s*(?:을|를|에|으로)?\s*(?:추가|등록|넣어|만들|생성|잡아)'
    r'\s*(?:해|어|아|해\s*줄|해\s*주실)?\s*(?:줘|주세요|줘요|할래|할게|래|줄래)?[.!?\s]*$'
)
_TIMED_CREATE_SUFFIX = re.compile(
    r'\s*(?:일정\s*(?:으로|을|를)?\s*)?(?:추가|등록|만들어|잡아)'
    r'\s*(?:해)?\s*(?:줘|주세요)[.!?\s]*$'
)
_SCHEDULE_TITLE_METADATA = re.compile(
    r'(?<!\w)(?:'
    r'\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|'
    r'(?:(?:이번|다음)\s*주\s*)?[월화수목금토일]요일|오늘|내일|모레|'
    r'정오|자정|(?:(?:오전|오후|아침|저녁|밤|낮)\s*)?'
    rf'(?:\d{{1,2}}\s*:\s*\d{{2}}|{HOUR_NUMBER}\s*시(?!간)(?:\s*(?:\d{{1,2}}\s*분|반|정각))?)|'
    rf'{HOUR_NUMBER}\s*시간(?:\s*(?:{MINUTE_NUMBER}\s*분|반))?|{MINUTE_NUMBER}\s*분(?:짜리)?|반\s*시간'
    r')(?:\s*(?:부터|동안|으로|에|간|로))?(?!\w)'
)


def _schedule_title(raw, proposed=''):
    """Extract a title from the registration clause and its supporting text."""
    quotes = r'"([^"]+)"|“([^”]+)”|\'([^\']+)\'|‘([^’]+)’'
    named = re.search(r'(?:제목|이름)(?:은|는|을|를)?\s*[:：]?\s*(?:' + quotes + ')', raw)
    if named and re.search(r'추가|등록|넣어|잡아', raw[:named.start()] + raw[named.end():]):
        return next(value for value in named.groups() if value)
    # A date correction may restate the complete request, including its new title.
    raw = re.sub(r'^(?:날짜|일시)(?:는|를)\s*(?=\d{4}[-/.])', '', raw)
    raw = re.sub(r'(추가|등록)(?:로|으로)\s*(?:고칠게|정정할게|변경할게)[.!]?$', r'\1해줘', raw)
    clauses = re.split(r'(?<=[.!?])\s+', raw)
    requests = []
    for index, clause in enumerate(clauses):
        suffix = _SCHEDULE_CREATE_SUFFIX.search(clause)
        if not suffix and _SCHEDULE_TITLE_METADATA.search(raw):
            suffix = _TIMED_CREATE_SUFFIX.search(clause)
        if suffix:
            requests.append((index, suffix.start()))
    if len(requests) != 1:
        return proposed
    index, end = requests[0]
    body = clauses[index][:end].strip()
    marker = _SCHEDULE_TITLE_METADATA.search(body)
    if marker and not _SCHEDULE_TITLE_METADATA.sub('', body[marker.start():]).strip():
        subject = body[:marker.start()].rstrip()
        if len(subject) >= 2 and '가' <= subject[-2] <= '힣':
            particle = '을' if (ord(subject[-2]) - ord('가')) % 28 else '를'
            if subject.endswith(particle):
                return subject[:-1]
    request_text = ' '.join([*clauses[:index], body])
    explicit = re.search(r'(?:^|[\s,，])제목\s*[:：]\s*(.+)', request_text)
    if explicit:
        explicit_quote = re.match(quotes, explicit.group(1))
        if explicit_quote:
            return next(value for value in explicit_quote.groups() if value)
        value = re.split(r'[.!?](?:\s|$)|[,，]', explicit.group(1), maxsplit=1)[0].strip()
        return value.strip('"“”\'‘’').strip()
    quoted = re.findall(quotes, request_text)
    if len(quoted) == 1:
        return next(value for value in quoted[0] if value)
    if re.search(r'제목\s*(?:은|을)|["“”\'‘’]', request_text):
        return proposed
    if index and re.fullmatch(
            r'(?:시작\s*(?:으로|해서|하는|하도록)|이대로|그렇게)?',
            _SCHEDULE_TITLE_METADATA.sub(' ', body).strip()):
        activity = _SCHEDULE_TITLE_METADATA.sub(' ', clauses[index - 1]).strip(' ,，.!?')
        activity = re.sub(r'\s*(?:할\s*거야|하려고\s*해|할\s*예정이야)\s*$', '', activity)
        if activity:
            return ' '.join(activity.split())
    if not _SCHEDULE_TITLE_METADATA.sub(' ', body).strip(' ,，.'):
        return ''
    if index < len(clauses) - 1:
        # Use the action clause rather than a model title copied from a trailing qualifier.
        return ' '.join(_SCHEDULE_TITLE_METADATA.sub(' ', body).split()).strip(' ,，.')
    source = proposed or body
    if proposed and not re.search(rf'(?<!\w){re.escape(proposed)}(?!\w)', body):
        source = re.sub(r'\s*일정$', '', proposed).strip()
        if not source or not re.search(rf'(?<!\w){re.escape(source)}(?!\w)', body):
            return proposed
    title = ' '.join(_SCHEDULE_TITLE_METADATA.sub(' ', source).split()).strip(' ,，.')
    return title


def _domain_in_text(raw):
    match = re.search(r'(?<![\w])(?:' + '|'.join(map(re.escape, DOMAINS)) + r')(?![A-Za-z])', raw, re.I)
    return next((domain for domain in DOMAINS if match and domain.casefold() == match[0].casefold()), None)


def _registration_domain(title, fallback):
    if re.search(r'수업|강의|과제|시험\s*(?:공부|준비)|(?:중간|기말)\s*고사|공부|스터디|복습|예습|학습|자격증', title):
        return 'Class Study'
    if re.search(r'면접|취업|자소서|이력서|인턴|출근|알바|면담|진로|포트폴리오', title):
        return 'Careers'  # 12-18: '교수님 면담' is 진로·일 even when the model guessed 생활
    if fallback:
        return fallback
    if re.search(r'면접|취업|자소서|이력서|인턴|회사|출근|업무|알바', title):
        return 'Careers'
    if re.search(r'친구|가족|엄마|아빠|부모님|생신|생일|데이트|모임|약속', title):
        return 'Relationship'
    return 'Lifestyle'


def _stage_create(a, ctx, *, previous_move=None):
    """정보 부족 시 DB를 만지지 않고 질문. 모델이 만들어낸 날짜/시간/분은 폐기."""
    old_fields = ctx.draft['fields'] if ctx.draft and ctx.draft.get('intent') == 'create_todo' else {}
    fields = dict(old_fields)
    raw = ctx.last_user_text
    evidence = _user_evidence(raw)
    if evidence['invalid_date']:
        raise AgentError(f"존재하지 않거나 형식이 잘못된 날짜야: {evidence['invalid_date']}. 올바른 날짜를 알려줘.")
    for key, value in a.items():
        if key not in {'date', 'time', 'minutes'} and value is not None and value != '' and fields.get(key) in (None, ''):
            fields[key] = value
    # Schedule coordinates come only from the user's turn or retained draft.
    if evidence['date_value']:
        fields['date'] = evidence['date_value']
    if evidence['time_value']:
        fields['time'] = evidence['time_value']
        fields.pop('ambiguous_hour', None)
    elif evidence['ambiguous_hour'] and not old_fields.get('time'):
        fields['ambiguous_hour'] = evidence['ambiguous_hour']
    if evidence['minutes_value'] is not None:
        fields['minutes'] = evidence['minutes_value']
    from agent.understand import time_span
    span = time_span(raw)
    if span:
        # 12-18: '내일 오후 1시부터 9시까지 공부 추가해줘': the range gives the start and the length
        fields['time'], fields['minutes'] = span
        fields.pop('ambiguous_hour', None)
        evidence = {**evidence, 'invalid_time': None}
    if evidence['invalid_time']:
        if old_fields.get('time'):
            fields['time'] = old_fields['time']
        else:
            fields.pop('time', None)
        return _need_info(ctx, 'create_todo', fields, '유효하지 않은 시작 시각이야. 00:00~23:59 사이로 알려줘.')
    # 마감일/장소/고정 여부도 사용자가 말하지 않았는데 모델이 생성한 값이면 버린다.
    if not re.search(r'마감|기한|까지|데드라인', raw) and not old_fields.get('deadline'):
        fields.pop('deadline', None)
        fields.pop('deadline_time', None)
    location = str(fields.get('location') or '').strip()
    if location and location not in raw and location != old_fields.get('location'):
        fields.pop('location', None)
    if not fields.get('location'):
        from services.places import named_place
        place = named_place(raw)  # UI 8단계: '학교에서 스터디' with 학교 on the map
        if place:
            fields['location'] = place
    if not re.search(r'고정|반드시|수업|회의', raw) and not old_fields.get('fixed'):
        fields['fixed'] = False
    title = _schedule_title(raw, str(fields.get('title') or '').strip())
    if title and (_not_a_registration_title(title) or (_BARE_REQUEST.fullmatch(raw) and not old_fields.get('title'))):
        title = old_fields.get('title') or ''
    from agent.casual import tidy_title
    if span and title:  # '9시까지 공부' left over from the range
        title = re.sub(r'^(?:(?:오전|오후|저녁|밤|아침|새벽)\s*)?\d{1,2}(?::\d{2}|\s*시(?:\s*반|\s*\d{1,2}\s*분)?)\s*까지\s*', '', title).strip()
        title = re.sub(r'^(?:반|\d{1,2}\s*분)\s*까지\s*', '', title).strip()
    fields['title'] = title = tidy_title(title)
    domain_source = re.sub(r'"[^"]*"|“[^”]*”|\'[^\']*\'|‘[^’]*’', ' ', raw)
    named_domain = _domain_in_text(domain_source)
    explicitly_named = named_domain and (
        re.search(r'분류|영역|카테고리', domain_source)
        or re.search(re.escape(named_domain) + r'\s*(?:으)?로', domain_source, re.I))
    if explicitly_named:
        fields['domain'], fields['domain_selected'] = named_domain, True
    missing_title = not title or len(title) > 200
    assumed_time = None
    # A dated intake that starts without a title defaults bare early hours to
    # afternoon. Named requests retain the usual AM/PM clarification.
    if ((missing_title or fields.get('ask_domain')) and fields.get('date')
            and not fields.get('time') and 1 <= (fields.get('ambiguous_hour') or 0) <= 6):
        assumed_time = fields['time'] = f"{fields.pop('ambiguous_hour') + 12:02d}:00"
    if missing_title:
        fields['title'] = ''
        fields['ask_domain'] = True
        question = '어떤 할 일을 등록할까?'
        if assumed_time:
            question = f"시작 시각은 {assumed_time}으로 해석했어. {question}"
        return _need_info(ctx, 'create_todo', fields, question)
    if fields.get('ask_domain') and not fields.get('domain_selected'):
        return _need_info(ctx, 'create_todo', fields,
                          '어느 분류에 넣을까? ' + ', '.join(DOMAINS))
    domain = (fields.get('domain') if fields.get('domain_selected')
              else _registration_domain(title, fields.get('domain')))
    if domain not in DOMAINS:
        raise AgentError('domain은 Class Study, Careers, Relationship, Lifestyle 중 하나야.')
    deadline = _date(fields.get('deadline'), required=False)
    deadline_time = _time(fields.get('deadline_time'), required=False)
    d = _date(fields.get('date'), required=False)
    t = _time(fields.get('time'), required=False)
    todo_only = bool(re.search(r'시간\s*없이|시간\s*미정|할\s*일\s*로만|TODO\s*로만|일단\s*등록', raw, re.I))
    scheduled_request = fields.get('scheduled_request') or bool(re.search(
        r'일정\s*(?:을|를|에|으로)?\s*(?:추가|등록|넣어|만들|잡아)', raw))
    fields['scheduled_request'] = scheduled_request
    if todo_only:
        fields['scheduled_request'] = False  # Keep the user's unscheduled choice through the next answer.
        if d and not deadline:
            fields['deadline'] = deadline = d  # 날짜만 있는 TODO는 마감일로 보존
        d, t = '', ''
        fields['date'] = ''
        fields['time'] = ''
    elif scheduled_request and not d and not t:
        # A6: no date or time → code suggests free slots instead of asking for them.
        return suggest_for_draft(ctx, fields)
    elif d and not t:
        if not fields.get('ambiguous_hour'):
            return suggest_for_draft(ctx, fields, day=d)
        duration_question = ' 소요 시간도 알려줘. 예: 30분' if not fields.get('minutes') else ''
        question = f"{fields['ambiguous_hour']}시는 오전이야, 오후야?"
        return _need_info(ctx, 'create_todo', fields, question + duration_question)
    elif t and not d:
        duration_question = ' 소요 시간도 알려줘. 예: 30분' if not fields.get('minutes') else ''
        return _need_info(ctx, 'create_todo', fields, '어느 날짜에 할까?' + duration_question)
    if d and t and not fields.get('minutes'):
        return _need_info(ctx, 'create_todo', fields, '얼마나 할 예정이야? 예: 1시간, 30분')
    if fields.get('ask_schedule_domain') and not fields.get('domain_selected'):
        return _need_info(ctx, 'create_todo', fields,
                          '어느 분류에 넣을까? ' + ', '.join(DOMAINS))
    minutes = _int(fields['minutes'], '소요 시간', 1, 1440) if fields.get('minutes') else 0
    loc = str(fields.get('location') or '').strip()[:100]
    if d:
        ok, reason = session_valid(d,t,minutes,deadline,deadline_time)
        if not ok:
            fields.pop('time',None)
            return _need_info(ctx,'create_todo',fields,f'{reason} 다른 시작 시간을 알려줄래?')
    args = {'title':title,'content':str(fields.get('content') or '')[:1000],
            'domain':domain,'deadline':deadline,'deadline_time':deadline_time,
            'date':d,'time':t,'minutes':minutes,'location':loc,
            'project':str(fields.get('project') or '')[:100], 'fixed':bool(fields.get('fixed') or False)}
    return stage_single_creation(args, ctx, previous_move=previous_move)


def suggest_for_draft(ctx, fields, *, day='', mode=None):
    """Free slots for the TODO being registered, shown as numbered lines and buttons."""
    from agent import time_suggest
    old = fields.get('suggest') or {}
    if mode in ('weekend', 'other_day'):
        day = ''
    elif mode:
        day = old.get('day', '')
    meal = old.get('meal') or time_suggest.meal_of(fields.get('title')) or time_suggest.meal_of(ctx.last_user_text)
    minutes = fields.get('minutes') or time_suggest.DEFAULT_MINUTES
    deadline = _date(fields.get('deadline'), required=False)
    slots = time_suggest.find_slots(
        minutes, deadline=deadline, deadline_time=_time(fields.get('deadline_time'), required=False) or '',
        day=day, meal=meal, mode=mode, shown=old.get('slots', ()) if mode else (),
        location=str(fields.get('location') or ''))
    fields = dict(fields)
    if not day:
        fields.pop('date', None)
    fields['suggest'] = {'slots': slots, 'day': day, 'meal': meal}
    return _need_info(ctx, 'create_todo', fields, time_suggest.question(
        slots, minutes_given=bool(fields.get('minutes')), meal=meal, day=day))


def pick_suggested(ctx, slot):
    """A suggested slot was chosen: fill the draft and continue the usual registration."""
    fields = dict(ctx.draft['fields'])
    fields.pop('suggest', None)
    fields.update(date=slot['date'], time=slot['time'], minutes=fields.get('minutes') or slot['minutes'])
    ctx.draft = {'intent': 'create_todo', 'fields': fields}
    return _stage_create(fields, ctx)


def stage_single_creation(args, ctx, *, move=None, previous_move=None, keep=None, split=None):
    """keep: the overlapping session the user chose to keep as it is ([겹쳐도 그대로 저장]).
    split (12-18): the session the new one goes inside ([사이에 끼워 넣기]); it is cut in two around it."""
    if keep:
        args = args | {'allow_overlap': True}
    if split:
        from agent.creation_conflict import can_split, split_parts
        if dict(_session(split['id'])) != split or not can_split(args, split):
            raise AgentError('기존 일정이 바뀌었거나 사이에 넣을 수 없어요. 다시 말해 주세요.')
        ctx.draft = None
        ctx.draft_question = ''
        (a_start, a_min), (b_start, b_min) = split_parts(args, split)
        end = lambda s, m: (datetime.fromisoformat(f"{split['work_date']}T{s}") + timedelta(minutes=m)).strftime('%H:%M')  # noqa: E731
        hours = lambda m: f'{m // 60}시간 {m % 60}분' if m % 60 and m // 60 else f'{m // 60}시간' if m >= 60 else f'{m}분'  # noqa: E731
        left = a_min + b_min
        summary = (f"‘{split['title']}’{_object_particle(split['title'])} {a_start}–{end(a_start, a_min)}, "
                   f"{b_start}–{end(b_start, b_min)}로 나누고 그 사이에 넣을까요? "
                   f"‘{split['title']}’{'은' if _object_particle(split['title']) == '을' else '는'} "
                   f"{hours(left)}으로 줄어요.\n\n" + _change_summary('create_todo', args))
        result = _stage('create_todo', args, ctx, summary=summary)
        ctx.pending['conflict_split'] = split
        return result
    if not move and not keep:
        row, reason = creation_collision(args)
        if row and previous_move and previous_move['original']['id'] == row['id']:
            move = previous_move
        elif row:
            state, question = conflict_state(args, row, reason)
            ctx.pending = None
            result = _need_info(ctx, 'create_todo', args, question)
            ctx.draft['conflict'] = state
            return result
    if move:
        original = move['original']
        validate_move(args, original, move['time'])
    ctx.draft = None
    ctx.draft_question = ''
    summary = _change_summary('create_todo', args)
    if move:
        updated = original | {'start_time': move['time']}
        before = format_session_interval(original).replace('~', '–')
        after = format_session_interval(updated).replace('~', '–')
        summary = (f"기존 일정 ‘{original['title']}’({_day_word(original['work_date'])} {before})은 {after}에 하도록 옮기고,"
                   f"\n\n{summary}")
    if keep and keep.get('travel'):
        # UI 8단계: no overlap, only less time than the travel time between them
        summary += (f"\n\n앞뒤 일정: ‘{keep['title']}’ {format_session_interval(keep).replace('~', '–')}"
                    f" ({keep['travel']} 그대로 둬요.)")
    elif keep:
        summary += (f"\n\n겹치는 일정: ‘{keep['title']}’ {format_session_interval(keep).replace('~', '–')}"
                    " (그대로 둬요. 일정 화면에 ‘일정이 겹쳐요!’가 보여요)")
    result = _stage('create_todo', args, ctx, summary=summary)
    if move:
        ctx.pending['conflict_move'] = move
    return result


def _stage_update(a, ctx, *, verified_selection=False):
    todo = _verified_todo(a, ctx, verified_selection=verified_selection)
    clean = _clean_todo_changes(todo, a.get('changes'))
    return _stage_todo_edit('update_todo', todo, clean, ctx)


def _stage_todo_edit(action, todo, changes, ctx, *, summary=None):
    args = {'todo_id': todo['id'], 'changes': changes}
    snapshots = {'todo': dict(todo)}
    if changes.keys() & {'deadline', 'deadline_time'}:
        moves = plan_deadline(todo, changes)
        summary = summary or _change_summary(action, args)
        if moves:
            args['moves'] = moves
            before = {row['id']: row for row in session_rows(todo['id'])}
            lines = []
            for move in moves:
                sid = move['session_id']
                old = before[sid]
                snapshots[sid] = _snapshot(old)
                lines.append(f"- 회차 ID:{sid} · {old['work_date']} {old['start_time']} → "
                             f"{move['date']} {move['time']} ({old['minutes']}분)")
            summary += f"\n\n새 마감에 맞춰 수행 회차 {len(moves)}개를 함께 옮겨.\n" + '\n'.join(lines)
    return _stage(action, args, ctx, snapshots=snapshots, summary=summary)


def _clean_todo_changes(todo, changes):
    """Validate TODO field edits shared by chat proposals and the TODO list form."""
    if not isinstance(changes,dict) or not changes:
        raise AgentError('수정할 필드가 없어.')
    allowed = {'title','content','domain','deadline','deadline_time','location','project','minutes','energy','progress'}
    if set(changes)-allowed:
        raise AgentError('수정할 수 없는 필드가 포함되어 있어.')
    clean = {}
    for key,value in changes.items():
        if key in ('deadline',):
            clean[key]=_date(value,required=False)
        elif key=='deadline_time':
            clean[key]=_time(value,required=False)
        elif key=='minutes':
            clean[key]=_int(value,'소요 시간',1,1440)
        elif key=='domain':
            if value not in DOMAINS:
                raise AgentError('잘못된 domain이야.')
            clean[key]=value
        elif key=='progress':
            if value not in STATES:
                raise AgentError('잘못된 진행 상태야.')
            clean[key]=value
        else:
            clean[key]=str(value or '')[:1000]
    return clean


def _validate_todo_deadline(todo, changes):
    if overdue_sessions(todo, changes)[1]:
        raise AgentError('기존 수행 회차가 새 마감일을 넘어서. 최신 일정으로 조정안을 다시 확인해 줘.')


def _todo_delete_children(todo_id):
    return {'sessions': [dict(row) for row in session_rows(todo_id)],
            'pattern_dates': [dict(row) for row in db.execute(
                'SELECT * FROM selected_pattern_dates WHERE todo_id=? ORDER BY work_date', (todo_id,))]}


def _stage_simple_todo(action,a,ctx,*,verified_selection=False):
    if action == 'delete_todo' and not verified_selection:
        raise AgentError('TODO 자체를 삭제하려면 정확한 TODO ID나 제목을 지정해 줘.')
    row = _verified_todo(a, ctx, active=(action!='delete_todo'), verified_selection=verified_selection)
    if action == 'delete_todo':
        scope = _todo_delete_children(row['id'])
        return _stage(action, {'todo_id': row['id'], 'title': row['title'],
                               'session_count': len(scope['sessions'])}, ctx,
                      rows=scope['sessions'], snapshots={'todo': dict(row)}, delete_scope=scope)
    return _stage(action, {'todo_id': row['id']}, ctx, rows=[row], snapshots={'todo': dict(row)})


def _stage_create_session(a,ctx):
    if not a.get('todo_id'):
        raise AgentError('기존 TODO의 수행 회차를 추가하려면 실제 TODO ID가 필요해.')
    todo = _verified_todo(a, ctx)
    text = ctx.last_user_text
    named = re.search(r'(?<!\w)' + re.escape(todo['title']) + r'(?=\s|의|에|$)', text)
    if not _explicit_ids(text, 'todo') and not (
            named and re.search(r'TODO|회차|세션|기존\s*할\s*일', text, re.I)):
        raise AgentError('기존 TODO에 회차를 추가하려는지 제목이나 TODO ID를 확인해 줘.')
    d,t = _date(a['date']),_time(a['time'])
    evidence = _user_evidence(ctx.last_user_text)
    if not evidence['date'] or not evidence['time'] or evidence['ambiguous_hour']:
        raise AgentError('새 회차의 날짜와 시작 시간을 정확히 확인해야 해. 오전/오후도 명시해 줘.')
    if (evidence['date_value'] and evidence['date_value']!=d) or (evidence['time_value'] and evidence['time_value']!=t):
        raise AgentError('사용자가 말한 날짜/시간과 도구 인수가 달라. 다시 확인해 줘.')
    known_minutes = a.get('minutes') or todo['minutes']
    if not known_minutes:
        raise AgentError('소요 시간이 없어. 사용자에게 몇 분 동안 할지 질문해 줘.')
    if a.get('minutes') and not evidence['minutes'] and int(a['minutes']) != int(todo['minutes'] or 0):
        raise AgentError('사용자가 말하지 않은 소요 시간을 추측할 수 없어.')
    minutes = _int(known_minutes,'소요 시간',1,1440)
    loc = str(a.get('location') or todo['location'] or '')[:100]
    return stage_selected_session(todo, d, t, minutes, loc, bool(a.get('fixed') or False), ctx)


def stage_selected_session(todo, d, t, minutes, loc, fixed, ctx):
    """Stage a session after a chat or form has resolved the parent and input values."""
    ok,reason=session_valid(d,t,minutes,todo['deadline'],todo['deadline_time'])
    if not ok:
        raise AgentError(reason)
    conflict,reason=session_collision(d,t,minutes,loc,todo['id'])
    if conflict:
        raise AgentError(f'일정 충돌: {conflict["title"]} ({reason})')
    return _stage('create_session',{'todo_id':todo['id'],'date':d,'time':t,'minutes':minutes,
                                    'location':loc,'fixed':fixed},ctx,
                  snapshots={'todo':dict(todo)},
                  summary=f"{todo['title']} · 수행 회차 추가 · {d} {t} · {minutes}분 · {loc or '장소 미정'} · "
                          + ('고정' if fixed else '유동'))


def _check_todo_snapshot(p):
    snapshot = p['snapshots'].get('todo')
    if snapshot is not None:
        current = db.execute('SELECT * FROM todo WHERE id=?',(snapshot['id'],)).fetchone()
        if current is None or dict(current)!=snapshot:
            raise AgentError('승인 대기 중 TODO가 변경되었어. 다시 조회한 후 요청해 줘.')


def _commit_pending(ctx):
    """LLM이 아닌 Python만 승인된 DB 쓰기를 수행한다. 실패하면 롤백."""
    with DB_LOCK:
        p = ctx.pending
        if not p or ctx.approval_reconfirm or (ctx.registration_question or {}).get('kind') == 'edit_create':
            return {'status':'no_pending','message':'승인할 변경 제안이 없어.'}
        ctx.pending = None
        return _apply_pending(ctx, p)


def _revalidate_pending(p):
    # 승인 직전 모든 ID의 최신 상태를 재검증한다.
    for sid,snap in p['snapshots'].items():
        if sid=='todo':
            continue
        if _snapshot(_session(sid)) != snap:
            raise AgentError('승인 대기 중 수행 회차가 변경됐어. 삭제/수정을 중단했어.')
    _check_todo_snapshot(p)
    action, args = p['action'], p['args']
    if action == 'create_session' and p.get('expect_no_sessions') and session_rows(args['todo_id']):
        raise AgentError('화면을 연 뒤 회차가 바뀌었어. 최신 일정을 확인해 줘.')
    if action == 'delete_sessions_by_ids':
        scope = p.get('delete_scope')
        rows = [dict(row) for row in _delete_scope_rows(scope)] if scope else None
        if (not scope or rows != scope['rows']
                or sorted(row['id'] for row in rows) != sorted(args['session_ids'])
                or [scope['start'], scope['end']] != args['range']):
            raise AgentError('미리보기 이후 삭제 범위가 바뀌었어. 삭제 대상을 다시 확인해 줘.')
    elif action == 'delete_todo':
        if (p['snapshots'].get('todo', {}).get('id') != args['todo_id']
                or p.get('delete_scope') != _todo_delete_children(args['todo_id'])):
            raise AgentError('미리보기 이후 연결 회차나 선택 날짜가 바뀌었어. 다시 확인해 줘.')
    elif action in ('update_todo', 'update_todo_details') and args['changes'].keys() & {'deadline', 'deadline_time'}:
        todo = _todo(args['todo_id'], active=False)
        if args.get('moves'):
            if plan_deadline(todo, args['changes']) != args['moves']:
                raise AgentError('승인 대기 중 가능한 시간이 바뀌었어. 마감일 변경을 다시 요청해 줘.')
        else:
            _validate_todo_deadline(todo, args['changes'])


def validate_creation_schedule(args, days):
    for day in days:
        ok, reason = session_valid(day, args['time'], args['minutes'], args.get('deadline', ''), args.get('deadline_time', ''))
        if not ok:
            raise AgentError(f'{day}: {reason}')
        if args.get('allow_overlap'):
            continue  # The user chose [겹쳐도 그대로 저장].
        conflict, reason = session_collision(day, args['time'], args['minutes'], args['location'], None)
        if conflict:
            raise AgentError(f"{day}: {conflict['title']} 일정과 충돌해 ({reason})")


def _apply_pending(ctx, p):
    action, a = p['action'], p['args']
    deleted_session_todo = None
    if db.in_transaction:
        raise AgentError('다른 DB 작업이 아직 끝나지 않았어. 변경을 적용하지 않았어.')
    with db:
        # Serialize revalidation and writes against other SQLite connections.
        db.execute('BEGIN IMMEDIATE')
        _revalidate_pending(p)
        if action=='delete_sessions_by_ids':
            ids=a['session_ids']
            if not ids or len(ids)>MAX_BULK_DELETE:
                raise AgentError('삭제할 회차 ID가 올바르지 않아.')
            start,end=a['range']
            if len(ids) == 1:
                deleted_session_todo = dict(_todo(_session(ids[0])['todo_id'], active=False))
            placeholders=','.join('?' for _ in ids)
            cur=db.execute(f'DELETE FROM work_sessions WHERE id IN ({placeholders}) AND work_date BETWEEN ? AND ?',
                           [*ids,start,end])
            if cur.rowcount != len(ids):
                raise AgentError('일부 회차가 존재하지 않아 삭제를 취소했어.')
            result=f'수행 회차 {cur.rowcount}개를 삭제했어. TODO 자체는 유지했어.'
        elif action=='reschedule_session':
            s=_session(a['session_id'])
            if (s['fixed'] and a.get('fixed') is not False) or str(s['todo_fixed']) in ('1','True'):
                raise AgentError('고정 일정은 변경할 수 없어.')
            ok,reason=session_valid(a['date'],a['time'],a['minutes'],s['deadline'],s['deadline_time'])
            if not ok:
                raise AgentError(reason)
            location = a.get('location', s['location'])
            conflict,reason=session_collision(a['date'],a['time'],a['minutes'],location,s['todo_id'],exclude_session_id=s['id'],
                                              travel=not a.get('allow_travel'))
            if conflict:
                raise AgentError('충돌로 인해 이동할 수 없어: '+reason)
            db.execute('UPDATE work_sessions SET work_date=?,start_time=?,minutes=? WHERE id=?',
                       (a['date'],a['time'],a['minutes'],s['id']))
            if 'location' in a:
                db.execute('UPDATE work_sessions SET location=? WHERE id=?', (location, s['id']))
            if 'fixed' in a:
                db.execute('UPDATE work_sessions SET fixed=? WHERE id=?', (int(a['fixed']), s['id']))
            result=f"회차 {s['id']}번을 {a['date']} {a['time']}으로 변경했어."
            moved = (a['date'], a['time']) != (s['work_date'], s['start_time'])
            if moved:
                new = {'work_date': a['date'], 'start_time': a['time'], 'minutes': a['minutes']}
                when = f"{_day_word(a['date'])} {format_session_interval(new)}"
                result = f"‘{s['title']}’{_object_particle(s['title'])} {when}{_ro(when)} 바꿨어요."
            elif a['minutes'] != s['minutes']:
                result = f"'{s['title']}' 회차의 소요 시간을 {a['minutes']}분으로 수정했어."
            elif 'location' in a:
                result = f"'{s['title']}' 회차의 장소를 {location or '미정'}으로 수정했어."
            elif 'fixed' in a:
                result = f"'{s['title']}' 회차 {s['id']}번의 고정 여부를 수정했어."
        elif action=='reschedule_plan':
            checked = _validate_reschedule_plan(a['edits'])
            for sid, v in checked.items():
                db.execute('UPDATE work_sessions SET work_date=?, start_time=? WHERE id=?', (v['date'], v['time'], sid))
            result = (f"일정 {len(checked)}개를 옮겼어요." if any(e.get('date') for e in a['edits'])
                      else f"수행 회차 {len(checked)}개의 시간을 함께 변경했어.")
        elif action=='reschedule_todo_sessions':
            ids = a['session_ids']
            if not ids or len(ids) > MAX_BULK_DELETE:
                raise AgentError('수정할 회차 목록이 올바르지 않아.')
            planned_times = dict.fromkeys(ids, a['time'])
            for sid in ids:
                s = _session(sid)
                if s['todo_id'] != a['todo_id'] or not (a['start_date'] <= s['work_date'] <= a['end_date']):
                    raise AgentError('수정 대상이 승인한 범위를 벗어났어.')
                if s['fixed'] or str(s['todo_fixed']) in ('1', 'True'):
                    raise AgentError('고정 일정은 수정할 수 없어.')
                ok, why = session_valid(s['work_date'], a['time'], s['minutes'], s['deadline'], s['deadline_time'])
                if not ok:
                    raise AgentError(f"{s['work_date']}: {why}")
                conflict, why = session_collision(s['work_date'], a['time'], s['minutes'], s['location'],
                                                  s['todo_id'], exclude_session_id=s['id'],
                                                  planned_times=planned_times)
                if conflict:
                    raise AgentError(f"{s['work_date']}: '{conflict['title']}' 일정과 충돌해 ({why})")
            for sid in ids:
                db.execute('UPDATE work_sessions SET start_time=? WHERE id=?', (a['time'], sid))
            result = f"TODO {a['todo_id']}번의 수행 회차 {len(ids)}개를 {a['time']}로 변경했어."
        elif action=='create_recurring_sessions':
            todo=_todo(a['todo_id'])
            days=a['dates']
            if not days or len(days)>60 or days != _planned_dates(a):
                raise AgentError('반복 회차의 날짜 범위가 올바르지 않아.')
            for day in days:
                ok,why=session_valid(day,a['time'],a['minutes'],todo['deadline'],todo['deadline_time'])
                if not ok: raise AgentError(f'{day}: {why}')
                conflict,why=session_collision(day,a['time'],a['minutes'],a['location'],todo['id'])
                if conflict: raise AgentError(f"{day}: {conflict['title']} 일정과 충돌해 ({why})")
            for day in days:
                db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,0)',
                           (todo['id'],day,a['time'],a['minutes'],a['location']))
            ctx.last_todo_id=todo['id']
            result=(f"‘{todo['title']}’에 {day_text(days[0])}부터 {day_text(days[-1])}까지 "
                    f"{_every(a)} {a['time']} 일정을 {len(days)}번 더했어요. 캘린더 탭에서 확인할 수 있어요.")
        elif action == 'edit_daily_range':
            apply_range(_todo(a['todo_id']), a)
            result = f"반복 기간을 {day_text(a['start'])} ~ {day_text(a['end'])}로 바꿨어요."
        elif action=='create_recurring_todo':
            # 한 번의 트랜잭션에서 TODO + 모든 Work Session을 원자적으로 등록한다.
            days = a['dates']
            if not days or len(days) > 60 or days != _planned_dates(a):
                raise AgentError('반복 날짜 범위가 유효하지 않아. 최대 60일이야.')
            validate_creation_schedule(a, days)
            subtasks, notes, detail, complexity = _creation_detail_columns(a)
            cur = db.execute('''INSERT INTO todo(title,content,domain,deadline,periodicity,rhythm,progress,complexity,detail,subtasks,notes,energy,minutes,project,storage,location,start_time,deadline_time,schedule_date,fixed,work_pattern,daily_minutes,weekly_count,pattern_weekdays,duration_mode)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (a['title'],'',a['domain'],'','반복',_every(a),'미진행',complexity,detail,subtasks,notes,'보통',a['minutes'],'','Weekly Timetable',a['location'],a['time'],'','',0,
                 '특정 요일' if a.get('weekdays') else '매일',a['minutes'],0,
                 ''.join('월화수목금토일'[n] for n in a.get('weekdays') or ()),'daily'))
            todo_id=cur.lastrowid
            for day in days:
                db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                           (todo_id,day,a['time'],a['minutes'],a['location'],0))
            ctx.last_todo_id=todo_id
            result=(f"‘{a['title']}’{_object_particle(a['title'])} {day_text(days[0])}부터 {day_text(days[-1])}까지 "
                    f"{_every(a)} {a['time']}에 총 {len(days)}번 등록했어요. 캘린더 탭에서 확인할 수 있어요.")
        elif action=='create_todo':
            move = p.get('conflict_move')
            split = p.get('conflict_split')
            if split:
                from agent.creation_conflict import can_split, split_parts
                if dict(_session(split['id'])) != split or not can_split(a, split):
                    raise AgentError('기존 일정이 바뀌어서 사이에 넣지 못했어요.')
                (_a_start, a_min), (b_start, b_min) = split_parts(a, split)
                db.execute('UPDATE work_sessions SET minutes=? WHERE id=?', (a_min, split['id']))
                db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                           (split['todo_id'], split['work_date'], b_start, b_min, split['location'] or '', 0))
            if move:
                original = move['original']
                validate_move(a, original, move['time'])
                changed = db.execute('UPDATE work_sessions SET start_time=? WHERE id=? AND todo_id=? AND work_date=?',
                                     (move['time'], original['id'], original['todo_id'], original['work_date']))
                if changed.rowcount != 1:
                    raise AgentError('선택한 회차가 바뀌어서 등록을 중단했어.')
            if a['date']:
                validate_creation_schedule(a, [a['date']])
            subtasks, notes, detail, complexity = _creation_detail_columns(a)
            cur=db.execute('''INSERT INTO todo(title,content,domain,deadline,periodicity,rhythm,progress,complexity,detail,subtasks,notes,energy,minutes,project,storage,location,start_time,deadline_time,schedule_date,fixed,work_pattern,daily_minutes,weekly_count,pattern_weekdays,duration_mode)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (a['title'],a['content'],a['domain'],a['deadline'],'일회성','','미진행',complexity,detail,subtasks,notes,'보통',a['minutes'],a['project'],'Weekly Timetable',a['location'],a['time'],a['deadline_time'],'',int(a['fixed']),'직접 지정' if a['date'] else 'AI 자동 분배',0,0,'','session' if a['date'] else 'total'))
            todo_id=cur.lastrowid
            if a['date']:
                db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                           (todo_id,a['date'],a['time'],a['minutes'],a['location'],int(a['fixed'])))
            result=f"TODO {todo_id}번에 '{a['title']}' ({a['domain']})을 등록했어."
            if a['date']:
                result += f" {a['date']} {a['time']}부터 {a['minutes']}분이야."
            if move:
                result += f" ‘{original['title']}’의 {original['work_date']} 회차만 {move['time']}로 옮겼어."
            if split:
                result += f" ‘{split['title']}’{_object_particle(split['title'])} 둘로 나눠 그 사이에 넣었어요."
        elif action in ('update_todo', 'update_todo_details'):
            row = _todo(a['todo_id'], active=action == 'update_todo')
            if row['canceled']:
                raise AgentError('취소된 TODO는 수정할 수 없어.')
            for move in a.get('moves', []):
                cur = db.execute('UPDATE work_sessions SET work_date=?, start_time=? WHERE id=? AND todo_id=?',
                                 (move['date'], move['time'], move['session_id'], row['id']))
                if cur.rowcount != 1:
                    raise AgentError('승인한 회차를 찾지 못했어.')
            for key,value in a['changes'].items():
                db.execute(f'UPDATE todo SET {key}=? WHERE id=?',(value,a['todo_id']))
            result=f"TODO {a['todo_id']}번의 {', '.join(a['changes'])} 항목을 수정했어."
            if action == 'update_todo_details':
                result = '저장했어요. ' + p['summary']
            elif a.get('moves'):
                result = f"‘{row['title']}’ 마감과 수행 회차 {len(a['moves'])}개의 일정을 함께 변경했어."
        elif action in ('complete_todo','cancel_todo'):
            _todo(a['todo_id'])
            if action=='complete_todo':
                db.execute("UPDATE todo SET progress='완료' WHERE id=?",(a['todo_id'],))
                result=f"TODO {a['todo_id']}번을 완료 처리했어. 향후 수행 회차는 Quest Log에서 제외돼."
            else:
                db.execute('UPDATE todo SET canceled=1 WHERE id=?',(a['todo_id'],))
                result=f"TODO {a['todo_id']}번을 취소 처리했어. 데이터는 보존돼."
        elif action=='delete_todo':
            _todo(a['todo_id'],active=False)
            scope = p['delete_scope']
            sessions = db.execute('DELETE FROM work_sessions WHERE todo_id=?',(a['todo_id'],)).rowcount
            dates = db.execute('DELETE FROM selected_pattern_dates WHERE todo_id=?',(a['todo_id'],)).rowcount
            todos = db.execute('DELETE FROM todo WHERE id=?',(a['todo_id'],)).rowcount
            if (todos, sessions, dates) != (1, len(scope['sessions']), len(scope['pattern_dates'])):
                raise AgentError('미리보기와 삭제 건수가 달라. 변경을 되돌렸어.')
            result=f"TODO {a['todo_id']}번과 연결된 회차를 영구 삭제했어."
        elif action=='create_session':
            todo=_todo(a['todo_id'])
            ok,reason=session_valid(a['date'],a['time'],a['minutes'],todo['deadline'],todo['deadline_time'])
            if not ok:
                raise AgentError(reason)
            conflict,reason=session_collision(a['date'],a['time'],a['minutes'],a['location'],todo['id'])
            if conflict:
                raise AgentError('일정 충돌로 회차를 등록할 수 없어: '+reason)
            cur=db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes,location,fixed) VALUES(?,?,?,?,?,?)',
                           (todo['id'],a['date'],a['time'],a['minutes'],a['location'],int(a['fixed'])))
            ctx.last_session_id=cur.lastrowid
            result=f'수행 회차 {cur.lastrowid}번을 등록했어.'
        else:
            raise AgentError('허용되지 않은 변경 작업이야.')
        # 트랜잭션이 끝나기 전에 DB 결과를 다시 확인한다. 실패하면 자동 롤백.
        if action == 'delete_sessions_by_ids':
            n = db.execute('SELECT COUNT(*) FROM work_sessions WHERE id IN (' + ','.join('?' for _ in a['session_ids']) + ')', a['session_ids']).fetchone()[0]
            if n != 0: raise AgentError('삭제 후 검증 실패')
        elif action == 'reschedule_session':
            verify = db.execute('SELECT work_date,start_time,minutes,location,fixed FROM work_sessions WHERE id=?',(a['session_id'],)).fetchone()
            if (not verify or (verify['work_date'],verify['start_time'],verify['minutes']) != (a['date'],a['time'],a['minutes'])
                    or ('location' in a and verify['location'] != a['location'])
                    or ('fixed' in a and verify['fixed'] != int(a['fixed']))):
                raise AgentError('변경 후 검증 실패')
        elif action == 'reschedule_plan':
            for e in a['edits']:
                check = db.execute('SELECT work_date,start_time FROM work_sessions WHERE id=?', (e['session_id'],)).fetchone()
                if not check or check['start_time'] != e['time'] or (e.get('date') and check['work_date'] != e['date']):
                    raise AgentError('복합 일정 수정 후 검증 실패')
        elif action == 'reschedule_todo_sessions':
            placeholders = ','.join('?' for _ in a['session_ids'])
            verified = db.execute(f'SELECT id,start_time FROM work_sessions WHERE id IN ({placeholders})',
                                  a['session_ids']).fetchall()
            if len(verified) != len(a['session_ids']) or any(r['start_time'] != a['time'] for r in verified):
                raise AgentError('반복 일정 수정 후 검증 실패')
        elif action == 'create_recurring_sessions':
            saved = db.execute('SELECT work_date,start_time,minutes FROM work_sessions WHERE todo_id=? AND work_date BETWEEN ? AND ? ORDER BY work_date',
                               (a['todo_id'],a['start_date'],a['end_date'])).fetchall()
            if len(saved) != len(a['dates']) or any((r['work_date'],r['start_time'],r['minutes']) != (day,a['time'],a['minutes']) for r,day in zip(saved,a['dates'])):
                raise AgentError('기존 TODO에 반복 회차 저장 후 검증 실패')
        elif action == 'create_recurring_todo':
            saved = db.execute('SELECT work_date,start_time,minutes FROM work_sessions WHERE todo_id=? ORDER BY work_date', (todo_id,)).fetchall()
            if len(saved) != len(a['dates']) or any((r['work_date'],r['start_time'],r['minutes']) != (day,a['time'],a['minutes']) for r,day in zip(saved,a['dates'])):
                raise AgentError('반복 회차 저장 후 검증 실패')
        elif action == 'create_todo':
            verify = db.execute('SELECT title,minutes FROM todo WHERE id=?',(todo_id,)).fetchone()
            if not verify or (verify['title'],verify['minutes']) != (a['title'],a['minutes']):
                raise AgentError('등록 후 검증 실패')
            if move and dict(_session(original['id'])) != original | {'start_time': move['time']}:
                raise AgentError('회차 이동 확인에 실패해서 등록을 되돌렸어.')
        elif action in ('update_todo', 'update_todo_details'):
            verify = db.execute('SELECT * FROM todo WHERE id=?',(a['todo_id'],)).fetchone()
            if not verify or any(verify[k] != v for k,v in a['changes'].items()):
                raise AgentError('수정 후 검증 실패')
            if a.get('moves'):
                _validate_todo_deadline(verify, {})
                for move in a['moves']:
                    s = db.execute('SELECT * FROM work_sessions WHERE id=?', (move['session_id'],)).fetchone()
                    if not s or (s['todo_id'], s['work_date'], s['start_time']) != (verify['id'], move['date'], move['time']):
                        raise AgentError('회차 이동 후 검증 실패')
                    conflict, why = session_collision(s['work_date'], s['start_time'], s['minutes'],
                                                      s['location'], s['todo_id'], exclude_session_id=s['id'])
                    if conflict:
                        raise AgentError(f"회차 ID:{s['id']} 충돌로 변경을 되돌렸어. {why}")
        elif action == 'create_session':
            verify = db.execute('SELECT todo_id,work_date,start_time,minutes,location,fixed FROM work_sessions WHERE id=?',
                                (cur.lastrowid,)).fetchone()
            if cur.rowcount != 1 or not verify or tuple(verify) != (
                    a['todo_id'], a['date'], a['time'], a['minutes'], a['location'], int(a['fixed'])):
                raise AgentError('회차 등록 후 검증 실패')
        elif action == 'delete_todo':
            if db.execute('SELECT 1 FROM todo WHERE id=?',(a['todo_id'],)).fetchone():
                raise AgentError('TODO 삭제 후 검증 실패')
        elif action in ('complete_todo','cancel_todo'):
            verify = db.execute('SELECT progress,canceled FROM todo WHERE id=?',(a['todo_id'],)).fetchone()
            if not verify or (action=='complete_todo' and verify['progress']!='완료') or (action=='cancel_todo' and verify['canceled']!=1):
                raise AgentError('상태 변경 후 검증 실패')
    ctx.last_deleted_session_todo = deleted_session_todo
    if action == 'update_todo_details':
        ctx.detail_todo_id = a['todo_id']
    if action in ('create_todo', 'create_recurring_todo'):
        ctx.last_todo_id = todo_id
        # 새 TODO 바로 다음 턴에서 세부 할 일이나 노트를 받을 수 있게 대상을 기억한다.
        ctx.detail_todo_id = todo_id
        if a.get('subtasks') or a.get('notes'):
            result += '\n\n' + '\n'.join(creation_detail_lines(a))
        else:
            ctx.detail_offer = todo_id
            result += '\n\n' + DETAIL_OFFER
    return {'status':'committed','action':action,'message':result,'verified':True}

# Ollama 공식 tool schema: type=function, function={name,description,parameters}.
def _tool(name, description, properties=None, required=()):
    return {'type':'function','function':{'name':name,'description':description,
            'parameters':{'type':'object','properties':properties or {},
                          'required':list(required)}}}

def _planned_dates(a):
    """The dates a repeat proposal covers: every day, or only its weekdays ('월수금')."""
    days = _repeat_dates(a['start_date'], a['end_date'])
    if a.get('weekdays'):
        days = [day for day in days if date.fromisoformat(day).weekday() in a['weekdays']]
    return days


def _every(a):
    from agent.repeat_phrases import weekday_label
    return weekday_label(a.get('weekdays'))


def _repeat_dates(start, end):
    a,b=_range(start,end)
    count=(date.fromisoformat(b)-date.fromisoformat(a)).days+1
    if count>60:
        raise AgentError('반복 일정은 한 번에 최대 60일까지만 등록할 수 있어.')
    return [(date.fromisoformat(a)+timedelta(days=i)).isoformat() for i in range(count)]

