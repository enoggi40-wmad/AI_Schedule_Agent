"""Ollama tool schema, chat orchestration and conversation controller (v26.1 behavior)."""
import json
import re
import os
import sqlite3
import difflib
import urllib.request
import urllib.error
from datetime import datetime, date, timedelta, time
from database.connection import db, DB_LOCK, MODEL, OLLAMA_URL, korea_now
from services.legacy import session_collision, session_valid
from agent.readers import (AgentError, MAX_HISTORY_MESSAGES, MAX_TOOL_ROUNDS, NO_WORDS, YES_WORDS, _int, _now_date, _range, _read_calendar, _read_conflicts, _read_daily, _read_quest_log, _read_recommend, _read_search_todos, _read_sessions, _read_todo_details, _session, _session_query, _time, _todo)
from agent.actions import (AgentContextV26, _audit, _commit_pending, _need_info, _resume_draft, _stage, _stage_create, _stage_create_session, _stage_delete_ids, _stage_delete_range, _stage_reschedule, _stage_bulk_reschedule, _stage_reschedule_plan, _stage_simple_todo, _stage_update, _tool, _user_evidence, _repeat_dates)
from agent.actions import _domain_in_text, _registration_domain, _schedule_title
from agent.readers import _date, _snapshot
def _str(description):
    return {'type':'string','description':description}
def _integer(description):
    return {'type':'integer','description':description}
def _array(description):
    return {'type':'array','items':{'type':'integer'},'description':description}
AGENT_TOOLS = [
    _tool('search_todos','TODO 제목, 프로젝트, 의미상 키워드로 실제 DB 검색. 검색 결과 ID를 확인하고 후속 도구에 사용.',
          {'query':_str('검색 키워드. 예: 엔진, DirectX, 과제'), 'project':_str('프로젝트명 필터'),
           'domain':_str('Class Study/Careers/Relationship/Lifestyle'),
           'status':_str('미진행/진행 중/완료'), 'start_deadline':_str('YYYY-MM-DD'),
           'end_deadline':_str('YYYY-MM-DD'),'limit':_integer('최대 반환 수') }),
    _tool('get_todo_details','TODO ID의 상세 정보와 관련 수행 회차 조회.',{'todo_id':_integer('TODO ID')},['todo_id']),
    _tool('get_sessions_by_range','날짜 범위의 실제 수행 회차 조회. 삭제 전에 조회 권장.',
          {'start_date':_str('시작 날짜 YYYY-MM-DD'),'end_date':_str('끝 날짜 YYYY-MM-DD'),
           'todo_id':_integer('선택 TODO ID'),'project':_str('프로젝트 필터'),
           'title':_str('작업 제목 부분 문자열')},['start_date','end_date']),
    _tool('get_daily_schedule','특정 날짜의 실제 수행 회차 조회.',{'date':_str('YYYY-MM-DD 또는 오늘/내일')},['date']),
    _tool('get_schedule_conflicts','지정 시간의 일정 충돌 여부 확인.',
          {'date':_str('YYYY-MM-DD'),'time':_str('HH:MM'),'minutes':_integer('소요 시간 분'),
           'location':_str('장소'),'exclude_session_id':_integer('이동 중인 회차 ID')},['date','time','minutes']),
    _tool('get_quest_log','해당 날짜 Quest Log와 Core/Sub 목록 조회.',{'date':_str('YYYY-MM-DD')},['date']),
    _tool('open_calendar','브라우저에서 월간 HTML 캘린더 열기. 작업명 검색/특정 TODO 필터 지원.',
          {'date':_str('표시 월의 YYYY-MM-DD'),'todo_id':_integer('특정 TODO만 보기'),
           'search':_str('작업명/프로젝트 검색어')}),
    _tool('recommend_schedule','기간별 작업량과 마감일/도메인 우선순위 조회. DB를 변경하지 않음.',
          {'start_date':_str('시작 YYYY-MM-DD'),'end_date':_str('종료 YYYY-MM-DD')}),
    _tool('delete_sessions_in_range','특정 기간의 Work Session만 삭제 제안. TODO는 유지. exclude_title_terms로 운동 등 제외. 사용자 승인 전 DB 변경 없음.',
          {'start_date':_str('시작 YYYY-MM-DD'),'end_date':_str('종료 YYYY-MM-DD'),
           'exclude_title_terms':{'type':'array','items':{'type':'string'},'description':'삭제하지 않을 작업명 키워드 목록'},
           'todo_id':_integer('선택 TODO ID')},['start_date','end_date']),
    _tool('delete_sessions_by_ids','직전에 조회한 Work Session ID만 삭제 제안. 사용자 승인 전 DB 변경 없음.',
          {'session_ids':_array('삭제할 Work Session ID 배열')},['session_ids']),
    _tool('reschedule_session','Work Session 하나의 날짜/시간 변경 제안. 고정 일정 및 충돌 검증. 승인 필요.',
          {'session_id':_integer('Work Session ID'), 'date':_str('새 날짜 YYYY-MM-DD'),
           'time':_str('새 시작 HH:MM'),'minutes':_integer('소요 시간 분'),
           'offset_minutes':_integer('기존 시작 시간 대비 이동 분. 늦추기 양수/앞당기기 음수')}),
    _tool('create_todo','새 TODO 등록 제안. 수행 회차 미정이면 date/time 모두 생략. 승인 필요.',
          {'title':_str('할 일 제목'),'content':_str('내용'), 'domain':_str('Class Study/Careers/Relationship/Lifestyle'),
           'deadline':_str('마감 YYYY-MM-DD'),'deadline_time':_str('마감 HH:MM'),
           'date':_str('수행 YYYY-MM-DD'),'time':_str('수행 HH:MM'),
           'minutes':_integer('소요 시간 분'), 'location':_str('장소'),
           'project':_str('프로젝트'),'fixed':{'type':'boolean','description':'고정 일정 여부'}},['title']),
    _tool('update_todo','TODO 필드 수정 제안. 변경할 필드만 changes에 전달. 승인 필요.',
          {'todo_id':_integer('TODO ID'), 'changes':{'type':'object','description':'허용 필드: title,content,domain,deadline,deadline_time,location,project,minutes,energy,progress'}},['todo_id','changes']),
    _tool('complete_todo','TODO 완료 처리 제안. 승인 필요.',{'todo_id':_integer('TODO ID')},['todo_id']),
    _tool('cancel_todo','TODO 취소(soft delete) 제안. DB 데이터 보존. 승인 필요.',{'todo_id':_integer('TODO ID')},['todo_id']),
    _tool('delete_todo','TODO 자체와 관련 수행 회차 영구 삭제 제안. 기간 회차 삭제와 다름. 승인 필요.',
          {'todo_id':_integer('TODO ID')},['todo_id']),
    _tool('create_session','기존 TODO에 실제 수행 회차 추가 제안. 승인 필요.',
          {'todo_id':_integer('TODO ID'),'date':_str('YYYY-MM-DD'),'time':_str('HH:MM'),
           'minutes':_integer('소요 시간 분'),'location':_str('장소'),
           'fixed':{'type':'boolean','description':'고정 여부'}},['todo_id','date','time']),
]
TOOL_FUNCTIONS = {
    'search_todos':_read_search_todos,
    'get_todo_details':_read_todo_details,
    'get_sessions_by_range':_read_sessions,
    'get_daily_schedule':_read_daily,
    'get_schedule_conflicts':_read_conflicts,
    'get_quest_log':_read_quest_log,
    'open_calendar':_read_calendar,
    'recommend_schedule':_read_recommend,
    'delete_sessions_in_range':_stage_delete_range,
    'delete_sessions_by_ids':_stage_delete_ids,
    'reschedule_session':_stage_reschedule,
    'create_todo':_stage_create,
    'update_todo':_stage_update,
    'complete_todo':lambda a,c:_stage_simple_todo('complete_todo',a,c),
    'cancel_todo':lambda a,c:_stage_simple_todo('cancel_todo',a,c),
    'delete_todo':lambda a,c:_stage_simple_todo('delete_todo',a,c),
    'create_session':_stage_create_session,
}
def _system_prompt(ctx):
    today=_now_date()
    week_start=today-timedelta(days=today.weekday())
    return f'''너는 Python SQLite 기반 개인 일정 관리 AI Agent다. 친근하고 명료한 한국어로 대화한다.
현재 한국 시간: {korea_now().strftime('%Y-%m-%d %H:%M')}, 오늘: {today}, 이번 주 월요일: {week_start}.
사용자가 정해진 명령어를 쓰도록 강요하지 마라. 자연어를 이해하고 필요할 때 tools를 호출한다.
사용자의 요청을 조회/등록/수정/삭제/캘린더 반영으로 구분한다.
'반영이 안 됐어'는 새 일정 생성 명령이 아니다. 기존 TODO와 수행 회차를 먼저 검색해 실제 누락 여부를 확인하라.
반복 일정의 기간, 매일 여부, 시작 시간, 회당 소요 시간을 대화에서 모으되 이미 받은 정보는 재질문하지 마라.
DB에 저장된 TODO와 캘린더에 표시되는 Work Session은 별개다. TODO만 있다고 캘린더에 표시됐다고 말하지 마라.
하나의 요청에서 과도한 Tool Calling을 하지 마라. 조회/확인 후 질문 또는 승인 대기에서 멈춰라.
내부 추론/영어 분석/도구 선택 과정은 출력하지 말고 한국어 사용자 답변만 반환하라.
절대 날짜/시간/소요시간/장소를 추측해서 도구 인수에 넣지 마라. 명시되지 않았다면 인수를 생략한다.
수행 날짜만 있고 시작 시간이 없으면 질문하고 멈춰라. 날짜+시간이 있는데 소요시간이 없으면 질문한다.
사용자가 'TODO로만 등록'이라고 하면 시간 없이 저장할 수 있다.
정보가 부족하면 한 번에 가장 중요한 질문 하나만 한다. 사용자가 답하면 기존 정보와 결합한다.
TODO 생성 요청이라면 create_todo에 사용자가 명시한 정보만 전달하라. Python이 누락 필드를 질문한다.
도구 오류가 발생하면 임의의 ID나 날짜로 재시도하지 말고 부족한 정보를 질문한다.
DB의 실제 정보가 필요하면 반드시 읽기 도구를 호출한다. 조회하지 않은 일정, ID, 건수를 지어내지 마라.
특정 TODO의 회차를 찾으려면 search_todos → get_todo_details 또는 get_sessions_by_range 순서로 조회하라.
'11월 9일부터 15일까지 일정 삭제'는 TODO 삭제가 아닌 해당 날짜 범위의 Work Session 삭제다.
'운동은 남겨줘'는 직전 삭제 요청의 날짜 범위를 유지하고 exclude_title_terms=['운동']으로 delete_sessions_in_range를 다시 호출하라.
기간 삭제는 delete_sessions_in_range를 사용하면 Python이 해당 기간 회차 ID를 안전하게 선정한다.
'그거', '나머지', '한 시간 늦춰'는 앞선 대화와 도구 조회 결과를 참조하되 모호하면 질문한다.
날짜는 가능한 YYYY-MM-DD로 변환한다. 년도가 없으면 {today.year}년으로 해석하되 불확실하면 확인한다.
조회 도구는 즉시 실행 가능하지만 변경 도구는 승인 대기 제안만 만든다. 실제 DB 변경은 Python이 사용자 승인 후 실행한다.
변경 제안이 만들어지면 사용자 승인을 기다려라. 승인 없이 완료했다고 절대 말하지 마라.
고정 일정, 시간 충돌, 마감일, 반복 회차를 존중한다. 존재하지 않는 도구를 호출하지 마라.
일상 대화에는 자연스럽게 응답할 수 있다. 실제 수행 시간 기록이 없으면 추정임을 밝혀라.
일정 재추천 도구는 조회 중심이며 자동 재배치는 기존 메뉴 6번에서 수행한다. 할 수 없는 기능을 했다고 말하지 마라.
최근 TODO ID={ctx.last_todo_id}, 최근 회차 ID={ctx.last_session_id}, 최근 조회 범위={ctx.last_range}.
정보 수집 중인 TODO={json.dumps(ctx.draft,ensure_ascii=False,default=str) if ctx.draft else '없음'}.
정보 수집 중인 반복 일정={json.dumps(ctx.repeat_draft,ensure_ascii=False,default=str) if ctx.repeat_draft else '없음'}.
검증된 TODO 후보 ID={ctx.last_todo_ids}, 검증된 회차 ID={sorted(ctx.last_session_ids)[:20]}.
'''
def ollama_chat_v26(messages):
    """실제 Ollama API tool_calls 응답을 그대로 전달한다. 테스트 시 교체 가능."""
    payload={'model':MODEL,'stream':False,'think':False,
             'options':{'temperature':0.2},'messages':messages,'tools':AGENT_TOOLS}
    req=urllib.request.Request(OLLAMA_URL,data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),
                               headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=150) as response:
            result=json.load(response)
    except (urllib.error.URLError,TimeoutError,OSError) as exc:
        raise AgentError(f'Ollama 연결 실패: {exc}. Ollama 실행과 qwen3:4b 설치를 확인해 줘.') from exc
    if not isinstance(result,dict) or not isinstance(result.get('message'),dict):
        raise AgentError('Ollama 응답 형식이 잘못됐어.')
    return result['message']
