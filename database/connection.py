"""SQLite connection, schema and backward-compatible migrations (v26.1).

Note: importing this module initializes the configured database.
Set TODO_AGENT_DB_PATH before importing it.
"""
import os
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from config import MODEL, OLLAMA_URL, DB_PATH, DATA_DIR
from database import device_scope

# Beta 1단계: the web API (api/) serves many devices, each with its own DB file. There, db and DB_LOCK mean
# "the device of this request", no DB is opened on import, and using them without a device is an error.
API_MODE = os.environ.get('TODO_AGENT_API') == '1'


def _clock_offset():
    """12-18: TODO_AGENT_NOW='2026-12-16T10:00' starts the clock there (measure runs on a test DB only)."""
    fixed = os.environ.get('TODO_AGENT_NOW')
    if not fixed or not os.environ.get('TODO_AGENT_DB_PATH'):
        return timedelta(0)
    start = datetime.fromisoformat(fixed).replace(tzinfo=timezone(timedelta(hours=9)))
    return start - datetime.now(timezone(timedelta(hours=9)))


_OFFSET = _clock_offset()


def korea_now():
    # Windows에서도 tzdata 설치 없이 한국 표준시 사용
    return datetime.now(timezone(timedelta(hours=9))) + _OFFSET

if not API_MODE:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
DB_LOCK = device_scope.ScopedLock() if API_MODE else threading.RLock()
# The installed app must never rewrite user schedules just by importing this module.
# Keep bootstrapping for new installations and isolated test databases.
_existing_app_db = not API_MODE and DB_PATH.absolute() == (DATA_DIR / 'todo.db').absolute() and DB_PATH.is_file()
if API_MODE:
    db = device_scope.ScopedDB()
elif _existing_app_db:
    db = sqlite3.connect(DB_PATH.absolute().as_uri() + '?mode=rw', uri=True, check_same_thread=False)
else:
    db = sqlite3.connect(DB_PATH, check_same_thread=False)
if not API_MODE:
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')


def _initialize_schema():
    db.execute('''CREATE TABLE IF NOT EXISTS todo (
     id INTEGER PRIMARY KEY, title TEXT, content TEXT, domain TEXT, deadline TEXT,
     periodicity TEXT, rhythm TEXT, progress TEXT, complexity TEXT,
     detail INTEGER, subtasks TEXT, notes TEXT, energy TEXT, minutes INTEGER,
     project TEXT, storage TEXT, canceled INTEGER DEFAULT 0
    )''')
    # 기존 todo.db를 그대로 사용하면서 새로운 장소/시간 컬럼만 추가한다.
    existing_columns = {row['name'] for row in db.execute('PRAGMA table_info(todo)')}
    for column in ('location', 'start_time', 'deadline_time', 'schedule_date', 'fixed'):
        if column not in existing_columns:
            db.execute(f"ALTER TABLE todo ADD COLUMN {column} TEXT DEFAULT ''")
    db.execute('''CREATE TABLE IF NOT EXISTS travel_times (
     origin TEXT NOT NULL, destination TEXT NOT NULL, minutes INTEGER NOT NULL,
     PRIMARY KEY (origin, destination)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS work_sessions (
     id INTEGER PRIMARY KEY AUTOINCREMENT,
     todo_id INTEGER NOT NULL,
     work_date TEXT NOT NULL,
     start_time TEXT NOT NULL,
     minutes INTEGER NOT NULL,
     location TEXT DEFAULT '',
     FOREIGN KEY(todo_id) REFERENCES todo(id)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS selected_pattern_dates (
     todo_id INTEGER NOT NULL, work_date TEXT NOT NULL,
     PRIMARY KEY(todo_id,work_date),
     FOREIGN KEY(todo_id) REFERENCES todo(id)
    )''')
    session_columns = {row['name'] for row in db.execute('PRAGMA table_info(work_sessions)')}
    if 'fixed' not in session_columns:
        db.execute('ALTER TABLE work_sessions ADD COLUMN fixed INTEGER DEFAULT 0')
    # v15: 기존 DB 보존, 수행 패턴에 따라 단일 시간 필드를 사용
    existing_columns = {row['name'] for row in db.execute('PRAGMA table_info(todo)')}
    for column, sql_type, default in (
        ('work_pattern', 'TEXT', "'AI 자동 분배'"),
        ('daily_minutes', 'INTEGER', '0'),
        ('weekly_count', 'INTEGER', '0'),
        ('pattern_weekdays', 'TEXT', "''"),
        ('duration_mode', 'TEXT', "'total'"),
    ):
        if column not in existing_columns:
            db.execute(f'ALTER TABLE todo ADD COLUMN {column} {sql_type} DEFAULT {default}')
    # 기존 rhythm에 '매일'이 적힌 경우, 반복 주기는 건드리지 않고 수행 패턴으로만 이전
    # 기존 minutes는 전체 예상 시간으로 유지하여 과거 데이터 의미가 임의로 바뀌지 않도록 한다.
    for row in db.execute("SELECT id, rhythm, periodicity, work_pattern FROM todo").fetchall():
        if row['rhythm'] and '매일' in row['rhythm'] and row['periodicity'] == '일회성' and row['work_pattern'] == 'AI 자동 분배':
            db.execute("UPDATE todo SET work_pattern='매일' WHERE id=?", (row['id'],))
    # v15 데이터 정규화: 반복 수행 패턴은 daily_minutes를 유일한 시간 기준으로 사용.
    # v14에서 이미 daily_minutes에 값이 저장되어 있으면 그 값을 보존한다.
    # 과거 total 모드의 반복 수행 패턴은 기존 minutes를 초기 하루 목표로 이전한다.
    for row in db.execute("SELECT id, work_pattern, duration_mode, minutes, daily_minutes FROM todo").fetchall():
        pattern = row['work_pattern'] or 'AI 자동 분배'
        daily_pattern = pattern in ('매일', '특정 요일', '주 N회')
        desired_mode = 'daily' if daily_pattern else 'total'
        if pattern == '직접 지정':
            desired_mode = 'session'
        if daily_pattern:
            current = int(row['daily_minutes'] or 0)
            if current <= 0:
                current = max(1, int(row['minutes'] or 60))
            db.execute("UPDATE todo SET daily_minutes=?, duration_mode='daily' WHERE id=?", (current, row['id']))
        elif row['duration_mode'] != desired_mode:
            db.execute('UPDATE todo SET duration_mode=? WHERE id=?', (desired_mode, row['id']))
    db.commit()


if not _existing_app_db and not API_MODE:  # api/devices.py makes each new device its tables
    _initialize_schema()


DOMAINS = ('Class Study', 'Careers', 'Lifestyle', 'Relationship')
# 겹치는 일정의 도메인 우선순위 (숫자가 작을수록 중요)
DOMAIN_PRIORITY = {'Class Study': 0, 'Careers': 1, 'Relationship': 2, 'Lifestyle': 3}

def priority(item):
    return DOMAIN_PRIORITY.get(item['domain'], 4)

STATES = ('미진행', '진행 중', '완료')
PATTERNS = ('매일', '특정 요일', '주 N회', 'AI 자동 분배', '직접 지정')
WEEKDAY_NAMES = '월화수목금토일'
