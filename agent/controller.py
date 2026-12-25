"""Ollama tool schema, chat orchestration and conversation controller (v26.1 behavior)."""
import json
import re
import os
import sqlite3
import difflib
import urllib.error
from datetime import datetime, date, timedelta, time
from database.connection import db, DB_LOCK, MODEL, korea_now
from services.legacy import TRAVEL_SHORT, session_collision, session_valid, travel_sentence
from services.calendar import format_session_interval
from agent.readers import (AgentError, MAX_HISTORY_MESSAGES, MAX_TOOL_ROUNDS, NO_WORDS, YES_WORDS, _int, _now_date, _range, _read_calendar, _read_conflicts, _read_daily, _read_quest_log, _read_recommend, _read_search_todos, _read_sessions, _read_todo_details, _session, _session_query, _time, _todo)
from agent.actions import (AgentContextV26, _audit, _commit_pending, _need_info, _resume_draft, _stage, _stage_create, _stage_create_session, _stage_delete_ids, _stage_delete_range, _stage_reschedule, _stage_bulk_reschedule, _stage_reschedule_plan, _stage_simple_todo, _stage_update, _tool, _user_evidence, _repeat_dates)
from agent.actions import (_SCHEDULE_TITLE_METADATA, _audit_unchanged_registration, _domain_in_text, _revalidate_pending,
                           _registration_domain, _schedule_title)
from agent.readers import _date, _snapshot, _explicit_ids, editable_todos_on, end_after, year_for
from agent.turn_state import NAMED_RENAME, Intent, active_operation, classify_turn, clear_work, tool_matches_intent
from agent.registration_edit import registration_edit_turn
from agent.creation_conflict import choice_notes, KEEP_BOTH, MOVE_EXISTING, NEW_TIME, SPLIT, overlap_question, suggested_times, validate_new_time
from agent.actions import stage_single_creation
from agent.field_edit import FIELDS, SUPPORTED, NAMED_DEADLINE, explicit_field_label, field_value, parse_field_changes, split_edit_answer
from agent.actions import _stage_scoped_sessions, _stage_session_fields
from agent import undo as _undo
from agent.time_values import clock_value, duration_minutes, shifted_start
from agent import understand as _understand
from agent import talk as _talk
from agent.model_call import post
from agent import navigation as _navigation
from services.priorities import recommend_text
from agent import short_answers as _short

_STALL = re.compile(r'(?:확인|찾아|알아|살펴|조회)\s*(?:해\s*)?(?:볼게|보겠|드릴게|드리겠)')
STALL_TEXT = ('그 질문은 아직 제가 바로 답하지 못해요. ‘이번 주 마감 뭐 남았어?’, ‘내일 2시간 공부할 시간 찾아줘’, '
              '‘오늘 남은 일정 알려줘’처럼 물어봐 주세요.')
_ASK_FIRST = re.compile(r'뭐\s*(?:부터|먼저)|뭘\s*먼저|무엇부터|먼저\s*(?:할|해야|하면)|우선\s*순위|급한\s*(?:거|것|일)|'
                        r'뭐\s*(?:해야\s*(?:해|돼|하지|할까)|하면\s*좋)|'
                        # '지금 할 거 추천해줘', '지금 뭐 할까'
                        r'할\s*(?:거|것|일)\s*(?:좀\s*)?추천|(?:지금|이제)\s*뭐\s*(?:할까|하지|하면)')


def day_schedule_text(day, ctx=None):
    """One day's sessions read from the database, said in a sentence or two (UI 5단계).

    The order is still remembered as the list targets, so '1번 옮겨줘' works next. Nothing is written.
    """
    rows = [r for r in _session_query(day, day, include_completed=True) if not r['canceled']]
    left = [r for r in rows if (r['progress'] or '') != '완료']
    done = [r for r in rows if (r['progress'] or '') == '완료']
    if ctx is not None:
        _remember_list(ctx, 'schedule', left, day=day)
    return _short.day_sentence(day, left, done)  # UI 5단계: a sentence, not a numbered list


def _short_read(text, ctx):
    """'이번 주 일정 알려줘', '보고서 제출 마감 언제야?', '오늘 저녁에 비는 시간 있어?' (UI 5단계)."""
    week = None if (_short._TOTAL.search(text) or _short._DEADLINES.search(text)) else _short.week_range(text)
    if week:
        start, end, name = week
        rows = _session_query(start, end)
        _remember_list(ctx, 'schedule', rows)
        ctx.messages.append({'role': 'user', 'content': text})
        today = korea_now().date().isoformat()
        return _reply(ctx, 'answered', _short.range_sentence(start, end, rows, name=name),
                      screen={'page': 'calendar', 'day': today if start <= today <= end else start,
                              'label': '캘린더에서 보기'})
    answer = (_bulk.postpone_answer(text) or _short.travel_answer(text) or _short.deadline_answer(text) or _short.deadlines_answer(text)
              or _short.slot_answer(text)
              or _short.total_time_answer(text) or _short.remaining_answer(text)
              or _short.free_time_answer(text) or _short.part_answer(text))
    if answer:
        ctx.messages.append({'role': 'user', 'content': text})
        return _reply(ctx, 'answered', answer)
    return None


def _priorities_asked(text):
    """'지금 뭐부터 하면 좋을까?', '오늘 급한 거 뭐야?' (today only; a change request is not a question)."""
    if not _ASK_FIRST.search(text) or re.search(r'옮|미뤄|삭제|지워|등록|추가|바꿔|수정|취소|완료', text):
        return False
    day = _user_evidence(text)['date_value']
    return not day or day == korea_now().date().isoformat()
from agent.todo_details import _REQUESTS as _DETAIL_REQUESTS, detail_turn, form_turn, _find_target
from agent.actions import creation_detail_lines, pick_suggested, stage_selected_session, suggest_for_draft
from agent import time_suggest as _time_suggest
from services.todo_details import extract_details
from agent.daily_range import day_text
from agent.actions import _object_particle
from agent import repeat_phrases
from agent import casual as _casual
from agent import multi as _multi
from agent import bulk_move as _bulk
from agent.actions import DETAIL_OFFER
from agent.actions import place_answer as _place_answer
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
날짜는 가능한 YYYY-MM-DD로 변환한다. 년도가 없으면 {today.year}년으로 해석하되{f' 1~2월은 {today.year + 1}년으로 해석하고' if today.month == 12 else ''} 불확실하면 확인한다.
조회 도구는 즉시 실행 가능하지만 변경 도구는 승인 대기 제안만 만든다. 실제 DB 변경은 Python이 사용자 승인 후 실행한다.
변경 제안이 만들어지면 사용자 승인을 기다려라. 승인 없이 완료했다고 절대 말하지 마라.
고정 일정, 시간 충돌, 마감일, 반복 회차를 존중한다. 존재하지 않는 도구를 호출하지 마라.
답은 해요체 한두 문장으로 한다. 번호 목록, 글머리 목록, 굵은 글씨, 이모지를 쓰지 마라. 항목이 많으면 개수와 가장 가까운 것 하나만 말한다.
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
    try:
        result=post(payload,150)
    except (ValueError, UnicodeError) as exc:
        raise AgentError('Ollama 응답을 JSON으로 읽지 못했어.') from exc
    except (urllib.error.URLError,TimeoutError,OSError) as exc:
        raise AgentError(f'Ollama 연결 실패: {exc}. Ollama 실행과 {MODEL} 설치를 확인해 줘.') from exc
    if not isinstance(result,dict) or not isinstance(result.get('message'),dict):
        raise AgentError('Ollama 응답 형식이 잘못됐어.')
    return result['message']
_REAL_CLIENT = ollama_chat_v26
NO_PENDING_TEXT = '지금 저장할 변경 내용이 없어요. 무엇을 바꿀지 다시 말해 주세요. 예: 내일 공부 일정을 오후 3시로 옮겨줘'
# A yes/no question in the model's own words, with no proposal behind it: '응' would find nothing to approve.
_CONFIRM_ASK = re.compile(r'(?:할|볼|줄|드릴|추가할|등록할|바꿀|수정할|삭제할|옮길|설정할)까요?\s*\?|\(\s*예\s*:|["“]\s*네\s*["”]|네\s*/\s*아니|예\s*/\s*아니|["“]\s*네\s*[,.!]|정보가\s*맞으면|라고\s*말씀해|라고\s*말해\s*주')
FAKE_QUESTION_TEXT = ('그 요청은 아직 바로 바꿀 수 있는 형태로 이해하지 못했어요. 무엇을 어떻게 바꿀지 한 문장으로 말해 주세요. '
                      '예: 내일 데이터 베이스 공부 분류를 공부로 바꿔줘')


def _reader_on(client):
    """The stage-2 reader runs only against the real model (tests pass or patch their own)."""
    return client is None and ollama_chat_v26 is _REAL_CLIENT and _understand.enabled()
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
def _user_range(raw, *, with_span=False):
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
        bounds = _range(
            f'{y1:04d}-{m1:02d}-{d1:02d}',
            f'{y2:04d}-{m2:02d}-{d2:02d}'
        )
        return (bounds, m.span()) if with_span else bounds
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
        year1 = int(y1 or year_for(int(m1), int(d1)))
        start = f'{year1:04d}-{int(m1):02d}-{int(d1):02d}'
        end = (f'{int(y2):04d}-{int(m2 or m1):02d}-{int(d2):02d}' if y2
               else end_after(start, int(m2) if m2 else None, int(d2)))
        bounds = _range(start, end)
        return (bounds, m.span()) if with_span else bounds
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
def _repeat_span(raw, d):
    """'오후 1시부터 11시까지' -> start 13:00 and 600 minutes, for every repeat path."""
    span = _understand.time_span(raw)
    if span:
        d['time'], d['minutes'] = span
        d.pop('ambiguous_hour', None)
    return bool(span)


def _plain_repeat_title(title):
    """'인간관계론 공부 일정' -> '인간관계론 공부'; a bare '일정' stays."""
    trimmed = re.sub(r'\s*(?:일정|스케줄|스케쥴)$', '', title or '').strip()
    return trimmed if len(trimmed) >= 2 else title