def _tool_args(call):
    if not isinstance(call, dict) or not isinstance(call.get('function'), dict):
        raise AgentError('도구 호출 형식이 올바르지 않아.')
    fn=call['function']
    name=fn.get('name')
    if not isinstance(name, str) or name not in TOOL_FUNCTIONS:
        raise AgentError('지원하지 않는 도구 요청이야.')
    arguments=fn.get('arguments', {})
    if isinstance(arguments,str):
        try:
            arguments=json.loads(arguments)
        except ValueError:
            raise AgentError('도구 인수 JSON을 읽지 못했어.')
    if not isinstance(arguments,dict):
        raise AgentError('도구 인수는 객체여야 해.')
    return name,arguments
def _tool_dispatch(name,args,ctx):
    func=TOOL_FUNCTIONS.get(name)
    if not func:
        raise AgentError(f'등록되지 않은 도구: {name}')
    return func(args,ctx)
# ==================== v26.1: Python-controlled conversational scheduling ====================
def _reply(ctx, status, message, **extra):
    """User-facing response; no raw model reasoning or tool argument dump."""
    print('AI > ' + message)
    ctx.messages.append({'role':'assistant','content':message})
    return {'status':status,'message':message,**extra}
def _user_range(raw):
    """여러 형태의 날짜 범위를 해석한다."""
    sep = r'\s*(?:부터|에서|~|∼|～|-+)\s*'
    full = (
        r'(\d{4})\s*(?:년|[-./\s])\s*'
        r'(\d{1,2})\s*(?:월|[-./\s])\s*'
        r'(\d{1,2})\s*일?'
    )
    # 양쪽 모두 연도가 있는 경우
    m = re.search(full + sep + full + r'\s*(?:까지)?', raw)
    if m:
        y1, m1, d1, y2, m2, d2 = map(int, m.groups())
        return _range(
            f'{y1:04d}-{m1:02d}-{d1:02d}',
            f'{y2:04d}-{m2:02d}-{d2:02d}'
        )
    # 첫 번째 날짜에만 연도가 있거나 연도가 생략된 경우
    m = re.search(
        r'(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일?'
        + sep +
        r'(?:(\d{4})년\s*)?(?:(\d{1,2})월\s*)?'
        r'(\d{1,2})일?\s*(?:까지)?',
        raw
    )
    if m:
        y1, m1, d1, y2, m2, d2 = m.groups()
        year1 = int(y1 or _now_date().year)
        year2 = int(y2 or year1)
        return _range(
            f'{year1:04d}-{int(m1):02d}-{int(d1):02d}',
            f'{year2:04d}-{int(m2 or m1):02d}-{int(d2):02d}'
        )
    return None
def _user_title(raw, previous=''):
    m=re.search(r'제목(?:은|을|을\s*)?\s*[:：]?\s*([^,.，。**\n**]+)',raw)
    if m:
        title=re.split(r'\s*(?:매일|오전|오후|\d{1,2}시|\d{1,2}:\d{2})\b',m.group(1))[0].strip(' ,.')
        return title[:200] or previous
    if previous:
        return previous
    m=re.search(r'([가-힣A-Za-z0-9 _-]{1,40}?)\s*일정\s*(?:을|를)?\s*(?:추가|등록|넣어)',raw)
    if m:
        title=m.group(1).strip()
        # '11월 ... 운동' 등 날짜 접두어 제거
        title=re.sub(r'^.*?(?:부터|까지)\s*','',title).strip()
        return (title+' 일정')[:200] if title else ''
    m=re.search(r'(운동|독서|공부|과제|회의|산책|헬스)',raw)
    return (m.group(1)+' 일정') if m else ''
def _repeat_question(ctx):
    d = ctx.repeat_draft
    if not d.get('title'):
        q = '등록할 일정의 제목은 뭐야?'
    elif d.get('needs_domain') and not d.get('domain'):
        q = (
            '어느 분류에 넣을까? '
            'Class Study, Careers, Relationship, Lifestyle'
        )
    elif not d.get('start_date') or not d.get('end_date'):
        q = '언제부터 언제까지 진행할까? 날짜 범위를 알려줘.'
    elif not d.get('repeat_daily'):
        q = (
            f"{d['start_date']}부터 "
            f"{d['end_date']}까지 매일 반복하는 일정이야?"
        )
    elif d.get('ambiguous_hour'):
        q = f"{d['ambiguous_hour']}시는 오전이야, 오후야?"
    elif not d.get('time'):
        q = '매일 몇 시에 시작할까?'
    elif not d.get('minutes'):
        q = (
            f"'{d['title']}'을(를) 한 번 진행하는 데 "
            '얼마나 걸릴 예정이야? 예: 1시간'
        )
    else:
        return _stage_repeat(ctx)
    ctx.draft_question = q
    _audit('repeat_collect', fields=d, question=q)
    return _reply(
        ctx,
        'needs_information',
        q,
        question=q,
        draft=dict(d)
    )
