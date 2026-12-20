"""UI 7단계: places on the 할 일 quest map and the travel minutes between them.

A to-do's place is its stored 기본 장소 (todo.location); an empty one is shown as '어디서나'. This module
adds one table, `places` (a place's spot on the map), and reuses the existing `travel_times` table
(origin, destination, minutes), saved in both directions. It never changes a to-do row itself:
moving a to-do to another place goes through the to-do editor so it can be undone.
"""
import re

from database import connection
from database.connection import DB_LOCK


class _DB:
    """The app's connection, looked up on each use (tests swap database.connection.db for a private one)."""
    def __getattr__(self, name):
        return getattr(connection.db, name)

    def __enter__(self):
        return connection.db.__enter__()

    def __exit__(self, *exc):
        return connection.db.__exit__(*exc)


db = _DB()

ANYWHERE = '어디서나'
MAX_NAME = 20
# Where a new place may go, in map units (0..1 of the width and height).
_SPOTS = [(x / 20, y / 20) for y in range(3, 18) for x in range(3, 18)]


def ensure_table():
    """Create the map table if it is missing (adds a table only; existing rows stay as they are)."""
    with DB_LOCK, db:
        db.execute('''CREATE TABLE IF NOT EXISTS places (
         name TEXT PRIMARY KEY, x REAL NOT NULL, y REAL NOT NULL, created INTEGER DEFAULT 0)''')
        db.execute('''CREATE TABLE IF NOT EXISTS travel_times (
         origin TEXT NOT NULL, destination TEXT NOT NULL, minutes INTEGER NOT NULL,
         PRIMARY KEY (origin, destination))''')


def key(name):
    """The stored place for a shown name: '어디서나' is an empty 기본 장소."""
    name = (name or '').strip()
    return '' if name == ANYWHERE else name


def shown(location):
    return (location or '').strip() or ANYWHERE


def _free_spot(taken):
    """The spot farthest from every place already on the map (a circle is about .22 wide and .25 high)."""
    if not taken:
        return (.5, .5)

    def room(spot):
        return min(((spot[0] - x) / .22) ** 2 + ((spot[1] - y) / .25) ** 2 for x, y in taken)
    return max(_SPOTS, key=room)


def todos():
    """Every active (not cancelled) to-do with its shown place."""
    rows = db.execute("SELECT * FROM todo WHERE canceled=0 ORDER BY id").fetchall()
    return [dict(row) | {'place': shown(row['location'])} for row in rows]


def places():
    """[{'name', 'x', 'y', 'left', 'total'}]: saved places plus any place a to-do already uses.

    A place a to-do uses but the map does not have yet gets a free spot and is saved, so it stays put.
    """
    ensure_table()
    with DB_LOCK:
        saved = {row['name']: row for row in db.execute('SELECT * FROM places ORDER BY created, rowid')}
        items = todos()
        used = list(dict.fromkeys(key(item['place']) for item in items))
        taken = [(row['x'], row['y']) for row in saved.values()]
        with db:
            for name in ['', *used]:  # '어디서나' is always on the map
                if name not in saved:
                    x, y = _free_spot(taken)
                    taken.append((x, y))
                    db.execute('INSERT OR IGNORE INTO places(name, x, y, created) VALUES(?,?,?,?)',
                               (name, x, y, len(taken)))
            rows = db.execute('SELECT * FROM places ORDER BY created, rowid').fetchall()
    result = []
    for row in rows:
        mine = [item for item in items if key(item['place']) == row['name']]
        result.append({'name': shown(row['name']), 'x': row['x'], 'y': row['y'], 'total': len(mine),
                       'left': sum(item['progress'] != '완료' for item in mine)})
    return result


def add(name):
    """A new place from [+]. Returns its shown name; raises ValueError for an empty or taken name."""
    name = ' '.join((name or '').split())[:MAX_NAME]
    if not name or name == ANYWHERE:
        raise ValueError('장소 이름을 적어 주세요.')
    ensure_table()
    with DB_LOCK:
        if db.execute('SELECT 1 FROM places WHERE name=?', (name,)).fetchone():
            raise ValueError(f'‘{name}’은 이미 지도에 있어요.')
        taken = [(row['x'], row['y']) for row in db.execute('SELECT x, y FROM places')]
        x, y = _free_spot(taken)
        with db:
            db.execute('INSERT INTO places(name, x, y, created) VALUES(?,?,?,?)', (name, x, y, len(taken) + 1))
    return name


