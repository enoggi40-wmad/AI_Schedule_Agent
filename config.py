"""Central runtime settings. Override via environment variables."""
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
# 12-18: a second app for 우진님's junior runs the same code with AI_SCHEDULE_INSTANCE set (Start_Hubae_Server.bat):
# its own data folder (DB, logs), port and public address. No password, like 우진님's app (우진님: 종강 전에는 로그인 창 없음).
INSTANCE = re.sub(r'[^a-z0-9_-]', '', os.environ.get('AI_SCHEDULE_INSTANCE', '').strip().lower())
INSTANCES = {'': {'port': 8506, 'https': 443}, 'hubae': {'port': 8507, 'https': 8443}}
if INSTANCE not in INSTANCES:
    raise SystemExit(f'알 수 없는 AI_SCHEDULE_INSTANCE: {INSTANCE}')
PORT = INSTANCES[INSTANCE]['port']
HTTPS_PORT = INSTANCES[INSTANCE]['https']
DATA_DIR = ROOT / 'data' / INSTANCE if INSTANCE else ROOT / 'data'
DATA_DIR.mkdir(parents=True, exist_ok=True)
MODEL = os.environ.get('OLLAMA_MODEL', 'qwen3:4b-instruct')
OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434/api/chat')
DB_PATH = Path(os.environ.get('TODO_AGENT_DB_PATH', str(DATA_DIR / 'todo.db')))
LOG_DIR = DATA_DIR / 'logs'