def _repeat_question(ctx):
    d = ctx.repeat_draft
    if d.get('repeat_phrase') and d.get('title'):
        asked = _repeat_phrase_question(ctx, d)
        if asked is not None:
            return asked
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
            f"{day_text(d['start_date'])}부터 "
            f"{day_text(d['end_date'])}까지 매일 하는 일정이야?"
        )
    elif d.get('ambiguous_hour'):
        q = f"{d['ambiguous_hour']}시는 오전이야, 오후야?"
    elif not d.get('time'):
        q = '매일 몇 시에 시작할까? 예: 오후 7시, 또는 오후 1시부터 3시까지'
    elif not d.get('minutes'):
        q = (
            f"‘{d['title']}’{_object_particle(d['title'])} 한 번 하는 데 "
            '얼마나 걸릴 예정이야? 예: 1시간, 또는 오후 1시부터 3시까지'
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
def _repeat_days(d):
    days = _repeat_dates(d['start_date'], d['end_date'])
    if d.get('weekdays'):
        days = [day for day in days if date.fromisoformat(day).weekday() in d['weekdays']]
    return days


def _repeat_phrase_question(ctx, d):
    """Questions for a repeat read by repeat_phrases: until when, then what time (free on every day)."""
    title = d['title']
    label = repeat_phrases.weekday_label(d.get('weekdays'))
    if not d.get('end_date'):
        d['end_choices'] = repeat_phrases.end_choices(d['start_date'])
        q = (f"‘{title}’{_object_particle(title)} {label} 언제까지 할까요? "
             '아래에서 고르거나 날짜를 말해 주세요. 예: 12월 31일까지')
    elif not d.get('time'):
        d.pop('end_choices', None)
        days = _repeat_days(d)
        minutes = int(d.get('minutes') or 60)
        today, now = _now_date().isoformat(), korea_now().strftime('%H:%M')

        def free(clock):
            # Today only counts when the clock is still ahead; a past start is skipped when staging.
            ahead = [day for day in days if day > today or clock > now]
            return bool(ahead) and all(session_valid(day, clock, minutes, '', '')[0] and
                                       not session_collision(day, clock, minutes, '', None)[0] for day in ahead)
        picked = (['19:00'] if days and free('19:00') else []) + (_clock_choices(days[0], minutes, '19:00', free) if days else [])
        d['time_choices'] = sorted(picked[:3])
        listed = ', '.join(d['time_choices'])
        q = (f"‘{title}’{_object_particle(title)} {label} 몇 시에 시작할까요?"
             + (f' 모든 날 비어 있는 시간: {listed}.' if listed else '') + ' 예: 오후 7시, 또는 오후 1시부터 3시까지')
    else:
        d.pop('end_choices', None)
        if not d.get('minutes'):
            d['minutes'], d['minutes_assumed'] = 60, True
        return None
    ctx.draft_question = q
    return _reply(ctx, 'needs_information', q, question=q, draft=dict(d))


def _stage_repeat(ctx):
    """반복 일정 검증 후 사용자 승인 대기 상태로 전환한다."""
    d = ctx.repeat_draft
    d.pop('time_choices', None)
    days = _repeat_days(d)
    if not days:
        d.pop('end_date', None)
        return _reply(ctx, 'needs_information',
                      f"그 기간에는 {repeat_phrases.weekday_label(d.get('weekdays'))} 해당하는 날이 없어요. "
                      '언제까지 할지 다시 말해 주세요.')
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
    # 지난 회차를 제외하기 전에 사용자 동의 받기 ('매일 7시 운동'처럼 시작일을 말하지 않았으면 그냥 다음 회차부터)
    if past_days and not d.get('skip_past_confirmed') and not d.get('auto_start'):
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
        if d.get('allow_overlap'):
            continue  # [겹쳐도 그대로 저장]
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
            original = dict(_session(conflict['id']))
            travel = travel_sentence(conflict) if reason == TRAVEL_SHORT else ''
            d['conflict_travel'] = bool(travel)  # UI 8단계: [그대로 저장] instead of [겹쳐도 그대로 저장]
            q = f"{day_text(day)} " + overlap_question(original, travel=travel)
            ctx.draft_question = q
            return _reply(ctx, 'needs_information', q, question=q, draft=dict(d))

    # 실제 등록할 날짜 범위로 시작일 조정
    args = {
        'title': d['title'],
        'domain': d.get('domain') or _registration_domain(d['title'], None),
        'start_date': future_days[0],
        'end_date': future_days[-1],
        'dates': future_days,
        'time': t,
        'minutes': minutes,
        'location': d.get('location', '')
    }
    if d.get('allow_overlap'):
        args['allow_overlap'] = True
    if d.get('weekdays'):
        args['weekdays'] = list(d['weekdays'])
    if d.get('minutes_assumed'):
        args['minutes_assumed'] = True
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
_KEEP_WORDS = re.compile(r'(?:겹쳐도\s*)?(?:그대로|둘\s*다)\s*(?:저장|등록|둬|놔)(?:해)?(?:줘)?|겹쳐도\s*(?:괜찮아|돼|상관없어)')
_NEW_WORDS = re.compile(r'새\s*일정(?:의)?\s*(?:시간|시각)(?:을)?\s*바꿔(?:줘)?')
_OLD_WORDS = re.compile(r'기존\s*(?:일정|회차)(?:만|을|를|의)?\s*(?:시간\s*(?:을|를)?\s*)?(?:옮겨|바꿔)(?:줘)?')


def _clock_choices(day, minutes, around, ok):
    """Up to three starts on the half hour, 09:00~22:00, nearest to `around`, for which ok(clock) holds."""
    base = int(around[:2]) * 60 + int(around[3:])
    starts = sorted(range(9 * 60, 22 * 60 + 1, 30), key=lambda m: (abs(m - base), m))
    picked = []
    for minute in starts:
        clock = f'{minute // 60:02d}:{minute % 60:02d}'
        if clock != around and ok(clock):
            picked.append(clock)
        if len(picked) == 3:
            break
    return picked


def _repeat_overlap_choice(raw, ctx, d):
    """The answer to a multi-day overlap question, or None to let the older handling read it."""
    text = raw.strip().rstrip('.!')
    days = [day for day in _repeat_dates(d['start_date'], d['end_date'])
            if datetime.strptime(f"{day} {d['time']}", '%Y-%m-%d %H:%M') >= korea_now().replace(tzinfo=None)]
    if text == KEEP_BOTH or _KEEP_WORDS.fullmatch(text):
        for key in ('conflict_session_id', 'conflict_title', 'conflict_date', 'moving_conflict', 'time_choices',
                    'conflict_travel'):
            d.pop(key, None)
        d['allow_overlap'] = True
        return _repeat_question(ctx)
    if text == NEW_TIME or _NEW_WORDS.fullmatch(text):
        minutes = int(d['minutes'])

        def free(clock):
            return all(session_valid(day, clock, minutes, '', '')[0]
                       and not session_collision(day, clock, minutes, d.get('location', ''),
                                                 d.get('existing_todo_id'))[0] for day in days)
        choices = _clock_choices(d['conflict_date'], minutes, d['time'], free)
        for key in ('conflict_session_id', 'conflict_title', 'conflict_date', 'moving_conflict', 'conflict_travel'):
            d.pop(key, None)
        d.pop('time', None)
        d['time_choices'] = choices
        q = (f"‘{d['title']}’{_object_particle(d['title'])} 매일 몇 시에 시작할까요? "
             + ('겹치지 않는 시간: ' + ', '.join(choices) if choices else '모든 날에 비어 있는 시간이 없어요.'))
        ctx.draft_question = q
        return _reply(ctx, 'needs_information', q, question=q, draft=dict(d))
    if text == MOVE_EXISTING or _OLD_WORDS.fullmatch(text):
        target = _session(d['conflict_session_id'])
        if target['fixed'] or str(target['todo_fixed']) in ('1', 'True'):
            q = f"‘{target['title']}’은 고정 일정이라 옮길 수 없어요. 겹쳐도 그대로 저장할까요, 새 일정 시간을 바꿀까요?"
            return _reply(ctx, 'needs_information', q, question=q)
        start = datetime.strptime(f"{target['work_date']} {d['time']}", '%Y-%m-%d %H:%M')
        new_end = start + timedelta(minutes=int(d['minutes']))

        def movable(clock):
            begin = datetime.strptime(f"{target['work_date']} {clock}", '%Y-%m-%d %H:%M')
            end = begin + timedelta(minutes=int(target['minutes']))
            return (session_valid(target['work_date'], clock, target['minutes'], target['deadline'],
                                  target['deadline_time'])[0]
                    and not (begin < new_end and start < end)
                    and not session_collision(target['work_date'], clock, target['minutes'], target['location'] or '',
                                              target['todo_id'], exclude_session_id=target['id'])[0])
        d['moving_conflict'] = True
        d['time_choices'] = _clock_choices(target['work_date'], int(target['minutes']), target['start_time'], movable)
        interval = format_session_interval(target).replace('~', '–')
        q = (f"기존 일정 ‘{target['title']}’({day_text(target['work_date'])} {interval}){_object_particle(target['title'])} "
             '몇 시로 바꿀까요? '
             + ('겹치지 않는 시간: ' + ', '.join(d['time_choices']) if d['time_choices'] else '이날은 빈 시간이 없어요.'))
        ctx.draft_question = q
        return _reply(ctx, 'needs_information', q, question=q, draft=dict(d))
    clock = clock_value(re.sub(r'(?:으로|로)(?:\s*(?:옮겨|바꿔)(?:줘)?)?$', '', text))
    if d.get('moving_conflict') and clock:
        target = _session(d['conflict_session_id'])
        ctx.last_session_ids, ctx.last_session_id = {target['id']}, target['id']
        ctx.last_todo_ids, ctx.selected_todo_id = [target['todo_id']], target['todo_id']
        try:
            _stage_session_fields(ctx, target, {'work_date': target['work_date'], 'start_time': clock,
                                                'minutes': target['minutes']})
            staged = _understand._staged(ctx)
        except AgentError as exc:
            return _reply(ctx, 'needs_information', f'{exc} 다른 시간을 말해 주세요.')
        d['waiting_conflict_move'] = True
        d.pop('time_choices', None)
        return staged
    return None


def _repeat_turn(raw,ctx):
    """Deterministic slot filling for explicit date-range repeating sessions."""
    if not ctx.repeat_draft:
        return None
    d=ctx.repeat_draft

    # 겹칠 때의 세 가지 선택: [겹쳐도 그대로 저장] / [새 일정 시간 바꾸기] / [기존 일정 시간 바꾸기]
    if d.get('conflict_session_id'):
        picked = _repeat_overlap_choice(raw, ctx, d)
        if picked is not None:
            return picked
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
    if d.get('repeat_phrase') and not d.get('end_date'):
        last = repeat_phrases.end_from_answer(raw, d['start_date'])
        if last:
            d['end_date'] = last
            return _repeat_question(ctx)
    if d.get('repeat_phrase') and not d.get('time'):
        clock, _assumed = repeat_phrases.clock_of(raw)
        if clock:
            d['time'] = clock
            if d['auto_start'] and d['start_date'] == _now_date().isoformat() and clock <= korea_now().strftime('%H:%M'):
                d['start_date'] = (_now_date() + timedelta(days=1)).isoformat()
            if not _repeat_span(raw, d) and _user_evidence(raw)['minutes_value']:
                d['minutes'] = _user_evidence(raw)['minutes_value']
            return _repeat_question(ctx)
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
    _repeat_span(raw, d)
    return _repeat_question(ctx)
def _start_repeat(raw,ctx):
    r=_user_range(raw, with_span=True)
    if not r or not re.search(r'추가|등록|넣어|만들|생성|잡아|예정|할\s*거',raw):
        return None
    # Explicit date range + schedule registration, not bulk deletion or a mere query.
    if re.search(r'삭제|지워|취소|제외|빼줘',raw):
        return None
    if not re.search(r'일정|운동|반복|매일|공부|회의|독서|산책',raw):
        return None
    bounds, (start, end) = r
    title_text = re.sub(r'\b(?:매일|날마다|하루마다)\b|(?<!\S)반복\s+(?=일정\s*(?:등록|추가))',
                        ' ', raw[:start] + ' ' + raw[end:]).strip()
    title = _plain_repeat_title(_schedule_title(title_text) or _user_title(title_text))
    evidence=_user_evidence(raw)
    d={'start_date':bounds[0],'end_date':bounds[1], 'title':title,
       'repeat_daily':bool(re.search(r'매일|날마다|하루마다',raw))}
    if evidence['time_value']: d['time']=evidence['time_value']
    if evidence['ambiguous_hour']: d['ambiguous_hour']=evidence['ambiguous_hour']
    if evidence['minutes_value']: d['minutes']=evidence['minutes_value']
    _repeat_span(raw, d)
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
    _repeat_span(raw, draft)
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
        _repeat_span(raw, fields)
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
        return _stage_create(ctx.draft['fields'], ctx, previous_move=(previous[1] or {}).get('conflict_move'))
    except (AgentError, ValueError, TypeError, sqlite3.Error):
        ctx.draft, ctx.pending, ctx.registration_question = previous
        raise


_DOMAIN_QUESTION = '어느 분류에 넣을까?'
_ANY_DOMAIN = re.compile(r'(?:아무\s*거나|아무\s*데나|상관\s*없어|알아서|네가|몰라|모르겠|글쎄)')


def _domain_answer(raw, ctx, fields):
    """12-20: the question lists 공부·진로·일·생활·사람·관계, so those words answer it ('공부', '공부로 해줘', '생활에 넣어줘')."""
    if not (ctx.draft_question or '').startswith(_DOMAIN_QUESTION):
        return ''
    text = re.sub(r'\s*(?:분류|카테고리)?(?:에|에다)?\s*넣어\s*(?:줘|주세요|줄래)?[.!]?\s*$', '', raw.strip())
    text = re.sub(r'\s*(?:분류|카테고리)(?=\s*(?:(?:으로|로)|[.!]|$))', '', text)
    text = _SCHEDULE_TITLE_METADATA.sub(' ', text).strip(' ,，')  # '공부 3시': the time is read by _stage_create
    domain = _understand.domain_value(text, answer=True)
    if not domain and len(raw) <= 20 and _ANY_DOMAIN.search(raw):
        domain = _registration_domain(fields.get('title', ''), '')
    return domain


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
    answered = '' if pending else _domain_answer(raw, ctx, fields)
    if answered:
        return _revise_registration(ctx, fields, {'domain': answered, 'domain_selected': True})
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
    rename = re.fullmatch(
        r'(?:아니\s*[,，]?\s*)?제목(?:은|을)?\s*["“\'‘]([^"”\'’]+)["”\'’]\s*(?:으)?로\s*해줘', raw.rstrip('.!'))
    if rename:
        return _revise_registration(ctx, fields, {'title': rename.group(1)})
    if not pending:
        return None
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


def _correct_proposed_time(text, ctx):
    """A replacement of a quoted coordinate refers only to the currently staged item."""
    pending = ctx.pending
    if not pending or pending['action'] not in {'create_todo', 'reschedule_session'}:
        return None
    match = re.fullmatch(
        r'(?:아니(?:요)?\s*[,，]\s*)?(?:(?:시작\s*시각|시간|소요\s*시간|길이)(?:는|은)?\s*)?'
        r'(.+?)\s*말고\s*(.+?)(?:으로|로)\s*(?:변경|수정|바꿔|옮겨|해)\s*(?:해)?\s*(?:줘|주세요)[.!]?', text)
    if not match:
        return None
    args = pending['args']
    for key, parse in (('time', clock_value), ('minutes', duration_minutes)):
        old, new = (parse(value.strip()) for value in match.groups())
        if old is None or new is None:
            continue
        ctx.messages.append({'role': 'user', 'content': text})
        ctx.last_user_text = match[2].strip()
        try:
            _revalidate_pending(pending)
            ctx.pending = None
            if old != args.get(key):
                return _reply(ctx, 'needs_information', '앞서 제안한 값이 달라. 대상과 새 값을 다시 알려줘.')
            if pending['action'] == 'create_todo':
                return _revise_registration(ctx, dict(args), {key: new})
            row = _session(args['session_id'])
            changed = args | {key: new}
            values = {'work_date': changed['date'], 'start_time': changed['time'], 'minutes': changed['minutes']}
            if 'location' in changed:
                values['location'] = changed['location']
            return _stage_session_fields(ctx, row, values)
        except (AgentError, ValueError, TypeError) as exc:
            clear_work(ctx)
            return _reply(ctx, 'needs_information', str(exc))
    return None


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


def _move_request(raw):
    return bool(re.search(r'옮겨|옮기|옮길|미뤄|미루|이동|앞당겨|늦춰', raw))


_EDIT_WISH = (r'(?:(?:수정|편집|변경)(?:\s*(?:해\s*(?:줘|주세요|줄래요?)|할\s*(?:거야|거예요|거에요|래요?|게요?)'
              r'|하고\s*싶(?:어(?:요)?|습니다)|하려고(?:\s*해요)?))?'
              r'|바꿔\s*(?:줘|주세요|줄래요?)|바꾸고\s*싶어(?:요)?)')
_EDIT_COMMAND = _EDIT_WISH + r'[.!?]?'
_EDIT_DAY = r'(오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})'
_OPEN_NAMED_EDIT = re.compile(rf'{_EDIT_DAY}(?:의|에)?\s+(.+?)\s+(?:일정|회차)(?:을|를)?\s*{_EDIT_COMMAND}')
_OPEN_ID_EDIT = re.compile(
    rf'(TODO|회차|세션)\s*(?:ID\s*[:：#]?\s*)?(\d+)(?:번)?(?:을|를)?\s*{_EDIT_COMMAND}', re.I)
_FIELD_TARGET_ID = re.compile(r'(TODO|회차|세션)?\s*ID\s*[:：#]?\s*(\d+)[.!]?', re.I)
_PICK_DAY = (r'(?:오늘|내일|모레|(?:이번\s*주\s*|다음\s*주\s*)?[월화수목금토일]요일'
             r'|\d{4}-\d{1,2}-\d{1,2}|(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|\d{1,2}[/.]\d{1,2})')
_OPEN_DAY_EDIT = re.compile(
    rf'(?:(?P<day>{_PICK_DAY})(?:의|에)?\s*)?(?:(?:기존|잡힌|등록된)\s*)?'
    rf'(?:일정|회차|스케줄|스케쥴)(?:을|를)?\s*(?:좀\s*)?{_EDIT_COMMAND}')
_TODO_NOUN = r'(?:TODO|투두|할\s*일)'
_PICK_TODO = re.compile(
    rf'(?:(?P<day>{_PICK_DAY})(?:의|에)?\s*)?(?:{_TODO_NOUN}(?:\s*목록(?:에서)?)?(?:을|를)?\s*{_EDIT_WISH}'
    rf'|(?:수정|편집|변경)할\s*{_TODO_NOUN}(?:\s*(?:목록|리스트))?(?:을|를)?'
    r'(?:\s*(?:보여|알려|조회해)\s*(?:줘|주세요)?)?)[.!?]?', re.I)
_EDIT_SCOPE_QUESTION = '수정할 TODO를 어떻게 찾을까? 날짜에서 선택하거나 전체 TODO에서 선택해 줘.'


def _pick_todos_for_day(ctx, value=None, *, notice=''):
    day, rows = None, []
    if value:
        try:
            day = _date(value)
            if ctx.ui_mode != 'streamlit':
                rows = editable_todos_on(day)
        except AgentError as exc:
            notice = str(exc)
    if ctx.ui_mode == 'streamlit' and not notice:
        ctx.field_edit_draft = None
        return _reply(ctx, 'calendar_ready', '캘린더에서 날짜를 누르고 수정할 TODO를 골라 줘.',
                      calendar_day=day or _now_date().isoformat())
    ctx.field_edit_draft = {'kind': 'todo', 'filter_day': day, 'selected': None, 'field': None,
                            'candidates': {r['id']: dict(r) for r in rows}}
    return _field_edit_question(ctx, notice)


def _choose_edit_scope(ctx, text):
    """Consume a scope answer only while the chat is waiting for that choice."""
    answer = re.sub(r'\s+', '', text).casefold().rstrip('.!?')
    by_date = re.fullmatch(r'(?:날짜(?:별)?|달력|캘린더)(?:에서|로)?(?:선택)?|1번?', answer)
    all_todos = re.fullmatch(r'전체(?:todo|투두|할일)?(?:목록)?(?:에서|으로)?(?:선택)?|2번?', answer)
    explicit_day = re.fullmatch(_PICK_DAY, text)
    if not (by_date or all_todos or explicit_day):
        return None
    day = text if explicit_day else ctx.field_edit_draft.get('requested_day')
    ctx.field_edit_draft = None
    ctx.last_user_text = text
    ctx.messages.append({'role': 'user', 'content': text})
    if all_todos:
        return _reply(ctx, 'calendar_ready', '전체 TODO 목록에서 수정할 항목을 골라 줘.',
                      calendar_scope='전체 TODO 목록')
    return _pick_todos_for_day(ctx, day)


def _field_edit_question(ctx, error=None):
    draft = ctx.field_edit_draft
    if 'filter_day' in draft and draft['selected'] is None:
        day, choices = draft['filter_day'], draft['candidates']
        if not choices:
            draft.update(stage='date', expected_input='date')
            question = (f'{day}에 해당하는 수정 가능한 TODO가 없어. 다른 날짜를 골라 줘.' if day else
                        '어느 날짜의 TODO를 수정할까? 날짜를 고르거나 채팅에 입력해 줘. 예: 내일, 12월 13일')
        else:
            draft.update(stage='target', expected_input='target')
            question = f'{day}에 해당하는 TODO {len(choices)}개 중 수정할 항목을 골라 줘.'
            if ctx.ui_mode != 'streamlit':
                question += '\n' + '\n'.join(f"{n}. {r['title']} (TODO ID:{r['id']})"
                                            for n, r in enumerate(choices.values(), 1))
    elif draft['kind'] == 'session' and draft['selected'] is None and ctx.ui_mode == 'streamlit':
        draft.update(stage='target', expected_input='target', old_value=None)
        day = draft.get('session_day')
        if draft['candidates']:
            label = _navigation.full_label(day) + ' ' if day else ''
            prompt = (error + ' ' if error else '') + f'{label}어떤 일정을 수정할까요?'
            labels = []
            for n, row in enumerate(draft['candidates'].values(), 1):
                interval = format_session_interval(row).replace('~', '–').replace('(T)', ' (다음 날)')
                labels.append(f"{n}. {interval} · {row['title']}")
            draft['target_labels'] = labels
            # Keep the complete numbered answer for text clients and model context.
            return _reply(ctx, 'needs_information', prompt + '\n' + '\n'.join(labels), button_prompt=prompt)
        elif day:
            question = f'{_navigation.full_label(day)}에 수정할 일정이 없어요. 다른 날짜를 골라 주세요.'
        else:
            question = '어느 날짜의 일정을 수정할까요?'
    elif draft['selected'] is None:
        draft.update(stage='target', expected_input='target', old_value=None)
        choices = '\n'.join(
            (f"{number}. {row['title']} ({row['domain']}, TODO ID:{row['id']})"
             if draft['kind'] == 'todo' else
             f"{number}. {row['title']} {row['work_date']} {row['start_time']} (회차 ID:{row['id']})")
            for number, row in enumerate(draft['candidates'].values(), 1))
        if draft.get('requested_title'):
            question = (f"새 제목 '{draft['requested_title']}'을 적용할 항목의 목록 번호나 TODO ID를 알려줘.\n"
                        + choices)
        else:
            question = ('수정할 항목의 번호, 제목 또는 ID를 알려줘.\n' + choices if choices
                        else '수정할 일정의 날짜나 회차 ID를 알려줘.')
    else:
        current = draft['candidates'][draft['selected']]
        field = draft['field']
        reference = f"{'회차' if draft['kind'] == 'session' else 'TODO'} ID {current['id']} '{current['title']}'"
        if draft['kind'] == 'session' and ctx.ui_mode == 'streamlit':
            reference = f"{_navigation.day_label(current['work_date'])} {current['start_time']} ‘{current['title']}’"
        if field is None:
            draft.update(stage='field', expected_input='field', old_value=None)
            fields = ', '.join(FIELDS[key][0] for key in SUPPORTED[draft['kind']])
            question = f'{reference}의 어떤 항목을 어떤 값으로 수정할까? 먼저 항목을 골라 줘. {fields}'
            if draft['kind'] == 'session' and ctx.ui_mode == 'streamlit':
                question = f'{reference} 일정에서 무엇을 바꿀까요?'
        else:
            label, _, kind = FIELDS[field]
            old = field_value(current, field)
            shown = f'{old}분' if field == 'minutes' and old is not None else old or '미정'
            draft.update(stage='value', expected_input=kind, old_value=old)
            options = ' Class Study, Careers, Relationship, Lifestyle 중에서 골라 줘.' if field == 'domain' else ''
            question = f"{reference}의 현재 {label}은(는) {shown}이야. 새 {label}을 알려줘.{options}"
            if field == 'minutes':
                question = f"{reference}의 현재 소요 시간은 {shown}이야. 몇 분으로 변경할까?"
    return _reply(ctx, 'needs_information', (error + ' ' if error else '') + question)


def _begin_field_edit(ctx, kind, rows, *, error=None, requested_title=None, session_day=None):
    snapshots = {row['id']: dict(row) for row in rows}
    selected = next(iter(snapshots)) if len(snapshots) == 1 else None
    ctx.field_edit_draft = {'kind': kind, 'candidates': snapshots, 'selected': selected, 'field': None}
    if session_day:
        ctx.field_edit_draft['session_day'] = session_day
    if requested_title is not None:
        ctx.field_edit_draft.update(field='title', requested_title=requested_title)
    return _field_edit_question(ctx, error)


def _field_edit_row(kind, target_id):
    return _session(target_id) if kind == 'session' else _todo(target_id)


def _begin_deadline_edit(match, ctx):
    rows = [r for r in _find_target(match['target']) if r['progress'] != '완료']
    if not rows:
        return _reply(ctx, 'needs_information', '마감일을 변경할 TODO를 찾지 못했어. 제목이나 TODO ID로 다시 요청해 줘.')
    ctx.field_edit_draft = {'kind': 'todo', 'candidates': {r['id']: dict(r) for r in rows},
                            'selected': rows[0]['id'] if len(rows) == 1 else None, 'field': 'deadline'}
    if len(rows) == 1 and match['value']:
        return _continue_field_edit(match['value'], ctx)
    ctx.field_edit_draft['requested_deadline'] = match['value']
    return _field_edit_question(ctx)


def _edit_sessions_for_day(ctx, day):
    rows = [_session(row['id']) for row in _session_query(day, day)] if day else []
    return _begin_field_edit(ctx, 'session', rows, session_day=day)


def _direct_field_edit(raw, ctx):
    identified = _OPEN_ID_EDIT.fullmatch(raw)
    if identified:
        kind = 'todo' if identified[1].casefold() == 'todo' else 'session'
        return _begin_field_edit(ctx, kind, [_field_edit_row(kind, int(identified[2]))])
    rename = NAMED_RENAME.fullmatch(raw)
    if rename:
        old_title, new_title = (value.strip(" \"'“”‘’") for value in rename.groups())
        if new_title and len(new_title) <= 200 and new_title not in {'새 이름', '새 제목'}:
            # A correction can name a display position in the rejected clause.
            # Resolve only the requested subject after the final correction marker.
            subject = re.split(r'(?:^|\s)(?:대신|말고)\s+', old_title)[-1].strip()
            typed = re.fullmatch(r'TODO\s*ID\s*[:：#]?\s*(\d+)(?:번)?', subject, re.I)
            if typed:
                rows = [_todo(int(typed[1]))]
            elif re.match(r'^(?:\d+\s*번|회차\s*ID|세션\s*ID)', subject, re.I):
                return _reply(ctx, 'needs_information', '제목을 바꿀 TODO의 제목이나 TODO ID를 알려줘.')
            else:
                def named(title):
                    return db.execute(
                        "SELECT * FROM todo WHERE title=? AND canceled=0 AND progress!='완료' ORDER BY id",
                        (title,)).fetchall()
                rows = named(subject)
                if not rows:
                    rows = named(re.sub(r'\s+(?:TODO|일정|할\s*일)$', '', subject, flags=re.I))
            if len(rows) > 1:
                return _begin_field_edit(ctx, 'todo', rows, requested_title=new_title)
            if rows:
                ctx.last_todo_ids = [rows[0]['id']]
                ctx.selected_todo_id = rows[0]['id']
                return _stage_update({'todo_id': rows[0]['id'], 'changes': {'title': new_title}},
                                     ctx, verified_selection=True)
            return _reply(ctx, 'needs_information', '제목을 바꿀 TODO를 찾지 못했어. TODO ID를 알려줘.')
    named = _OPEN_NAMED_EDIT.fullmatch(raw)
    if named:
        day = _date(named[1])
        title = named[2].strip(" \"'“”‘’")
        rows = [_session(row['id']) for row in _session_query(day, day) if row['title'] == title]
        error = None if rows else '그 날짜에 제목이 일치하는 회차가 없어.'
        return _begin_field_edit(ctx, 'session', rows, error=error)
    return None


def _continue_field_edit(raw, ctx):
    draft = ctx.field_edit_draft
    kind = draft['kind']
    preset_changes = None
    if draft['selected'] is None:
        if 'filter_day' in draft:
            answer = raw.strip().rstrip('.!')
            if re.fullmatch(_PICK_DAY, answer):
                return _pick_todos_for_day(ctx, answer)
            if not draft['candidates']:
                return _field_edit_question(ctx)
        if kind == 'session' and re.fullmatch(_PICK_DAY, raw.rstrip('.!')):
            return _edit_sessions_for_day(ctx, _date(raw.rstrip('.!')))
        ordinal = re.fullmatch(r'(\d+)\s*번[.!]?', raw)
        typed = _FIELD_TARGET_ID.fullmatch(raw)
        snapshots = draft['candidates']
        target = None
        if ordinal and 1 <= int(ordinal[1]) <= len(snapshots):
            target = list(snapshots)[int(ordinal[1]) - 1]
        elif typed and (not typed[1] or (typed[1].casefold() == 'todo') == (kind == 'todo')):
            target = int(typed[2])
            if not snapshots and not draft.get('session_day'):
                row = _field_edit_row(kind, target)
                snapshots[target] = dict(row)
        elif not ordinal and not typed:
            matches = [key for key, row in snapshots.items() if row['title'] == raw.strip(" \"'“”‘’")]
            if len(matches) == 1:
                target = matches[0]
        if target not in snapshots:
            return _field_edit_question(ctx, '수정 대상을 하나로 확인하지 못했어.')
        if 'filter_day' in draft:
            day = draft['filter_day']
            current = next((r for r in editable_todos_on(day) if r['id'] == target), None)
            if current is None or dict(current) != snapshots[target]:
                return _pick_todos_for_day(ctx, day, notice='조회 뒤 항목이 바뀌어서 목록을 새로 확인했어.')
        draft['selected'] = target
        if draft.get('requested_deadline'):
            raw = draft.pop('requested_deadline')
        elif draft.get('requested_title'):
            preset_changes = {'title': draft['requested_title']}
        else:
            return _field_edit_question(ctx)
    target_id = draft['selected']
    previous = draft['candidates'][target_id]
    try:
        row = _field_edit_row(kind, target_id)
    except AgentError:
        row = None
    if row is None or dict(row) != previous:
        ctx.field_edit_draft = None
        return _reply(ctx, 'needs_information', '수정 대상이 조회한 뒤 바뀌었어. 대상을 다시 조회해 줘.')
    incoming, value = split_edit_answer(raw)
    current_field = draft['field']
    if (current_field and FIELDS[current_field][2] == 'text' and incoming and value
            and not explicit_field_label(raw, incoming)):
        incoming, value = None, raw
    unsupported = re.fullmatch(
        r'(반복(?:\s*(?:설정|주기))?|기타)(?:만|을|를)?(?:\s*(?:변경|수정)(?:해줘)?)?[.!]?', raw)
    if unsupported or (incoming and incoming not in SUPPORTED[kind]):
        name = unsupported[1] if unsupported else FIELDS[incoming][0]
        return _field_edit_question(ctx, f'이 대상의 {name} 변경은 지원하지 않아.')
    if incoming:
        draft['field'] = incoming
        if not value:
            return _field_edit_question(ctx)
    if not draft['field']:
        return _field_edit_question(ctx)
    field = draft['field']
    try:
        changes = preset_changes or parse_field_changes(
            row, field, value, command=bool(incoming or re.search(r'바꿔|수정|변경', raw)))
        if kind == 'session':
            result = _stage_session_fields(ctx, row, changes)
        else:
            ctx.last_todo_id = ctx.selected_todo_id = target_id
            ctx.last_todo_ids = [target_id]
            result = _stage_update({'todo_id': target_id, 'changes': changes}, ctx, verified_selection=True)
    except (AgentError, ValueError, TypeError) as exc:
        return _field_edit_question(ctx, str(exc) if isinstance(exc, AgentError) else '유효한 값을 알려줘.')
    ctx.pending['field_edit'] = {**draft, 'stage': 'value', 'expected_input': FIELDS[field][2],
                                 'old_value': field_value(row, field), 'new_values': changes}
    ctx.field_edit_draft = None
    return result


def _move_question(ctx):
    draft = ctx.session_move_draft
    if not draft['selected']:
        options = '\n'.join(f"{n}. {title} ({snap[2]} {snap[3]}, 회차 ID:{sid})"
                            for n, (sid, (snap, title)) in enumerate(draft['candidates'].items(), 1))
        return _reply(ctx, 'needs_information',
                      f"어떤 일정을 옮길까? 목록 번호, 제목이나 회차 ID를 알려줘.\n{options}")
    title = draft['candidates'][draft['selected']][1]
    return _reply(ctx, 'needs_information', f"'{title}' 일정을 몇 시로 옮길까? 예: 17:00")


def _collect_move(ctx, rows, *, source_day, destination, time, selected=None):
    ctx.session_move_draft = {
        'source_day': source_day, 'destination': destination, 'time': time, 'selected': selected,
        'candidates': {row['id']: (_snapshot(row), row['title']) for row in rows},
    }
    return _move_question(ctx)


def _continue_move(raw, ctx, evidence):
    draft = ctx.session_move_draft
    if evidence['invalid_date'] or evidence['invalid_time']:
        return _reply(ctx, 'needs_information', '유효한 날짜와 시작 시각을 알려줘. 앞서 확인한 일정은 보관했어.')
    if evidence['ambiguous_hour']:
        return _reply(ctx, 'needs_information', '새 시작 시각의 오전·오후를 함께 알려줘. 예: 오후 5시')
    if evidence['time_value']:
        draft['time'] = evidence['time_value']
    if evidence['date_value'] and re.search(r'(?:새|변경할)\s*날짜|날짜(?:만|를)?\s|(?:으)?로\s*$', raw):
        draft['destination'] = evidence['date_value']
    if not draft['selected']:
        answer = raw.strip(" \"'“”‘’.!")
        explicit = re.fullmatch(r'(?:회차\s*)?ID\s*[:：]?\s*(\d+)|회차\s*(\d+)번?', answer, re.I)
        requested = int(explicit[1] or explicit[2]) if explicit else None
        ordinal = re.fullmatch(r'(\d+)\s*번', answer)
        if ordinal and 1 <= int(ordinal[1]) <= len(draft['candidates']):
            requested = list(draft['candidates'])[int(ordinal[1]) - 1]
        candidates = [sid for sid, (_, title) in draft['candidates'].items()
                      if (sid == requested if requested is not None else title == answer)]
        if len(candidates) == 1:
            draft['selected'] = candidates[0]
    sid = draft['selected']
    if not sid:
        return _move_question(ctx)
    source_day = draft['candidates'][sid][0][2]
    row = next((r for r in _session_query(source_day, source_day) if r['id'] == sid), None)
    if row is None or (_snapshot(row), row['title']) != draft['candidates'][sid]:
        ctx.session_move_draft = None
        return _reply(ctx, 'needs_information', '조회한 뒤 일정이 바뀌었어. 날짜와 제목을 다시 알려줘.')
    ctx.last_session_ids = {sid}
    ctx.last_session_id = sid
    ctx.last_todo_ids = [row['todo_id']]
    ctx.selected_todo_id = row['todo_id']
    destination = draft['destination'] or source_day
    if draft.get('relative') and not draft['time']:
        shift = shifted_start(draft['relative'], source_day, row['start_time'])
        if shift:
            destination, draft['time'] = shift.date().isoformat(), shift.strftime('%H:%M')
    if not draft['time'] and destination != source_day:
        draft['time'] = row['start_time']  # 12-18: '그거 목요일로 미뤄줘' keeps the same start time
    if not draft['time']:
        return _move_question(ctx)
    selection = (sid, destination, draft['time'])
    ctx.last_user_text = raw
    try:
        result = _stage_reschedule({'session_id': sid, 'date': selection[1], 'time': selection[2]},
                                   ctx, confirmed_move=selection)
    except (AgentError, ValueError, TypeError) as exc:
        draft['time'] = ''
        return _reply(ctx, 'needs_information', f'{exc} 다른 시작 시각을 알려줘.')
    ctx.session_move_draft = None
    return result


_MOVE_REFERENCE = re.compile(
    r'^(?:(?:아까|방금)\s*)?(?:그거|그것|그\s*(?P<title>.+?))(?:(?:만|을|를|은|는))?\s+(?:다시\s+)?(?P<change>'
    r'(?:오늘|내일|모레|\d|오전|오후|저녁|아침|밤|낮|한\s*시간|반\s*시간|[월화수목금토일]요일|다음\s*주|담주|주말).*)$')
_REFERS = re.compile(r'^(?:(?:아까|방금)\s*)?(?:그거|그것)\s')


def _referred_move(raw, ctx, reference, candidates):
    title = reference['title']
    if title and title not in {'일정', '회차', '세션'}:
        candidates = [(snap, name) for snap, name in candidates
                      if title in {name, name + ' 일정', name + ' 회차'}]
    if not candidates:
        return _reply(ctx, 'needs_information', '직전 조회와 일치하는 일정의 날짜와 제목을 알려줘.')
    ev = _user_evidence(raw)
    relative = re.sub(r'\s*(?:줘|주세요)[.!?]?$', '', reference['change']).strip()
    hour = re.search(r'(\d{1,2})\s*시\s*(반|\d{1,2}\s*분)?', reference['change'])
    if ev['ambiguous_hour'] and len(candidates) == 1 and hour and 1 <= int(hour[1]) <= 12:
        # 12-18: '아까 그거 다시 7시로' for an 18:00 schedule means 19:00, the same half of the day.
        h = int(hour[1]) % 12 + (12 if int(candidates[0][0][3][:2]) >= 12 else 0)
        m = 30 if hour[2] == '반' else int(re.sub(r'\D', '', hour[2])) if hour[2] else 0
        ev = {**ev, 'ambiguous_hour': False, 'time_value': f'{h:02d}:{m:02d}'}
    if ev['invalid_date'] or ev['invalid_time'] or ev['ambiguous_hour']:
        return _reply(ctx, 'needs_information', '새 날짜와 시작 시각을 정확하게 알려줘.')
    if (len(candidates) == 1 and ev['date_value'] and ev['date_value'] < candidates[0][0][2]
            and re.search(r'[월화수목금토일]요일', reference['change'])
            and not re.search(r'이번|다음|담|지난|저번', reference['change'])):
        # 12-18: '그거 목요일로 미뤄줘' for next Wednesday's schedule is the Thursday after it, not this week's
        moved = date.fromisoformat(ev['date_value'])
        while moved.isoformat() < candidates[0][0][2]:
            moved += timedelta(days=7)
        ev = {**ev, 'date_value': moved.isoformat()}
    ctx.session_move_draft = {
        'source_day': None, 'destination': ev['date_value'], 'time': ev['time_value'],
        'relative': relative, 'selected': candidates[0][0][0] if len(candidates) == 1 else None,
        'candidates': {snap[0]: (snap, name) for snap, name in candidates},
    }
    return _continue_move(raw, ctx, ev)


def _direct_reschedule(raw, ctx):
    """Resolve a clearly named, date-specific session edit from the real DB.
    A small local model may skip search_todos and invent an ID. This guarded
    path performs the required lookup in Python instead. It never writes before
    approval, and refuses to choose among multiple matching sessions.
    """
    if not (_move_request(raw) or re.search(r'수정|변경|바꿔', raw)):
        return None
    if re.search(r'삭제|지워|취소|완료', raw):
        return None
    ev = _user_evidence(raw)
    clear_move = _move_request(raw)
    compact = lambda x: re.sub(r'[^0-9a-z가-힣]', '', str(x).lower())
    utterance = compact(raw)
    dates = re.findall(r'\d{4}-\d{1,2}-\d{1,2}', raw)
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
        if clear_move and not ev['minutes_value']:
            if not rows:
                return _reply(ctx, 'needs_information', '해당 날짜에 옮길 일정이 없어. 날짜와 제목을 다시 알려줘.')
            if len(dates) > 2:
                return _reply(ctx, 'needs_information', '원래 날짜와 변경 후 날짜를 하나씩 알려줘.')
            return _collect_move(ctx, rows, source_day=ev['date_value'],
                                 destination=_date(dates[1]) if len(dates) == 2 else ev['date_value'],
                                 time=ev['time_value'] if not ev['invalid_time'] else '')
        return None
    if len(matches) != 1:
        return _collect_move(ctx, matches, source_day=ev['date_value'],
                             destination=_date(dates[1]) if len(dates) == 2 else ev['date_value'],
                             time=ev['time_value'] if not ev['invalid_time'] else '')
    target = matches[0]
    span = _understand.time_span(raw)
    if span and len(dates) <= 2:
        # '12월 15일 DB공부 오후 3시부터 5시 반까지로 옮겨줘': the range gives the start and the length.
        ctx.last_session_ids, ctx.last_session_id = {target['id']}, target['id']
        destination = _date(dates[1]) if len(dates) == 2 else target['work_date']
        _stage_session_fields(ctx, _session(target['id']),
                              {'work_date': destination, 'start_time': span[0], 'minutes': span[1]})
        return _understand._staged(ctx)
    if ev['invalid_time']:
        return _reply(ctx, 'needs_information', '유효하지 않은 시작 시각이야. 00:00~23:59 사이로 알려줘.')
    if ev['ambiguous_hour']:
        return _reply(ctx, 'needs_information',
                      f"{ev['ambiguous_hour']}시는 오전이야, 오후야? 기존 일정은 {target['start_time']}이야.")
    if not ev['time_value']:
        destination = _date(dates[1]) if len(dates) == 2 else target['work_date']
        return _collect_move(ctx, [target], source_day=target['work_date'],
                             destination=destination, time='', selected=target['id'])
    ctx.last_todo_ids = [target['todo_id']]
    ctx.selected_todo_id = target['todo_id']
    ctx.last_session_ids = {target['id']}
    ctx.last_session_id = target['id']
    ctx.last_range = (target['work_date'], target['work_date'])
    _audit('direct_reschedule_lookup', date=target['work_date'], session_id=target['id'])
    if len(dates) > 2:
        return _reply(ctx, 'needs_information', '변경 후 날짜를 하나로 지정해 줘.')
    destination = _date(dates[1]) if len(dates) == 2 else target['work_date']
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
    tail = raw[match.end():]
    including_sessions = re.fullmatch(
        r'(?:은|는|을|를)?\s*(?:연결된\s*)?회차(?:까지|를)?\s*포함(?:해서|하여)?\s*'
        r'(?:항목|TODO)\s*(?:자체|전체)(?:를|을)?\s*(?:영구\s*)?(?:삭제|지워)\s*(?:해)?\s*(?:줘|주세요)[.!]?', tail, re.I)
    if re.search(r'회차|수행\s*일정|세션', raw) and not including_sessions:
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
            return _begin_field_edit(ctx, 'todo', [row])
        return None

    todo_id = int(match.group(1))
    _todo(todo_id)  # 존재하지 않는 ID는 기존 DB 검증 로직이 거부
    ctx.last_todo_ids = [todo_id]
    ctx.last_todo_id = todo_id
    ctx.selected_todo_id = todo_id

    if is_delete:
        targets = re.findall(r'\bTODO\s*ID\s*[:：#]?\s*(\d+)', raw, re.I)
        evidence = _user_evidence(raw)
        if evidence['date'] or evidence['time']:
            return _reply(ctx, 'needs_information',
                          '특정 날짜나 시각의 회차만 지울지, TODO 자체를 지울지 확인해 줘.')
        if (len(targets) != 1 or not (including_sessions or re.fullmatch(
                r'(?:은|는|을|를|의|만)?\s*(?:(?:전체|자체)(?:를|을)?\s*|와\s*연결된\s*일정까지\s*등록\s*항목\s*자체를\s*|'
                r'말한\s*거(?:야|예요)[.!]?\s*)?'
                r'(?:영구\s*)?(?:삭제|지워|지우)\s*(?:해)?\s*(?:줘|주세요)[.!?]?', tail))):
            return _reply(ctx, 'needs_information', '삭제할 TODO ID 하나와 TODO 전체 삭제 여부를 확인해 줘.')
        _audit('direct_todo_id_delete_lookup', todo_id=todo_id)
        return _stage_simple_todo('delete_todo', {'todo_id': todo_id}, ctx, verified_selection=True)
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
    if classify_turn(raw, awaiting_title=True).intent not in {Intent.UNKNOWN, Intent.REVISE}:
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
        r'(?:삭제|지워|지우)\s*(?:해(?:\s*(?:줘|주세요))?|줘|주세요|고\s*싶어)?\s*[.!]?\s*',
        raw, re.I)
    return int(m.group(1)) if m else None