def _stage_repeat(ctx):
    """반복 일정 검증 후 사용자 승인 대기 상태로 전환한다."""
    d = ctx.repeat_draft
    days = _repeat_dates(d['start_date'], d['end_date'])
    t = _time(d['time'])
    minutes = _int(d['minutes'], '소요 시간', 1, 1440)
    # 한국 현재 시각을 기준으로 과거 회차와 미래 회차 구분
    now = korea_now().replace(tzinfo=None)
    past_days = []
    future_days = []
    for day in days:
        start = datetime.strptime(
            f'{day} {t}', '%Y-%m-%d %H:%M'
        )
        if start < now:
            past_days.append(day)
        else:
            future_days.append(day)
    # 모든 회차가 이미 지난 경우
    if not future_days:
        d.pop('start_date', None)
        d.pop('end_date', None)
        d.pop('skip_past_confirmed', None)
        return _repeat_question(ctx)
    # 지난 회차를 제외하기 전에 사용자 동의 받기
    if past_days and not d.get('skip_past_confirmed'):
        d['awaiting_skip_past'] = True
        q = (
            f"{past_days[0]}부터 {past_days[-1]}까지 "
            f"{len(past_days)}회는 이미 지난 시간이야. "
            f"이 회차들을 제외하고 "
            f"{future_days[0]}부터 등록할까?"
        )
        ctx.draft_question = q
        return _reply(
            ctx,
            'needs_information',
            q,
            question=q,
            draft=dict(d)
        )
    d.pop('awaiting_skip_past', None)
    # 등록할 모든 날짜 검증
    for day in future_days:
        ok, reason = session_valid(
            day, t, minutes, '', ''
        )
        if not ok:
            return _reply(
                ctx,
                'error',
                f'{day} 일정 검증 실패: {reason}'
            )
        conflict, reason = session_collision(
            day,
            t,
            minutes,
            d.get('location', ''),
            d.get('existing_todo_id')
        )
        if conflict:
            # 반복 일정 시간은 그대로 유지하고 충돌 대상 회차를 보존한다.
            d['conflict_session_id'] = conflict['id']
            d['conflict_title'] = conflict['title']
            d['conflict_date'] = day
            q = (f"{day} {t}에는 '{conflict['title']}' 일정이 있어 ({reason}). "
                 f"'{conflict['title']}'을 옮길까, 아니면 '{d['title']}' 시간을 바꿀까?")
            ctx.draft_question = q
            return _reply(ctx, 'needs_information', q, question=q, draft=dict(d))

    # 실제 등록할 날짜 범위로 시작일 조정
    args = {
        'title': d['title'],
        'domain': d.get('domain', 'Lifestyle'),
        'start_date': future_days[0],
        'end_date': future_days[-1],
        'dates': future_days,
        'time': t,
        'minutes': minutes,
        'location': d.get('location', '')
    }
    if d.get('existing_todo_id'):
        todo = _todo(d['existing_todo_id'])
        args['todo_id'] = todo['id']
        staged = _stage(
            'create_recurring_sessions',
            args,
            ctx,
            snapshots={'todo': dict(todo)}
        )
    else:
        staged = _stage(
            'create_recurring_todo',
            args,
            ctx
        )
    # 승인 대기 제안이 생성된 뒤에만 임시 입력 정보 초기화
    ctx.repeat_draft = None
    _audit(
        'repeat_staged',
        summary=staged['summary'],
        count=len(future_days)
    )
    return staged
def _repeat_turn(raw,ctx):
    """Deterministic slot filling for explicit date-range repeating sessions."""
    if not ctx.repeat_draft:
        return None
    d=ctx.repeat_draft

    # 충돌 중 다른 일정을 옮기라는 요청은 반복 일정의 시간 변경이 아니다.
    if d.get('conflict_session_id'):
        if re.search(r'옮겨|미뤄|변경|수정|바꿔|늦춰|앞당겨', raw):
            target = _session(d['conflict_session_id'])  # 실제 DB에서 재확인
            compact = lambda x: re.sub(r'[^0-9a-z가-힣]', '', x.lower())
            target_key = compact(target['title'].replace(' 일정', ''))
            repeat_key = compact(d['title'])
            utterance = compact(raw)
            if target_key not in utterance or repeat_key in utterance:
                return _reply(ctx, 'needs_information',
                    f"'{target['title']}'을 옮기는 거야, 아니면 '{d['title']}' 시간을 바꾸는 거야? 명확히 알려줘.")
            ev = _user_evidence(raw)
            if ev['ambiguous_hour'] or not ev['time_value']:
                return _reply(ctx, 'needs_information',
                    f"'{target['title']}'을 몇 시로 옮길까? 예: 21:00")
            ctx.last_session_ids = {target['id']}
            ctx.last_session_id = target['id']
            ctx.last_todo_ids = [target['todo_id']]
            ctx.selected_todo_id = target['todo_id']
            staged = _stage_reschedule({
                'session_id': target['id'], 'date': target['work_date'],
                'time': ev['time_value']
            }, ctx)
            d['waiting_conflict_move'] = True
            return staged
        if re.search(r'시간|시작|오전|오후|\d{1,2}시|\d{1,2}:\d{2}', raw):
            # 단순 시간 답변은 이동 대상이 모호하다. 명시적인 제목이 필요하다.
            if d['title'] not in raw:
                return _reply(ctx, 'needs_information',
                    f"'{d['conflict_title']}'을 옮길지, '{d['title']}'을 옮길지 먼저 알려줘.")
            d.pop('conflict_session_id', None)
            d.pop('conflict_title', None)
            d.pop('conflict_date', None)
        else:
            return _reply(ctx, 'needs_information',
                f"'{d['conflict_title']}'을 옮길지, '{d['title']}'을 옮길지 알려줘.")
    # 지난 회차 제외 여부 확인
    if d.get('awaiting_skip_past'):
        answer = raw.strip().lower().rstrip('.!')
        if answer in YES_WORDS:
            d['skip_past_confirmed'] = True
            d.pop('awaiting_skip_past', None)
            return _repeat_question(ctx)
        if answer in NO_WORDS:
            d.pop('awaiting_skip_past', None)
            d.pop('skip_past_confirmed', None)
            # 제목, 분류, 시간 등은 보존
            d.pop('start_date', None)
            d.pop('end_date', None)
            return _repeat_question(ctx)
        return _reply(
            ctx,
            'needs_information',
            '지난 회차를 제외할까? 응 또는 아니라고 답해줘.'
        )
    if raw.strip() in ('Class Study', 'Careers', 'Relationship', 'Lifestyle'):
        d['domain'] = raw.strip()
    if raw.lower().strip().rstrip('.!') in NO_WORDS or re.match(r'^\s*취소\b',raw):
        ctx.last_cancelled_repeat=dict(d)
        ctx.repeat_draft=None
        _audit('repeat_cancel')
        if re.search(r'캘린더|달력',raw):
            return _show_calendar(ctx)
        return _reply(ctx,'cancelled','반복 일정 등록을 취소했어. DB는 변경되지 않았어.')
    if re.search(r'매일|날마다|하루마다',raw):
        d['repeat_daily']=True
    if re.fullmatch(r'\s*(?:응|네|맞아|그래|예|좋아)\s*[.!]?\s*',raw) and not d.get('repeat_daily'):
        d['repeat_daily']=True
    if re.fullmatch(r'\s*(?:아니|아니요|매일은\s*아니야)\s*[.!]?\s*',raw) and not d.get('repeat_daily'):
        ctx.repeat_draft=None
        return _reply(ctx,'needs_information','그럼 어느 날짜에 운동할지 알려줄래? 매일이 아닌 일정은 날짜를 지정해 줘.')
    d['title']=_user_title(raw,d.get('title',''))
    r=_user_range(raw)
    if r:
        d['start_date'],d['end_date']=r
    evidence=_user_evidence(raw)
    if d.get('ambiguous_hour') and raw.strip() in ('오전','오후','아침','저녁','밤'):
        hour=d.pop('ambiguous_hour')
        if raw.strip() in ('오후','저녁','밤') and hour<12: hour+=12
        if raw.strip() in ('오전','아침') and hour==12: hour=0
        d['time']=f'{hour:02d}:00'
    elif evidence['ambiguous_hour']:
        d['ambiguous_hour']=evidence['ambiguous_hour']
        d.pop('time',None)
    elif evidence['time_value']:
        d['time']=evidence['time_value']
        d.pop('ambiguous_hour',None)
    if evidence['minutes_value']:
        d['minutes']=evidence['minutes_value']
    return _repeat_question(ctx)
def _start_repeat(raw,ctx):
    r=_user_range(raw)
    if not r or not re.search(r'추가|등록|넣어|만들|생성|잡아|예정|할\s*거',raw):
        return None
    # Explicit date range + schedule registration, not bulk deletion or a mere query.
    if re.search(r'삭제|지워|취소|제외|빼줘',raw):
        return None
    if not re.search(r'일정|운동|반복|매일|공부|회의|독서|산책',raw):
        return None
    title=_user_title(raw)
    evidence=_user_evidence(raw)
    d={'start_date':r[0],'end_date':r[1], 'title':title,
       'repeat_daily':bool(re.search(r'매일|날마다|하루마다',raw))}
    if evidence['time_value']: d['time']=evidence['time_value']
    if evidence['ambiguous_hour']: d['ambiguous_hour']=evidence['ambiguous_hour']
    if evidence['minutes_value']: d['minutes']=evidence['minutes_value']
    ctx.repeat_draft=d
    return _repeat_question(ctx)
def _start_named_work(raw, ctx):
    """제작·개발·준비 등 자연어 작업 요청을 수집한다."""
    if re.search(r'수정|변경|삭제|취소|검색|찾아|보여', raw):
        return None
    pattern = (
        r'^\s*([가-힣A-Za-z0-9 _-]{2,50}?)'
        r'\s*(?:도|을|를)?\s*'
        r'(제작|개발|준비|연습|작업)'
        r'\s*(?:할|하|해|하려|예정|$)'
    )
    match = re.search(pattern, raw)
    if not match:
        return None
    subject = match.group(1).strip()
    action = match.group(2)
    title = f'{subject} {action}'
    draft = {
        'title': title,
        'needs_domain': True,
        'repeat_daily': bool(
            re.search(r'매일|날마다|하루마다', raw)
        )
    }
    date_range = _user_range(raw)
    if date_range:
        draft['start_date'], draft['end_date'] = date_range
    evidence = _user_evidence(raw)
    if evidence['time_value']:
        draft['time'] = evidence['time_value']
    if evidence['ambiguous_hour']:
        draft['ambiguous_hour'] = evidence['ambiguous_hour']
    if evidence['minutes_value']:
        draft['minutes'] = evidence['minutes_value']
    ctx.repeat_draft = draft
    return _repeat_question(ctx)
def _show_calendar(ctx):
    # Streamlit calendar reads the DB on every rerun; never rely on a stale HTML file.
    today=_now_date()
    start=today.replace(day=1).isoformat()
    end=(today.replace(day=1)+timedelta(days=32)).replace(day=1)-timedelta(days=1)
    count=len(_session_query(start,end.isoformat()))
    if ctx.ui_mode=='streamlit':
        return _reply(ctx,'calendar_ready',f'이번 달 DB에 수행 일정 {count}개가 있어. 왼쪽 🗓️ 캘린더 탭에서 바로 확인할 수 있어.')
    result=_read_calendar({'date':today.isoformat()},ctx)
    return _reply(ctx,'calendar_ready',f"캘린더를 열었어. 이번 달 수행 일정은 {count}개야.",calendar=result)
