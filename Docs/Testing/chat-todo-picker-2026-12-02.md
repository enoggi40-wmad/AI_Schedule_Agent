# AI 채팅 날짜별 TODO 선택 검증

| 검증 범위 | 결과 | 실행 근거 |
| --- | --- | --- |
| 채팅·날짜 조회와 Streamlit 위젯 | 8/8 PASS | [실행 로그](../../evaluation_pilot/results/chat-todo-picker-20261202/test_chat_todo_picker.log) |
| 모바일 브라우저 | 390×844, 17/17 PASS | [검사 결과](../../evaluation_pilot/results/chat-todo-picker-20261202/mobile/results.json) · [날짜별 선택 화면](../../evaluation_pilot/results/chat-todo-picker-20261202/mobile/edit-picker-390.png) |
| 기존 마감일·회차 승인 | 12/12 PASS | [회귀 로그](../../evaluation_pilot/results/chat-todo-picker-20261202/test_deadline_adjustment.log) |
| 기존 질문·답변 계약 | 55/55 PASS, 249턴 | [판정 JSON](../../evaluation_pilot/results/chat-todo-picker-20261202/question-contracts.json) |
| 기존 평가 오류 회귀 스크립트 | PASS | [실행 로그](../../evaluation_pilot/results/chat-todo-picker-20261202/test_evaluation_regressions.log) |

합성 데이터에서 “아니 Todo목록 보여줘봐봐 → 수정할거야 → 2026-12-11 → 2번 → 마감일 → 2026-12-13 → 승인”을 재현했다. 제목이 같은 TODO ID 6과 9가 있었고 2번은 ID 9였다. 승인 전 DB는 같았고 승인 후 ID 9의 마감만 변경됐다. 실제 회차 ID 6은 다른 TODO 소속으로 유지됐다. [테스트 코드](../../tests/test_chat_todo_picker.py)

조회 경계에는 기간 중간 날짜, 마감일, 선택 수행일, 자정을 넘는 회차, 정확히 자정에 끝나는 회차, 완결·취소 항목을 포함했다. 회차가 여러 개인 TODO는 한 번만 표시됐다. 잘못된 날짜와 빈 결과 뒤에 날짜를 다시 입력할 수 있었고, 조회 후 수행일이 바뀐 TODO를 고르면 목록을 새로 표시했다. [대화 검사 로그](../../evaluation_pilot/results/chat-todo-picker-20261202/controller.log)

Streamlit AppTest에서 날짜·TODO·필드·새 마감일 버튼을 조작하고 승인 이후의 SQLite 값을 검사했다. 별도의 로컬 Streamlit 서버와 합성 SQLite 파일을 사용한 Chromium 테스트에서는 실제 터치 이벤트로 날짜·대상·제목을 선택하고 변경 제안을 취소했다. 긴 제목 버튼은 390px 안에서 줄바꿈됐다. 운영 DB와 실물 휴대폰에 테스트 데이터를 입력하지 않았다. [브라우저 테스트 코드](../../tests/test_mobile_details.cjs)
