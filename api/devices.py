"""Devices of the beta: a long random token for each, and behind it one folder, one DB, one lock, one chat memory.

The token is the only key to the data, so it is shown once and never stored: the folder is named after its
SHA-256. What a client sends is checked for its form and hashed; it never becomes part of a path itself.
"""
from contextlib import contextmanager
import hashlib
import os
import re
import secrets
import threading

from config import DATA_DIR
from database import connection, device_scope
from agent.actions import AgentContextV26

ROOT = DATA_DIR / 'devices'
MAX_DEVICES = int(os.environ.get('TODO_AGENT_MAX_DEVICES', '50'))
_TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')  # secrets.token_urlsafe(32)
_open = {}
_lock = threading.Lock()


class UnknownDevice(Exception):
    pass


class TooManyDevices(Exception):
    pass


class DeviceBusy(Exception):
    pass


class Device:
    def __init__(self, folder):
        self.store = device_scope.DeviceStore(folder)
        self.reset_chat()

    def reset_chat(self):
        """A new conversation. In memory only: a server restart also clears it."""
        self.ctx = AgentContextV26(ui_mode='streamlit', undo_mode=True)
        self.log = []            # [{'role', 'text'}] shown in the chat
        self.turn_id = secrets.token_hex(8)  # buttons belong to the answer they came with
        self.offer_day = None    # "화면도 … 이동할까요?"
        self.link = None         # [캘린더에서 보기] under the last answer
        self.t_hint = False
        self.proposal = None     # (id, ctx): a direct edit waiting for 승인

    @contextmanager
    def active(self, wait=10):
        """Work on this device's data: its lock is held and db means its database."""
        if not self.store.lock.acquire(timeout=wait):
            raise DeviceBusy
        try:
            with device_scope.use(self.store):
                try:
                    yield self
                finally:
                    if self.store.db.in_transaction:  # an unexpected error halfway: keep nothing of it
                        self.store.db.rollback()
        finally:
            self.store.lock.release()


def _folder(token):
    return ROOT / hashlib.sha256(token.encode('ascii')).hexdigest()


def create():
    """A new device with an empty database. Returns its token, which cannot be shown again."""
    with _lock:
        ROOT.mkdir(parents=True, exist_ok=True)
        if sum(1 for _ in ROOT.iterdir()) >= MAX_DEVICES:
            raise TooManyDevices
        token = secrets.token_urlsafe(32)
        folder = _folder(token)
        folder.mkdir()
        device_scope.connect(folder / 'todo.db', create=True).close()
        device = Device(folder)
        with device.active():
            connection._initialize_schema()
        _open[folder.name] = device
    return token


def get(token):
    """The device of a token; UnknownDevice for anything the server did not issue."""
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise UnknownDevice
    folder = _folder(token)
    with _lock:
        device = _open.get(folder.name)
        if device is None:
            if not (folder / 'todo.db').is_file():
                raise UnknownDevice
            device = _open[folder.name] = Device(folder)
        return device


def close_all():
    with _lock:
        for device in _open.values():
            with device.store.lock:
                device.store.db.close()
        _open.clear()