def _remember_list(ctx, kind, rows, *, day=None):
    ctx.last_displayed_list = {'kind': kind, 'date': day,
                               'items': [dict(row) for row in rows]}


def _forget_list(ctx):
    ctx.last_displayed_list = None
    ctx.last_displayed_todo_ids = []
    ctx.last_response_kind = None


_DELETE_COMMAND = (
    r'(?:삭제(?:\s*(?:해\s*줘|해\s*주세요|할\s*(?:거야|게|(?:거|것이?)\s*있어)|하고\s*싶어))?'
    r'|(?:지울|없앨)\s*(?:거야|게|(?:거|것이?)\s*있어)|(?:지워|없애)\s*(?:줘|주세요))[.!?]?'
)
_SESSION_NOUN = r'(?:수행\s*)?(?:일정|회차|스케줄|스케쥴)들?'
# Only an entire, unqualified day expression can request all its sessions.
# A title, time, quoted text, exclusion or ID must go through target resolution.
_DAY_SESSION_DELETE = re.compile(
    rf'(?P<day>{_PICK_DAY})(?:에|의)?\s*(?:(?:모든|전체|전부)\s*)?{_SESSION_NOUN}'
    r'(?:만|을|를)?\s*(?:(?:다|모두|전부|전체)(?:를)?\s*'
    r'|(?P<one>(?:중(?:에|에서)?\s*)?(?:하나|한\s*(?:건|개))(?:만|를)?)\s*)?'
    r'(?:삭제\s*해|지워|없애)\s*(?:줘|주세요)[.!?]?')
