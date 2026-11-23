# v27.2 대화 상태 및 반복 일정 패치

## 수정 내용

- '졸업작품도 제작할거야'와 같은 프로젝트 일정 요청을 시작할 때부터 Python의 `repeat_draft`에 제목/도메인/시간 정보를 보관합니다.
- '2026년 11월 9일 부터 2026년 12월 20일 까지', '2026 11 09 ~ 2026 12 20', ISO 범위 표현을 해석합니다.
- 이미 지난 회차가 섞여 있으면 전체 요청을 폐기하지 않고, **지난 회차 제외에 대한 별도 사용자 동의**를 구합니다. 동의 후에도 DB 저장 전 최종 승인 절차를 유지합니다.
- '한 번 운동하는 데' 같은 고정 질문을 실제 작업 제목을 사용하는 질문으로 변경합니다.
- 일정 충돌 시 초안을 보존하여 새 시간을 제시하면 재시도할 수 있습니다. 기존 일정은 자동으로 이동하지 않습니다.

## 데스크탑 적용

1. Streamlit 실행 중이라면 터미널에서 `Ctrl+C`로 종료합니다.
2. 현재 프로젝트와 `data/todo.db`를 별도로 백업합니다.
3. `agent/controller.py`를 이 패키지의 파일로 교체합니다. 다른 파일은 바꿀 필요 없습니다.
4. 기존 데스크탑 가상환경에서 실행합니다.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

## 테스트

```powershell
.\.venv\Scripts\python.exe tests/test_v27_2_multiturn.py
.\.venv\Scripts\python.exe tests/test_v27_1_hotfix.py
.\.venv\Scripts\python.exe tests/test_v26_1_offline.py
.\.venv\Scripts\python.exe tests/test_v26_1_new.py
```

테스트는 임시 DB를 사용합니다. 실사용 DB를 변경하지 않습니다.

## 범위와 한계

- 이번 패치는 사용자에게서 확인된 **프로젝트 일정 다중 턴 흐름**과 날짜 범위 파싱을 우선 개선했습니다. 모든 자연어 일정 요청에 대한 완전한 범용 상태 기계는 아직 아닙니다.
- Ollama 및 실제 Windows/Streamlit 연결은 이 환경에서 직접 실행하지 못했습니다. 해당 테스트는 사용자의 PC에서 확인해야 합니다.
- JSON Schema 기반 Ollama 응답 구조화는 별도 단계로 남아 있습니다.
