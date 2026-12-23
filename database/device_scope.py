"""Which device's database the code is working on right now (web API only; the Streamlit app never sets one).

The current device lives in a ContextVar, so requests running at the same time in different threads each see
their own. A new thread starts without a device: using the DB there raises NoDeviceError instead of reaching
some other database.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import sqlite3
import threading

_current = ContextVar('todo_agent_device', default=None)


class NoDeviceError(RuntimeError):
    """The database was used without a device. Not an AgentError, so the chat code never swallows it."""


class DeviceStore:
    """One device's folder, connection and lock."""
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.RLock()
        self.db = connect(self.folder / 'todo.db')


def connect(path, *, create=False):
    uri = Path(path).absolute().as_uri() + ('?mode=rwc' if create else '?mode=rw')
    connection = sqlite3.connect(uri, uri=True, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    return connection


def current():
    store = _current.get()
    if store is None:
        raise NoDeviceError('기기가 정해지지 않은 채 DB를 쓰려고 했어요.')
    return store


def active():
    return _current.get() is not None


@contextmanager
def use(store):
    token = _current.set(store)
    try:
        yield store
    finally:
        _current.reset(token)


class ScopedDB:
    """Stands in for the sqlite3 connection that the agent and services import by name."""
    def __getattr__(self, name):
        return getattr(current().db, name)

    def __enter__(self):
        return current().db.__enter__()

    def __exit__(self, *exc):
        return current().db.__exit__(*exc)


class ScopedLock:
    """Stands in for DB_LOCK: each device has its own, so one person's AI answer does not hold up the others."""
    def acquire(self, *args, **options):
        return current().lock.acquire(*args, **options)

    def release(self):
        current().lock.release()

    def __enter__(self):
        return current().lock.__enter__()

    def __exit__(self, *exc):
        return current().lock.__exit__(*exc)
