"""Who may come in: connected browsers and invites.

A user is a folder with one database. Any number of browsers can be connected to it, each with its own token.
A new browser gets in only by redeeming an invite: 'phone' joins the user who made it (10 minutes, once), 'tester'
starts a new empty user (made on this computer only, with python -m api.invite). Tokens and codes are long random
values; only their SHA-256 is kept (devices/access.db), so neither can be read back from the disk.
"""
from collections import deque
from contextlib import closing
import re
import secrets
import threading
import time

from api import devices
from database import device_scope

PHONE_SECONDS = 10 * 60
TESTER_SECONDS = 7 * 24 * 3600
_CODE = re.compile(r'[A-Za-z0-9_-]{32}')  # secrets.token_urlsafe(24)
_FOLDER = re.compile(r'[0-9a-f]{64}')
_making = threading.Lock()


class BadInvite(Exception):
    """Unknown, used, expired or revoked. The caller is never told which."""


class TooOften(Exception):
    pass


class Limit:
    """At most `most` times in `seconds` for each key. In memory only."""
    def __init__(self, most, seconds):
        self.most, self.seconds = most, seconds
        self._times, self._lock = {}, threading.Lock()

    def _recent(self, key, now):
        times = self._times.get(key)
        while times and times[0] <= now - self.seconds:
            times.popleft()
        return times

    def full(self, key):
        with self._lock:
            return len(self._recent(key, time.monotonic()) or ()) >= self.most

    def count(self, key):
        """Count one more; TooOften when there is no room."""
        now = time.monotonic()
        with self._lock:
            times = self._recent(key, now)
            if times is None:
                if len(self._times) >= 5000:  # many different keys: forget those that are quiet by now
                    self._times = {k: v for k, v in self._times.items() if v and v[-1] > now - self.seconds}
                times = self._times.setdefault(key, deque())
            if len(times) >= self.most:
                raise TooOften
            times.append(now)


requests = Limit(600, 60)
_talk = [Limit(20, 60), Limit(300, 24 * 3600)]
_voice = [Limit(10, 60), Limit(100, 24 * 3600)]
_wrong = Limit(10, 600)        # wrong codes from one address
_wrong_all = Limit(500, 600)   # and from all together


def talk(device):
    for limit in _talk:
        limit.count(device.store.folder.name)


def voice(device):
    for limit in _voice:
        limit.count(device.store.folder.name)


def _open():
    """access.db, made on first use. The browsers from before invites stay connected: their folder is named after their token's hash."""
    path = devices.ROOT / 'access.db'
    with _making:
        devices.ROOT.mkdir(parents=True, exist_ok=True)
        db = device_scope.connect(path, create=True)
        if db.execute('PRAGMA user_version').fetchone()[0] >= 2:
            return db
        try:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version < 1:
                db.execute('''CREATE TABLE connections (id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT NOT NULL UNIQUE,
                    folder TEXT NOT NULL, name TEXT NOT NULL, created INTEGER NOT NULL, seen INTEGER NOT NULL)''')
                db.execute('''CREATE TABLE invites (id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT NOT NULL UNIQUE,
                    kind TEXT NOT NULL CHECK (kind IN ('phone','tester')), folder TEXT, note TEXT NOT NULL DEFAULT '',
                    created INTEGER NOT NULL, expires INTEGER NOT NULL, used INTEGER)''')
                now = int(time.time())
                for folder in devices.folders():
                    if _FOLDER.fullmatch(folder.name):
                        db.execute('INSERT INTO connections (hash, folder, name, created, seen) VALUES (?,?,?,?,?)',
                                   (folder.name, folder.name, '처음 연결한 브라우저', now, now))
            if version < 2:  # kakao.py: a keyed hash of the account, one account for one user
                db.execute('CREATE TABLE kakao (who TEXT PRIMARY KEY, folder TEXT NOT NULL UNIQUE, created INTEGER NOT NULL)')
                db.execute('PRAGMA user_version=2')
            db.commit()
        except BaseException:
            db.rollback()
            db.close()
            raise
        return db


def folder_of(token):
    """The folder name and connection id of a token, or None."""
    hashed = devices.digest(token)
    with closing(_open()) as db:
        row = db.execute('SELECT * FROM connections WHERE hash=?', (hashed,)).fetchone()
        if row is None:
            return None
        now = int(time.time())
        if now - row['seen'] > 600:
            with db:
                db.execute('UPDATE connections SET seen=? WHERE id=?', (now, row['id']))
        return row['folder'], row['id']


def _connect(db, folder, name):
    token, now = secrets.token_urlsafe(32), int(time.time())
    db.execute('INSERT INTO connections (hash, folder, name, created, seen) VALUES (?,?,?,?,?)',
               (devices.digest(token), folder, name, now, now))
    return token


def invite(folder=None, note=''):
    """A new code. With a folder it joins that user's data, without one it starts a new user. Shown only this once."""
    code, now = secrets.token_urlsafe(24), int(time.time())
    with closing(_open()) as db, db:
        db.execute('DELETE FROM invites WHERE expires<?', (now - 30 * 24 * 3600,))
        if folder:  # only the newest phone link of a user works
            db.execute("DELETE FROM invites WHERE kind='phone' AND folder=? AND used IS NULL", (folder,))
        db.execute('INSERT INTO invites (hash, kind, folder, note, created, expires) VALUES (?,?,?,?,?,?)',
                   (devices.digest(code), 'phone' if folder else 'tester', folder, note[:40], now,
                    now + (PHONE_SECONDS if folder else TESTER_SECONDS)))
    return code


def redeem(code, name, address=''):
    """A token for a code. The code is used up in the same step, so two browsers can never both get in with it."""
    if _wrong.full(address) or _wrong_all.full(''):
        raise TooOften
    if isinstance(code, str) and _CODE.fullmatch(code):
        now = int(time.time())
        with closing(_open()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM invites WHERE hash=? AND used IS NULL AND expires>?', (devices.digest(code), now)).fetchone()
            if row:
                folder = row['folder'] or devices.create()
                db.execute('UPDATE invites SET used=?, folder=? WHERE id=?', (now, folder, row['id']))
                return _connect(db, folder, name)
    _wrong.count(address)
    _wrong_all.count('')
    raise BadInvite


def connections(folder, own):
    with closing(_open()) as db:
        return [{'id': row['id'], 'name': row['name'], 'mine': row['id'] == own, 'created': row['created'], 'seen': row['seen']}
                for row in db.execute('SELECT * FROM connections WHERE folder=? ORDER BY id', (folder,))]


def disconnect(folder, connection_id):
    """Take a browser of this user off. Its token stops working at once."""
    with closing(_open()) as db, db:
        if not db.execute('DELETE FROM connections WHERE id=? AND folder=?', (connection_id, folder)).rowcount:
            raise LookupError


def open_invites():
    with closing(_open()) as db:
        return [dict(row) for row in db.execute('SELECT id, kind, note, expires FROM invites WHERE used IS NULL AND expires>? ORDER BY id', (int(time.time()),))]


def revoke(invite_id):
    with closing(_open()) as db, db:
        return bool(db.execute('DELETE FROM invites WHERE id=? AND used IS NULL', (invite_id,)).rowcount)


def users():
    with closing(_open()) as db:
        return [dict(row) for row in db.execute('''SELECT folder, COUNT(*) AS browsers, MIN(created) AS created, MAX(seen) AS seen
            FROM connections GROUP BY folder ORDER BY MIN(id)''')]
