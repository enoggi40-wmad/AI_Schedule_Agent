# AI Personal Schedule Agent v27 (1단계: 구조 리팩터링)

## 목표와 범위

기존 v26.1 기능을 최대한 유지하면서 3,400줄 규모 단일 Python 파일을 여러 모듈로 분리했습니다.
**JSON Schema 기반 해석 및 대화 상태 로직 개선은 아직 적용하지 않았습니다.**

## 프로젝트 구성

- `app.py`: Streamlit 웹 UI 실행 진입점
- `config.py`: Ollama 모델/URL, DB 경로 등 환경 설정
- `database/connection.py`: SQLite 연결 및 기존 스키마/호환 마이그레이션
- `services/legacy.py`: 기존 TODO 메뉴, 일정 생성/추천 및 Quest 로직 (추가 분리 예정)
- `services/calendar.py`: 브라우저 HTML 캘린더 생성
- `agent/readers.py`: 검증, 조회, 날짜·시간 처리
- `agent/actions.py`: 변경안 작성, 승인, DB 변경/검증
- `agent/controller.py`: Ollama 도구 스키마와 대화 제어
- `agent/api.py`: 기존 UI/테스트를 위한 통합 접근 지점
- `cli.py`: 기존 콘솔 메뉴
- `tests/`: v26.1 회귀 테스트
- `prompts/`: 2단계에서 Markdown 프롬프트 분리 예정
- `data/`: SQLite 및 생성된 캘린더/로그 (개인 데이터 미포함)

- [개발 요약](Docs/DEVELOPMENT_LOG.md)에서 날짜별 주요 성과와 상세 기록을 확인할 수 있습니다. 문서 작성 규칙은 [AGENTS.md](AGENTS.md)에 있습니다.

## Windows 설치 및 실행

서버 PC에서 [Start_Server.bat](Start_Server.bat)을 더블클릭하면 `git pull` 후 같은 폴더의 `app.py`가 `http://127.0.0.1:8506`에서 실행된다. 브라우저는 자동으로 열리지 않으며, `.streamlit/secrets.toml`에 12자 이상의 `app_password`가 있어야 로그인할 수 있다. Python과 Streamlit이 설치된 환경이 필요하다.

AI 채팅에서 기존 TODO 이름을 지정해 “프로젝트 제출에 기획, 개발, 테스트, 보고서 작성 추가해줘”라고 입력하고 **승인**을 누른다. 이어 “그중 기획이랑 개발 완료해줘”를 승인하면 Quest Log에 **2/4 · 50%**가 표시된다. “프로젝트 제출 노트: 발표 전에 자료 확인”도 승인 후 저장된다. 해당 날짜에 회차가 없는 TODO는 Quest Log의 **다른 TODO 확인**에서 선택할 수 있다.

1. 기존 v26.1 프로젝트와 `todo.db`를 먼저 별도 백업합니다.
2. 이 압축을 새 폴더에 풉니다.
3. 기존 데이터를 유지하려면 **기존 `todo.db` 파일을 `data/todo.db`에 복사**합니다. 원본을 이동하지 마세요.
4. VS Code 터미널에서 다음 명령을 실행합니다.

```powershell
python -m pip install -r requirements.txt
ollama list
streamlit run app.py
```

기본 모델은 `qwen3:4b-instruct`입니다. 다른 모델을 쓰려면 PowerShell에서 ` $env:OLLAMA_MODEL="모델명" `을 지정하세요.
기본 DB 경로는 `data/todo.db`이고, `TODO_AGENT_DB_PATH` 환경 변수로 변경할 수 있습니다.

콘솔 버전은 `python cli.py`로 실행합니다.

## 테스트

```powershell
python tests/test_v26_1_offline.py
python tests/test_v26_1_new.py
```

테스트는 임시 SQLite DB를 사용합니다. 실제 `data/todo.db`를 테스트 대상으로 사용하지 않습니다.

## 다음 단계

1. `services/legacy.py`에서 CLI 입력 로직과 서비스 로직 추가 분리
2. 프롬프트를 `prompts/*.md`로 분리하고 Ollama JSON Schema 출력 도입
3. 대화 상태 안정화, 중복 질문/JSON 노출 방지, 충돌 해결 대화 개선
4. 실제 Ollama/Windows 환경 통합 검증

> 기존 DB 스키마를 그대로 유지합니다. 실제 데이터는 이 ZIP에 포함하지 않습니다.


## v27.1 hotfix (2026-11-09)

- Streamlit calendar navigation now uses `_requested_page` before the `active_page` radio widget is created.
- A clear date + task name + new start time edit looks up the actual session in SQLite, previews the change, and waits for approval.
- Multiple matching sessions are never silently selected. The existing collision and fixed-session checks remain enabled.
- These fixes do not change the database schema. Keep a backup of `data/todo.db` before replacing project files.
