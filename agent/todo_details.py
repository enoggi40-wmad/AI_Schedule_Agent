"""Ground checklist and note requests in one existing TODO before proposing writes."""
import re

from agent.actions import _stage
from agent.readers import NO_WORDS, YES_WORDS
from agent.turn_state import Intent, classify_turn, clear_work
from database.connection import db
from services.todo_details import checklist, checklist_changes, progress_label, split_items


_CHECKLIST = r'(?:세부\s*(?:할\s*일|항목|작업)|체크리스트)'
_NOTE = r'(?:노트|메모)'
_READ = r'(?:보여|알려|확인해|조회해)\s*(?:줘|주세요)?'
_WRITE = r'(?:변경|수정|저장|작성|기록|바꿔|적어|써)(?:\s*해)?\s*(?:줘|주세요)?'
_ENDING = r'(?:\s*해)?\s*(?:줘|주세요)?[.!?]?'
_REQUESTS = (
    ('note', re.compile(rf'(?P<target>.+?)\s+{_NOTE}(?:에|를|을)?\s*[:：]\s*(?P<value>.+)', re.S)),
    ('note', re.compile(rf'(?P<target>.+?)\s+{_NOTE}에\s+(?P<value>.+?)(?:이?라고)?\s+{_WRITE}[.!?]?', re.S)),
    ('note', re.compile(rf'(?P<target>.+?)\s+{_NOTE}(?:를|을)?\s+(?P<value>.+?)(?:으로|로)\s+{_WRITE}[.!?]?', re.S)),
    ('note_read', re.compile(rf'(?P<target>.+?)\s+{_NOTE}(?:를|만|도)?\s*{_READ}[.!?]?')),
    ('check_read', re.compile(rf'(?P<target>.+?)\s+(?:진행률|{_CHECKLIST})(?:을|를|만|도)?\s*{_READ}[.!?]?')),
    ('check_state', re.compile(rf'(?:(?P<target>.+?)(?:의\s*{_CHECKLIST}(?:에서)?|에서)|(?P<ref>그\s*중(?:에서)?))\s+'
                               rf'(?P<value>.+?)(?:을|를)?\s+(?P<state>미완료|미진행|완료)(?:로|로\s*변경|로\s*바꿔|로\s*돌려|처리)?{_ENDING}')),
    ('check_add', re.compile(rf'(?P<target>.+?)에\s+(?P<value>.+?)(?:을|를)?\s+추가{_ENDING}')),
)
_SEPARATOR = re.compile(r'\s*[,，]\s*|\s+(?:및|그리고)\s+|(?:이랑|랑|하고)\s+')
# "TODO ID:5", "TODO 5번" and "TODO 5" all name TODO 5 (the agent's replies say "TODO 5번").
_TODO_ID = re.compile(r'TODO\s*(?:ID\s*[:：#]?\s*)?(\d+)(?:\s*번)?', re.I)
# "TODO 5번 세부할일 추가", "보고서에 세부 할 일 추가할래": the items are still to come.
_ASK_ITEMS = re.compile(rf'(?P<target>.+?)(?:에|의)?\s*{_CHECKLIST}(?:을|를|도)?\s*(?:추가|넣)'
                        r'(?:할래|할게|하고\s*싶어|하자|할\s*거야|해\s*(?:줘|주세요)|해)?[.!?]?')
_ASK_ITEMS_TEXT = ('추가할 세부 할 일을 알려줘. 한 줄에 하나씩 적거나 쉼표로 구분해 줘. 예: 기획, 개발, 테스트\n\n'
                   '노트는 "노트: 내용"처럼 적어줘.')
# A finished sentence ("고마워", "몇 시야?") is a new message, not a sub-task name.
_SENTENCE_END = re.compile(r'(?:[?？]|(?:줘|요|다|까|야|어|아|워|지|해|네|래|게)[.!~]*)$')
# Dates and clock times mean a schedule request; "3장 작성" or "2시간 공부" are still sub-tasks.
_SCHEDULE_WORDS = re.compile(r'일정|회차|세션|TODO|등록|내일|오늘|모레|제목|오전|오후|장소|위치|매주|매일|\d{1,2}\s*시(?!간)|'
                             r'\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}:\d{2}', re.I)