_SELECTED_DELETE = re.compile(
    r'(?:(?:이|그|방금\s*(?:고른|선택한)|선택한)\s*(?:일정|회차)|이거|그거|이것|그것)'
    r'(?:만|을|를)?\s*' + _DELETE_COMMAND)
_OPEN_SESSION_DELETE = re.compile(
    r'(?:(?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})(?:에|의)?\s*)?'
    rf'(?:{_SESSION_NOUN}\s*(?:중(?:에|에서)?|을|를|만)?\s*)?'
    r'(?:(?:하나|한\s*개)(?:를)?\s*)?' + _DELETE_COMMAND
)
_OPEN_TODO_DELETE = re.compile(r'TODO\s*(?:(?:자체|전체)\s*)?(?:도|까지|를|만)?\s*'
                               + _DELETE_COMMAND, re.I)
_ORDINAL_RENAME = re.compile(
    r'(?:(?:방금|아까|직전(?:에)?)\s*(?:보인|보여\s*준|본)\s*)?(\d+)\s*번(?:의)?\s*'
    r'(?:제목|이름)(?:을|를)?\s*(?:바꾸고\s*싶어|(.+?)(?:으로|로)\s*(?:바꿔|변경|수정)\s*(?:해)?\s*(?:줘|주세요))[.!]?')
_ORDINAL_EDIT = re.compile(
    r'(\d+)\s*번\s*(?:TODO|일정|회차|항목)?(?:을|를)?\s*(?:수정|변경)(?:\s*해)?\s*(?:줘|주세요)?[.!]?',
    re.I)


def _stage_selected_todo_delete(ctx, todo_id):
    _todo(todo_id, active=False)
    ctx.last_todo_ids = [todo_id]
    ctx.last_todo_id = ctx.selected_todo_id = todo_id
    return _stage_simple_todo('delete_todo', {'todo_id': todo_id}, ctx, verified_selection=True)


def _stage_selected_session_delete(ctx, row, *, by_title=False, time=None, todo_id=None):
    _audit('delete_target_resolved', todo_id=row['todo_id'], session_id=row['id'],
           date=row['work_date'])
    ctx.last_range = (row['work_date'], row['work_date'])
    ctx.last_session_ids = {row['id']}
    return _stage_delete_ids({'session_ids': [row['id']]}, ctx,
                             scoped_title=row['title'] if by_title else None,
                             scoped_time=time, scoped_todo_id=todo_id, verified=True)


def _display_session_list(ctx, rows, day=None, *, select=False, corrected=False, span=None):
    _remember_list(ctx, 'schedule', rows, day=day)
    status = 'needs_information' if select else 'answered'
    if not rows:
        return _reply(ctx, status, '해당 범위에 시작하는 일정이 없어.' +
                      (' 다른 날짜를 알려줘.' if select else ''))
    if not select:
        # UI 5단계: a sentence; the rows stay remembered for '1번', and the screen shows them all.
        if day:
            return _reply(ctx, status, _short.day_sentence(day, rows))
        days = sorted(row['work_date'] for row in rows)
        start, end = span or (days[0], days[-1])
        return _reply(ctx, status, _short.range_sentence(start, end, rows),
                      screen={'page': 'calendar', 'day': days[0], 'label': '캘린더에서 보기'})
    lines = []
    if select:
        heading = f'{day} 삭제 대상 후보'
        if corrected:
            heading = '삭제 요청으로 처리할게. ' + heading
        lines.extend((heading, ''))
    for index, row in enumerate(rows, 1):
        prefix = '' if day else f"{row['work_date']} "
        lines.append(f"{index}. {prefix}{format_session_interval(row)} {row['title']} ({row['minutes']}분)")
    if select:
        lines += ['', '삭제할 회차의 목록 번호나 제목을 알려줘.']
    return _reply(ctx, status, '\n'.join(lines))


def _direct_todo_list(raw, ctx):
    """Show a DB-backed, stable list and remember its displayed ordinal mapping."""
    filtered = re.fullmatch(r'TODO\s*제목에\s*[\'"]([^\'"]+)[\'"](?:이|가)\s*들어가는\s*항목만\s*보여줘[.!]?', raw, re.I)
    if not filtered and not _is_todo_list_request(raw):
        return None
    rows = db.execute('SELECT * FROM todo WHERE canceled=0 ORDER BY id ASC').fetchall()
    if filtered:
        rows = [row for row in rows if filtered.group(1).casefold() in row['title'].casefold()]
    ctx.last_displayed_todo_ids = [row['id'] for row in rows]
    ctx.last_response_kind = 'todo_list'
    ctx.last_todo_ids = list(ctx.last_displayed_todo_ids)
    ctx.selected_todo_id = None
    _remember_list(ctx, 'todo', rows)
    return _reply(ctx, 'answered', _short.todo_list_sentence(rows),  # UI 5단계
                  screen={'page': 'todo', 'label': '할 일 목록 보기'})


def _direct_list_ordinal_delete(raw, ctx, *, selection=None):
    """Interpret '2번' as displayed list position, never silently as TODO ID."""
    ordinal = selection if selection is not None else _ordinal_delete_number(raw)
    rename = _ORDINAL_RENAME.fullmatch(raw)
    edit = _ORDINAL_EDIT.fullmatch(raw)
    if ordinal is None and not (rename or edit):
        return None
    if rename or edit:
        ordinal = int((rename or edit)[1])
    displayed = ctx.last_displayed_list
    if selection is not None and displayed and (
            displayed['kind'] != 'schedule' or displayed['date'] != ctx.delete_scope_date):
        displayed = None
    if not displayed or not displayed['items']:
        return _reply(ctx, 'needs_information',
                      '어떤 목록의 번호인지 확인할 수 없어. 일정이나 TODO 목록을 먼저 보여달라고 해줘.')
    items = displayed['items']
    if ordinal < 1 or ordinal > len(items):
        return _reply(ctx, 'needs_information',
                      f'방금 보여준 목록에는 {len(items)}개만 있어. 번호를 다시 알려줘.')
    shown = items[ordinal - 1]
    if displayed['kind'] == 'schedule':
        if rename or re.search(r'TODO|할\s*일', raw, re.I):
            return _reply(ctx, 'needs_information', '직전 목록은 수행 일정이야. TODO 목록이나 삭제할 회차를 다시 확인해 줘.')
        row = next((r for r in _session_query(shown['work_date'], shown['work_date'])
                    if r['id'] == shown['id']), None)
        _forget_list(ctx)
        if row is None or dict(row) != shown:
            return _reply(ctx, 'needs_information', '조회 뒤 해당 회차가 바뀌었어. 일정 목록을 다시 확인해 줘.')
        if edit:
            ctx.last_read_session = (_snapshot(row), row['title'])
            return _begin_field_edit(ctx, 'session', [_session(row['id'])])
        return _stage_selected_session_delete(ctx, row)
    if re.search(r'\d+\s*번\s*(?:일정|회차)', raw):
        return _reply(ctx, 'needs_information', '직전 목록은 TODO 목록이야. 일정 목록을 다시 확인해 줘.')
    todo_id = shown['id']
    row = db.execute('SELECT * FROM todo WHERE id=? AND canceled=0', (todo_id,)).fetchone()
    _forget_list(ctx)
    if row is None or dict(row) != shown:
        return _reply(ctx, 'needs_information', '조회 뒤 해당 TODO가 바뀌었어. 목록을 다시 확인해 줘.')
    ctx.last_todo_ids = [todo_id]
    ctx.last_todo_id = todo_id
    ctx.selected_todo_id = todo_id
    if rename:
        if rename[2]:
            value = rename[2].strip(" \"'“”‘’")
            if value:
                return _stage_update({'todo_id': todo_id, 'changes': {'title': value}}, ctx, verified_selection=True)
        ctx.title_edit_draft = {'todo_id': todo_id}
        return _reply(ctx, 'needs_information', f"TODO ID {todo_id} '{_todo(todo_id)['title']}'의 새 이름을 알려줘.")
    if edit:
        return _begin_field_edit(ctx, 'todo', [row])
    return _stage_simple_todo('delete_todo', {'todo_id': todo_id}, ctx, verified_selection=True)


def _direct_todo_read(raw, ctx):
    if re.fullmatch(r'(?:현재\s*)?(?:등록된\s*)?TODO는?\s*(?:총\s*)?몇\s*개(?:야|니)?[?]?', raw, re.I):
        count = db.execute('SELECT COUNT(*) FROM todo WHERE canceled=0').fetchone()[0]
        return _reply(ctx, 'answered', f'TODO는 총 {count}개야.')
    match = re.fullmatch(r'TODO\s*ID\s*:\s*(\d+)(?:에\s*배정된)?\s*(제목|소요\s*시간)(?:은|는|을|를)?\s*(?:알려줘|몇\s*분이야)[?.]?', raw, re.I)
    if match:
        row = _todo(match.group(1), active=False)
        answer = row['title'] if match.group(2) == '제목' else f"{row['minutes']}분"
        return _reply(ctx, 'answered', f"TODO ID:{row['id']} {match.group(2)}은 {answer}이야.")
    return None


def _direct_session_read(raw, ctx):
    looked_day = _navigation.day_lookup(raw)
    if looked_day:
        # '목요일 일정 보여줘', '12월 10일에 뭐 있어?': the day comes from the one date reader and the list
        # from the database, so the model can neither miscount the date nor make up an empty day.
        return _reply(ctx, 'answered', day_schedule_text(looked_day, ctx))
    range_request = re.fullmatch(
        r'([\d년월일부터에서까지~∼～./\s-]+?)\s+(?:수행\s*)?(?:일정|회차)'
        r'\s*(?:(?:있는\s*날짜와\s*항목을?|목록)\s*)?(?:보여|알려|조회해)\s*(?:줘|주세요)[?.!]?', raw)
    if range_request and (date_range := _user_range(range_request[1])):
        return _display_session_list(ctx, _session_query(*date_range), span=date_range)
    day_prefix = re.match(r'^(\d{4}-\d{1,2}-\d{1,2}|오늘|내일|모레)(?:에)?\s+(.+)$', raw)
    if not day_prefix:
        return None
    day_text, request = day_prefix.groups()
    match = re.fullmatch(
        r'(.+?)\s+(?:일정\s+)?시작\s*(?:시간|시각)(?:은|을|이)?\s*'
        r'(?:알려\s*줘|알려\s*주세요|확인해\s*줘|언제야)[?.!]?', request)
    if not match:
        match = re.fullmatch(r'(.+?)(?:은|는)?\s+몇\s*시에\s*시작(?:해|하니|하나요)[?.!]?', request)
    if not match:
        match = re.fullmatch(r'(.+?)(?:은|는)?\s+몇\s*시(?:야|예요|인가요|지)[?.!]?', request)
    title_only = re.fullmatch(
        r'(.+?)\s*에\s*시작하는\s*(?:일정|회차)(?:의)?\s*(?:제목|이름)만\s*(?:알려|보여)\s*(?:줘|주세요)[?.!]?',
        request)
    period = re.fullmatch(
        r'(오전|오후)(?:에)?\s*(?:(?:잡힌|시작하는)\s*)?(?:일정|회차)만\s*(?:알려|보여)\s*(?:줘|주세요)[?.!]?',
        request)
    daily = re.fullmatch(
        r'(?:(?:전체|모든)\s*)?(?:일정|회차)(?:\s*목록)?(?:부터|을|를)?\s*(?:(?:전부|모두|먼저)\s*)?'
        r'(?:다음\s*목록\s*)?(?:알려|보여|조회해)\s*(?:줘|주세요)[?.!]?', request)
    if not (match or title_only or period or daily):
        return None
    day = _date(day_text)
    rows = _session_query(day, day)
    if daily:
        return _reply(ctx, 'answered', day_schedule_text(day, ctx))
    if title_only:
        clock = clock_value(title_only[1].strip())
        if not clock:
            ctx.read_draft = {'date': day, 'expected_input': 'clock'}
            return _reply(ctx, 'needs_information', '조회할 시작 시각을 정확히 알려줘. 예: 18:00')
        titles = [row['title'] for row in rows if row['start_time'] == clock]
        return _reply(ctx, 'answered', '\n'.join(titles) or '그 시각에 시작하는 일정이 없어.')
    if period:
        morning = period.group(1) == '오전'
        return _display_session_list(ctx, [row for row in rows if (row['start_time'] < '12:00') == morning], day)
    title = match.group(1).strip('"“”\'‘’')
    rows = [row for row in rows if row['title'] == title]
    if len(rows) > 1:
        return _display_session_list(ctx, rows, day)
    if len(rows) != 1:
        ctx.read_draft = {'date': day, 'expected_input': 'session'}
        return _reply(ctx, 'needs_information', '해당 날짜에 일정을 하나로 특정할 수 없어. 제목이나 회차를 확인해 줘.')
    row = rows[0]
    ctx.last_read_session = (_snapshot(row), row['title'])
    return _reply(ctx, 'answered', f"{day} {row['title']}의 시작 시각은 {row['start_time']}이야.")


def _answer_daily_session_count(raw, ctx):
    match = re.fullmatch(
        rf'{_EDIT_DAY}(?:에|의)?\s+(?:(?:있는|잡힌)\s+)?(?:일정|회차)(?:은|는|이|가)?\s*'
        r'(?:총\s*)?몇\s*개(?:야|니|인가요|예요|인지)?[?.!]?\s*'
        r'(?:(?:총\s*)?개수만\s*알려\s*(?:줘|주세요)[.!?]?)?', raw)
    if not match:
        return None
    day = _date(match[1])
    return _reply(ctx, 'answered', f'{day} 수행 일정은 총 {len(_session_query(day, day))}개야.')


def _continue_session_read(raw, ctx):
    question = ctx.read_draft
    day = question['date']
    text = raw.strip().rstrip('.!?')
    rows = _session_query(day, day)
    if question['expected_input'] == 'clock':
        clock = clock_value(text)
        if not clock:
            return _reply(ctx, 'needs_information', '조회할 시작 시각을 오전·오후 또는 24시간제로 알려줘. 예: 18:00')
        ctx.read_draft = None
        titles = [row['title'] for row in rows if row['start_time'] == clock]
        return _reply(ctx, 'answered', '\n'.join(titles) or '그 시각에 시작하는 일정이 없어.')
    explicit = re.fullmatch(r'(?:회차\s*)?ID\s*[:：]?\s*(\d+)', text, re.I)
    selected = [row for row in rows if row['id'] == int(explicit[1])] if explicit else [
        row for row in rows if row['title'] == text.strip(" \"'“”‘’")]
    if len(selected) != 1:
        return _reply(ctx, 'needs_information', f'{day}의 일정 제목이나 회차 ID를 알려줘.')
    ctx.read_draft = None
    row = selected[0]
    ctx.last_read_session = (_snapshot(row), row['title'])
    return _reply(ctx, 'answered', f"{day} {row['title']}의 시작 시각은 {row['start_time']}이야.")


def _delete_target_question(ctx, *, corrected=False):
    current = ctx.delete_target_draft
    title = current['title']
    if not title:
        if not current['date']:
            lead = '삭제 요청으로 처리할게. ' if corrected else ''
            return _reply(ctx, 'needs_information', lead + '어느 날짜의 일정을 삭제할까? 날짜나 회차 ID를 알려줘.')
        day = current['date']
        return _display_session_list(ctx, _session_query(day, day, todo_id=current.get('todo_id')),
                                     day, select=True, corrected=corrected)
    if not current['date']:
        return _reply(ctx, 'needs_information',
                      f"'{title}'의 어느 날짜 회차를 삭제할까? 날짜나 회차 ID를 알려줘. TODO 자체를 지우려면 그렇게 지정해 줘.")
    if current['candidates']:
        return _display_session_list(ctx, current['candidates'], current['date'], select=True)
    return _reply(ctx, 'needs_information',
                  f"{current['date']}에 '{title}' 회차가 없어. 다른 날짜나 제목을 알려줘.")


def _select_dated_delete(ctx, title, day, time=None, *, todo_id=None):
    rows = [row for row in _session_query(day, day, todo_id=todo_id)
            if row['title'] == title and (not time or row['start_time'] == time)]
    if len(rows) == 1:
        return _stage_selected_session_delete(ctx, rows[0], by_title=True, time=time, todo_id=todo_id)
    ctx.delete_target_draft = {'title': title, 'date': day, 'scope': 'session',
                               'time': time, 'todo_id': todo_id, 'candidates': [dict(row) for row in rows]}
    return _delete_target_question(ctx)


def _wait_for_delete_target(ctx, day=None, *, corrected=False, use_list=False, todo_id=None):
    if use_list:
        day = ctx.last_displayed_list['date']
    ctx.delete_target_draft = {'title': None, 'date': day, 'scope': 'session',
                               'time': None, 'todo_id': todo_id, 'candidates': []}
    if use_list:
        return _reply(ctx, 'needs_information', '직전 일정 목록에서 삭제할 회차 번호나 제목을 알려줘.')
    return _delete_target_question(ctx, corrected=corrected)


def _continue_todo_delete(text, ctx):
    draft = ctx.delete_target_draft
    target = re.fullmatch(
        r'(?:TODO\s*)?ID\s*[:：#]?\s*(\d+)(?:번)?(?:을|를|만)?'
        r'(?:\s*(?:말한\s*거(?:야|예요)[.!]?\s*)?(?:삭제|지워)\s*(?:해)?\s*(?:줘|주세요))?[.!]?',
        text, re.I)
    if target:
        todo_id = int(target[1])
        shown = next((row for row in draft['candidates'] if row['id'] == todo_id), None)
        try:
            row = _todo(todo_id, active=False)
            if row['canceled'] or (draft['candidates'] and (shown is None or dict(row) != shown)):
                raise AgentError('조회한 삭제 후보와 일치하지 않아.')
            return _stage_selected_todo_delete(ctx, todo_id)
        except AgentError as exc:
            return _reply(ctx, 'needs_information', str(exc) + ' 삭제할 TODO ID나 제목을 확인해 줘.')
    title = text.strip(" \"'“”‘’")
    matches = db.execute('SELECT * FROM todo WHERE title=? AND canceled=0 ORDER BY id', (title,)).fetchall()
    if len(matches) == 1:
        return _stage_selected_todo_delete(ctx, matches[0]['id'])
    if matches:
        draft['candidates'] = [dict(row) for row in matches]
        choices = ', '.join(f"TODO ID {row['id']} ({row['domain']})" for row in matches)
        return _reply(ctx, 'needs_information', f'같은 제목의 TODO가 여러 개야. 삭제할 TODO ID를 알려줘. {choices}')
    return _reply(ctx, 'needs_information', '삭제할 TODO의 정확한 제목이나 TODO ID를 알려줘.')


