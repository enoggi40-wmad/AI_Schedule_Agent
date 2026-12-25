"""Users of the beta: one folder, one DB, one lock and one chat memory each, shared by all browsers connected to it.

Which token belongs to which folder is in access.py. What a client sends is checked for its form and hashed; it never
becomes part of a path itself.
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
from services import diary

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
        self.ctx = AgentContextV26(ui_mode='streamlit', undo_mode=True, talk=True)
        self.log = []            # [{'role', 'text'}] shown in the chat
        self.turn_id = secrets.token_hex(8)  # buttons belong to the answer they came with
        self.offer_day = None    # "화면도 … 이동할까요?"
        self.link = None         # [캘린더에서 보기] under the last answer
        self.t_hint = False
        self.stopper = None      # stops the question being answered (agent/model_call.py)
        self.answered = (None, None)  # (send_id, answer) of the last sentence, for one sent twice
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


def digest(secret):
    return hashlib.sha256(secret.encode('ascii')).hexdigest()


def folders():
    return [entry for entry in ROOT.iterdir() if entry.is_dir()] if ROOT.is_dir() else []


def _folder(token):
    return ROOT / access.folder_of(token)[0]


def create():
    """A new user with an empty database. Returns the name of its folder."""
    with _lock:
        ROOT.mkdir(parents=True, exist_ok=True)
        if len(folders()) >= MAX_DEVICES:
            raise TooManyDevices
        folder = ROOT / secrets.token_hex(32)
        folder.mkdir()
        device_scope.connect(folder / 'todo.db', create=True).close()
        device = Device(folder)
        with device.active():
            connection._initialize_schema()
            for statement in diary.SCHEMA:
                device.store.db.execute(statement)
            device.store.db.commit()
        _open[folder.name] = device
    return folder.name


def find(token):
    """The device of a token and the id of this browser's connection; UnknownDevice for anything the server did not issue."""
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise UnknownDevice
    found = access.folder_of(token)
    if found is None:
        raise UnknownDevice
    folder = ROOT / found[0]
    with _lock:
        device = _open.get(folder.name)
        if device is None:
            if not (folder / 'todo.db').is_file():
                raise UnknownDevice
            device = Device(folder)
            diary.prepare(device.store)  # a device from before the diary
            _open[folder.name] = device
        return device, found[1]


def get(token):
    return find(token)[0]


def close_all():
    with _lock:
        for device in _open.values():
            with device.store.lock:
                device.store.db.close()
        _open.clear()


from api import access  # noqa: E402  (access needs this module)