# Answers to the question asked right after a TODO is registered.
_OFFER_NOTE = re.compile(rf'{_NOTE}\s*[:：]\s*(?P<value>.+)', re.S)
_OFFER_ITEMS = re.compile(rf'(?P<explicit>{_CHECKLIST}\s*[:：]\s*)?(?P<value>.+?)'
                          rf'(?P<verb>(?:을|를)?\s*(?:추가|넣어)(?:\s*해)?\s*(?:줘|주세요)?)?[.!]?', re.S)
_OFFER_DECLINE = {'괜찮아', '괜찮아요', '없어', '없어요', '필요 없어', '필요없어', '됐어', '안 할래', '나중에', '아니야'}


def _unquote(value):
    text = value.strip()
    return text[1:-1] if len(text) >= 2 and (text[0], text[-1]) in {
        ('"', '"'), ("'", "'"), ('‘', '’'), ('“', '”')} else text


def _find_target(target):
    # Prefer an exact title (e.g. "정기 회의") before stripping a possessive particle.
    for name in dict.fromkeys((target.strip(), target.removesuffix('의').strip())):
        typed = _TODO_ID.fullmatch(name)
        column, key = ('id', int(typed[1])) if typed else ('title', _unquote(name))
        rows = db.execute(f'SELECT * FROM todo WHERE {column}=? AND canceled=0 ORDER BY id', (key,)).fetchall()
        if rows:
            return rows
    return []


def _find_part(target):
    """One open TODO whose title contains the name ('과제' → '과제 제출'), else []."""
    name = _unquote(target.removesuffix('의').strip())
    if len(name) < 2:
        return []
    rows = db.execute("SELECT * FROM todo WHERE canceled=0 AND COALESCE(progress,'')!='완료' AND title LIKE ? "
                      "ORDER BY id", (f'%{name}%',)).fetchall()
    return rows if len(rows) == 1 else []


def _apply_request(ctx, row, request, reply):
    mode, value = request['mode'], request['value']
    target = f"{row['title']} (TODO ID:{row['id']})"
    if mode == 'note_read':
        ctx.detail_todo_id = row['id']
        return reply(ctx, 'answered', f"{target} 노트\n" + (row['notes'] or '작성된 노트 없음'))
    if mode == 'note':
        changes = {'notes': _unquote(value)}
        summary = f"{target} 노트 수정\n{changes['notes']}"
    else:
        items = checklist(row)
        if mode == 'check_read':
            ctx.detail_todo_id = row['id']
            lines = [f"{item['title']} · {item['progress']}" for item in items]
            return reply(ctx, 'answered', '\n'.join([target, progress_label(items), *lines]))
        titles = [item['title'] for item in items]
        names = [_unquote(name) for name in split_items(value)] or ['']
        if mode == 'check_state' and _unquote(value) in titles:
            names = [_unquote(value)]
        if not all(names) or len(set(names)) != len(names):
            return reply(ctx, 'needs_information', '서로 다른 세부 항목 이름을 알려줘.')
        if mode == 'check_add':
            if any(name in titles for name in names):
                return reply(ctx, 'needs_information', '이미 있는 세부 항목이 있어. 추가할 새 항목 이름을 알려줘.')
            items.extend({'title': name, 'progress': '미진행'} for name in names)
            effect = '추가'
        else:
            if any(titles.count(name) != 1 for name in names):
                return reply(ctx, 'needs_information', '세부 항목 이름을 하나씩 확인해 줘. 현재 항목: ' + ', '.join(titles))
            effect = '완료' if request['state'] == '완료' else '미진행'
            for item in items:
                if item['title'] in names:
                    item['progress'] = effect
        changes = checklist_changes(row, items)
        summary = f"{target} · {', '.join(names)} {effect}\n{progress_label(items)}"
    return _stage('update_todo_details', {'todo_id': row['id'], 'changes': changes}, ctx,
                  snapshots={'todo': dict(row)}, summary=summary)