def _begin_todo_delete(ctx, deleted_todo, *, referential):
    old = ctx.pending if ctx.pending and ctx.pending['action'] == 'delete_sessions_by_ids' else None
    clear_work(ctx)
    ctx.delete_target_draft = {'title': None, 'date': None, 'scope': 'todo', 'time': None, 'candidates': []}
    if referential:
        try:
            if old:
                scope_rows = old['delete_scope']['rows']
                if len(scope_rows) == 1:
                    _revalidate_pending(old)
                    return _stage_selected_todo_delete(ctx, scope_rows[0]['todo_id'])
            elif deleted_todo:
                row = _todo(deleted_todo['id'], active=False)
                if dict(row) == deleted_todo:
                    return _stage_selected_todo_delete(ctx, row['id'])
        except AgentError:
            return _reply(ctx, 'needs_information', '직전 삭제 대상이 바뀌었어. TODO ID나 제목을 다시 알려줘.')
    return _reply(ctx, 'needs_information', '연결 회차까지 삭제할 TODO의 제목이나 ID를 알려줘.')


def _narrow_todo_delete(ctx, day):
    old = ctx.pending['snapshots']['todo']
    clear_work(ctx)
    try:
        row = _todo(old['id'], active=False)
    except AgentError:
        return _reply(ctx, 'needs_information', '기존 TODO가 없어. 삭제 대상을 다시 알려줘.')
    if dict(row) != old:
        return _reply(ctx, 'needs_information', '기존 TODO가 바뀌었어. 삭제 대상을 다시 확인해 줘.')
    if day:
        rows = _session_query(day, day, todo_id=row['id'])
        if len(rows) == 1:
            return _stage_selected_session_delete(ctx, rows[0], todo_id=row['id'])
    return _wait_for_delete_target(ctx, day, todo_id=row['id'])


def _continue_delete_selection(text, ctx, evidence):
    draft = ctx.delete_target_draft
    if draft['scope'] == 'todo':
        return _continue_todo_delete(text, ctx)
    ordinal = re.fullmatch(r'(\d+)\s*번[.!]?', text)
    if ordinal:
        return _direct_list_ordinal_delete(text, ctx, selection=int(ordinal[1]))
    date_revision = re.fullmatch(
        r'날짜(?:만|를|는)?\s+.+?(?:으로|로)\s*(?:바꿔|변경해|수정해)\s*(?:줘|주세요)?[.!?]?', text)
    if date_revision and evidence['date_value'] and not _user_range(text):
        day = evidence['date_value']
        if draft['title']:
            return _select_dated_delete(ctx, draft['title'], day, draft['time'], todo_id=draft.get('todo_id'))
        return _wait_for_delete_target(ctx, day, todo_id=draft.get('todo_id'))
    if draft['title']:
        return _continue_named_delete(text, ctx, evidence)
    if evidence['invalid_date']:
        return _reply(ctx, 'needs_information', '유효한 날짜를 알려줘.')
    day_only = re.fullmatch(
        r'(?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}월\s*\d{1,2}일)(?:에|로|이요|요)?[.!]?',
        text)
    if day_only and evidence['date_value']:
        return _wait_for_delete_target(ctx, evidence['date_value'], todo_id=draft.get('todo_id'))
    target = re.fullmatch(r'회차\s*(?:ID\s*[:：]?\s*)?(\d+)(?:번)?[.!]?', text, re.I)
    if target:
        try:
            row = _session(int(target[1]))
        except AgentError:
            return _reply(ctx, 'needs_information', '해당 회차를 찾을 수 없어. 회차 ID를 확인해 줘.')
        if ((draft['date'] and row['work_date'] != draft['date'])
                or (draft.get('todo_id') and row['todo_id'] != draft['todo_id'])):
            return _reply(ctx, 'needs_information', '현재 선택한 TODO와 날짜 범위에 맞는 회차 ID를 알려줘.')
        return _stage_selected_session_delete(ctx, row)
    title = text.strip(" \"'“”‘’.!")
    if db.execute('SELECT 1 FROM todo WHERE title=? AND canceled=0', (title,)).fetchone():
        if draft['date']:
            return _select_dated_delete(ctx, title, draft['date'], todo_id=draft.get('todo_id'))
        draft['title'] = title
        return _delete_target_question(ctx)
    return _delete_target_question(ctx)


def _continue_named_delete(text, ctx, evidence):
    draft = ctx.delete_target_draft
    if evidence['invalid_date'] or evidence['invalid_time'] or evidence['ambiguous_hour']:
        return _reply(ctx, 'needs_information', '삭제할 회차의 날짜와 시각을 정확히 알려줘.')
    target = re.fullmatch(r'회차\s*(?:ID\s*[:：]?\s*)?(\d+)(?:번)?[.!]?', text, re.I)
    if target:
        try:
            row = _session(int(target[1]))
        except AgentError:
            return _delete_target_question(ctx)
        if (row['title'] != draft['title'] or (draft['date'] and row['work_date'] != draft['date'])
                or (draft.get('todo_id') and row['todo_id'] != draft['todo_id'])):
            return _delete_target_question(ctx)
        if draft['date']:
            shown = next((r for r in draft['candidates'] if r['id'] == row['id']), None)
            fresh = next((r for r in _session_query(draft['date'], draft['date']) if r['id'] == row['id']), None)
            if shown is None or fresh is None or dict(fresh) != shown:
                ctx.delete_target_draft = None
                return _reply(ctx, 'needs_information', '회차가 바뀌었어. 날짜와 제목을 다시 확인해 줘.')
        return _stage_selected_session_delete(ctx, row)
    if re.fullmatch(r'TODO\s*(?:자체|전체)(?:을|를)?\s*삭제\s*해\s*줘[.!]?', text, re.I):
        rows = db.execute('SELECT id FROM todo WHERE title=? AND canceled=0', (draft['title'],)).fetchall()
        if len(rows) == 1:
            todo_id = rows[0]['id']
            ctx.last_todo_ids = [todo_id]
            ctx.selected_todo_id = todo_id
            return _stage_simple_todo('delete_todo', {'todo_id': todo_id}, ctx, verified_selection=True)
        return _reply(ctx, 'needs_information', '같은 제목의 TODO를 하나로 확인할 수 없어. TODO ID를 알려줘.')
    if evidence['date_value'] and not _user_range(text):
        day_only = re.fullmatch(r'(?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})(?:에|로|의)?[.!]?', text)
        if day_only:
            return _select_dated_delete(ctx, draft['title'], evidence['date_value'], draft['time'],
                                        todo_id=draft.get('todo_id'))
    if text.strip(' ."\'“”‘’') == draft['title'] or re.fullmatch(
            r'(?:(?:그|해당)\s*(?:일정|회차)(?:을|를)?\s*)?(?:삭제|지워)\s*(?:해)?\s*(?:줘|주세요)[.!]?', text):
        return _delete_target_question(ctx)
    return None


def _direct_named_delete(raw, ctx):
    suffix_date = re.search(r'\s+((?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})(?:의)?\s+(?:일정|회차)\s*중(?:에|에서)?)[.!?]?$', raw)
    if suffix_date:
        raw = suffix_date[1].split()[0].removesuffix('의') + ' ' + raw[:suffix_date.start()]
    raw = re.sub(r'^(?:일단|먼저|우선|대신|전체\s*말고)\s+', '', raw)
    keep = re.search(r'\s*(?:삭제하고|지우고)\s+(.+?)\s*TODO(?:는|\s*자체는)\s*(?:남겨|유지해)\s*줘[.!]?$', raw, re.I)
    if keep:
        if not _user_range(raw[:keep.start()]) or not re.search(r'회차만\s*$', raw[:keep.start()]):
            return None
        raw = raw[:keep.start()] + ' 삭제해 줘'
    command = re.search(r'\s*(?:(?:삭제|지워|없애|지우고)\s*(?:해)?\s*(?:줘|주세요|싶은데|싶어)'
                        r'|(?:삭제하|지우|없애)려(?:는데|고\s*해))'
                        r'(?:[.!?]\s*TODO(?:는|\s*자체는)\s*(?:남겨|유지해)\s*줘)?[.!?]?$', raw)
    if not command:
        return None
    if re.search(r'삭제하지|지우지|제외|말고|전체|모두', raw):
        return None
    head = raw[:command.start()].strip()
    ev = _user_evidence(raw)
    session_ref = re.search(r'회차\s*(?:ID\s*[:：]?\s*)?(\d+)(?:번)?(?:만|을|를)?$', head, re.I)
    if session_ref:
        row = _session(int(session_ref[1]))
        reference = head[:session_ref.start()]
        todo_ref = re.search(r'\bTODO\s*ID\s*[:：#]?\s*(\d+)(?:의)?', reference, re.I)
        if todo_ref:
            reference = reference[:todo_ref.start()] + reference[todo_ref.end():]
        title = _SCHEDULE_TITLE_METADATA.sub(' ', reference).strip(' "\'“”‘’')
        if (ev['invalid_time'] or ev['ambiguous_hour'] or _user_range(raw)
                or (ev['date_value'] and ev['date_value'] != row['work_date'])
                or (ev['time_value'] and ev['time_value'] != row['start_time'])
                or (todo_ref and int(todo_ref[1]) != row['todo_id'])
                or (title and title != row['title'])):
            return _reply(ctx, 'needs_information', '회차 ID와 날짜·시각·제목 또는 TODO ID가 일치하지 않아. 다시 확인해 줘.')
        ctx.last_range = (row['work_date'], row['work_date'])
        ctx.last_session_ids = {row['id']}
        return _stage_delete_ids({'session_ids': [row['id']]}, ctx, verified=True)
    if re.search(r'회차', head) or (ev['date_value'] and not re.search(r'TODO', head, re.I)):
        date_range = _user_range(raw)
        if date_range:
            bounds, span = _user_range(head, with_span=True)
            reference = (head[:span[0]] + ' ' + head[span[1]:]).strip()
            named = re.fullmatch(r'(.+?)\s+(?:수행\s*)?회차(?:만|를|을)?', reference)
            if named:
                title = named[1].strip(" \"'“”‘’")
                if keep and keep[1].strip() != title:
                    return _reply(ctx, 'needs_information', '유지할 TODO와 삭제할 회차의 제목을 다시 확인해 줘.')
                matches = db.execute('SELECT id FROM todo WHERE title=? AND canceled=0', (title,)).fetchall()
                if len(matches) == 1:
                    return _stage_scoped_sessions({'start': bounds[0], 'end': bounds[1], 'title': title,
                                                   'todo_id': matches[0]['id']}, ctx)
                # Explicit numeric references are handled by the range verifier below.
                if not _explicit_ids(reference, 'todo'):
                    return _reply(ctx, 'needs_information', '기간 내 삭제할 회차의 정확한 TODO ID를 알려줘.')
            if re.search(r'\bTODO\s*ID\s*[:：#]?\s*\d+', head, re.I):
                return _stage_delete_range({'start_date': date_range[0], 'end_date': date_range[1]}, ctx)
            return None
        if not ev['date_value']:
            title = re.sub(r'\s*(?:수행\s*)?회차\s*(?:하나|한\s*(?:건|개))?(?:만|을|를)?$',
                           '', head).strip(" \"'“”‘’")
            if title and db.execute('SELECT 1 FROM todo WHERE title=? AND canceled=0', (title,)).fetchone():
                ctx.delete_target_draft = {'title': title, 'date': None, 'time': None,
                                           'scope': None, 'candidates': []}
                return _delete_target_question(ctx)
            return _reply(ctx, 'needs_information', '삭제할 수행 회차의 날짜나 회차 ID를 알려줘.')
        if ev['invalid_time'] or ev['ambiguous_hour']:
            return _reply(ctx, 'needs_information', '삭제 대상을 확인할 수 있도록 유효한 시작 시각이나 회차 ID를 알려줘.')
        title = _SCHEDULE_TITLE_METADATA.sub(' ', head).strip()
        additional = re.fullmatch(r'(.+?)\s+(?:수행\s*)?회차\s*(?:또|추가로)\s*(?:하나|한\s*건)(?:만|를)?', title)
        if additional:
            title = additional[1].strip()
            rows = [dict(row) for row in _session_query(ev['date_value'], ev['date_value']) if row['title'] == title]
            ctx.delete_target_draft = {'title': title, 'date': ev['date_value'], 'scope': 'session',
                                       'time': None, 'candidates': rows}
            return _delete_target_question(ctx)
        title = re.sub(rf'\s*{_SESSION_NOUN}(?:만|을|를)?$|만$', '', title).strip(' "\'“”‘’')
        if ev['time_value'] and not db.execute('SELECT 1 FROM todo WHERE title=?', (title,)).fetchone():
            title = re.sub(r'^(?:잡힌|시작하는|예정된)\s+', '', title)
        if not title or re.fullmatch(r'(?:(?:전부|전체|모든)\s*)?(?:수행\s*)?일정(?:을|를)?(?:\s*(?:전부|모두))?', title):
            return None  # Explicit whole-day scope is validated by the range tool.
        if title.endswith(('을', '를')) and not db.execute('SELECT 1 FROM todo WHERE title=?', (title,)).fetchone():
            title = title[:-1].strip()
        return _select_dated_delete(ctx, title, ev['date_value'], ev['time_value'])
    if not re.search(r'TODO', raw, re.I) or re.search(r'\bID\b', raw, re.I):
        title = re.sub(r'\s+(?:일정|회차)(?:을|를)?$|만$', '', head).strip(' "\'“”‘’')
        if title and db.execute('SELECT 1 FROM todo WHERE title=? AND canceled=0', (title,)).fetchone():
            if ctx.delete_scope_date:
                if ev['invalid_time'] or ev['ambiguous_hour']:
                    return _reply(ctx, 'needs_information', '삭제할 회차의 시작 시각을 정확히 알려줘.')
                return _select_dated_delete(ctx, title, ctx.delete_scope_date, ev['time_value'])
            ctx.delete_target_draft = {'title': title, 'date': None, 'time': None,
                                       'scope': None, 'candidates': []}
            return _delete_target_question(ctx)
        return None
    title_match = re.fullmatch(r'(.+?)\s*TODO(?:\s*자체)?(?:을|를)?\s*(?:통째로|영구)?', head, re.I)
    if not title_match:
        return None
    title = re.sub(r'^제목이\s*(?:정확히\s*)?', '', title_match[1])
    title = re.sub(r'(["\'”’])인$', r'\1', title).strip(' "\'“”‘’')
    rows = db.execute('SELECT * FROM todo WHERE canceled=0 ORDER BY id').fetchall()
    matches = [row for row in rows if row['title'] == title]
    if len(matches) > 1:
        ctx.delete_target_draft = {'scope': 'todo', 'title': title, 'date': None, 'time': None,
                                   'candidates': [dict(row) for row in matches]}
        choices = ', '.join(f"TODO ID:{row['id']} {row['title']} ({row['domain']})" for row in matches)
        return _reply(ctx, 'needs_information', f'삭제할 항목의 TODO ID를 알려줘: {choices}')
    if len(matches) == 1:
        ctx.last_todo_ids = [matches[0]['id']]
        ctx.selected_todo_id = matches[0]['id']
        return _stage_simple_todo('delete_todo', {'todo_id': matches[0]['id']}, ctx, verified_selection=True)
    return None


def _creation_conflict_turn(text, ctx, state):
    args = ctx.draft['fields']
    stage = state['stage']
    old = state['original']
    choose_new = text == NEW_TIME or re.fullmatch(r'새\s*일정(?:의)?\s*(?:시간|시각)(?:을)?\s*바꿔(?:줘)?', text)
    choose_old = text == MOVE_EXISTING or re.fullmatch(
        r'기존\s*(?:일정|회차)(?:만|을|를|의)?\s*(?:시간\s*(?:을|를)?\s*)?(?:옮겨|바꿔)(?:줘)?', text)
    choose_keep = text == KEEP_BOTH or re.fullmatch(
        r'(?:겹쳐도\s*)?(?:그대로|둘\s*다)\s*(?:저장|등록|둬|놔)(?:해)?(?:줘)?|겹쳐도\s*(?:괜찮아|돼|상관없어)', text)
    choose_split = state.get('split') and (text == SPLIT or re.fullmatch(
        r'(?:그\s*)?(?:사이에|중간에|가운데에?)\s*(?:끼워\s*)?(?:넣어|넣기|끼워|넣자|넣을래)(?:\s*(?:줘|주세요))?[.!]?', text))
    answer = re.sub(r'(?:으로|로)(?:\s*(?:옮겨|바꿔)(?:줘)?)?[.!]?$', '', text).strip()
    dated = re.fullmatch(rf'({_PICK_DAY})(?:에)?\s+(.+)', answer)
    clock = clock_value(dated[2] if dated else answer)
    intent = classify_turn(text).intent
    if not (choose_new or choose_old or choose_keep or choose_split or clock) and intent in {
            Intent.CREATE, Intent.UPDATE, Intent.READ, Intent.DELETE, Intent.COMPOUND}:
        clear_work(ctx)
        return None
    ctx.last_user_text = text
    ctx.messages.append({'role': 'user', 'content': text})
    if intent == Intent.CANCEL:
        clear_work(ctx)
        return _reply(ctx, 'cancelled', '등록을 취소했어. 기존 회차도 그대로야.')
    if choose_keep:
        return stage_single_creation(args, ctx, keep=old | {'travel': state.get('travel', '')})
    if choose_split:
        try:
            return stage_single_creation(args, ctx, split=old)
        except AgentError as exc:
            return _reply(ctx, 'needs_information', str(exc))
    if choose_new or choose_old:
        if choose_old and state['blocked']:
            return _reply(ctx, 'needs_information', state['blocked'] + ' 새 일정의 시간을 골라 줘.')
        moving = bool(choose_old)
        state['stage'] = 'move' if moving else 'new'
        state['choices'] = suggested_times(args, state, moving=moving)
        label = f"기존 일정 ‘{old['title']}’" if moving else f"새 일정 ‘{args['title']}’"
        question = (f"{label}{_object_particle(old['title'] if moving else args['title'])} 몇 시로 바꿀까요? "
                    '아래 시간을 누르거나 직접 말해 주세요.')
        if state['choices']:
            question += ' 겹치지 않는 시간: ' + choice_notes(args, state, state['choices'], moving=moving)
        else:
            question += ' 이날은 겹치지 않는 빈 시간이 없어요.'
        ctx.draft_question = question
        return _reply(ctx, 'needs_information', question)
    if clock:
        try:
            day = _date(dated[1]) if dated else args['date']
            if stage == 'move':
                if day != old['work_date']:
                    return _reply(ctx, 'needs_information', f"기존 회차는 {old['work_date']} 안에서 옮길 시각을 골라 줘.")
                return stage_single_creation(args, ctx, move={'original': old, 'time': clock})
            candidate = args | {'date': day, 'time': clock}
            validate_new_time(candidate)
            return stage_single_creation(candidate, ctx)
        except AgentError as exc:
            return _reply(ctx, 'needs_information', str(exc) + ' 다른 시간을 선택하거나 취소해 줘.')
    return _reply(ctx, 'needs_information', ctx.draft_question)


_CREATE_ACTIONS = ('create_todo', 'create_recurring_todo')


