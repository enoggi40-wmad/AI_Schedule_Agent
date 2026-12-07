# 하루 일정 충돌 해결 검증

사용자 사진의 대화인 “오늘 동아리 회식 일정 추가” → “오후 8시” → “2시간”을 기준으로 삼았다. 메모리 DB에 졸업 작품 제작 회차를 이틀 연속 20시에 두고, 첫날 회차만 22시로 옮긴 뒤 회식을 20~22시에 등록했다. 승인 전에는 전체 DB 스냅샷이 같았고, 승인 후에는 기존 TODO와 다음 날 회차가 그대로였다. [재현 테스트](../../tests/test_creation_conflict.py) · [최종 실행 로그](../../evaluation_pilot/results/creation-conflict-20261203/test_creation_conflict-final.log)

| 검증 범위 | 최종 결과 | 실행 근거 |
| --- | --- | --- |
| 기존 회차 이동, 새 일정 시간 변경, 승인·취소, 예외 시 롤백 | 12/12 PASS | [충돌 테스트](../../evaluation_pilot/results/creation-conflict-20261203/test_creation_conflict-final.log) |
| 터치로 회차와 가능 시각 선택, 승인 전후 DB 확인, 기존 모바일 화면 | 29/29 PASS | [390×844 Chrome 결과](../../evaluation_pilot/results/creation-conflict-20261203/mobile-final/results.json) · [충돌 선택](../../evaluation_pilot/results/creation-conflict-20261203/mobile-final/conflict-choices-390.png) · [승인 제안](../../evaluation_pilot/results/creation-conflict-20261203/mobile-final/combined-approval-390.png) |
| 기존 등록 정정·채팅 TODO 선택·마감일 조정 | 10/10, 13/13, 12/12 PASS | [등록 정정](../../evaluation_pilot/results/creation-conflict-20261203/test_registration_edit-final.log) · [TODO 선택](../../evaluation_pilot/results/creation-conflict-20261203/test_chat_todo_picker-final.log) · [마감일](../../evaluation_pilot/results/creation-conflict-20261203/test_deadline_adjustment-final.log) |
| 기존 대화 계약·다중 Streamlit 세션·평가 오류 회귀 | 55/55, 28/28, 회귀 스크립트 PASS | [대화 계약](../../evaluation_pilot/results/creation-conflict-20261203/test_question_answer_contracts-final.json) · [WebSocket](../../evaluation_pilot/results/creation-conflict-20261203/test_streamlit_system-final.json) · [평가 회귀](../../evaluation_pilot/results/creation-conflict-20261203/test_evaluation_regressions-final.log) |

고정 회차와 여러 회차가 동시에 겹칠 때는 새 일정의 시간을 선택할 수 있다. 제안한 시각은 소요 시간, 마감, 다른 회차와의 중복 및 등록된 이동 시간 검사를 거친다. 승인 전에 대상 회차나 주변 일정이 바뀌면 승인을 거부했다. 회차 이동 후 새 TODO를 넣는 시점에 SQLite 오류를 발생시켰을 때도 트랜잭션 전체가 롤백됐다. [충돌 검증 코드](../../agent/creation_conflict.py) · [격리 테스트](../../tests/test_creation_conflict.py)

첫 병렬 실행에서 기존 WebSocket 검사와 평가 회귀가 Streamlit 테스트 화면의 3초 시작 제한을 초과했다. 같은 시나리오를 순차 재실행해 통과했고 최종 코드에서도 확인했다. 휴대폰 동작은 실제 Streamlit과 Chrome 터치 에뮬레이션으로 검사했다. [첫 WebSocket 로그](../../evaluation_pilot/results/creation-conflict-20261203/websocket.log) · [첫 평가 회귀 로그](../../evaluation_pilot/results/creation-conflict-20261203/evaluation.log) · [모바일 테스트 코드](../../tests/test_mobile_details.cjs)

노트북 서버 재시작 후 11시 8분에 로컬 및 휴대폰용 HTTPS 주소의 상태 확인 요청이 모두 HTTP 200과 `ok`를 반환했다. 운영 일정에는 테스트 등록이나 이동을 실행하지 않았다. [상태 확인 기록](../../evaluation_pilot/results/creation-conflict-20261203/live-health.json)