def _begin(ctx, raw):
    clear_work(ctx)
    ctx.last_read_session = ctx.last_displayed_list = None
    ctx.last_user_text = raw
    ctx.messages.append({'role': 'user', 'content': raw})


def _offer_turn(raw, todo_id, ctx, reply):
    """Answer to "세부 할 일이나 노트도 추가할까?" for the TODO that was just registered."""
    rows = _find_target(f'TODO ID:{todo_id}')
    if not rows:
        return None
    row = rows[0]
    norm = raw.strip().lower().rstrip('.!')
    if norm in NO_WORDS or norm in _OFFER_DECLINE:
        _begin(ctx, raw)
        return reply(ctx, 'answered', f"알겠어. 나중에 필요하면 \"{row['title']}에 기획, 개발 추가해줘\"나 "
                                      f"\"{row['title']} 노트: 내용\"처럼 말해줘.")
    if norm in YES_WORDS:
        _begin(ctx, raw)
        ctx.detail_offer = ctx.detail_todo_id = row['id']
        return reply(ctx, 'needs_information', _ASK_ITEMS_TEXT)
    if any(pattern.fullmatch(raw) for _, pattern in _REQUESTS):
        return None  # "그 TODO에 … 추가해줘" keeps the general request flow.
    note = _OFFER_NOTE.fullmatch(raw)
    if note:
        request = {'mode': 'note', 'value': note['value'].strip(), 'state': None}
    else:
        items = _OFFER_ITEMS.fullmatch(raw.strip())
        value = items['value'].strip() if items else ''
        names = split_items(value)
        # One plain name ("기획") counts too, but a finished sentence ("고마워") does not.
        listed = items and (items['explicit'] or items['verb'] or len(names) > 1
                            or (len(names) == 1 and not _SENTENCE_END.search(value)))
        # A date, time or schedule word means a new request, not a sub-task list.
        if (not listed or _SCHEDULE_WORDS.search(value)
                or classify_turn(' '.join(names) or raw).intent not in {Intent.UNKNOWN, Intent.CREATE}):
            return None
        request = {'mode': 'check_add', 'value': value, 'state': None}
    _begin(ctx, raw)
    return _apply_request(ctx, row, request, reply)