def move(name, x, y):
    """Save where a place was dragged to (map units, kept inside the map)."""
    x, y = (min(.95, max(.05, float(v))) for v in (x, y))
    ensure_table()
    with DB_LOCK, db:
        db.execute('UPDATE places SET x=?, y=? WHERE name=?', (x, y, key(name)))


def rename(old, new):
    """12-20: a place's new name, also on its to-dos, their sessions and its travel times. Returns the new name."""
    old, new = key(old), ' '.join((new or '').split())[:MAX_NAME]
    if not old:
        raise ValueError('‘어디서나’는 이름을 바꿀 수 없어요.')
    if not new or new == ANYWHERE:
        raise ValueError('장소 이름을 적어 주세요.')
    if new == old:
        raise ValueError('지금과 같은 이름이에요.')
    ensure_table()
    with DB_LOCK:
        if not db.execute('SELECT 1 FROM places WHERE name=?', (old,)).fetchone():
            raise ValueError('화면을 연 뒤 장소가 바뀌었어요. 다시 골라 주세요.')
        if db.execute('SELECT 1 FROM places WHERE name=?', (new,)).fetchone():
            raise ValueError(f'‘{new}’은 이미 지도에 있어요.')
        with db:
            # Leftover travel times of a removed place that had the new name would clash.
            db.execute('DELETE FROM travel_times WHERE origin=? OR destination=?', (new, new))
            db.execute('UPDATE places SET name=? WHERE name=?', (new, old))
            db.execute('UPDATE travel_times SET origin=? WHERE origin=?', (new, old))
            db.execute('UPDATE travel_times SET destination=? WHERE destination=?', (new, old))
            db.execute('UPDATE todo SET location=? WHERE TRIM(location)=?', (new, old))
            db.execute('UPDATE work_sessions SET location=? WHERE TRIM(location)=?', (new, old))
    return new


def remove(name):
    """Take an empty place off the map (one that no to-do uses); its travel times go with it."""
    name = key(name)
    if not name:
        raise ValueError('‘어디서나’는 지울 수 없어요.')
    with DB_LOCK:
        if any(key(item['place']) == name for item in todos()):
            raise ValueError('이 장소의 할 일을 먼저 다른 장소로 옮겨 주세요.')
        with db:
            db.execute('DELETE FROM places WHERE name=?', (name,))
            db.execute('DELETE FROM travel_times WHERE origin=? OR destination=?', (name, name))


def links():
    """[{'a', 'b', 'minutes'}], one per pair of places on the map."""
    ensure_table()
    on_map = {row['name'] for row in db.execute('SELECT name FROM places')}
    seen, result = set(), []
    for row in db.execute('SELECT * FROM travel_times ORDER BY origin, destination'):
        pair = frozenset((row['origin'], row['destination']))
        if len(pair) == 2 and pair <= on_map and pair not in seen:
            seen.add(pair)
            result.append({'a': row['origin'], 'b': row['destination'], 'minutes': int(row['minutes'])})
    return result


def set_travel(a, b, minutes):
    """Travel minutes between two places, both ways; 0 removes the line."""
    a, b = key(a), key(b)
    if not a or not b:
        raise ValueError('‘어디서나’에는 이동 시간을 정할 수 없어요.')
    if a == b:
        raise ValueError('서로 다른 두 장소를 골라 주세요.')
    minutes = int(minutes)
    if not 0 <= minutes <= 24 * 60:
        raise ValueError('이동 시간은 0분에서 1440분 사이로 적어 주세요.')
    ensure_table()
    with DB_LOCK, db:
        db.execute('DELETE FROM travel_times WHERE (origin=? AND destination=?) OR (origin=? AND destination=?)',
                   (a, b, b, a))
        if minutes:
            db.executemany('INSERT INTO travel_times(origin, destination, minutes) VALUES(?,?,?)',
                           [(a, b, minutes), (b, a, minutes)])


def named_place(text):
    """UI 8단계: a place from the map said as 'X에서' ('내일 학교에서 스터디'), longest name first; '' if none.

    Only places already on the map or used by a to-do count, so nothing new is guessed from a sentence.
    """
    text = text or ''
    ensure_table()
    names = {row['name'] for row in db.execute('SELECT name FROM places')}
    names |= {row['location'] for row in db.execute("SELECT DISTINCT location FROM todo WHERE canceled=0")}
    names |= {row['location'] for row in db.execute('SELECT DISTINCT location FROM work_sessions')}
    for name in sorted((n for n in names if n), key=len, reverse=True):
        if re.search(r'(?<![가-힣\w])' + re.escape(name) + r'\s*에서', text):
            return name
    return ''
