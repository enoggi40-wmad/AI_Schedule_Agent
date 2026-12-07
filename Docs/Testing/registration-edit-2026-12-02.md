# 새 TODO 등록 초안 정정 검증

기존 등록 제안에서 속성을 하나씩 바꾸고, 마지막에 승인하거나 취소하는 흐름을 검증했다. 모든 DB 변경 시나리오는 메모리 DB 또는 임시 SQLite 파일에서 실행했다. 이 정정 흐름은 모델 호출 없이 동작한다. [대화·위젯 테스트](../../tests/test_registration_edit.py) · [모바일 테스트](../../tests/test_mobile_details.cjs)

| 검증 범위 | 결과 | 실행 증거 |
| --- | --- | --- |
| 등록 초안 정정, 승인, 취소, 재승인, 작업 전환, 충돌 | 10/10 PASS | [최종 로그](../../evaluation_pilot/results/registration-edit-20261202/verified.log) |
| 390×844 Chrome에서 승인·정정·취소 한 줄 배치, 두 번 정정 후 취소, 기존 화면 | 25/25 PASS | [브라우저 결과](../../evaluation_pilot/results/registration-edit-20261202/mobile-verified/results.json) · [정정 화면](../../evaluation_pilot/results/registration-edit-20261202/mobile-verified/creation-revised-390.png) |
| 기존 대화 계약과 Streamlit 다중 세션 | 55/55 및 28/28 PASS | [대화 계약](../../evaluation_pilot/results/registration-edit-20261202/contracts-verified.json) · [WebSocket 결과](../../evaluation_pilot/results/registration-edit-20261202/websocket-verified.json) |
| 기존 채팅·캘린더, 마감일 조정, 평가 오류 회귀 | 13/13, 12/12 및 회귀 스크립트 PASS | [캘린더](../../evaluation_pilot/results/registration-edit-20261202/picker-verified.log) · [마감일](../../evaluation_pilot/results/registration-edit-20261202/deadline.log) · [평가 회귀](../../evaluation_pilot/results/registration-edit-20261202/evaluation-verified.log) |
| 스크립트 기반 상태 전환 | 13 PASS, 0 FAIL, 1 REVIEW | [이번 실행](../../evaluation_pilot/results/state_transitions_scripted_20261202_143607_988220.json) · [이전 실행](../../evaluation_pilot/results/state_transitions_scripted_20261201_184500_178484.json) |

일회성 등록의 11개 속성은 제목, 분류, 수행 날짜, 시작 시각, 소요 시간, 마감일, 마감 시각, 장소, 프로젝트, 내용, 고정 여부다. 각 정정 후 제안의 인수 전체를 비교했다. 시작 시각과 소요 시간이 포함된 내용을 입력해도 일정 좌표를 유지했다. 시간 미정 TODO에 수행 날짜를 추가했을 때는 회차를 만드는 데 필요한 시각·소요 시간만 추가로 물었다. 반복 TODO에서는 종료일을 정정한 뒤 승인한 날짜에만 회차가 생겼다. [검증 코드](../../tests/test_registration_edit.py)

초기 테스트의 두 입력을 기존 대화 흐름에 맞추는 과정에서 시간 미정 선택이 후속 분류 답변까지 유지되지 않는 문제를 확인했다. 추가한 충돌 검사에서는 진행 상태가 NULL인 기존 TODO에 속한 회차가 승인 검증에서 누락됐다. 미입력 상태도 충돌 검사에 포함한 후에는 승인 요청을 거부하고 기존 한 회차만 남았다. [초기 실행](../../evaluation_pilot/results/registration-edit-20261202/targeted-initial.log) · [시간 미정 수집](../../evaluation_pilot/results/registration-edit-20261202/targeted.log) · [충돌 재현](../../evaluation_pilot/results/registration-edit-20261202/targeted-final.log) · [최종 결과](../../evaluation_pilot/results/registration-edit-20261202/verified.log)

상태 전환 S06은 무관한 발화에 대한 응답을 사람이 검토하도록 시나리오에 지정돼 있다. 이번 실행과 이전 실행 모두 자동 검사에 실패한 턴은 없으며 기존 REVIEW를 유지했다. [판정 코드](../../tests/test_state_transitions.py)

14시 38분에 재시작한 노트북 서버와 휴대폰용 HTTPS 주소에서 상태 확인 응답 HTTP 200과 `ok`를 확인했다. 실제 휴대폰의 로그인 후 편집 화면은 별도로 확인할 수 있다. [서버 확인 기록](../../evaluation_pilot/results/registration-edit-20261202/live-health.json)