def _named_todo(text):
    """The active TODO whose title is written in the sentence (longest title wins, spaces ignored)."""
    squeezed = re.sub(r'\s+', '', text)
    rows = db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료'").fetchall()
    named = [r for r in rows if r['title'] and re.sub(r'\s+', '', r['title']) in squeezed]
    return max(named, key=lambda r: len(r['title'])) if named else None


def _slot_answer(ctx, text, result):
    if result is not None:
        ctx.messages.append({'role': 'assistant', 'content': result.get('question') or result.get('message')
                             or result.get('summary') or ''})
    return result


def _todo_slots(ctx, todo, *, mode=None):
    """Suggestions for one more session of an existing TODO ('졸업작품 언제 하면 좋을까?')."""
    old = ctx.slot_draft or {}
    last = db.execute('SELECT minutes FROM work_sessions WHERE todo_id=? ORDER BY work_date DESC, start_time DESC LIMIT 1',
                      (todo['id'],)).fetchone()
    minutes = (last and last['minutes']) or todo['minutes'] or _time_suggest.DEFAULT_MINUTES
    meal = _time_suggest.meal_of(todo['title'])
    slots = _time_suggest.find_slots(minutes, deadline=todo['deadline'] or '', deadline_time=todo['deadline_time'] or '',
                                     meal=meal, mode=mode, shown=old.get('slots', ()) if mode else (),
                                     location=todo['location'] or '', todo_id=todo['id'])
    ctx.slot_draft = {'todo_id': todo['id'], 'slots': slots, 'meal': meal}
    message = f"‘{todo['title']}’ " + _time_suggest.question(slots, minutes_given=True, meal=meal)
    return _reply(ctx, 'needs_information', message)


_END_FIX = re.compile(r'까지|라고|이라고|끝(?:나|내|은|는|시간|시각)')


_REPEAT_FIX = re.compile(r'.{0,20}?(?:으로|로)\s*(?:해\s*(?:줘|주세요)?|바꿔\s*(?:줘|주세요)?|할게|하자|할래)[.!]?')


def _pending_repeat_fix(text, ctx):
    """'1시간 반으로 해줘', '저녁 8시로 바꿔줘' right after a repeat proposal: the same repeat, a new proposal."""
    pending = ctx.pending
    if not pending or pending['action'] != 'create_recurring_todo' or not _REPEAT_FIX.fullmatch(text):
        return None
    evidence = _user_evidence(text)
    clock, _assumed = repeat_phrases.clock_of(text) if evidence['time'] else ('', False)
    span = _understand.time_span(text)
    if not (clock or span or evidence['minutes_value']) or evidence['date']:
        return None
    a = pending['args']
    d = {'title': a['title'], 'domain': a['domain'], 'start_date': a['start_date'], 'end_date': a['end_date'],
         'time': a['time'], 'minutes': a['minutes'], 'location': a.get('location', ''), 'repeat_daily': True,
         'repeat_phrase': True, 'auto_start': True}
    if a.get('weekdays'):
        d['weekdays'] = list(a['weekdays'])
    if span:
        d['time'], d['minutes'] = span
    else:
        if clock:
            d['time'] = clock
        if evidence['minutes_value']:
            d['minutes'] = evidence['minutes_value']
        elif a.get('minutes_assumed') and not clock:
            return None
        elif a.get('minutes_assumed'):
            d['minutes_assumed'] = True
    ctx.messages.append({'role': 'user', 'content': text})
    ctx.pending = None
    ctx.repeat_draft = d
    return _repeat_question(ctx)


def _pending_move_fix(text, ctx):
    """'5시 30분이라고', '3시부터 5시 반까지' right after a move proposal: the same session, a new proposal.

    Before, the model answered with a proposal-looking text while the real proposal was dropped,
    so the following '좋아' found nothing to save."""
    pending = ctx.pending
    if not pending or pending['action'] != 'reschedule_session' or 'moves' in pending['args']:
        return None
    if text.lower().strip().rstrip('.!') in YES_WORDS | NO_WORDS:
        return None
    args = pending['args']
    span = _understand.time_span(text)
    if span:
        start, minutes = span
    else:
        if not _END_FIX.search(text) or re.search(r'옮|미뤄|당겨|삭제|지워|취소|오늘|내일|모레|요일|\d+\s*월', text):
            return None
        end, sure = _understand._clock_reading(text)
        if end is None:
            return None
        start = args['time']
        begin = int(start[:2]) * 60 + int(start[3:])
        if not sure and end <= begin:
            end += 720
        if end <= begin:
            return None
        minutes = end - begin
    ctx.last_user_text = text
    ctx.messages.append({'role': 'user', 'content': text})
    try:
        _stage_session_fields(ctx, _session(args['session_id']),
                              {'work_date': args['date'], 'start_time': start, 'minutes': minutes})
    except AgentError as exc:
        return _reply(ctx, 'needs_information',
                      f"그 시간으로는 바꿀 수 없어요 ({str(exc).replace('일정 충돌: ', '')}). 다른 시간을 말해 주세요.")
    return _understand._staged(ctx)


def _slot_turn(text, ctx):
    """A6: suggest free times instead of asking for them, and take a pick, '더 늦게', '주말로', ...

    Returns None when the sentence is not about choosing a time."""
    draft = ctx.draft if (ctx.draft and ctx.draft.get('intent') == 'create_todo' and not ctx.pending
                          and not ctx.draft.get('conflict')) else None
    if draft:
        fields = draft['fields']
        shown = (fields.get('suggest') or {}).get('slots') or []
        slot = _time_suggest.picked(text, shown) if shown else None
        mode = _time_suggest.follow_mode(text) if shown else None
        ask = _time_suggest.asks_when(text) and fields.get('title')
        if not (slot or mode or ask):
            return None
        ctx.last_user_text = text
        ctx.messages.append({'role': 'user', 'content': text})
        try:
            if slot:
                return _slot_answer(ctx, text, pick_suggested(ctx, slot))
            day = '' if mode in ('weekend', 'other_day') else (fields.get('suggest') or {}).get('day') or fields.get('date') or ''
            return _slot_answer(ctx, text, suggest_for_draft(ctx, fields, day=day, mode=mode))
        except (AgentError, ValueError, TypeError) as exc:
            return _reply(ctx, 'error', str(exc))
    held = ctx.slot_draft
    if held and not ctx.pending and text.lower().strip().rstrip('.!') in NO_WORDS:
        ctx.slot_draft = None
        ctx.messages.append({'role': 'user', 'content': text})
        return _reply(ctx, 'cancelled', '알겠어요. 시간은 잡지 않았어요.')
    if held and not ctx.pending:
        slot = _time_suggest.picked(text, held['slots'])
        mode = _time_suggest.follow_mode(text)
        try:
            todo = _todo(held['todo_id']) if (slot or mode) else None
        except AgentError:
            todo = None
        if todo:
            ctx.last_user_text = text
            ctx.messages.append({'role': 'user', 'content': text})
            try:
                if slot:
                    ctx.slot_draft = None
                    return stage_selected_session(dict(todo), slot['date'], slot['time'], slot['minutes'],
                                                  todo['location'] or '', False, ctx)
                return _todo_slots(ctx, todo, mode=mode)
            except (AgentError, ValueError, TypeError) as exc:
                return _reply(ctx, 'error', str(exc))
        ctx.slot_draft = None
    if not ctx.pending and not active_operation(ctx) and _time_suggest.asks_when(text):
        todo = _named_todo(text)
        if todo and not re.search(r'옮|미뤄|삭제|지워|바꿔|수정|취소|완료', text):
            ctx.last_user_text = text
            ctx.messages.append({'role': 'user', 'content': text})
            return _todo_slots(ctx, todo)
    return None


def _session_rows():
    return {row['id']: tuple(row) for row in db.execute('SELECT * FROM work_sessions')}


def _remember_touched(ctx, before):
    """12-18: after a saved change that added or moved exactly one session, '그거 …' next means that one."""
    after = _session_rows()
    touched = [sid for sid, row in after.items() if before.get(sid) != row]
    if len(touched) != 1:
        return
    row = next((r for r in _session_query(after[touched[0]][2], after[touched[0]][2], include_completed=True)
                if r['id'] == touched[0]), None)
    if row is not None:
        ctx.last_read_session = (_snapshot(row), row['title'])
    return row


def agent_turn_v26(raw, ctx, *, client=None, registration_value=False):
    """One turn. In undo mode (6단계) a small change is saved at once and can be undone with '되돌려줘'."""
    if not registration_value:
        raw = _casual.normalize(raw)  # 12-18: '낼', '월욜', '담주', '12월 말까지'
        if ctx.talk:
            raw = _talk.rewrite(raw, ctx)
        parts = None if (ctx.pending or active_operation(ctx)) else _multi.split(raw)
        if parts:
            # 12-18: '내일 9시에 운동하고 10시에 영어공부 1시간씩 넣어줘': one after the other, one undo for both
            ctx.queued_turns = parts[1:]
            result = _run_queue(ctx, _one_turn(parts[0], ctx, client=client), client)
            if ctx.talk:
                _talk.after(ctx)
            return result
    result = _one_turn(raw, ctx, client=client, registration_value=registration_value)
    result = _run_queue(ctx, result, client)
    if ctx.talk:
        _talk.after(ctx)
    return result


def _run_queue(ctx, result, client):
    """After a saved change, the next request of a two-in-one sentence runs; the replies are joined."""
    while getattr(ctx, 'queued_turns', None) and (result or {}).get('status') == 'committed':
        first_change = ctx.last_change if result.get('undo') else None
        nxt = ctx.queued_turns.pop(0)
        ctx.detail_offer = ctx.detail_todo_id = None
        second = _one_turn(nxt, ctx, client=client)
        if second.get('undo') and first_change:
            ctx.last_change = _multi.merge(first_change, ctx.last_change)
        first_text = re.sub(r'\n\n(?:세부 할 일이나 노트도 추가할까\?.*|잘못됐으면 .*)$', '', result.get('message') or '',
                            flags=re.S)
        first_text = first_text.split('\n\n' + _undo.HINT)[0].split('\n\n' + DETAIL_OFFER)[0]
        key = 'message' if second.get('message') else 'question'
        joined = {**second, key: first_text + '\n\n' + (second.get(key) or '')}
        if second.get('status') != 'committed':
            joined['status'] = second.get('status')
        result = joined
    if (result or {}).get('status') not in ('committed', 'awaiting_user_approval', 'needs_information'):
        ctx.queued_turns = []
    return result


def _one_turn(raw, ctx, *, client=None, registration_value=False):
    before = _session_rows()
    asked_before = next((m['content'] for m in reversed(ctx.messages) if m.get('role') == 'assistant'), None)
    result = _agent_turn_v26(raw, ctx, client=client, registration_value=registration_value)
    if ((result or {}).get('status') == 'needs_information' and asked_before
            and (result.get('message') or result.get('question')) == asked_before):
        # 12-18: the same question twice in a row: say that the answer was not understood.
        key = 'message' if result.get('message') else 'question'
        result = {**result, key: '잘 못 알아들었어요. ' + result[key]}
    if (result or {}).get('status') == 'committed':
        row = _remember_touched(ctx, before)
        today = korea_now().date().isoformat()
        if row is not None and row['work_date'] != today and not result.get('screen'):
            # 12-18: added or moved to another day: a button to that day's 일정 screen
            from agent.navigation import screen_title
            label = screen_title(row['work_date']).split(' · ')[0]
            result = {**result, 'screen': {'page': 'today', 'day': row['work_date'], 'label': f'{label} 일정 보기'}}
    return result


def _agent_turn_v26(raw, ctx, *, client=None, registration_value=False):
    if not getattr(ctx, 'undo_mode', False):
        return _turn_v26(raw, ctx, client=client, registration_value=registration_value)
    text = (raw or '').strip()
    if not registration_value and _undo.ASKED.fullmatch(text):
        ctx.messages.append({'role': 'user', 'content': text})
        try:
            return _reply(ctx, 'undone', _undo.undo_last(ctx))
        except AgentError as exc:
            return _reply(ctx, 'error', str(exc))
    result = _turn_v26(raw, ctx, client=client, registration_value=registration_value)
    status = (result or {}).get('status')
    if status == 'committed' and not result.get('undo'):
        ctx.last_change = None  # an approved change came after it: only the last change can be undone
    return _save_small_change(ctx, result)


def _save_small_change(ctx, result):
    """Undo mode: a small proposal is saved now (same checks as 승인) instead of waiting for 승인."""
    if (not getattr(ctx, 'undo_mode', False) or (result or {}).get('status') != 'awaiting_user_approval'
            or not _undo.instant(ctx.pending) or ctx.repeat_draft):
        return result
    try:
        result, _rec = _undo.save_now(ctx)
    except (AgentError, sqlite3.Error, ValueError, TypeError) as exc:
        clear_work(ctx)
        return _reply(ctx, 'error', str(exc))
    print('AI > ' + result['message'])
    ctx.messages.append({'role': 'assistant', 'content': result['message']})
    return result


def _busy(ctx):
    """Anything open in this chat: a proposal, a question, a list to pick from or an offer."""
    return bool(ctx.pending or active_operation(ctx) or ctx.read_draft or ctx.understand_draft or ctx.slot_draft
                or ctx.registration_question or ctx.detail_offer or ctx.delete_target_draft)


_NOTHING_TO_CANCEL = re.compile(r'(?:아니\s*)?(?:취소|취소해\s*(?:줘|주세요)?|그만|됐어|안\s*할래)[.!]?')
_NAMED_CHANGE = re.compile(
    r'^(?P<name>[가-힣A-Za-z0-9]+?)(?:을|를|은|는|이|가|도|만)?\s+(?:.*\s)?'
    r'(?:바꿔|옮겨|미뤄|늦춰|당겨|앞당겨|늘려|줄여|빼\s*줘|빼줘|지워|삭제|취소\s*(?:됐|해|할)|그만\s*(?:할래|하자|둘래))')
_NOT_A_NAME = re.compile(r'^(?:오늘|내일|낼|모레|어제|이번|다음|담주|지난|저번|그거|그것|그|그중|그중에|거기|이거|저거|아까|방금|전부|다|모두|'
                         r'일정|할일|\d.*|[월화수목금토일]요일|주말|매일|매주|아니|응|네)$')


def _idle(ctx):
    """Nothing open except the '세부 할 일이나 노트도 추가할까?' offer, which a new request may pass by."""
    return not _busy(ctx) or (ctx.detail_offer and not (ctx.pending or active_operation(ctx) or ctx.read_draft
                                                         or ctx.understand_draft or ctx.slot_draft
                                                         or ctx.registration_question or ctx.delete_target_draft))


def _missing_target(text, ctx):
    """12-18: '면담 4시로 바꿔줘' with no 면담: say so instead of making a new '면담 로 바꿔줘' or picking another."""
    match = _NAMED_CHANGE.match(text)
    if (not match or re.search(r'추가|등록|넣어|잡아|만들어|ID|TODO|회차|세션|\d+\s*번', text, re.I)
            or _bulk._ASK.search(text) or _short._span_words(match['name'])
            or any(pattern.fullmatch(text) for _, pattern in _DETAIL_REQUESTS)):
        return None
    name = match['name']
    if _NOT_A_NAME.match(name) or len(name) < 2:
        return None
    key = name.replace(' ', '').lower()
    titles = [r['title'] for r in db.execute("SELECT title FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료'")]
    if any(key in (t or '').replace(' ', '').lower() for t in titles):
        return None
    if ctx.talk and _talk._named(text):
        return None  # '운동이랑 치과 지워줘': both are known
    ctx.messages.append({'role': 'user', 'content': text})
    soon = [r['title'] for r in _session_query(korea_now().date().isoformat(),
                                               (korea_now().date() + timedelta(days=7)).isoformat())]
    names = list(dict.fromkeys(soon))[:3]
    hint = (' 가까운 일정은 ' + ', '.join(f'‘{n}’' for n in names)
            + ('이' if _short._final(names[-1]) else '가') + ' 있어요.') if names else ''
    return _reply(ctx, 'answered', f'‘{name}’ 일정을 찾지 못했어요.{hint} 제목을 다시 말해 주세요.')


_WEEKLY = re.compile(r'(?:아니\s*)?(?:그거\s*)?매주(?:야|요|이야|예요|에요|\s*반복(?:이야|해\s*줘)?|로\s*해\s*(?:줘|주세요)|로|\s*해)?[.!]?')


def _weekly_after(text, ctx):
    """12-18: '매주야' right after a one-off schedule (saved, or still waiting): make it a weekly repeat instead."""
    if not _WEEKLY.fullmatch(text):
        return None
    pending = ctx.pending if ctx.pending and ctx.pending['action'] == 'create_todo' else None
    fields = (pending or {}).get('args') or ((ctx.draft or {}).get('fields') if (ctx.draft or {}).get('intent') == 'create_todo' else None)
    rec = ctx.last_change
    if fields and fields.get('date') and fields.get('time') and fields.get('minutes') and fields.get('title'):
        day, clock, minutes, title = fields['date'], fields['time'], int(fields['minutes']), fields['title']
        clear_work(ctx)
    elif rec and rec.get('kind') == 'added' and ctx.last_read_session:
        snap, title = ctx.last_read_session
        day, clock, minutes = snap[2], snap[3], int(snap[4])
        try:
            _undo.undo_last(ctx)  # the one-off goes; the weekly one replaces it
        except AgentError as exc:
            return _reply(ctx, 'error', str(exc))
        ctx.detail_offer = ctx.detail_todo_id = None
        ctx.last_read_session = None
    else:
        return None
    start = datetime.fromisoformat(f'{day}T{clock}')
    end = start + timedelta(minutes=minutes)
    weekday = '월화수목금토일'[start.weekday()]
    sentence = f"매주 {weekday}요일 {start:%H:%M}부터 {end:%H:%M}까지 {title}"
    result = _turn_v26(sentence, ctx)
    return {**result, **{k: '매주 반복으로 바꿀게요. ' + result[k] for k in ('message', 'question') if result.get(k)}}


_APPROVED_AGAIN = re.compile(r'(?:승인(?:할게요?|합니다|해\s*(?:줘|주세요)?)?|확인|저장(?:해\s*(?:줘|주세요))?)[.!]?')


def _already_saved(ctx):
    """12-20: '승인' after a change that was saved at once: say it is saved, and how."""
    try:
        row = _session(ctx.last_read_session[0][0]) if ctx.last_read_session else None
        title = _todo(row['todo_id'])['title'] if row else ''
    except AgentError:
        row = None
    if not row:
        return '이미 저장했어요. 따로 승인하지 않아도 돼요.'
    return f'이미 저장했어요. ‘{title}’ {_undo.when(row)}'