def _calendar_reflect(raw,ctx):
    if not (re.search(r'반영|안\s*보여|누락|없던데|빠졌',raw) and re.search(r'캘린더|달력',raw)):
        return None
    m=re.search(r'(운동|공부|독서|과제|회의|산책|헬스)',raw)
    if not m:
        return _show_calendar(ctx)
    keyword=m.group(1)
    todos=db.execute("SELECT * FROM todo WHERE canceled=0 AND progress!='완료' AND title LIKE ? ORDER BY id DESC",('%'+keyword+'%',)).fetchall()
    found=[]
    for todo in todos:
        count=db.execute('SELECT COUNT(*) FROM work_sessions WHERE todo_id=?',(todo['id'],)).fetchone()[0]
        found.append((todo,count))
    _audit('calendar_check',keyword=keyword, matches=[{'id':t['id'],'title':t['title'],'sessions':n} for t,n in found])
    with_sessions=[(t,n) for t,n in found if n]
    if with_sessions:
        desc=', '.join(f"{t['title']}({n}회)" for t,n in with_sessions[:5])
        return _reply(ctx,'calendar_checked',f'실제 DB에 {desc}가 등록돼 있어. 🗓️ 캘린더 탭에서 해당 월을 확인해 줘. TODO만 등록된 다른 운동 일정이 있을 수도 있어.')
    if len(found)>1:
        return _reply(ctx,'needs_information','운동 TODO가 여러 개 있지만 수행 회차가 없어. 어떤 TODO에 일정을 추가할까? '+', '.join(f"{t['id']}번 {t['title']}" for t,n in found[:5]))
    if len(found)==1:
        todo=found[0][0]
        ctx.last_todo_ids=[todo['id']]
        ctx.selected_todo_id=todo['id']
        ctx.calendar_draft={'kind':'existing','todo_id':todo['id'],'title':todo['title']}
        return _reply(ctx,'needs_information',f"'{todo['title']}' TODO는 있지만 캘린더에 표시할 수행 회차가 없어. 어느 날짜에 운동할 예정이야?")
    ctx.calendar_draft={'kind':'new','title':keyword+' 일정'}
    return _reply(ctx,'needs_information',f"'{keyword}' 일정이 DB에서 확인되지 않아. 새로 등록하려면 운동할 날짜나 기간부터 알려줘.")
def _calendar_missing_turn(raw,ctx):
    """Continue the 'not reflected in calendar' conversation without asking again."""
    d=ctx.calendar_draft
    if not d:
        return None
    if re.match(r'^\s*취소\b',raw):
        ctx.calendar_draft=None
        return _reply(ctx,'cancelled','일정 추가 요청을 취소했어. DB는 변경하지 않았어.')
    r=_user_range(raw)
    if r:
        ctx.calendar_draft=None
        fields={'start_date':r[0],'end_date':r[1],'title':d['title'],
                'repeat_daily':bool(re.search(r'매일|날마다|하루마다',raw))}
        if d.get('kind')=='existing':
            fields['existing_todo_id']=d['todo_id']
        ev=_user_evidence(raw)
        if ev['time_value']: fields['time']=ev['time_value']
        if ev['ambiguous_hour']: fields['ambiguous_hour']=ev['ambiguous_hour']
        if ev['minutes_value']: fields['minutes']=ev['minutes_value']
        ctx.repeat_draft=fields
        return _repeat_question(ctx)
    ev=_user_evidence(raw)
    if ev['date_value']:
        ctx.calendar_draft=None
        if d['kind']=='new':
            fields={'title':d['title'],'date':ev['date_value']}
            if ev['time_value']: fields['time']=ev['time_value']
            if ev['minutes_value']: fields['minutes']=ev['minutes_value']
            if ev['ambiguous_hour']: fields['ambiguous_hour']=ev['ambiguous_hour']
            return _stage_create(fields,ctx)
        # For existing TODO, reuse the v26 create-session path when date/time/duration
        # are all provided; otherwise ask for one missing item and retain context.
        d['date']=ev['date_value']
        if ev['time_value']: d['time']=ev['time_value']
        if ev['minutes_value']: d['minutes']=ev['minutes_value']
        ctx.calendar_draft=d
    elif d.get('date'):
        if ev['time_value']: d['time']=ev['time_value']
        if ev['minutes_value']: d['minutes']=ev['minutes_value']
    if d['kind']=='existing' and d.get('date'):
        if not d.get('time'):
            return _reply(ctx,'needs_information','그날 몇 시에 시작할까?')
        if not d.get('minutes'):
            return _reply(ctx,'needs_information','얼마나 할 예정이야? 예: 1시간')
        todo=_todo(d['todo_id'])
        ok,reason=session_valid(d['date'],d['time'],d['minutes'],todo['deadline'],todo['deadline_time'])
        if not ok: return _reply(ctx,'error',reason)
        conflict,reason=session_collision(d['date'],d['time'],d['minutes'],todo['location'] or '',todo['id'])
        if conflict: return _reply(ctx,'error',f"'{conflict['title']}' 일정과 겹쳐 ({reason}).")
        args={'todo_id':todo['id'],'date':d['date'],'time':d['time'],'minutes':d['minutes'],
              'location':todo['location'] or '', 'fixed':False}
        ctx.calendar_draft=None
        return _stage('create_session',args,ctx,snapshots={'todo':dict(todo)})
    return _reply(ctx,'needs_information','어느 날짜에 등록할까? 예: 내일 또는 11월 10일부터 16일까지')
def _model_answer(content):
    """Suppress accidental Qwen reasoning leakage instead of displaying it as chat."""
    s=str(content or '')
    s=re.sub(r'<think>.*?</think>','',s,flags=re.S|re.I)
    if '<think>' in s.lower() or '</think>' in s.lower():
        s=re.sub(r'(?s)^.*?</think>','',s,flags=re.I)
        s=re.sub(r'(?s)<think>.*$','',s,flags=re.I)
    s=s.strip()
    if _looks_like_tool_text(s):
        return ''
    if re.match(r'(?i)^(okay,? let.s see|the user says|first,? i need|wait,? the|i need to figure|let me think|translating that)',s):
        return ''
    if len(s)>1800 and re.search(r'(?i)tool calls|the user|function call|previous context',s):
        return ''
    if re.search(r'(?i)\b(?:tool_calls|search_todos|create_session|create_todo|function call)\b',s) and not re.search(r'[가-힣]',s):
        return ''
    return s


def _looks_like_tool_text(text):
    return bool(re.search(r'(?i)<\/?(?:tool_call|function)(?:\s|>|=)|\b(?:functions|tools)\.\w+\s*\(|'
                          r'["\'](?:tool_calls|function_call|arguments)["\']\s*:|'
                          r'\b[a-z]+_[a-z_]+\s*\(', str(text or '')))


def _revise_registration(ctx, fields, changes):
    previous = ctx.draft, ctx.pending, ctx.registration_question
    ctx.draft = {'intent': 'create_todo', 'fields': fields | changes}
    ctx.pending = None
    ctx.registration_question = None
    try:
        return _stage_create(ctx.draft['fields'], ctx)
    except (AgentError, ValueError, TypeError, sqlite3.Error):
        ctx.draft, ctx.pending, ctx.registration_question = previous
        raise


def _registration_turn(raw, ctx, evidence):
    pending = ctx.pending if ctx.pending and ctx.pending['action'] == 'create_todo' else None
    draft = ctx.draft if ctx.draft and ctx.draft['intent'] == 'create_todo' else None
    if not (pending or draft):
        return None
    fields = dict(pending['args'] if pending else draft['fields'])
    if pending:
        fields['domain_selected'] = True
    current_domain = fields.get('domain') if fields.get('domain_selected') else _registration_domain(
        fields.get('title', ''), fields.get('domain'))
    norm = raw.lower().strip().rstrip('.!')
    waiting = ctx.registration_question
    if waiting is not None and norm in YES_WORDS:
        changes = {'domain': waiting['domain'], 'domain_selected': True} if waiting['kind'] == 'confirm_domain' else {}
        return _revise_registration(ctx, fields, changes)
    if waiting is not None and norm in NO_WORDS - {'취소', '중단', '그만'}:
        return _revise_registration(ctx, fields, {})
    if norm in NO_WORDS or norm in YES_WORDS:
        return None
    domain = _domain_in_text(raw)
    is_question = re.search(r'맞(?:아|나요|습니까)|어울려|맞는\s*분류|어떤\s*(?:분류|영역)|분류가\s*뭐', raw)
    if is_question and (domain or re.search(r'분류|영역|카테고리', raw)):
        recommendation = _registration_domain(fields.get('title', ''), current_domain)
        ctx.registration_question = {'kind': 'confirm_domain', 'domain': recommendation}
        return _reply(ctx, 'needs_information',
                      f"현재 분류는 {current_domain}야. "
                      f"{recommendation}{'로 유지' if recommendation == current_domain else '로 변경'}할까? "
                      "이 답변으로 일정이 저장되지는 않아.")
    if domain and (raw.casefold() == domain.casefold() or re.search(
                    r'분류|영역|카테고리|(?:으)?로\s*(?:변경|수정|바꿔|해\s*줘|지정)', raw)):
        return _revise_registration(ctx, fields, {'domain': domain, 'domain_selected': True})
    if not pending:
        return None
    rename = re.fullmatch(
        r'(?:아니\s*[,，]?\s*)?제목(?:은|을)?\s*["“\'‘]([^"”\'’]+)["”\'’]\s*(?:으)?로\s*해줘', raw.rstrip('.!'))
    if rename:
        return _revise_registration(ctx, fields, {'title': rename.group(1)})
    if re.search(r'변경|수정|바꿔|옮겨|(?:으)?로\s*해\s*줘', raw) and not re.search(r'등록|삭제', raw):
        if evidence['invalid_time'] or evidence['ambiguous_hour']:
            ctx.registration_question = {'kind': 'review_revision'}
            return _reply(ctx, 'needs_information', '새 시작 시각을 00:00~23:59 형식으로 알려줘. 기존 제안은 보관했어.')
        changes = {key: evidence[source] for key, source in (
            ('date', 'date_value'), ('time', 'time_value'), ('minutes', 'minutes_value')
        ) if evidence[source] is not None and evidence[source] != ''}
        if changes:
            return _revise_registration(ctx, fields, changes)
    if re.search(r'^(?:아니(?:요)?\s*[,，]?\s*)?취소|승인\s*안\s*할게', norm):
        return None
    ctx.registration_question = {'kind': 'review_revision'}
    return _reply(ctx, 'needs_information',
                  '기존 등록 제안은 보관했어. 바꿀 제목, 분류, 날짜, 시작 시각 또는 소요 시간을 알려줘. '
                  '기존 제안을 다시 보려면 “응”이라고 말해줘.')


