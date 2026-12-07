"""Supported edit fields and validation of answers to their questions."""

import re
from datetime import datetime, timedelta

from agent.readers import AgentError, _date
from agent.time_values import clock_value, duration_change, shifted_start
from database.connection import DOMAINS, STATES


# Storage key (except derived end_time), display label, aliases, answer type.
FIELDS = {
    'title': ('제목', r'제목|이름', 'text'),
    'domain': ('분류', r'분류|영역|카테고리', 'domain'),
    'work_date': ('날짜', r'날짜|일자', 'date'),
    'start_time': ('시작 시각', r'시작\s*(?:시간|시각)', 'clock'),
    'minutes': ('소요 시간', r'소요\s*시간|소요|지속\s*시간|길이', 'duration'),
    'end_time': ('종료 시각', r'(?:종료|끝나는)\s*(?:시간|시각)', 'end_clock'),
    'location': ('장소', r'장소|위치', 'text'),
    'deadline_time': ('마감 시각', r'마감\s*(?:시간|시각)', 'clock'),
    'deadline': ('마감일', r'마감\s*(?:날짜|일)|마감|기한', 'date'),
    'content': ('내용', r'내용|설명', 'text'),
    'project': ('프로젝트', r'프로젝트', 'text'),
    'energy': ('에너지', r'에너지', 'text'),
    'progress': ('진행 상태', r'진행\s*상태|진행도|상태', 'progress'),
}
SUPPORTED = {
    'session': ('work_date', 'start_time', 'minutes', 'end_time', 'location'),
    'todo': ('title', 'domain', 'location', 'deadline', 'deadline_time', 'content',
             'project', 'energy', 'progress', 'minutes'),
}

_CHANGE_SUFFIX = re.compile(r'\s*(?:변경|수정|바꿔|조정)(?:\s*해)?(?:\s*(?:줘|주세요))?$')
_DAY = (r'(?:\d{4}-\d{1,2}-\d{1,2}|(?:(?:\d{4}년\s*)?\d{1,2}월\s*)?\d{1,2}일'
        r'|오늘|내일|모레|(?:이번|다음)\s*주\s*[월화수목금토일]요일)')
NAMED_DEADLINE = re.compile(
    rf'(?P<target>.+?)\s+(?:마감\s*(?:날짜|일)?|기한)(?:을|를|은|는)?\s*'
    rf'(?P<value>(?:{_DAY}\s*에서\s*)?{_DAY})?\s*(?:으로|로|까지)?\s*'
    r'(?:변경|수정|바꿔|조정|앞당겨|늦춰|미뤄)(?:\s*해)?(?:\s*(?:줘|주세요))?[.!?]?')


def split_edit_answer(raw):
    """Separate a field label from an optional value in a short follow-up."""
    text = re.sub(r'^아니(?:요)?\s*[,，]\s*', '', raw).strip().rstrip('.!?')
    command = _CHANGE_SUFFIX.search(text)
    if command:
        text = text[:command.start()].strip()
    for field, (_, aliases, _) in FIELDS.items():
        label = rf'(?:{aliases})(?:만|은|는|을|를)?'
        if re.fullmatch(label, text):
            return field, ''
        prefix = re.fullmatch(rf'{label}(?:\s*[:：]\s*|\s+)(.+)', text)
        if prefix:
            return field, prefix[1].strip()
        suffix = re.fullmatch(rf'(.+?)\s+{label}', text)
        if suffix:
            return field, suffix[1].strip()
    return None, text


def explicit_field_label(raw, field):
    _, aliases, _ = FIELDS[field]
    return bool(re.match(rf'^(?:{aliases})(?:(?:만|은|는|을|를)(?:\s|$)|\s*[:：])',
                         re.sub(r'^아니(?:요)?\s*[,，]\s*', '', raw)))


def field_value(row, field):
    if field == 'end_time':
        try:
            start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
            end = start + timedelta(minutes=row['minutes'])
        except (ValueError, TypeError, OverflowError):
            return None
        return end.strftime('%H:%M' if end.date() == start.date() else '%Y-%m-%d %H:%M')
    return row[field]


def parse_field_changes(row, field, text, *, command=False):
    """Normalize only the selected value; preserve unrelated fields."""
    label, _, kind = FIELDS[field]
    if kind != 'text' or command:
        text = re.sub(r'(?:으로|로)$', '', text).strip()
    text = re.sub(r'\s*(?:해주세요|해줘|주세요|줘)$', '', text).strip()
    if kind == 'duration':
        value = duration_change(text, int(row['minutes'] or 0))
        if value is not None and 1 <= value <= 1440:
            return {field: value}
    elif kind == 'date':
        if field == 'deadline':
            old, sep, new = text.partition('에서')
            if sep:
                if parse_field_changes(row, field, old.strip())[field] != row[field]:
                    raise AgentError(f"현재 마감일은 {row[field] or '미설정'}이야. 새 마감일을 알려줘.")
                text = new.strip()
            day = re.fullmatch(r'(\d{1,2})일', text)
            if day:
                if not row[field]:
                    raise AgentError('새 마감일의 월과 일을 함께 알려줘.')
                return {field: _date(f"{row[field][:7]}-{day[1]}")}
        if re.fullmatch(r'오늘|내일|모레|(?:이번|다음)\s*주\s*[월화수목금토일]요일|'
                        r'\d{4}-\d{1,2}-\d{1,2}|(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일', text):
            return {field: _date(text)}
    elif kind == 'clock':
        if field == 'start_time':
            shifted = shifted_start(text, row['work_date'], row['start_time'])
            if shifted is not None:
                return {'work_date': shifted.date().isoformat(), field: shifted.strftime('%H:%M')}
        clock = clock_value(text)
        if clock:
            return {field: clock}
        if re.fullmatch(r'(?:[1-9]|1[0-2])\s*시(?:\s*반)?', text):
            raise AgentError('오전 또는 오후를 함께 알려줘. 예: 오후 2시')
    elif kind == 'end_clock':
        if re.fullmatch(r'.+(?:늘려|줄여|더\s*길게|더\s*짧게)', text):
            relative = duration_change(text, row['minutes'])
            if relative is not None and 1 <= relative <= 1440:
                return {'minutes': relative}
        tomorrow = re.match(r'^(?:다음\s*날|익일)\s+', text)
        if tomorrow:
            text = text[tomorrow.end():]
        text = re.sub(r'(?:에\s*끝나게|까지)$', '', text).strip()
        clock = clock_value(text)
        if clock:
            start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
            end = datetime.fromisoformat(f"{row['work_date']}T{clock}") + timedelta(days=bool(tomorrow))
            minutes = int((end - start).total_seconds() // 60)
            if 1 <= minutes <= 1440:
                return {'minutes': minutes}
    elif kind == 'domain':
        for domain in DOMAINS:
            if text.casefold() == domain.casefold():
                return {field: domain}
    elif kind == 'progress':
        if text in STATES:
            return {field: text}
    else:
        value = text.strip(" \"'“”‘’")
        if value and len(value) <= (100 if field in {'location', 'project'} else 200 if field == 'title' else 1000):
            return {field: value}
    raise AgentError(f'{label}에 맞는 값을 다시 알려줘.')
