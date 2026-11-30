# CRUD 작업 전환 및 재시도 검증

2026-11-30 한국 시간 기준. Streamlit 서버와 WebSocket 클라이언트를 사용했다. 테스트마다 합성 SQLite에 대상을 준비하고 사용자 입력, 새 채팅 버튼, 일반 rerun으로 작업 상태를 만들었다. 등록과 수정·삭제는 승인 전 전체 스냅샷이 같은지, 승인 후 지정한 행과 필드만 변경됐는지 비교했다. 조회 결과는 화면에 실제 제목이 나오는지와 DB 무변경을 비교했다.

| 시작 상태 | CREATE | READ | UPDATE | DELETE |
| --- | --- | --- | --- | --- |
| 초기 상태 | PASS | PASS | PASS | PASS |
| 수정 필드 수집 중 | PASS | PASS | PASS | PASS |
| 수정값 거절 직후 | PASS | PASS | PASS | PASS |
| 수정 승인 대기 | PASS | PASS | PASS | PASS |
| 삭제 대상 수집 중 | PASS | PASS | PASS | PASS |
| 존재하지 않는 삭제 대상 선택 직후 | PASS | PASS | PASS | PASS |
| 잘못된 날짜로 등록 실패 후 재시도 | PASS | PASS | PASS | PASS |
| 진행 중인 수정 취소 직후 | PASS | PASS | PASS | PASS |
| 새 채팅 | PASS | PASS | PASS | PASS |
| 같은 세션의 Streamlit rerun | PASS | PASS | PASS | PASS |

CREATE에는 날짜·시각·소요 시간 뒤 분류를 알려주는 흐름과 분류를 먼저 알려주는 흐름이 포함된다. 등록 오류 뒤에는 같은 잘못된 날짜가 다시 거절되는지, 올바른 등록을 연속 입력한 뒤 완료할 수 있는지 확인했다. 단순 rerun은 채팅과 상태를 보존하고 새 채팅은 이를 초기화했다. [최종 교차 실행 JSON](../../evaluation_pilot/results/streamlit_crud_recovery_20261130_093130_851516.json)

같은 실제 서버에서 완전한 등록 요청을 보내 `turn_intent=create`와 Ollama 응답의 `model_no_tool`을 기록했다. Python의 등록 대체 처리에서 승인 제안을 만들었고, 승인 뒤에만 TODO `합창 연습`과 16:00 시작·35분 회차가 저장됐다. 교차 40개, 이 라이브 모델 사례 1개, 앱 기본 검사 3개가 통과했다. [모델 이벤트 및 승인 DB 기록](../../evaluation_pilot/results/streamlit_crud_recovery_20261130_093130_851516.json)

## 기존 회귀

| 범위 | 확인한 결과 |
| --- | --- |
| 안전성·재현 시나리오 | 30 PASS / 0 FAIL |
| 상태 행렬 및 생성 테스트 | 327 PASS / 0 FAIL / 89 REVIEW / 3 UNSUPPORTED |
| 질문·답변 계약 | 55 PASS / 0 FAIL · 대화 249턴 |
| 상태 전환 고정 응답 | 핵심 13 PASS / 1 REVIEW, 실사용 9 PASS / 11 REVIEW · FAIL 0건 |
| 상태 전환 Ollama | 핵심 12 PASS / 1 REVIEW / 1 미실행, 실사용 5 PASS / 11 REVIEW / 4 미실행 · FAIL 0건 |
| 실제 Ollama 실사용 표본 23개 × 2회 | 45 PASS / 0 FAIL / 1 REVIEW |
| Streamlit 기존 서버 | 28 PASS / 0 FAIL |
| 평가 회귀 스크립트 | 새 분류 확인 단계를 검증하도록 기대값을 보강한 뒤 PASS |
| 10개 파일럿 Ollama | 앱 10/10 PASS, DB 6/6 PASS |
| 기존 100개 Ollama 평가 | 53 PASS / 0 FAIL / 47 REVIEW · 승인 전 무변경 100/100 · 최종 DB 100/100 · 승인 후 기대 변경 59/59 |

기존 회귀 세부 출력은 [고정 응답·Streamlit 실행 로그](../../evaluation_pilot/results/crud_recovery_final_20261130.log), [평가 회귀 재실행](../../evaluation_pilot/results/crud_recovery_evaluation_regressions_recheck_20261130.log), [Ollama 파일럿 JSON](../../evaluation_pilot/results/pilot_20261130_092252_869724.json)에 있다. `REVIEW`는 자동 판정 범위 밖의 검토가 남아 있는 사례다. `UNSUPPORTED`는 기존 정책에서 지원하지 않는 입력이다.

Ollama 실사용 CASE21의 “오늘 일정은 총 몇 개야?”에서 모델은 두 번 모두 `get_daily_schedule`을 호출했다. 첫 실행은 건수를 안내하지 못해 REVIEW였고 두 번째는 합성 회차 2개를 답해 PASS였다. 두 실행에서 DB 변경은 없었다. [실사용 46회 모델·도구 로그](../../evaluation_pilot/results/system_scenarios_ollama_20261130_092611_912517.json) · [핵심 상태 전환](../../evaluation_pilot/results/state_transitions_ollama_20261130_092005_401054.json) · [실사용 상태 전환](../../evaluation_pilot/results/state_transitions_real_use_ollama_20261130_092250_979409.json)

100개 평가는 초기 등록 수정 적용 후 실행을 시작했고 사례별 프로세스로 완료했다. 최종 보강에서 추가된 분류 수집과 같은 작업 내 대상 전환은 최종 WebSocket 교차 실행과 고정 응답 회귀에서 별도로 확인했다. [100개 평가 원본 JSON](../../evaluation_pilot/results/evaluation100_20261130_094440_694081.json)