def _recover_registration_draft(ctx):
    """Recover session state left by the older named-work start path."""
    if not ctx.draft or ctx.draft.get('intent') != 'create_todo' or not ctx.repeat_draft:
        return
    orphan = ctx.repeat_draft
    fields = ctx.draft['fields']
    if orphan.get('needs_domain') and not orphan.get('start_date') and not orphan.get('end_date'):
        if not fields.get('title') and orphan.get('title'):
            ctx.draft = {'intent': 'create_todo',
                         'fields': fields | {'title': orphan['title'], 'ask_domain': True}}
        ctx.repeat_draft = None
        _audit('registration_draft_recovered', filled_fields=sorted(
            key for key, value in ctx.draft['fields'].items() if value))


def _no_tool_fallback(raw,ctx):
    if re.search(r'캘린더|달력',raw) and re.search(r'보여|열어',raw):
        return _show_calendar(ctx)
    title = _schedule_title(raw)
    if title or (re.search(r'일정|운동|독서|과제|회의|공부',raw) and re.search(r'추가|등록|잡아|만들|할\s*거',raw)):
        # Schedule intent must not silently become an unscheduled TODO.
        title = title or _user_title(raw)
        evidence=_user_evidence(raw)
        fields={'title':title,'scheduled_request':True}
        if evidence['date_value']: fields['date']=evidence['date_value']
        if evidence['time_value']: fields['time']=evidence['time_value']
        if evidence['ambiguous_hour']: fields['ambiguous_hour']=evidence['ambiguous_hour']
        if evidence['minutes_value']: fields['minutes']=evidence['minutes_value']
        return _stage_create(fields,ctx)
    return None
def _stage_bulk_or_ask_conflict(d, ctx):
    """반복 일정 수정이 단일 외부 회차와 충돌하면 그 회차의 이동 시간을 묻는다."""
    try:
        return _stage_bulk_reschedule(d, ctx)
    except AgentError as exc:
        rows = _session_query(d['start_date'], d['end_date'], todo_id=d['todo_id'])
        collisions = {}
        for row in rows:
            conflict, _ = session_collision(row['work_date'], d['time'], row['minutes'],
                                            row['location'], row['todo_id'],
                                            exclude_session_id=row['id'])
            if conflict and conflict['todo_id'] != d['todo_id']:
                collisions[conflict['id']] = conflict
        if len(collisions) != 1:
            raise  # 충돌이 복잡하면 자동으로 한 회차를 선택하지 않는다.
        conflict = next(iter(collisions.values()))
        ctx.bulk_edit_draft = {**d, 'awaiting_conflict_move': conflict['id']}
        return _reply(ctx, 'needs_information',
            f"'{conflict['title']}' 일정과 충돌해. '{conflict['title']}'을 몇 시로 옮길까? "
            '두 변경을 함께 검증한 뒤 한 번에 승인받을게. 예: 21:00')


def _direct_bulk_reschedule(raw, ctx):
    """반복 TODO의 미래 수행 회차 시작 시간을 일괄 수정한다."""
    d = ctx.bulk_edit_draft
    if d:
        if raw.strip().lower() in NO_WORDS:
            ctx.bulk_edit_draft = None
            return _reply(ctx, 'cancelled', '반복 일정 수정을 취소했어.')
        ev = _user_evidence(raw)
        if ev['ambiguous_hour'] or not ev['time_value']:
            return _reply(ctx, 'needs_information', '변경할 시작 시간을 HH:MM으로 알려줘. 예: 16:00')
        if d.get('awaiting_conflict_move'):
            sid = d['awaiting_conflict_move']
            rows = _session_query(d['start_date'], d['end_date'], todo_id=d['todo_id'])
            edits = [{'session_id': row['id'], 'time': d['time']} for row in rows]
            edits.append({'session_id': sid, 'time': ev['time_value']})
            ctx.bulk_edit_draft = None
            return _stage_reschedule_plan({'edits': edits}, ctx)
        ctx.bulk_edit_draft = None
        return _stage_bulk_or_ask_conflict({**d, 'time': ev['time_value']}, ctx)

    if not re.search(r'수정|변경|바꿔|옮겨|미뤄', raw):
        return None
    # '16:00 시작으로', '시작을 16시로', '일정 수정'도 시간 수정 요청으로 인식
    if not re.search(r'시작|전체|반복|매일|일정', raw):
        return None
    # '내일 운동 일정 수정'처럼 하루가 명시된 요청은 단일 회차 수정 경로에 맡긴다.
    ev = _user_evidence(raw)
    if ev['date_value'] and not _user_range(raw) and not re.search(r'전체|반복|매일', raw):
        return None
    # 제목을 포함하는 실제 TODO만 후보로 선정. 추측한 ID 사용 금지.
    compact = lambda x: re.sub(r'[^0-9a-z가-힣]', '', x.lower())
    utterance = compact(raw)
    candidates = []
    for todo in db.execute("SELECT id,title FROM todo WHERE canceled=0 AND progress!='완료'"):
        title = compact(todo['title'])
        first = compact(todo['title'].split()[0])
        if (title and title in utterance) or (len(first) >= 3 and first in utterance):
            candidates.append(todo)
    if not candidates:
        return _reply(ctx, 'needs_information',
                      '수정할 TODO를 DB에서 특정하지 못했어. 등록된 일정 제목을 알려줘.')
    if len(candidates) > 1:
        return _reply(ctx, 'needs_information',
                      '수정 대상이 여러 개야. TODO ID를 포함해 다시 알려줘: ' +
                      ', '.join(f"{t['id']}번 {t['title']}" for t in candidates[:8]))
    todo = candidates[0]
    today = (korea_now().date() + timedelta(days=1)).isoformat()
    rows = db.execute('SELECT work_date,start_time FROM work_sessions WHERE todo_id=? AND work_date>=? ORDER BY work_date',
                      (todo['id'], today)).fetchall()
    if not rows:
        return _reply(ctx, 'needs_information', '변경할 미래 수행 회차가 없어.')
    dates = _user_range(raw)
    start_date = dates[0] if dates else rows[0]['work_date']
    end_date = dates[1] if dates else rows[-1]['work_date']
    if start_date < today:
        return _reply(ctx, 'needs_information', '지난 날짜는 변경할 수 없어. 미래 날짜 범위를 지정해 줘.')
    d = {'todo_id': todo['id'], 'start_date': start_date, 'end_date': end_date}
    ev = _user_evidence(raw)
    if ev['ambiguous_hour'] or not ev['time_value']:
        ctx.bulk_edit_draft = d
        return _reply(ctx, 'needs_information',
            f"'{todo['title']}'의 {start_date}~{end_date} 수행 회차를 몇 시로 바꿀까? 예: 16:00")
    return _stage_bulk_or_ask_conflict({**d, 'time': ev['time_value']}, ctx)


def _direct_reschedule(raw, ctx, previous_read=None):
    """Resolve a clearly named, date-specific session edit from the real DB.
    A small local model may skip search_todos and invent an ID. This guarded
    path performs the required lookup in Python instead. It never writes before
    approval, and refuses to choose among multiple matching sessions.
    """
    if not re.search(r'수정|변경|옮겨|바꿔|미뤄|이동', raw):
        return None
    if re.search(r'삭제|지워|취소|완료', raw):
        return None
    ev = _user_evidence(raw)
    compact = lambda x: re.sub(r'[^0-9a-z가-힣]', '', str(x).lower())
    utterance = compact(raw)
    reference = re.match(r'^그\s+(.+?)(?:을|를)(?=\s|$)', raw)
    dates = re.findall(r'\d{4}-\d{1,2}-\d{1,2}', raw)
    if reference:
        if previous_read is None:
            return _reply(ctx, 'needs_information', '어떤 직전 일정을 옮길지 날짜와 제목을 알려줘.')
        saved_snapshot, saved_title = previous_read
        candidates = _session_query(saved_snapshot[2], saved_snapshot[2])
        matches = [row for row in candidates if _snapshot(row) == saved_snapshot and row['title'] == saved_title]
        referred = compact(reference.group(1))
        title = compact(saved_title)
        if not matches or referred not in {'일정', '회차', title, title + '일정', title + '회차'}:
            return _reply(ctx, 'needs_information', '직전 조회와 일치하는 일정을 확인할 수 없어. 날짜와 제목을 알려줘.')
    else:
        if not ev['date_value']:
            return None
        rows = _session_query(ev['date_value'], ev['date_value'])
        matches = []
        for row in rows:
            title = compact(row['title'])
            base = re.sub(r'(일정|하기)$', '', title)
            if (len(title) >= 2 and title in utterance) or (len(base) >= 2 and base in utterance):
                matches.append(row)
    if not matches:
        return None
    if len(matches) != 1:
        options = ', '.join(f"{r['title']}({r['start_time']}, 회차 {r['id']}번)" for r in matches[:6])
        return _reply(ctx, 'needs_information',
                      f"{ev['date_value']}에 해당하는 일정이 여러 개야: {options}. 어떤 회차인지 구체적으로 알려줘.")
    target = matches[0]
    if ev['invalid_time']:
        return _reply(ctx, 'needs_information', '유효하지 않은 시작 시각이야. 00:00~23:59 사이로 알려줘.')
    if ev['ambiguous_hour']:
        return _reply(ctx, 'needs_information',
                      f"{ev['ambiguous_hour']}시는 오전이야, 오후야? 기존 일정은 {target['start_time']}이야.")
    if not ev['time_value']:
        return _reply(ctx, 'needs_information',
                      f"'{target['title']}' 일정은 {target['start_time']}에 시작해. 몇 시로 변경할까?")
    ctx.last_todo_ids = [target['todo_id']]
    ctx.selected_todo_id = target['todo_id']
    ctx.last_session_ids = {target['id']}
    ctx.last_session_id = target['id']
    ctx.last_range = (target['work_date'], target['work_date'])
    _audit('direct_reschedule_lookup', date=target['work_date'], session_id=target['id'])
    if len(dates) > (1 if reference else 2):
        return _reply(ctx, 'needs_information', '변경 후 날짜를 하나로 지정해 줘.')
    destination = ((ev['date_value'] or target['work_date']) if reference
                   else _date(dates[1]) if len(dates) == 2 else target['work_date'])
    return _stage_reschedule({'session_id':target['id'], 'date':destination,
                              'time':ev['time_value']}, ctx)