def _turn_v26(raw, ctx, *, client=None, registration_value=False):
    """One chat turn. Sub-tasks and a note written into a registration sentence
    ("... 등록해줘. 세부 할 일: 기획, 개발 / 노트: 내용") ride along with the TODO proposal."""
    text = raw.strip()
    ctx.understand_tried = False
    small = _casual.reply(text) if text and not registration_value and not _busy(ctx) else None
    if small is None and text and not registration_value and _idle(ctx) and _casual._THANKS.fullmatch(text):
        small = _casual.reply(text)  # '고마워' after an add: the offer of sub-tasks closes too
    if small:
        ctx.detail_offer = ctx.detail_todo_id = None
        ctx.messages.append({'role': 'user', 'content': text})
        return _reply(ctx, 'answered', small)
    if ctx.talk and text and not registration_value:
        known = _talk.before(text, ctx)
        if known is not None:
            return known
    bulk = _bulk.request(text) if text and not registration_value and _idle(ctx) else None
    if bulk:
        # 12-18: '오늘 거 다 내일로 미뤄줘': one proposal that moves every schedule left that day, with 승인
        ctx.messages.append({'role': 'user', 'content': text})
        ctx.detail_offer = ctx.detail_todo_id = None
        src, dst = bulk
        try:
            edits, kept = _bulk.plan(src, dst)
        except ValueError as exc:
            return _reply(ctx, 'needs_information', str(exc))
        stay = f" {', '.join(kept)}은(는) 이미 시작했거나 고정이라 그대로 둬요." if kept else ''
        if not edits:
            return _reply(ctx, 'answered', f'{_short._short_day(src)}에 옮길 일정이 없어요.{stay}')
        try:
            result = _stage_reschedule_plan({'edits': edits}, ctx)
        except AgentError as exc:
            return _reply(ctx, 'needs_information', str(exc))
        if stay and ctx.pending:
            ctx.pending['summary'] = result['summary'] = result['summary'] + '\n\n' + stay.strip()
        return result
    weekly = _weekly_after(text, ctx) if text and not registration_value else None
    if weekly is not None:
        return weekly
    if text and not registration_value and ctx.last_change and ctx.last_read_session and _idle(ctx):
        # 12-20: '내일 9시부터 12시야' right after adding one schedule: its time, not a note and not a new question
        try:
            row = _session(ctx.last_read_session[0][0])
        except AgentError:
            row = None
        fixed = _understand.time_fix(text, row) if row else None
        if fixed:
            ctx.detail_offer = ctx.detail_todo_id = None
            ctx.messages.append({'role': 'user', 'content': text})
            if (fixed['date'], fixed['time'], fixed['minutes']) == (row['work_date'], row['start_time'], row['minutes']):
                return _reply(ctx, 'answered', _already_saved(ctx))
            try:
                return _stage_session_fields(ctx, row, {'work_date': fixed['date'], 'start_time': fixed['time'],
                                                        'minutes': fixed['minutes']})
            except AgentError as exc:
                return _reply(ctx, 'needs_information', str(exc))
        # '응' answers the open '세부 할 일이나 노트도 적을까요?'; without that offer it is one more approval
        if _APPROVED_AGAIN.fullmatch(text) or (not ctx.detail_offer and text.lower().rstrip('.!') in YES_WORDS):
            ctx.detail_offer = ctx.detail_todo_id = None
            ctx.messages.append({'role': 'user', 'content': text})
            return _reply(ctx, 'answered', _already_saved(ctx))
    place = _place_answer(text) if text and not registration_value else None
    if place and ctx.last_read_session and not (ctx.pending or active_operation(ctx)):
        # 12-18: '장소는 학교 연구실' right after adding (or reading) one schedule: that schedule's place
        sid = ctx.last_read_session[0][0]
        ctx.detail_offer = ctx.detail_todo_id = None
        ctx.messages.append({'role': 'user', 'content': text})
        try:
            return _stage_session_fields(ctx, _session(sid), {'location': place})
        except AgentError as exc:
            return _reply(ctx, 'needs_information', str(exc))
    if text and not registration_value and not _busy(ctx) and _NOTHING_TO_CANCEL.fullmatch(text):
        ctx.messages.append({'role': 'user', 'content': text})
        return _reply(ctx, 'answered', '지금 취소할 진행 중인 일이 없어요.')
    if text and not registration_value and _idle(ctx):
        missing = _missing_target(text, ctx)
        if missing is not None:
            return missing
    if text and not registration_value:
        suggested = _pending_move_fix(text, ctx) or _pending_repeat_fix(text, ctx) or _slot_turn(text, ctx)
        if suggested is not None:
            return suggested
    screen_day = None if registration_value else _navigation.navigation_day(text)
    if screen_day:
        # '오늘 날짜 홈으로 이동해': the screen changes, not a schedule. Open questions and proposals stay.
        ctx.messages.append({'role': 'user', 'content': text})
        return _reply(ctx, 'navigate', f'화면을 {_navigation.with_ro(_navigation.screen_title(screen_day))} 바꿨어요.', day=screen_day)
    if not registration_value and _priorities_asked(text):
        # '지금 뭐부터 하면 좋을까?': the same three as the top of the 일정 screen, chosen by code.
        ctx.messages.append({'role': 'user', 'content': text})
        return _reply(ctx, 'answered', recommend_text())
    if text and not registration_value and not (ctx.pending or active_operation(ctx)):
        # UI 5단계: a week, a deadline or free time is read from the database and said in a sentence or two.
        read = _short_read(text, ctx)
        if read is not None:
            return read
    if text and not registration_value and not (active_operation(ctx) or ctx.read_draft or ctx.understand_draft):
        # '매일 저녁 7시 운동 20일까지', '월수금 9시 수업': a new repeat schedule, read by code (4단계).
        now = korea_now()
        reading = repeat_phrases.read_repeat(text, now.date(), now.strftime('%H:%M'))
        try:
            ranged = reading and _user_range(text)  # '12월 17일 ~ 12월 18일 …' keeps its own path
        except AgentError:
            ranged = True
        if reading and not ranged:
            ctx.last_user_text = text
            ctx.messages.append({'role': 'user', 'content': text})
            _repeat_span(text, reading)
            ctx.repeat_draft = reading
            try:
                return _repeat_question(ctx)
            except (AgentError, ValueError, TypeError) as exc:
                ctx.repeat_draft = None
                return _reply(ctx, 'needs_information', str(exc))
    # A generic edit starts with the actual day's sessions. Don't let a model
    # reinterpret this request or consume it as the answer to a different draft.
    opening = _OPEN_DAY_EDIT.fullmatch(text) if not registration_value else None
    if opening and not (ctx.draft or {}).get('conflict'):
        ctx.last_user_text = text
        ctx.messages.append({'role': 'user', 'content': text})
        field = ctx.field_edit_draft or {}
        if not opening['day'] and field.get('kind') == 'session' and not ctx.pending:
            return _field_edit_question(ctx)
        clear_work(ctx)
        _forget_list(ctx)
        ctx.last_read_session = ctx.last_deleted_session_todo = None
        try:
            day = _date(opening['day']) if opening['day'] else None
        except AgentError as exc:
            return _begin_field_edit(ctx, 'session', [], error=str(exc))
        return _edit_sessions_for_day(ctx, day)
    if ctx.understand_draft and text and not registration_value:
        answered = _understand.continue_draft(text, ctx)
        if answered is not None:
            return answered
    busy = bool(active_operation(ctx) or ctx.pending or ctx.read_draft or ctx.detail_selection)
    if text and not registration_value and not ctx.pending and not ctx.registration_question:
        request, items, notes = extract_details(text)
        intent = classify_turn(request).intent if request else None
        # "보고서 노트: 내용" on its own is a note for an existing TODO, not a registration.
        if (items or notes) and (intent == Intent.CREATE or intent == Intent.UNKNOWN and not any(
                p.fullmatch(text) for _, p in _DETAIL_REQUESTS)):
            if len(set(items)) != len(items):
                ctx.messages.append({'role': 'user', 'content': text})
                return _reply(ctx, 'needs_information', '세부 할 일 이름이 겹쳐. 서로 다른 이름으로 다시 알려줘.')
            ctx.creation_details = {'subtasks': items, 'notes': notes}
            raw = request
    result = _agent_turn(raw, ctx, client=client, registration_value=registration_value)
    if (_reader_on(client) and not busy and not registration_value and not ctx.understand_tried
            and result and result.get('status') in ('needs_information', 'error') and not ctx.pending
            and not re.search(r'TODO|ID|회차|\d+\s*번|세부|노트|메모|제목|이름', text, re.I)
            and classify_turn(text).intent in {Intent.UPDATE, Intent.DELETE, Intent.UNKNOWN, Intent.REVISE}):
        retried = _understand.retry_after_rule_question(text, ctx) if _understand.names_something(text) else None
        if retried is not None:
            return retried
    details, pending = ctx.creation_details, ctx.pending or {}
    if details and pending.get('action') in _CREATE_ACTIONS:
        if 'subtasks' not in pending['args']:
            pending['args'].update(details)
            pending['summary'] = '\n\n'.join([pending['summary'], *creation_detail_lines(details)])
            if result and result.get('status') == 'awaiting_user_approval':
                result['summary'] = pending['summary']
        ctx.creation_details = None
    elif details and not (ctx.draft or ctx.repeat_draft):
        ctx.creation_details = None  # the request went elsewhere or was cancelled
    return _midnight_note(text, ctx, result) if not registration_value else result


_DAY_WORDS = re.compile(r'오늘|내일|모레')


def _midnight_note(text, ctx, result):
    """00:00–04:00, '내일 …': say which day '오늘'/'내일' is before the proposal or question (B단계).

    The words keep their calendar meaning (after midnight '오늘' is the new day); the note only makes it visible."""
    now = korea_now()
    said = _DAY_WORDS.search(text or '')
    if not said or now.hour >= 4 or not result or result.get('status') not in ('awaiting_user_approval', 'needs_information'):
        return result
    today = now.date()
    note = f'자정이 지나 오늘은 {day_text(today)}이에요.'
    word = said.group()
    if word != '오늘':
        gap = {'내일': 1, '모레': 2}[word]
        note = f"자정이 지나 오늘은 {day_text(today)}이고, 말씀하신 ‘{word}’{'은' if word == '내일' else '는'} {day_text(today + timedelta(days=gap))}이에요."
    if result['status'] == 'awaiting_user_approval' and ctx.pending and not ctx.pending['summary'].startswith('자정이'):
        ctx.pending['summary'] = note + '\n\n' + ctx.pending['summary']
        for key in ('summary', 'pending'):
            if key in result:
                result[key] = ctx.pending['summary']
    elif result['status'] == 'needs_information':
        for key in ('question', 'message'):
            if result.get(key) and not result[key].startswith('자정이'):
                result[key] = note + ' ' + result[key]
    return result


def detail_form_turn(ctx, todo_id, items, notes):
    """Rows typed into the sub-task form shown after a registration; staged for approval."""
    try:
        return _save_small_change(ctx, form_turn(ctx, todo_id, items, notes, _reply))
    except (AgentError, ValueError, sqlite3.Error) as exc:
        return _reply(ctx, 'needs_information', str(exc))


