"""Read and update the checklist representation shared with the legacy CLI."""
import json

from database.connection import STATES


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


def checklist_changes(todo, items):
    if items:
        states = {item['progress'] for item in items}
        progress = '완료' if states == {'완료'} else '미진행' if states == {'미진행'} else '진행 중'
    else:
        progress = todo['progress']
    detail = int(bool(items or todo['detail']))
    return {'subtasks': json.dumps(items, ensure_ascii=False), 'progress': progress,
            'detail': detail, 'complexity': '복잡한 TODO' if detail else '단순한 TODO'}