def _direct_todo_id_edit(raw, ctx):
    """명시적 TODO ID 수정/삭제는 DB 조회 후 기존 승인 경로로 전달한다.

    모델이 검색 도구를 건너뛰어도 실제 DB에서 검증한 ID만 사용한다.
    날짜/회차 변경과 제목 수정은 구분하고, 승인 전에는 DB를 변경하지 않는다.
    """
    match = re.search(r'\bTODO\s*ID\s*[:：#]?\s*(\d+)(?![\dA-Za-z_])', raw, re.I)
    if not match:
        return None

    # 회차 수정/삭제는 TODO 전체 수정/삭제와 별도 작업이다.
    if re.search(r'회차|수행\s*일정|세션', raw):
        return None

    is_delete = bool(re.search(r'삭제|지워|지우기', raw)) and not re.search(r'삭제하지|지우지|삭제는\s*하지', raw)
    state_action = None
    if re.search(r'완료\s*(?:처리|로\s*변경)', raw):
        state_action = 'complete_todo'
    elif re.search(r'취소\s*상태', raw):
        state_action = 'cancel_todo'
    is_title_edit = bool(re.search(r'이름|제목', raw) and
                         re.search(r'변경|수정|바꾸|바꿔|고치|고쳐', raw))
    if not (is_delete or is_title_edit or state_action):
        if (re.search(r'수정|변경|바꾸|고치', raw)
                and not re.search(r'날짜|시간|시각|마감|기한|소요|내용|분류|분야|장소|진행|상태|프로젝트', raw)):
            row = _todo(match.group(1))
            return _reply(ctx, 'needs_information',
                          f"TODO ID {row['id']} '{row['title']}'의 어떤 항목을 어떤 값으로 수정할까?")
        return None

    todo_id = int(match.group(1))
    _todo(todo_id)  # 존재하지 않는 ID는 기존 DB 검증 로직이 거부
    ctx.last_todo_ids = [todo_id]
    ctx.last_todo_id = todo_id
    ctx.selected_todo_id = todo_id

    if is_delete:
        _audit('direct_todo_id_delete_lookup', todo_id=todo_id)
        return _stage_simple_todo('delete_todo', {'todo_id': todo_id}, ctx)
    if state_action:
        return _stage_simple_todo(state_action, {'todo_id': todo_id}, ctx)

    title_match = re.search(
        r'(?:이름|제목)(?:을|를|은|는)?\s*(.+?)\s*(?:으로|로)\s*'
        r'(?:변경|수정|바꿔|고쳐)', raw
    )
    if not title_match:
        # The user named a TODO and wants a rename, but has not given a new title.
        ctx.title_edit_draft = {'todo_id': todo_id}
        return _reply(ctx, 'needs_information',
                      f"TODO ID {todo_id} '{_todo(todo_id)['title']}'의 새 이름을 알려줘.")
    new_title = title_match.group(1).strip().strip('\"\'“”‘’ ')
    if not new_title:
        return None
    _audit('direct_todo_id_title_lookup', todo_id=todo_id, new_title=new_title)
    return _stage_update({'todo_id': todo_id, 'changes': {'title': new_title}}, ctx)

def _continue_title_edit(raw, ctx):
    """Continue an explicit-ID title rename without asking Ollama to rediscover the ID."""
    draft = ctx.title_edit_draft
    if not draft:
        return None
    if raw.strip().lower() in NO_WORDS or re.fullmatch(r'\s*취소(?:해줘)?\s*', raw):
        ctx.title_edit_draft = None
        return _reply(ctx, 'cancelled', '이름 변경을 취소했어. DB는 그대로야.')
    # A fresh, clearly unrelated command supersedes the unanswered question.
    if re.search(r'TODO\s*ID|목록|리스트|보여|조회|삭제|등록|추가|일정', raw, re.I):
        ctx.title_edit_draft = None
        return None
    title = re.sub(r'\s*(?:으로|로)\s*(?:바꿔|변경|수정)(?:줘|주세요)?\s*$', '', raw).strip()
    title = title.strip('\"\'“”‘’ ')
    if not title or len(title) > 200 or '\n' in title:
        return _reply(ctx, 'needs_information', '변경할 새 제목을 한 줄로 알려줘.')
    todo_id = draft['todo_id']
    _todo(todo_id)  # Revalidate the stored ID against the real DB.
    ctx.last_todo_ids = [todo_id]
    ctx.last_todo_id = todo_id
    ctx.selected_todo_id = todo_id
    result = _stage_update({'todo_id': todo_id, 'changes': {'title': title}}, ctx)
    ctx.title_edit_draft = None
    return result


def _is_todo_list_request(raw):
    return bool(re.search(r'(?:TODO|투두|할\s*일)\s*(?:전체\s*)?(?:목록|리스트)', raw, re.I)
                and re.search(r'보여|조회|알려|확인|출력', raw))


def _ordinal_delete_number(raw):
    m = re.fullmatch(
        r'\s*(?:(?:방금|직전)(?:\s*(?:목록|리스트)(?:의|에서)?)?\s*|그\s*중\s*)?'
        r'(\d+)\s*번\s*(?:(?:TODO|할\s*일|일정)\s*)?(?:을|를)?\s*'
        r'(?:삭제|지워|지우)(?:해|해줘|줘|주세요|고\s*싶어)?\s*[.!]?\s*',
        raw, re.I)
    return int(m.group(1)) if m else None


def _direct_todo_list(raw, ctx):
    """Show a DB-backed, stable list and remember its displayed ordinal mapping."""
    filtered = re.fullmatch(r'TODO\s*제목에\s*[\'"]([^\'"]+)[\'"](?:이|가)\s*들어가는\s*항목만\s*보여줘[.!]?', raw, re.I)
    if not filtered and not _is_todo_list_request(raw):
        return None
    rows = db.execute('SELECT id, title FROM todo WHERE canceled=0 ORDER BY id ASC').fetchall()
    if filtered:
        rows = [row for row in rows if filtered.group(1).casefold() in row['title'].casefold()]
    ctx.last_displayed_todo_ids = [row['id'] for row in rows]
    ctx.last_response_kind = 'todo_list'
    ctx.last_todo_ids = list(ctx.last_displayed_todo_ids)
    ctx.selected_todo_id = None
    if not rows:
        return _reply(ctx, 'answered', '등록된 TODO가 없어.')
    lines = [f'TODO 목록 ({len(rows)}개):']
    lines.extend(f"{i}. {row['title']} (TODO ID: {row['id']})" for i, row in enumerate(rows, 1))
    return _reply(ctx, 'answered', '\n'.join(lines))


def _direct_list_ordinal_delete(raw, ctx):
    """Interpret '2번' as displayed list position, never silently as TODO ID."""
    ordinal = _ordinal_delete_number(raw)
    rename = re.fullmatch(r'(\d+)\s*번(?:의)?\s*(?:제목|이름)을?\s*바꾸고\s*싶어[.!]?', raw)
    if ordinal is None and not rename:
        return None
    if rename:
        ordinal = int(rename.group(1))
    ids = ctx.last_displayed_todo_ids if ctx.last_response_kind == 'todo_list' else []
    if not ids:
        return _reply(ctx, 'needs_information',
                      '어떤 목록의 번호인지 확인할 수 없어. TODO 목록을 먼저 보여달라고 해줘.')
    if ordinal < 1 or ordinal > len(ids):
        return _reply(ctx, 'needs_information',
                      f'방금 보여준 목록에는 {len(ids)}개만 있어. 삭제할 번호를 다시 알려줘.')
    todo_id = ids[ordinal - 1]
    _todo(todo_id)
    ctx.last_todo_ids = [todo_id]
    ctx.last_todo_id = todo_id
    ctx.selected_todo_id = todo_id
    ctx.last_response_kind = None
    ctx.last_displayed_todo_ids = []
    if rename:
        ctx.title_edit_draft = {'todo_id': todo_id}
        return _reply(ctx, 'needs_information', f"TODO ID {todo_id} '{_todo(todo_id)['title']}'의 새 이름을 알려줘.")
    return _stage_simple_todo('delete_todo', {'todo_id': todo_id}, ctx)


