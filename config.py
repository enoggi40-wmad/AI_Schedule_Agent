"""Central runtime settings. Override via environment variables."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / 'data'
DATA_DIR.mkdir(parents=True, exist_ok=True)
MODEL = os.environ.get('OLLAMA_MODEL', 'qwen3:4b-instruct')
OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434/api/chat')
DB_PATH = Path(os.environ.get('TODO_AGENT_DB_PATH', str(DATA_DIR / 'todo.db')))
LOG_DIR = DATA_DIR / 'logs'