def _agent_turn(raw, ctx, *, client=None, registration_value=False):
    """Resolve the turn against the active work before any slot is filled."""
    text = raw.strip()
    if not text and not registration_value:
        return None
    conflict = (ctx.draft or {}).get('conflict')
    if conflict and not registration_value:
        resolution = _creation_conflict_turn(text, ctx, conflict)
        if resolution is not None:
            return resolution
    revision = registration_edit_turn(text, ctx, _reply, form_value=registration_value)
    if revision is not None or registration_value:
        return revision
    try:
        detail = detail_turn(text, ctx, _reply)
        if detail is not None:
            return detail
    except (AgentError, ValueError, sqlite3.Error) as exc:
        return _reply(ctx, 'needs_information', str(exc))
    field = ctx.field_edit_draft or {}
    decision = classify_turn(text, awaiting_title=bool(ctx.title_edit_draft or
                             field.get('field') == 'title' and field.get('stage') == 'value'))
    intent = decision.intent
    if field.get('stage') == 'scope':
        selected = _choose_edit_scope(ctx, text)
        if selected:
            return selected
        if intent in {Intent.UNKNOWN, Intent.APPROVE, Intent.AMBIGUOUS}:
            ctx.messages.append({'role': 'user', 'content': text})
            return _reply(ctx, 'needs_information', _EDIT_SCOPE_QUESTION)
        if intent != Intent.CANCEL:
            ctx.field_edit_draft = None
    picker = _PICK_TODO.fullmatch(text)
    bare_edit = (re.fullmatch(_EDIT_WISH + r'[.!?]?', text) and not active_operation(ctx)
                 and (not ctx.last_displayed_list or ctx.last_displayed_list['kind'] == 'todo'))
    if picker or bare_edit:
        clear_work(ctx)
        _forget_list(ctx)
        ctx.last_read_session = ctx.last_deleted_session_todo = None
        ctx.last_user_text = text
        ctx.messages.append({'role': 'user', 'content': text})
        requested_day = picker['day'] if picker else None
        if ctx.ui_mode == 'streamlit':
            ctx.field_edit_draft = {'kind': 'todo', 'stage': 'scope', 'field': None,
                                    'selected': None, 'requested_day': requested_day}
            return _reply(ctx, 'needs_information', _EDIT_SCOPE_QUESTION)
        return _pick_todos_for_day(ctx, requested_day)
    deadline_request = NAMED_DEADLINE.fullmatch(text)
    if deadline_request and intent != Intent.COMPOUND:
        clear_work(ctx)
        _forget_list(ctx)
        ctx.last_read_session = ctx.last_deleted_session_todo = None
        ctx.last_user_text = text
        ctx.messages.append({'role': 'user', 'content': text})
        return _begin_deadline_edit(deadline_request, ctx)
    if (ctx.pending and ctx.pending['args'].get('moves') and
            re.fullmatch(r'(?:(?:네가|니가|너가|알아서|자동으로|직접)\s*)*'
                         r'(?:(?:수행\s*)?(?:일정|회차)(?:를|도)?\s*)?(?:조정|재배치|옮겨)'
                         r'\s*(?:해)?\s*(?:줘|주세요)[.!?]?', text)):
        ctx.messages.append({'role': 'user', 'content': text})
        ctx.approval_reconfirm = False
        return _reply(ctx, 'awaiting_user_approval', ctx.pending['summary'], summary=ctx.pending['summary'])
    new_schedule = intent == Intent.CREATE and bool(_schedule_title(text))
    deleted_todo, ctx.last_deleted_session_todo = ctx.last_deleted_session_todo, None
    evidence = _user_evidence(text)
    open_session = _OPEN_SESSION_DELETE.fullmatch(text)
    schedule_list = ctx.last_displayed_list
    just_read, ctx.last_read_session = ctx.last_read_session, None
    # 12-18: '아까 그거 다시 3시로' has no move verb and may read as a new schedule; '그거' still means a move.
    refers = bool(_REFERS.match(text)) and bool(re.search(r'(?:으)?로\s*(?:바꿔|해)?\s*(?:줘|주세요)?[.!]?$', text))
    ref = (_MOVE_REFERENCE.fullmatch(text)
           if (intent in {Intent.UPDATE, Intent.REVISE} or refers) and (_move_request(text) or refers) else None)
    if ref:
        candidates = [just_read] if just_read else []
        if schedule_list and schedule_list['kind'] == 'schedule':
            candidates = [(_snapshot(row), row['title']) for row in schedule_list['items']]
        clear_work(ctx)
        _forget_list(ctx)
        ctx.last_user_text = text
        ctx.messages.append({'role': 'user', 'content': text})
        return _referred_move(text, ctx, ref, candidates)
    use_schedule_list = bool(open_session and not evidence['date'] and not ctx.pending
                             and schedule_list and schedule_list['kind'] == 'schedule' and schedule_list['items'])
    bare_ordinal = re.fullmatch(r'\d+\s*번[.!]?', text)
    if not (use_schedule_list or (ctx.delete_target_draft and bare_ordinal)
            or _ordinal_delete_number(text) is not None or _ORDINAL_RENAME.fullmatch(text)
            or _ORDINAL_EDIT.fullmatch(text)):
        _forget_list(ctx)
    _recover_registration_draft(ctx)
    current = active_operation(ctx)
    _audit('turn_intent', intent=intent.value, correction=decision.correction,
           active=current.value if current else None)
    if decision.correction and ctx.pending:
        corrected = _correct_proposed_time(text, ctx)
        if corrected is not None:
            return corrected

    if ctx.read_draft and intent == Intent.UNKNOWN:
        ctx.messages.append({'role': 'user', 'content': text})
        return _continue_session_read(text, ctx)
    if ctx.read_draft and intent in {Intent.READ, Intent.UPDATE, Intent.CREATE, Intent.DELETE, Intent.CANCEL}:
        ctx.read_draft = None
        if intent == Intent.CANCEL and not current:
            return _reply(ctx, 'cancelled', '진행 중인 조회를 취소했어.')

    if intent == Intent.COMPOUND:
        clear_work(ctx)
        return _reply(ctx, 'needs_information',
                      '한 번에 여러 작업을 요청했어. 변경은 제안하지 않았어. 먼저 할 한 가지 작업을 대상과 함께 새 요청으로 알려줘.')
    if intent == Intent.AMBIGUOUS:
        if ctx.pending:
            ctx.approval_reconfirm = True
        question = ctx.draft_question if ctx.draft and ctx.draft_question else '어떤 일정이나 작업을 말하는지 알려줘.'
        return _reply(ctx, 'needs_information', f'어떤 걸 뜻하는지 아직 알 수 없어. {question}')
    if intent == Intent.UNRELATED and ctx.talk and not current:
        intent = Intent.UNKNOWN  # '짜증나': 하루 answers it as talk
    if intent == Intent.UNRELATED:
        _audit_unchanged_registration(ctx)
        if ctx.pending:
            ctx.approval_reconfirm = True
        question = ('진행 중인 요청은 그대로야. 계속할 내용이나 새 작업을 알려줘.'
                    if current else '일정에서 도와줄 일이 있으면 알려줘.')
        return _reply(ctx, 'needs_information', question)
    if intent == Intent.APPROVE and ctx.pending and ctx.approval_reconfirm:
        ctx.approval_reconfirm = False
        return _reply(ctx, 'awaiting_user_approval', ctx.pending['summary'], summary=ctx.pending['summary'])
    delete_request = re.sub(r'^아니(?:요)?\s*[,，]\s*', '', text)
    if intent == Intent.DELETE:
        day_request = _DAY_SESSION_DELETE.fullmatch(delete_request)
        if day_request and ctx.pending and ctx.pending['action'] == 'delete_todo' and re.search(r'회차\s*만', text):
            # '졸업작품제작 삭제' → '오늘 회차만 삭제해줘' narrows that TODO's delete to the day;
            # it must not become every session of the day (12-15: other TODOs were included).
            day_request = None
        selected_request = field.get('kind') == 'session' and _SELECTED_DELETE.fullmatch(delete_request)
        if day_request or selected_request:
            # A new delete supersedes the edit, including any unapproved changes.
            clear_work(ctx)
            _forget_list(ctx)
            ctx.last_user_text = text
            ctx.messages.append({'role': 'user', 'content': text})
            try:
                if day_request:
                    day = _date(day_request['day'])
                    if day_request['one']:
                        return _wait_for_delete_target(ctx, day)
                    return _stage_scoped_sessions({'start': day, 'end': day}, ctx)
                chosen = field['selected']
                if chosen is None or schedule_list or just_read:
                    return _wait_for_delete_target(ctx, field.get('session_day'))
                row = _session(chosen)
                if dict(row) != field['candidates'][chosen]:
                    return _reply(ctx, 'needs_information', '선택한 일정이 바뀌었어요. 다시 선택해 주세요.')
                return _stage_selected_session_delete(ctx, row)
            except (AgentError, ValueError, sqlite3.Error) as exc:
                return _reply(ctx, 'needs_information', str(exc))
    if intent == Intent.DELETE and _OPEN_TODO_DELETE.fullmatch(delete_request):
        referential = re.match(r'TODO\s*(?:(?:자체|전체)\s*)?(?:도|까지)', delete_request, re.I)
        return _begin_todo_delete(ctx, deleted_todo, referential=bool(referential))
    if ctx.pending and ctx.pending['action'] == 'delete_todo' and intent == Intent.DELETE:
        single = re.fullmatch(r'전체\s*말고\s+(?:오늘|내일|모레|\d{4}-\d{1,2}-\d{1,2})(?:에|의)?\s+'
                              r'(.+?)\s+(?:수행\s*)?회차만\s*(?:삭제|지워|없애)\s*(?:해)?\s*(?:줘|주세요)[.!]?', text)
        if single and single[1] == ctx.pending['args']['title'] and evidence['date_value']:
            return _narrow_todo_delete(ctx, evidence['date_value'])
    if (intent == Intent.DELETE and ctx.pending and ctx.pending['action'] == 'delete_todo'
            and open_session and re.search(r'회차\s*만', text) and not evidence['invalid_date']):
        return _narrow_todo_delete(ctx, evidence['date_value'])
    if ctx.pending and current == Intent.DELETE and intent in {Intent.UNKNOWN, Intent.DELETE}:
        if bare_ordinal:
            clear_work(ctx)
            return _wait_for_delete_target(ctx)
        scope = ctx.pending.get('delete_scope') or {}
        titles = {row['title'] for row in scope.get('rows', [])}
        if ctx.pending['action'] == 'delete_todo':
            titles = {ctx.pending['args'].get('title')}
        if ((len(titles) == 1 and text.strip(" \"'“”‘’.!") in titles)
                or re.fullmatch(r'(?:삭제|지워)\s*(?:해)?\s*(?:줘|주세요)[.!]?', text)):
            try:
                _revalidate_pending(ctx.pending)
            except AgentError:
                ctx.pending = None
                return _reply(ctx, 'needs_information', '미리보기 뒤 삭제 대상이 바뀌었어. 날짜와 제목을 다시 확인해 줘.')
            return _reply(ctx, 'awaiting_user_approval', ctx.pending['summary'], summary=ctx.pending['summary'])

    norm = text.lower().rstrip('.!')
    repeat_decision = ctx.repeat_draft and ctx.repeat_draft.get('awaiting_skip_past')
    if (intent == Intent.CANCEL and current and not repeat_decision
            and not (ctx.registration_question and norm in NO_WORDS - {'취소', '중단', '그만'})):
        if ctx.repeat_draft:
            ctx.last_cancelled_repeat = dict(ctx.repeat_draft)
        clear_work(ctx)
        return _reply(ctx, 'cancelled', '진행 중인 요청을 취소했어. DB는 그대로야.')
    if intent == Intent.APPROVE and not ctx.pending and not current and ctx.last_change:
        return _reply(ctx, 'answered', _already_saved(ctx))
    if intent == Intent.APPROVE and not ctx.pending and current not in {Intent.CREATE, Intent.UPDATE}:
        return _reply(ctx, 'no_pending', NO_PENDING_TEXT)
    field_revision = ctx.pending and ctx.pending.get('field_edit')
    opening_edit = (_OPEN_NAMED_EDIT.fullmatch(text)
                    or _OPEN_ID_EDIT.fullmatch(text) or _ORDINAL_EDIT.fullmatch(text)
                    or _ORDINAL_RENAME.fullmatch(text) or NAMED_RENAME.fullmatch(text))
    new_edit = intent == Intent.UPDATE and (
        _explicit_ids(text, 'todo') or _explicit_ids(text, 'session')
        or (_move_request(text) and (evidence['date_value'] or re.match(r'^그\s+.+?(?:을|를)\s', text))))
    field_followup = (intent in {Intent.UNKNOWN, Intent.REVISE, Intent.UPDATE}
                      and not (opening_edit or new_edit)
                      and (not _explicit_ids(text, 'todo') or ctx.field_edit_draft
                           and ctx.field_edit_draft['selected'] is None
                           and _FIELD_TARGET_ID.fullmatch(text))
                      and (not _explicit_ids(text, 'session') or ctx.field_edit_draft
                           and ctx.field_edit_draft['selected'] is None))
    if ctx.field_edit_draft and not ctx.pending and intent == Intent.APPROVE:
        return _field_edit_question(ctx, '아직 승인할 제안이 없어.')
    if field_followup and (ctx.field_edit_draft or field_revision and (
            decision.correction or intent == Intent.REVISE or split_edit_answer(text)[0])):
        if field_revision:
            ctx.field_edit_draft = field_revision
            ctx.pending = None
            ctx.approval_reconfirm = False
        ctx.last_user_text = text
        ctx.messages.append({'role': 'user', 'content': text})
        try:
            return _continue_field_edit(text, ctx)
        except (AgentError, ValueError, TypeError) as exc:
            return _field_edit_question(ctx, str(exc))
    if ctx.session_move_draft and intent == Intent.APPROVE:
        return _move_question(ctx)
    if (ctx.session_move_draft and not decision.correction
            and intent in {Intent.UNKNOWN, Intent.REVISE}):
        return _continue_move(text, ctx, evidence)
    explicit_delete = intent == Intent.DELETE and (
        _explicit_ids(text, 'todo') or _explicit_ids(text, 'session'))
    selecting_todo = (ctx.delete_target_draft and ctx.delete_target_draft['scope'] == 'todo'
                      and re.fullmatch(r'(?:TODO\s*)?ID\s*[:：#]?\s*\d+\s*(?:만|을|를)?\s*'
                                       r'(?:삭제|지워)\s*(?:해)?\s*(?:줘|주세요)[.!]?', text, re.I))
    if selecting_todo:
        return _continue_todo_delete(text, ctx)
    if (ctx.delete_target_draft and not decision.correction and not explicit_delete
            and (intent in {Intent.UNKNOWN, Intent.REVISE}
                 or (intent == Intent.DELETE and ctx.delete_target_draft['title']))):
        result = _continue_delete_selection(text, ctx, evidence)
        if result is not None:
            return result
        if intent in {Intent.UNKNOWN, Intent.REVISE}:
            return _delete_target_question(ctx)

    # Read independently of a registration question. A pending write is
    # invalidated, while an unfinished registration can resume after the read.
    if intent == Intent.READ and current:
        saved_draft = ctx.draft if not ctx.pending and current == Intent.CREATE else None
        saved_edit = ctx.field_edit_draft if not ctx.pending else None
        saved_question = ctx.draft_question
        clear_work(ctx)
        try:
            return _process_turn(text, ctx, client=client, intent=intent)
        finally:
            if saved_draft and not active_operation(ctx):
                ctx.draft, ctx.draft_question = saved_draft, saved_question
            if saved_edit and not active_operation(ctx):
                ctx.field_edit_draft = saved_edit

    switching = bool(current and (decision.correction or intent != current or ctx.pending
                                  or opening_edit or new_edit or new_schedule or explicit_delete))
    conflict_title = (ctx.repeat_draft or {}).get('conflict_title')
    conflict_edit = bool(intent == Intent.UPDATE and conflict_title
                         and conflict_title.removesuffix(' 일정') in text
                         and (evidence['time'] or _move_request(text)))
    carried_day = ctx.delete_scope_date if intent == Intent.DELETE and decision.correction else None
    if switching and (intent in {Intent.CREATE, Intent.DELETE, Intent.UPDATE} or opening_edit) and not conflict_edit:
        clear_work(ctx)
        if intent == Intent.CREATE and current != Intent.CREATE:
            title = _schedule_title(text)
            if title and not evidence['invalid_date'] and evidence['date_value']:
                ctx.last_user_text = text
                ctx.messages.append({'role': 'user', 'content': text})
                try:
                    return _stage_create({'title': title}, ctx)
                except (AgentError, ValueError, TypeError, sqlite3.Error) as exc:
                    return _reply(ctx, 'error', str(exc))

    if intent == Intent.DELETE:
        # A date and a request to delete one item still require a selection.
        correction_only = decision.correction and not re.search(r'\d|회차|TODO\s*ID', text, re.I)
        dated_command = evidence['date_value'] and re.search(r'(?:삭제\s*해|지워|없애)\s*(?:줘|주세요)[.!?]?$', text)
        if ((open_session and not dated_command) or correction_only) and not evidence['invalid_date']:
            return _wait_for_delete_target(ctx, evidence['date_value'] or carried_day or ctx.delete_scope_date,
                                           corrected=decision.correction, use_list=use_schedule_list)
    effective_intent = (Intent.DELETE if current == Intent.DELETE and intent in {Intent.UNKNOWN, Intent.REVISE}
                        else intent)
    return _process_turn(text, ctx, client=client, intent=effective_intent)


def _process_turn(raw,ctx,*,client=None,intent=Intent.UNKNOWN):
    """사용자 발화 1회 처리. client는 통합 테스트용 Ollama 대체 함수."""
    client=client or ollama_chat_v26
    user_text=raw.strip()
    if not user_text:
        return None
    previous_pending = None
    ctx.last_user_text = user_text
    ctx.messages.append({'role':'user','content':user_text})
    _audit('user_input', text=user_text)
    evidence = _user_evidence(user_text)
    if evidence['invalid_date']:
        return _reply(ctx, 'error',
                      f"존재하지 않거나 형식이 잘못된 날짜야: {evidence['invalid_date']}. 올바른 날짜를 알려줘.")
    if intent == Intent.CREATE and evidence['invalid_time'] and not (ctx.pending or ctx.draft):
        return _stage_create({'title': _schedule_title(user_text), 'scheduled_request': True}, ctx)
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
            if intent == Intent.UNKNOWN and not active_operation(ctx):
                # An unclear request with a separately stated name can be clarified
                # without interpreting the unknown verb or staging a change.
                named = re.fullmatch(r'(?:일정|할\s*일|TODO)\s+[^.!?]{1,32}?\s*부탁(?:해|해요)?[.!?]\s*'
                                     r'(?:이름|제목)(?:은|는)\s+(.+?)(?:이야|야|이에요|예요)[.!?]?', user_text, re.I)
                if named:
                    title = named[1].strip(" \"'“”‘’")
                    if title and len(title) <= 200:
                        return _need_info(ctx, 'create_todo', {'title': title, 'scheduled_request': True},
                                          f"새 일정의 제목이 '{title}' 맞아? 등록할 날짜, 시작 시각, 소요 시간을 알려줘.")
            direct=_calendar_reflect(user_text,ctx)
            if direct is not None: return direct
            if not ctx.draft:
                direct=_start_repeat(user_text,ctx)
                if direct is not None: return direct
                direct = _start_named_work(user_text, ctx)
                if direct is not None: return direct
            command = re.sub(r'"[^"]*"|“[^”]*”|\'[^\']*\'|‘[^’]*’', ' ', user_text)
            if (intent == Intent.CREATE and not ctx.draft
                    and not re.search(r'\bTODO\s*ID|기존\s*TODO|회차|마감|기한|장소|고정|프로젝트|에서\s|반복|추천|충돌', command, re.I)):
                title = _schedule_title(user_text)
                if title:
                    return _stage_create({
                        'title': title,
                        'scheduled_request': True,
                        'ask_schedule_domain': not any(evidence[key] for key in ('date', 'time', 'minutes')),
                    }, ctx)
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
                clear_work(ctx)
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
                scope = ctx.pending.get('delete_scope')
                old_terms = list(prior.get('excluded_title_terms') or [])
                old_terms.append(keep_match.group(1).lower())
                ctx.pending=None
                try:
                    if not scope:
                        raise AgentError('삭제 범위를 다시 지정해 줘.')
                    result=_stage_delete_range({}, ctx, revision={**scope, 'excluded': old_terms})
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
    # Independent reads never fall into a deterministic mutation path.
    if not ctx.pending and intent != Intent.READ:
        try:
            direct = _direct_field_edit(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_todo_id_edit(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_named_delete(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_bulk_reschedule(user_text, ctx)
            if direct is not None:
                return direct
            direct = _direct_reschedule(user_text, ctx)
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
    def recover_complete_create():
        if (intent != Intent.CREATE or ctx.draft or ctx.pending
                or not all(evidence[key] for key in ('date_value', 'time_value', 'minutes_value'))
                or re.search(r'\bTODO\s*ID|기존\s*TODO|회차|마감|기한|장소|고정|분류|프로젝트', user_text, re.I)):
            return None
        title = _schedule_title(user_text)
        if title:
            try:
                return _stage_create({'title': title}, ctx)
            except (AgentError, ValueError, TypeError):
                pass
        return None

    def tool_retry(reason):
        _audit('model_turn_failed', intent=intent.value, reason=reason)
        if previous_pending is not None:
            ctx.pending = previous_pending
            ctx.approval_reconfirm = True
            return _reply(ctx, 'needs_information',
                          '변경 요청을 처리하지 못했어. 기존 제안은 보관했어. '
                          '바꿀 조건을 다시 말하거나 기존 제안을 다시 보려면 “응”이라고 해 줘.')
        if intent == Intent.UPDATE and _move_request(user_text):
            return _reply(ctx, 'needs_information', '옮길 일정의 날짜와 제목 또는 회차 ID를 알려줘.')
        recovered = recover_complete_create()
        if recovered is not None:
            return recovered
        if intent == Intent.READ:
            count = _answer_daily_session_count(user_text, ctx)
            if count is not None:
                return count
        guidance = {
            Intent.CREATE: '등록할 일정의 제목과 날짜를 알려줘.',
            Intent.READ: '조회할 일정의 제목, 날짜 또는 ID를 알려줘.',
            Intent.UPDATE: '수정할 대상과 바꿀 항목을 알려줘.',
            Intent.DELETE: '삭제할 대상의 제목, 날짜 또는 ID를 알려줘.',
        }
        return _reply(ctx, 'needs_information',
                      '요청을 처리하지 못했어. ' + guidance.get(intent, '할 작업과 대상을 다시 알려줘.'))

    if (_reader_on(None if client is _REAL_CLIENT else client) and previous_pending is None
            and not (ctx.draft or ctx.repeat_draft or ctx.calendar_draft) and intent != Intent.READ):
        ctx.understand_tried = True
        try:
            understood = _understand.understand_turn(user_text, ctx, creating=intent == Intent.CREATE)
        except (AgentError, ValueError, TypeError, sqlite3.Error) as exc:
            understood = _reply(ctx, 'needs_information', str(exc))
        if understood is not None:
            return understood
    if ctx.talk and intent == Intent.READ and previous_pending is None and not (ctx.draft or ctx.repeat_draft or ctx.calendar_draft):
        return _talk.question(user_text, ctx)
    for _ in range(MAX_TOOL_ROUNDS):
        messages=[{'role':'system','content':_system_prompt(ctx)}]+ctx.messages
        try:
            msg=client(messages)
        except AgentError as exc:
            return tool_retry(str(exc))
        if not isinstance(msg, dict):
            return tool_retry('invalid model message')
        calls=msg.get('tool_calls')
        if calls is None:
            calls = []
        if not isinstance(calls,list):
            return tool_retry('tool_calls is not a list')
        try:
            parsed_calls = [_tool_args(call) for call in calls]
        except AgentError as exc:
            return tool_retry(str(exc))
        if not calls:
            if _looks_like_tool_text(msg.get('content')):
                return tool_retry('tool call returned as text')
            if intent == Intent.READ:
                count = _answer_daily_session_count(user_text, ctx)
                if count is not None:
                    return count
            # 일정 변경 요청은 실제 DB 변경 제안 없이 모델 설명으로 대체할 수 없다.
            if re.search(r'수정|변경|바꿔|옮겨|미뤄|이동', user_text) and re.search(r'시작|시간|\d{1,2}:\d{2}|\d{1,2}시', user_text):
                return _reply(ctx, 'needs_information',
                    '실제 일정 수정 제안을 만들지 못했어. 변경할 일정 제목과 시작 시간을 다시 확인해 줘.')
            answer=_model_answer(msg.get('content'))
            _audit('model_no_tool',answer_preview=answer[:250],thinking_present=bool(msg.get('thinking')))
            try:
                fallback=None if intent in {Intent.DELETE, Intent.READ, Intent.UPDATE} else _no_tool_fallback(user_text,ctx)
            except (AgentError,ValueError,TypeError) as exc:
                return _reply(ctx,'error',str(exc))
            if fallback is not None:
                return fallback
            if not answer:
                answer='일정 작업을 실행하지 못했어. 등록할 날짜와 내용을 알려주면 확인해 볼게.'
            if _STALL.search(answer) or (intent == Intent.READ and re.search(r'\d+\s*(?:시간|개|시|분)', answer)):
                # 12-18: the model promised to look and stopped, or made up counts and times; say what works.
                answer = STALL_TEXT
            if not ctx.pending and _CONFIRM_ASK.search(answer):
                answer = FAKE_QUESTION_TEXT
            if not ctx.pending and re.search(r'변경\s*제안|→', answer):
                # A proposal only exists when the code staged one; text that looks like one would be saved by nothing.
                answer = ('변경 제안을 만들지 못했어요. 바꿀 일정과 시간을 다시 말해 주세요. '
                          '예: 데이터 베이스 공부 오후 3시부터 5시 반까지로 옮겨줘')
            if re.search(r'등록했|삭제했|변경했|수정했|완료했|저장했', answer):
                answer='아직 DB 변경이 확인되지 않았어. 먼저 실제 일정을 조회하고 승인받아야 해.'
            return _reply(ctx,'answered',answer)
        # 도구 호출을 대화 기록에 보존해야 후속 Tool Calling이 맥락을 유지한다.
        ctx.messages.append({'role':'assistant','content':str(msg.get('content') or ''),'tool_calls':calls})
        staged=False
        for call_index,(call, (name, args)) in enumerate(zip(calls, parsed_calls)):
            try:
                if not tool_matches_intent(name, intent):
                    raise AgentError('요청과 맞지 않는 변경 작업이야.')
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
            recovered = recover_complete_create()
            if recovered is not None:
                return recovered
            if intent == Intent.READ:
                count = _answer_daily_session_count(user_text, ctx)
                if count is not None:
                    return count
            if intent == Intent.UPDATE and _move_request(user_text):
                return _reply(ctx, 'needs_information', '옮길 일정의 날짜와 제목 또는 회차 ID를 알려줘.')
            msg='정확한 대상을 확인하지 못해 작업을 중단했어. ' + ctx.last_tool_error
            print('AI > '+msg)
            ctx.messages.append({'role':'assistant','content':msg})
            return {'status':'error','message':msg}
    print('AI > 한 번의 요청에서 도구 호출이 너무 많아 중단했어. 조금 더 구체적으로 말해줘.')
    return {'status':'max_tool_rounds'}