def detail_turn(raw, ctx, reply):
    previous, ctx.detail_todo_id = ctx.detail_todo_id, None
    offer, ctx.detail_offer = ctx.detail_offer, None
    draft = ctx.detail_selection
    if offer and not draft:
        answered = _offer_turn(raw, offer, ctx, reply)
        if answered is not None:
            return answered
    if draft:
        typed = _TODO_ID.fullmatch(raw)
        ordinal = re.fullmatch(r'(\d+)\s*번', raw)
        if typed or ordinal:
            index = int(ordinal[1]) - 1 if ordinal else -1
            ids = list(draft['candidates'])
            tid = int(typed[1]) if typed else ids[index] if 0 <= index < len(ids) else None
            if tid not in ids:
                return reply(ctx, 'needs_information', '표시된 목록 번호나 TODO ID를 알려줘.')
            rows = _find_target(f'TODO ID:{tid}')
            ctx.detail_selection = None
            if not rows or dict(rows[0]) != draft['candidates'][tid]:
                return reply(ctx, 'needs_information', '선택 전에 TODO가 바뀌었어. 다시 조회해 줘.')
            return _apply_request(ctx, rows[0], draft['request'], reply)
    ask = _ASK_ITEMS.fullmatch(raw)
    if ask:
        target = ask['target'].strip()
        referential = target in {'그 TODO', '그 항목', '그 할 일', '이 TODO'}
        rows = _find_target(f'TODO ID:{previous}' if previous else '') if referential else _find_target(target)
        if len(rows) == 1:
            _begin(ctx, raw)
            ctx.detail_offer = ctx.detail_todo_id = rows[0]['id']
            return reply(ctx, 'needs_information', f"{rows[0]['title']}에 " + _ASK_ITEMS_TEXT)
        if rows or _TODO_ID.fullmatch(target):
            _begin(ctx, raw)
            return reply(ctx, 'needs_information', '어느 TODO인지 하나로 정할 수 없어. TODO 목록에서 펼쳐서 추가해 줘.'
                         if rows else '그 번호의 TODO를 찾지 못했어. TODO 목록에서 확인해 줘.')
    for mode, pattern in _REQUESTS:
        match = pattern.fullmatch(raw)
        if not match:
            continue
        parts = match.groupdict()
        target = parts.get('target') or ''
        value = (parts.get('value') or '').strip()
        explicit = re.match(rf'{_CHECKLIST}(?:으로|로|을|를)?\s+', value)
        if mode == 'check_add' and explicit:
            value = value[explicit.end():]
        referential = parts.get('ref') or target in {'그 TODO', '그 항목', '그 할 일'}
        rows = _find_target(f'TODO ID:{previous}' if previous else '') if referential else _find_target(target)
        if not rows and not referential and mode in ('note', 'note_read', 'check_read'):
            rows = _find_part(target)  # 12-18: '과제 메모에 …' for the TODO '과제 제출'
        if mode == 'check_add' and not explicit and not referential:
            # Ordinary calendar registration ("...에 일정 추가") keeps its own flow.
            if (not rows and not _SEPARATOR.search(value)) or re.search(r'(?:일정|회차|세션)(?:을|를)?$', value):
                return None
        clear_work(ctx)
        ctx.last_read_session = ctx.last_displayed_list = None
        ctx.last_user_text = raw
        ctx.messages.append({'role': 'user', 'content': raw})
        request = {'mode': mode, 'value': value, 'state': parts.get('state')}
        if not rows:
            return reply(ctx, 'needs_information', f"‘{_unquote(target) or '그'}’ 할 일을 찾지 못했어요. 제목을 그대로 말해 주세요.")
        if len(rows) > 1:
            ctx.detail_selection = {'request': request, 'candidates': {r['id']: dict(r) for r in rows}}
            choices = '\n'.join(f"{i}. {r['title']} ({r['domain']}, TODO ID:{r['id']})"
                                for i, r in enumerate(rows, 1))
            return reply(ctx, 'needs_information', '같은 제목이 있어. 목록 번호나 TODO ID를 골라줘.\n' + choices)
        return _apply_request(ctx, rows[0], request, reply)
    return None


def form_turn(ctx, todo_id, items, notes, reply):
    """Sub-task rows and a note typed into the form shown after a registration."""
    ctx.detail_offer = None
    names = [name.strip() for name in items if name and name.strip()]
    notes = (notes or '').strip()
    label = ' / '.join(part for part in (', '.join(names), notes and '노트: ' + notes) if part)
    _begin(ctx, label or '세부 할 일 입력')
    rows = _find_target(f'TODO ID:{todo_id}')
    if not rows:
        return reply(ctx, 'needs_information', '그 TODO를 찾지 못했어. TODO 목록에서 확인해 줘.')
    row = rows[0]
    if not names and not notes:
        ctx.detail_offer = ctx.detail_todo_id = row['id']
        return reply(ctx, 'needs_information', '추가할 세부 할 일이나 노트를 적어줘.')
    current = checklist(row)
    titles = [item['title'] for item in current]
    if len(set(names)) != len(names) or any(name in titles for name in names):
        ctx.detail_offer = ctx.detail_todo_id = row['id']
        return reply(ctx, 'needs_information', '이미 있거나 겹치는 세부 할 일이 있어. 서로 다른 새 이름으로 적어줘.')
    current.extend({'title': name, 'progress': '미진행'} for name in names)
    changes = checklist_changes(row, current) if names else {}
    if notes:
        changes['notes'] = notes
    lines = [row['title']]
    if names:
        lines.append(f"세부 할 일 추가 · {', '.join(names)} ({progress_label(current)})")
    if notes:
        lines.append('노트 · ' + notes)
    return _stage('update_todo_details', {'todo_id': row['id'], 'changes': changes}, ctx,
                  snapshots={'todo': dict(row)}, summary='\n\n'.join(lines))
