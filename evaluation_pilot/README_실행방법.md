# AI Personal Schedule Agent | 10개 예비 비교 실험

## 목적과 비교 범위

- **내 앱**: 노트북에서 실행 중인 기존 `agent/controller.py` + `agent/actions.py` + Ollama `qwen3:4b`를 실제로 호출해 일정 등록/조회/수정/삭제 흐름을 평가합니다.
- **상용 모델 기준선**: OpenAI API의 `gpt-4.1-mini`가 **동일한 가상 일정 데이터와 대화**를 보고 의도와 대상을 올바르게 판단하는지 평가합니다. **ChatGPT 웹/앱 제품 자체의 성능 테스트는 아닙니다.**
- 두 대상 모두 사전에 작성한 정답(`pilot_cases.json`)으로 채점합니다. **상용 모델의 답변을 정답으로 삼지 않습니다.**
- 앱은 실제 테스트용 SQLite에서 승인까지 수행하며, 상용 모델은 SQLite를 변경하지 않습니다. 따라서 DB 저장 성공률은 앱만 별도로 측정합니다.

## 설치 (노트북 Windows)

1. 이 ZIP을 압축 해제하면 `evaluation_pilot` 폴더가 생깁니다.
2. 그 폴더 **전체를** `C:\Users\wj100\AI_Schedule_Agent_v27\evaluation_pilot` 위치에 복사하세요. (프로젝트 안에 넣는 방식입니다.)
3. Ollama가 실행 중이고 `ollama list`에서 `qwen3:4b`가 보이는지 확인하세요.
4. **먼저 `run_dry_run.bat`를 더블클릭**하세요. 10개 문장 목록만 보여 주고 모델이나 DB를 실행하지 않습니다.
5. **`run_local_only.bat`를 더블클릭**하면 내 앱 테스트 10개가 자동 실행됩니다.
6. OpenAI API 키가 있으면 `run_pilot.bat`를 더블클릭하세요. 키를 묻는 입력창이 나타나면 붙여넣으세요. 키는 파일에 저장되지 않습니다. **ChatGPT Plus 구독과 OpenAI API 이용료는 별개**입니다.
7. 결과는 `evaluation_pilot\results\pilot_날짜.csv`와 `.json`으로 저장됩니다. CSV는 Excel에서 열 수 있습니다.

## 안전 장치

- 실제 `data\todo.db`를 사용하지 않습니다. 환경변수 `TODO_AGENT_DB_PATH`를 프로젝트 모듈 import 전에 강제로 `evaluation_pilot\results\pilot_sandbox_날짜.sqlite3`로 설정합니다.
- 테스트 10개는 각각 동일한 가상 TODO 3개로 초기화됩니다.
- 수정/삭제 제안이 **정답과 일치할 때만** 테스트 코드가 `응`을 보내 승인합니다.
- 테스트용 DB 파일이 이미 존재하면 **실수로 덮어쓰지 않도록 중단**합니다. 다시 실행하려면 **`evaluation_pilot\results\pilot_sandbox_날짜.sqlite3`만 삭제**하세요. 실제 `data` 폴더의 DB를 삭제하지 마세요.
- GPT API로 전송되는 데이터는 **가상 일정과 실험 문장뿐**입니다. 실제 사용자 일정이나 실제 DB는 전송하지 않습니다.

## 결과 해석

- `local_pass`: 내 앱의 의도/대상/필드 판단 또는 조회 응답이 정답과 일치했는가?
- `local_db_pass`: 승인까지 수행한 **쓰기 시나리오**의 실제 테스트 DB 상태가 정답과 일치했는가? 읽기/재질문은 빈 값입니다.
- `gpt_pass`: 상용 모델이 가상 DB 문맥에서 의도/대상/필드를 올바르게 판단했는가? API를 실행하지 않았다면 빈 값입니다.
- `local_ms`와 `gpt_ms`는 **호출 구조가 달라 직접적인 모델 속도 비교로 쓰기 어렵습니다.**
- 10개 예비 테스트는 실험 도구 검증용입니다. 100개 본실험 전에 실패 사례를 확인하고 질문·채점 규칙을 다듬으세요.
- 다중 턴 케이스는 전체 대화를 하나의 시나리오로 채점합니다.

## 현재 10개 케이스

1. 날짜/시각/소요시간을 포함한 일정 등록
2. 소요시간이 빠진 등록 요청
3. TODO 목록 조회
4. 특정 날짜의 일정 조회
5. 명시적 TODO ID로 제목 변경
6. 명시적 TODO ID로 삭제
7. 특정 회차 시간 변경
8. 삭제 대상이 모호할 때 재질문
9. 이름 변경을 여러 턴으로 진행
10. 목록 조회 후 `2번 삭제해줘`

## 중요한 주의점

`pilot_compare.py`는 프로젝트의 `agent/controller.py`, `agent/actions.py`, `database/connection.py`를 그대로 사용합니다. 버전이 달라 파일 이름/함수 이름이 변경됐다면 실행 오류가 날 수 있습니다. 프로젝트 파일을 수정하지 않으므로 원본을 보호합니다. 테스트 중 `Ollama 연결 실패`가 발생하면 Ollama 서버가 켜져 있는지 확인하세요.
