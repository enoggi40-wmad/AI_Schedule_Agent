"""카카오 연결 (optional): the Kakao account is only a way back to one's own data. It is not needed to use the app.

What is kept of a Kakao account is one keyed hash of its number, in access.db beside the folder it belongs to. No name,
mail or picture is asked for, and Kakao's tokens are dropped as soon as the number is read. An account nobody connected
gets nothing and makes no user. Off until Set_Kakao.bat has saved the two keys (data/kakao.json, never in git).
"""
from contextlib import closing
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from urllib import error, parse, request

from api import access, devices
from config import DATA_DIR

KEYS = DATA_DIR / 'kakao.json'
AUTH = os.environ.get('TODO_AGENT_KAKAO_AUTH', 'https://kauth.kakao.com')  # tests put a made-up Kakao here
API = os.environ.get('TODO_AGENT_KAKAO_API', 'https://kapi.kakao.com')
SECONDS = 10 * 60
PATH = '/api/kakao/callback'
_starts = access.Limit(20, 600)       # from one address
_starts_all = access.Limit(300, 600)  # and from all together
_trips = {}     # hash of state -> what this trip to Kakao was for. In memory: a restart only means pressing the button again
_choices = {}   # hash of nonce -> the other schedule this browser may change to
_lock = threading.Lock()
log = logging.getLogger('uvicorn.error')


class Off(Exception):
    """No keys, or no address from outside."""


class Refused(Exception):
    """Ends the trip; the word tells the page what to say."""


class _Stay(request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None  # the keys go to Kakao's own address and nowhere else


_web = request.build_opener(_Stay)


def keys():
    try:
        found = json.loads(KEYS.read_text(encoding='utf-8'))
        if found['on'] and all(isinstance(found[k], str) and found[k] for k in ('rest_api_key', 'client_secret', 'hash_key')):
            return found
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def redirect_uri(host=None):
    host = (host or os.environ.get('BETA_PUBLIC_HOST', '')).strip().lower()
    return f'https://{host}{PATH}' if host else None


def ready():
    return bool(keys() and redirect_uri())


def _put(store, key, value):
    now = time.monotonic()
    with _lock:
        for old in [k for k, v in store.items() if v['until'] <= now]:
            del store[old]
        store[key] = {**value, 'until': now + SECONDS}


def _take(store, key):
    """Once only, also when what follows fails."""
    with _lock:
        found = store.pop(key, None)
    return found if found and found['until'] > time.monotonic() else None


def _hash(text):
    return hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()


def start(address='', browser=None):
    """Where to send the browser, and a secret its cookie must bring back.

    browser = (folder, connection id) connects that schedule; None looks for the schedule of the account.
    """
    found = keys()
    if not found or not redirect_uri():
        raise Off
    _starts.count(address)
    _starts_all.count('')
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    _put(_trips, _hash(state), {'nonce': _hash(nonce), 'browser': browser})
    return AUTH + '/oauth/authorize?' + parse.urlencode({
        'response_type': 'code', 'client_id': found['rest_api_key'], 'redirect_uri': redirect_uri(), 'state': state}), nonce


def _call(url, data=None, headers=None):
    body = parse.urlencode(data).encode() if data else None
    ask = request.Request(url, body, {'Content-Type': 'application/x-www-form-urlencoded;charset=utf-8', **(headers or {})})
    try:
        with _web.open(ask, timeout=10) as answer:
            found = json.loads(answer.read(100_000))
    except error.HTTPError as problem:
        with problem:
            code = re.search(rb'KOE\d{3}', problem.read(10_000))
        code = code.group().decode() if code else str(problem.code)
        if code == 'KOE320':  # the code was used or is too old
            raise Refused('expired') from None
        log.warning('카카오 로그인 실패: %s', code)  # Kakao's error number only; never the address, code or keys
        raise Refused('setup' if code.startswith('KOE') else 'down') from None
    except (OSError, ValueError):
        raise Refused('down') from None
    if not isinstance(found, dict):
        raise Refused('down')
    return found


def _who(found, code):
    """The keyed hash of the account that logged in. The app's key is part of it: another app numbers people anew."""
    token = _call(AUTH + '/oauth/token', {
        'grant_type': 'authorization_code', 'client_id': found['rest_api_key'], 'client_secret': found['client_secret'],
        'redirect_uri': redirect_uri(), 'code': code}).get('access_token')
    if not isinstance(token, str) or not re.fullmatch(r'[\x21-\x7e]+', token):
        raise Refused('down')
    number = _call(API + '/v2/user/me', headers={'Authorization': 'Bearer ' + token}).get('id')
    if type(number) is not int or number <= 0:
        raise Refused('down')
    return hmac.new(found['hash_key'].encode(), f"{found['rest_api_key']}:{number}".encode(), 'sha256').hexdigest()


def finish(state, nonce, code='', problem='', name='브라우저', browser=None):
    """(word for the page, token or None). browser is who the browser is now: (folder, connection id) or None."""
    trip = _take(_trips, _hash(state))
    if not trip or not hmac.compare_digest(trip['nonce'], _hash(nonce)) or trip['browser'] not in (None, browser):
        return 'expired', None
    if problem or not code:
        return ('cancelled' if problem == 'access_denied' else 'down'), None
    found = keys()
    if not found:
        return 'down', None
    try:
        who = _who(found, code)
    except Refused as refused:
        return str(refused), None
    with closing(access._open()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT folder FROM kakao WHERE who=?', (who,)).fetchone()
        theirs, mine = row and row['folder'], browser and browser[0]
        if theirs and not mine:
            return 'found', access._connect(db, theirs, name)
        if theirs and theirs != mine:
            _put(_choices, _hash(nonce), {'folder': theirs, 'who': who, 'browser': browser})
            return 'choose', None
        if theirs:
            return 'linked', None
        if not trip['browser']:
            return 'unknown', None
        if db.execute('SELECT 1 FROM kakao WHERE folder=?', (mine,)).fetchone():
            return 'other', None
        db.execute('INSERT INTO kakao (who, folder, created) VALUES (?,?,?)', (who, mine, int(time.time())))
        return 'linked', None


def change(nonce, name, browser):
    """Yes to 'choose': a token for the other schedule. The one of now stays as it is, only this browser leaves it."""
    choice = _take(_choices, _hash(nonce))
    if not choice or choice['browser'] != browser:
        return None
    with closing(access._open()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM kakao WHERE who=? AND folder=?', (choice['who'], choice['folder'])).fetchone():
            return None  # taken off meanwhile
        # The old connection stays in the list without a browser, so the owner still sees that user and can invite them back.
        db.execute('UPDATE connections SET name=?, hash=? WHERE id=?',
                   ('다른 일정으로 바꾼 기기', devices.digest(secrets.token_urlsafe(32)), browser[1]))
        return access._connect(db, choice['folder'], name)


def since(folder):
    with closing(access._open()) as db:
        row = db.execute('SELECT created FROM kakao WHERE folder=?', (folder,)).fetchone()
        return row and row['created']


def unlink(folder):
    with closing(access._open()) as db, db:
        db.execute('DELETE FROM kakao WHERE folder=?', (folder,))