def _direct_todo_read(raw, ctx):
    if re.fullmatch(r'(?:현재\s*)?(?:등록된\s*)?TODO는?\s*(?:총\s*)?몇\s*개(?:야|니)?[?]?', raw, re.I):
        count = db.execute('SELECT COUNT(*) FROM todo WHERE canceled=0').fetchone()[0]
        return _reply(ctx, 'answered', f'TODO는 총 {count}개야.')
    match = re.fullmatch(r'TODO\s*ID\s*:\s*(\d+)(?:에\s*배정된)?\s*(제목|소요\s*시간)(?:은|는)?\s*(?:알려줘|몇\s*분이야)[?.]?', raw, re.I)
    if match:
        row = _todo(match.group(1), active=False)
        answer = row['title'] if match.group(2) == '제목' else f"{row['minutes']}분"
        return _reply(ctx, 'answered', f"TODO ID:{row['id']} {match.group(2)}은 {answer}이야.")
    return None


def _direct_session_read(raw, ctx):
    day_prefix = re.match(r'^(\d{4}-\d{1,2}-\d{1,2}|오늘|내일|모레)(?:에)?\s+(.+)$', raw)
    if not day_prefix:
        return None
    day_text, request = day_prefix.groups()
    match = re.fullmatch(
        r'(.+?)\s+(?:일정\s+)?시작\s*(?:시간|시각)(?:은|을)?\s*'
        r'(?:알려\s*줘|알려\s*주세요|언제야)[?.!]?', request)
    if not match:
        match = re.fullmatch(r'(.+?)(?:은|는)?\s+몇\s*시에\s*시작(?:해|하니|하나요)[?.!]?', request)
    title_only = re.fullmatch(
        r'(.+?)\s*에\s*시작하는\s*(?:일정|회차)(?:의)?\s*(?:제목|이름)만\s*(?:알려|보여)\s*(?:줘|주세요)[?.!]?',
        request)
    period = re.fullmatch(
        r'(오전|오후)(?:에)?\s*(?:(?:잡힌|시작하는)\s*)?(?:일정|회차)만\s*(?:알려|보여)\s*(?:줘|주세요)[?.!]?',
        request)
    if not (match or title_only or period):
        return None
    day = _date(day_text)
    rows = _session_query(day, day)
    if title_only:
        evidence = _user_evidence(title_only.group(1))
        if evidence['invalid_time'] or not evidence['time_value']:
            return _reply(ctx, 'needs_information', '조회할 시작 시각을 정확히 알려줘. 예: 18:00')
        titles = [row['title'] for row in rows if row['start_time'] == evidence['time_value']]
        return _reply(ctx, 'answered', '\n'.join(titles) or '그 시각에 시작하는 일정이 없어.')
    if period:
        morning = period.group(1) == '오전'
        lines = []
        for row in rows:
            if (row['start_time'] < '12:00') == morning:
                start = datetime.fromisoformat(f"{day}T{row['start_time']}")
                end = start + timedelta(minutes=row['minutes'])
                end_label = end.strftime('%H:%M' if start.date() == end.date() else '%Y-%m-%d %H:%M')
                lines.append(f"{row['start_time']}~{end_label} {row['title']} ({row['minutes']}분)")
        return _reply(ctx, 'answered', '\n'.join(lines) or f"{day} {period.group(1)}에 시작하는 일정이 없어.")
    title = match.group(1).strip('"“”\'‘’')
    rows = [row for row in rows if row['title'] == title]
    if len(rows) != 1:
        return _reply(ctx, 'needs_information', '해당 날짜에 일정을 하나로 특정할 수 없어. 제목이나 회차를 확인해 줘.')
    row = rows[0]
    ctx.last_read_session = (_snapshot(row), row['title'])
    return _reply(ctx, 'answered', f"{day} {row['title']}의 시작 시각은 {row['start_time']}이야.")


def _direct_named_delete(raw, ctx):
    if not re.search(r'(?:삭제해줘|지워줘)(?:[.!]|$)', raw):
        return None
    if re.search(r'삭제하지|지우지|제외|말고|전체|모두', raw):
        return None
    if re.search(r'회차', raw):
        ev = _user_evidence(raw)
        if _user_range(raw) or re.search(r'회차\s*(?:ID\s*[:：]?)?\s*\d+', raw, re.I):
            return None
        if not ev['date_value']:
            return _reply(ctx, 'needs_information', '삭제할 수행 회차의 날짜나 회차 ID를 알려줘.')
        if ev['invalid_time'] or ev['ambiguous_hour']:
            return _reply(ctx, 'needs_information', '삭제 대상을 확인할 수 있도록 유효한 시작 시각이나 회차 ID를 알려줘.')
        rows = _session_query(ev['date_value'], ev['date_value'])
        matches = [row for row in rows if row['title'] in raw and
                   (not ev['time_value'] or row['start_time'] == ev['time_value'])]
        if len(matches) == 1:
            ctx.last_range = (ev['date_value'], ev['date_value'])
            ctx.last_session_ids = {matches[0]['id']}
            return _stage_delete_ids({'session_ids': [matches[0]['id']]}, ctx)
        return _reply(ctx, 'needs_information', '삭제할 수행 회차를 하나로 특정할 수 없어. 회차 ID를 알려줘.')
    if not re.search(r'TODO', raw, re.I) or re.search(r'\bID\b', raw, re.I):
        return None
    rows = db.execute('SELECT id, title, domain FROM todo WHERE canceled=0 ORDER BY id').fetchall()
    matches = [row for row in rows if row['title'] and row['title'] in raw]
    if len(matches) > 1:
        choices = ', '.join(f"TODO ID:{row['id']} {row['title']} ({row['domain']})" for row in matches)
        return _reply(ctx, 'needs_information', f'삭제할 항목의 TODO ID를 알려줘: {choices}')
    if len(matches) == 1:
        ctx.last_todo_ids = [matches[0]['id']]
        ctx.selected_todo_id = matches[0]['id']
        return _stage_simple_todo('delete_todo', {'todo_id': matches[0]['id']}, ctx)
    return None


