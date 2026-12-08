# AI Personal Schedule Agent — 노트북용 통합본 (v27 + 최신 일정 수정 패치)

이 압축파일은 **v27.2 전체 프로젝트**에 가장 최근 수정된 `agent/controller.py`와 `agent/actions.py`를 적용한 통합본입니다.

## 포함된 수정
- 자연어 반복 일정 등록: 제목/분류/기간/매일 여부/시작 시간/소요 시간 순차 수집
- 지난 날짜가 포함된 반복 일정: 지난 회차 제외 여부 확인 후 미래 회차만 등록 제안
- 반복 일정 시작 시간 일괄 수정 및 실제 DB 조회
- 기존 일정과 충돌하면 어느 일정을 옮길지 확인하고, 필요하면 여러 회차를 한 번에 변경 제안
- 승인 전에 실제 DB를 변경하지 않으며, 승인 직전 충돌 및 변경 대상 재검증
- Ollama가 도구를 호출하지 않은 경우 일정 변경을 완료했다고 잘못 안내하는 응답 방지

## Windows 노트북에서 처음 실행하기

1. 압축을 풀고 `AI_Schedule_Agent_v27` 폴더를 VS Code로 엽니다.
2. PowerShell 터미널에서 다음을 실행합니다.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3:4b-instruct
.\.venv\Scripts\python.exe -m streamlit run app.py
```

`ollama` 명령이 없으면 Ollama를 별도로 설치한 후 실행하세요. 설치된 Python 환경에 따라 `py` 대신 `python`을 사용할 수 있습니다.

## 기존 일정 데이터를 가져오려면

- **기존 프로젝트의 `data/todo.db`를 먼저 백업**하세요.
- 이 압축파일에는 개인 일정 DB가 **포함되어 있지 않습니다**.
- 기존 DB를 유지하려면 노트북에 있던 `todo.db` 또는 PC에서 복사한 `todo.db`를 이 폴더의 `data/todo.db`로 복사한 후 앱을 실행하세요.
- 데이터가 없으면 새 빈 DB가 만들어집니다. 새 DB가 보인다고 기존 데이터가 삭제된 것은 아닙니다.
- 다른 DB 경로를 사용하려면 `TODO_AGENT_DB_PATH` 환경변수로 지정할 수 있습니다.

## 오프라인 코드 테스트

아래 테스트는 Ollama 없이 각각 별도의 임시 DB에서 실행됩니다.

```powershell
.\.venv\Scripts\python.exe tests\test_v26_1_offline.py
.\.venv\Scripts\python.exe tests\test_v26_1_new.py
.\.venv\Scripts\python.exe tests\test_v27_1_hotfix.py
.\.venv\Scripts\python.exe tests\test_v27_2_multiturn.py
.\.venv\Scripts\python.exe tests\test_latest_bundle.py
```

## 유의사항

- 실제 사용자 DB에서의 전체 통합 테스트는 별도로 필요합니다.
- 자연어 입력의 모든 변형을 지원하는 것은 아닙니다. 일정 대상이 모호하면 추가 질문하거나 작업을 중단하도록 설계했습니다.
- 최초 개발 계획서의 Subtasks/Notes 자연어 완전 관리, 모든 종류의 반복 규칙 등은 아직 추후 구현 범위입니다.
- `data/todo_calendar.html`은 실행 중 다시 생성되는 출력 파일로, 이 배포본에서 제외했습니다.
