"""Read and update the checklist representation shared with the legacy CLI."""
import json
import re

from database.connection import STATES

# "1. 기획 2. 개발", "1) 기획", "① 기획": a number followed by "." or ")" starts a new item.
# "3장 작성" or "2.5 버전" keep their digits because no space follows the mark.
_NUMBERED = re.compile(r'(?:^|\s)(?:\d{1,2}[.)]|[①-⑳])\s+')
_SEPARATOR = re.compile(r'\s*[,，、]\s*|\s+(?:및|그리고)\s+|(?:이랑|랑|하고)\s+')
_BULLET = re.compile(r'^\s*(?:[-*•·]\s+)')
_ITEMS_LABEL = r'세부\s*(?:할\s*일|항목|작업)|체크리스트'
_NOTE_LABEL = r'노트|메모'
_CLAUSE = re.compile(rf'(?P<label>{_ITEMS_LABEL}|{_NOTE_LABEL})\s*(?:[:：]|(?:은|는)\s)\s*')


def split_items(text):
    """Sub-task names from one answer: lines, numbered items, commas, 및/그리고/랑."""
    names = []
    for line in str(text or '').splitlines():
        line = _BULLET.sub('', line)
        for part in _NUMBERED.split(' ' + line):
            names.extend(piece.strip().strip('.').strip() for piece in _SEPARATOR.split(part))
    return [name for name in names if name]


def extract_details(text):
    """Split "…등록해줘. 세부 할 일: 기획, 개발 / 노트: 내용" into (request, items, note).

    Only an explicit label ("세부 할 일:", "세부 할 일은", "노트:") starts a clause, so an ordinary
    request is returned unchanged with no items and no note.
    """
    clauses = list(_CLAUSE.finditer(text))
    if not clauses:
        return text, [], ''
    request = text[:clauses[0].start()].strip().rstrip('/,.，').strip()
    items, notes = [], []
    for index, match in enumerate(clauses):
        end = clauses[index + 1].start() if index + 1 < len(clauses) else len(text)
        value = text[match.end():end].strip().rstrip('/').strip()
        if re.fullmatch(_NOTE_LABEL, match['label']):
            notes.append(value.rstrip('.').strip())
        else:
            items.extend(split_items(value))
    return request, items, '\n'.join(note for note in notes if note)


def checklist(todo):
    try:
        items = json.loads(todo['subtasks'] or '[]')
    except (TypeError, ValueError) as exc:
        raise ValueError('저장된 세부 할 일을 읽을 수 없어.') from exc
    if not isinstance(items, list) or any(
        not isinstance(item, dict) or not isinstance(item.get('title'), str)
        or item.get('progress') not in STATES for item in items
    ):
        raise ValueError('저장된 세부 할 일 형식을 확인해 줘.')
    return items


def progress_label(items):
    if not items:
        return '세부 할 일 없음'
    done = sum(item['progress'] == '완료' for item in items)
    return f'{done}/{len(items)} · {done / len(items):.0%}'


def display_titles(rows):
    """Screen labels without internal IDs: the title, plus a date only when titles repeat."""
    rows = list(rows)
    counts = {}
    for row in rows:
        counts[row['title']] = counts.get(row['title'], 0) + 1
    labels, used = {}, {}
    for row in rows:
        label = row['title'] or '(제목 없음)'
        if counts[row['title']] > 1:
            keys = row.keys() if hasattr(row, 'keys') else ()
            when = next((row[key] for key in ('schedule_date', 'deadline') if key in keys and row[key]), '')
            label += f' · {"마감 " if when and when == row["deadline"] else ""}{when}' if when else ''
        used[label] = used.get(label, 0) + 1
        labels[row['id']] = label if used[label] == 1 else f'{label} ({used[label]})'
    return labels


def checklist_changes(todo, items):
    if items:
        states = {item['progress'] for item in items}
        progress = '완료' if states == {'완료'} else '미진행' if states == {'미진행'} else '진행 중'
    else:
        progress = todo['progress']
    detail = int(bool(items or todo['detail']))
    return {'subtasks': json.dumps(items, ensure_ascii=False), 'progress': progress,
            'detail': detail, 'complexity': '복잡한 TODO' if detail else '단순한 TODO'}