def agent_turn_v26(raw,ctx,*,client=None):
    """사용자 발화 1회 처리. client는 통합 테스트용 Ollama 대체 함수."""
    client=client or ollama_chat_v26
    user_text=raw.strip()
    if not user_text:
        return None
    previous_read, ctx.last_read_session = ctx.last_read_session, None
    previous_pending = None
    ctx.last_user_text = user_text
    ctx.messages.append({'role':'user','content':user_text})
    _audit('user_input', text=user_text)
    _recover_registration_draft(ctx)
    evidence = _user_evidence(user_text)
    if evidence['invalid_date']:
        return _reply(ctx, 'error',
                      f"존재하지 않거나 형식이 잘못된 날짜야: {evidence['invalid_date']}. 올바른 날짜를 알려줘.")
    # A direct '취소. 달력 보여줘' cancels a draft/proposal, not an existing TODO.
    if re.match(r'^\s*취소\b',user_text) and re.search(r'캘린더|달력',user_text):
        if ctx.repeat_draft:
            ctx.last_cancelled_repeat=dict(ctx.repeat_draft)
        ctx.repeat_draft=None
        ctx.calendar_draft=None
        ctx.draft=None
        ctx.pending=None
        ctx.registration_question=None
        _audit('cancel_then_calendar')
        return _show_calendar(ctx)
    try:
        registration = _registration_turn(user_text, ctx, evidence)
        if registration is not None:
            return registration
    except (AgentError, ValueError, TypeError, sqlite3.Error) as exc:
        return _reply(ctx, 'error', str(exc))
    if ctx.calendar_draft:
        try:
            return _calendar_missing_turn(user_text,ctx)
        except (AgentError,ValueError,TypeError) as exc:
            return _reply(ctx,'error',str(exc))
    if ctx.repeat_draft and not ctx.pending and not ctx.draft:
        try:
            return _repeat_turn(user_text,ctx)
        except (AgentError,ValueError,TypeError) as exc:
            return _reply(ctx,'error',str(exc))
    if not ctx.pending:
        try:
            direct=_calendar_reflect(user_text,ctx)
            if direct is not None: return direct
            if not ctx.draft:
                direct=_start_repeat(user_text,ctx)
                if direct is not None: return direct
                direct = _start_named_work(user_text, ctx)
                if direct is not None: return direct
            if re.search(r'캘린더|달력',user_text) and re.search(r'보여|열어',user_text) and not re.search(r'추가|등록|삭제|수정',user_text):
                return _show_calendar(ctx)
        except (AgentError,ValueError,TypeError) as exc:
            return _reply(ctx,'error',str(exc))
    if ctx.title_edit_draft and not ctx.pending:
        try:
            continued = _continue_title_edit(user_text, ctx)
            if continued is not None:
                return continued
        except (AgentError, ValueError, TypeError, sqlite3.Error) as exc:
            return _reply(ctx, 'error', str(exc))
    if ctx.draft and not ctx.pending and ctx.draft.get('intent')=='create_todo':
        try:
            r=_user_range(user_text)
            if r:
                old=ctx.draft['fields']
                ctx.draft=None
                ev=_user_evidence(user_text)
                fields={'start_date':r[0],'end_date':r[1],'title':old.get('title',''),
                        'repeat_daily':bool(re.search(r'매일|날마다|하루마다',user_text))}
                if ev['time_value']: fields['time']=ev['time_value']
                if ev['minutes_value']: fields['minutes']=ev['minutes_value']
                ctx.repeat_draft=fields
                return _repeat_question(ctx)
        except (AgentError,ValueError,TypeError) as exc:
            return _reply(ctx,'error',str(exc))
    if ctx.draft and not ctx.pending:
        try:
            resumed = _resume_draft(user_text, ctx)
        except (AgentError, ValueError, TypeError) as exc:
            msg='입력 내용을 확인해 줘: '+str(exc)
            print('AI > '+msg)
            return {'status':'error','message':msg}
        if resumed is not None:
            ctx.messages.append({'role':'assistant','content':resumed.get('question') or resumed.get('message') or resumed.get('summary') or ''})
            _audit('draft_result', result=resumed)
            return resumed
    if ctx.pending:
        norm=user_text.lower().strip().rstrip('.!')
        if norm in YES_WORDS:
            try:
                result=_commit_pending(ctx)
                _audit('commit', result=result)
                print('AI > '+result['message'])
                ctx.messages.append({'role':'assistant','content':result['message']})
                if (result.get('action') == 'reschedule_session'
                        and ctx.repeat_draft
                        and ctx.repeat_draft.get('waiting_conflict_move')):
                    d = ctx.repeat_draft
                    for key in ('waiting_conflict_move', 'conflict_session_id',
                                'conflict_title', 'conflict_date'):
                        d.pop(key, None)
                    next_result = _repeat_question(ctx)
                    if next_result.get('status') == 'awaiting_user_approval':
                        next_result['summary'] = result['message'] + '\n\n' + next_result['summary']
                    return next_result
                ctx.repeat_draft=None
                return result
            except (AgentError,sqlite3.Error,ValueError,TypeError) as exc:
                ctx.pending=None
                print('AI > 승인된 작업을 실행하지 못했어: '+str(exc))
                ctx.messages.append({'role':'assistant','content':'변경 실패: '+str(exc)})
                return {'status':'error','message':str(exc)}
        if norm in NO_WORDS or re.fullmatch(
                r'(?:아니(?:요)?\s*[,，]?\s*|그거\s*)?(?:취소해(?:줘)?|취소|삭제하지\s*마|승인\s*안\s*할게\s*[.,]?\s*취소해(?:줘)?)', norm):
            ctx.pending=None
            ctx.registration_question=None
            if ctx.repeat_draft and ctx.repeat_draft.get('waiting_conflict_move'):
                ctx.repeat_draft.pop('waiting_conflict_move', None)
            _audit('cancel')
            print('AI > 변경을 취소했어. DB는 그대로야.')
            ctx.messages.append({'role':'assistant','content':'변경 취소, DB 변경 없음.'})
            return {'status':'cancelled','message':'변경을 취소했어. DB는 그대로야.'}
        # 삭제 제안의 '운동은 남겨줘'는 이전 날짜 범위를 코드에서 보존한다.
        keep_match = re.search(r'([^\s,]+?)(?:은|는)\s*(?:남겨줘|제외해줘|빼줘)', user_text)
        if ctx.pending['action']=='delete_sessions_by_ids' and keep_match:
            prior=ctx.pending['args']
            if 'range' in prior:
                old_terms=list(prior.get('excluded_title_terms') or [])
                old_terms.append(keep_match.group(1))
                ctx.pending=None
                try:
                    result=_stage_delete_range({'start_date':prior['range'][0],
                        'end_date':prior['range'][1], 'exclude_title_terms':old_terms},ctx)
                    _audit('revised_delete',result=result)
                    return result
                except AgentError as exc:
                    print('AI > '+str(exc))
                    return {'status':'error','message':str(exc)}
        # 조건을 바꾸면 기존 승인을 무효화한다. 오래된 제안을 '응'으로 실행하는 사고 방지.
        old=ctx.pending['summary']
        previous_pending = ctx.pending
        ctx.pending=None
        ctx.messages.append({'role':'system','content':'사용자가 기존 변경 제안의 조건을 수정했으므로 이전 승인 대기는 무효. '
                            '이전 제안: '+old+' 새 조건을 반영해 조회 후 변경 제안을 다시 만들어라.'})
    # Safe deterministic read/selection path. Do not depend on model luck for list display.
    if not ctx.pending:
        try:
            direct = _direct_todo_list(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_list_ordinal_delete(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_todo_read(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_session_read(user_text, ctx)
            if direct is not None:
                return direct
        except (AgentError, ValueError, TypeError, sqlite3.Error) as exc:
            return _reply(ctx, 'error', str(exc))
    if ctx.last_response_kind == 'todo_list' and not _is_todo_list_request(user_text):
        ctx.last_response_kind = None
        ctx.last_displayed_todo_ids = []
    # Safe deterministic edit path: look up the actual session before asking Ollama.
    if not ctx.pending:
        try:
            direct = _direct_todo_id_edit(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_named_delete(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_bulk_reschedule(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_reschedule(user_text, ctx, previous_read)
            if direct is not None:
                return direct
            if (not ctx.draft and evidence['date_value']
                    and re.search(r'일정\s*(?:을|를|에)?\s*(?:등록|추가|넣어|만들|잡아)', user_text)
                    and not _schedule_title(user_text)
                    and re.match(r'^(?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})\s+', user_text)):
                return _stage_create({'scheduled_request': True}, ctx)
            if re.search(r'제목\s*[:：]|(?<=[.!?])\s+', user_text):
                title = _schedule_title(user_text)
                if title and evidence['date_value']:
                    return _stage_create({'title': title}, ctx)
        except (AgentError, ValueError, TypeError, sqlite3.Error) as exc:
            return _reply(ctx, 'error', str(exc))
    # 지나치게 긴 대화는 최근 메시지 위주로 유지한다. 대화 중 도구 호출 페어는 보존.
    if len(ctx.messages)>MAX_HISTORY_MESSAGES:
        ctx.messages=ctx.messages[-MAX_HISTORY_MESSAGES:]
        while ctx.messages and ctx.messages[0]['role']=='tool':
            ctx.messages.pop(0)
    errors_in_turn = 0
    def tool_retry():
        if previous_pending is not None:
            ctx.pending = previous_pending
            return _reply(ctx, 'needs_information',
                          '변경 요청을 처리하지 못했어. 기존 제안은 보관했어. '
                          '바꿀 조건을 다시 말하거나 기존 제안대로 저장하려면 승인해 줘.')
        # Recover a complete registration from the user's words alone. A malformed
        # model call cannot supply fields or authorize a write.
        if not ctx.draft and not ctx.pending and evidence['date_value'] and evidence['time_value'] and evidence['minutes_value']:
            title = _schedule_title(user_text)
            if title:
                try:
                    return _stage_create({'title': title}, ctx)
                except (AgentError, ValueError, TypeError):
                    pass
        return _reply(ctx, 'needs_information', '요청을 처리하지 못했어. 바꾸려는 항목을 다시 말해 줄래?')

    for _ in range(MAX_TOOL_ROUNDS):
        messages=[{'role':'system','content':_system_prompt(ctx)}]+ctx.messages
        try:
            msg=client(messages)
        except AgentError:
            return tool_retry()
        if not isinstance(msg, dict):
            return tool_retry()
        calls=msg.get('tool_calls')
        if calls is None:
            calls = []
        if not isinstance(calls,list):
            return tool_retry()
        try:
            parsed_calls = [_tool_args(call) for call in calls]
        except AgentError:
            return tool_retry()
        if not calls:
            if _looks_like_tool_text(msg.get('content')):
                return tool_retry()
            # 일정 변경 요청은 실제 DB 변경 제안 없이 모델 설명으로 대체할 수 없다.
            if re.search(r'수정|변경|바꿔|옮겨|미뤄|이동', user_text) and re.search(r'시작|시간|\d{1,2}:\d{2}|\d{1,2}시', user_text):
                return _reply(ctx, 'needs_information',
                    '실제 일정 수정 제안을 만들지 못했어. 변경할 일정 제목과 시작 시간을 다시 확인해 줘.')
            answer=_model_answer(msg.get('content'))
            _audit('model_no_tool',answer_preview=answer[:250],thinking_present=bool(msg.get('thinking')))
            try:
                fallback=_no_tool_fallback(user_text,ctx)
            except (AgentError,ValueError,TypeError) as exc:
                return _reply(ctx,'error',str(exc))
            if fallback is not None:
                return fallback
            if not answer:
                answer='일정 작업을 실행하지 못했어. 등록할 날짜와 내용을 알려주면 확인해 볼게.'
            if re.search(r'등록했|삭제했|변경했|수정했|완료했|저장했', answer):
                answer='아직 DB 변경이 확인되지 않았어. 먼저 실제 일정을 조회하고 승인받아야 해.'
            return _reply(ctx,'answered',answer)
        # 도구 호출을 대화 기록에 보존해야 후속 Tool Calling이 맥락을 유지한다.
        ctx.messages.append({'role':'assistant','content':str(msg.get('content') or ''),'tool_calls':calls})
        staged=False
        for call_index,(call, (name, args)) in enumerate(zip(calls, parsed_calls)):
            try:
                _audit('tool_call', name=name, arguments=args)
                result=_tool_dispatch(name,args,ctx)
            except (AgentError,KeyError,ValueError,TypeError,sqlite3.Error) as exc:
                result={'status':'error','message':str(exc)}
            _audit('tool_result', name=str((call.get('function') or {}).get('name') or ''), result=result)
            if result.get('status') == 'error':
                errors_in_turn += 1
                ctx.last_tool_error = result.get('message','도구 실행 실패')
            ctx.messages.append({'role':'tool','name':str((call.get('function') or {}).get('name') or ''),
                                 'content':json.dumps(result,ensure_ascii=False,default=str)})
            if result.get('status') in ('awaiting_user_approval','needs_information'):
                staged=True
                # 한 응답에 여러 도구 호출이 있으면, 승인 대기 이후 도구는 실행하지 않는다.
                # 누락된 tool 응답으로 다음 Ollama 호출의 대화 형식이 깨지지 않게 한다.
                for skipped in calls[call_index+1:]:
                    ctx.messages.append({'role':'tool',
                        'name':str((skipped.get('function') or {}).get('name') or ''),
                        'content':json.dumps({'status':'skipped','reason':'사용자 승인 대기 중'},ensure_ascii=False)})
                break
        if staged:
            if ctx.draft:
                return {'status':'needs_information','question':ctx.draft_question}
            return {'status':'awaiting_user_approval','pending':ctx.pending['summary']}
        if errors_in_turn >= 2:
            msg='정확한 대상을 확인하지 못해 작업을 중단했어. ' + ctx.last_tool_error
            print('AI > '+msg)
            ctx.messages.append({'role':'assistant','content':msg})
            return {'status':'error','message':msg}
    print('AI > 한 번의 요청에서 도구 호출이 너무 많아 중단했어. 조금 더 구체적으로 말해줘.')
    return {'status':'max_tool_rounds'}
