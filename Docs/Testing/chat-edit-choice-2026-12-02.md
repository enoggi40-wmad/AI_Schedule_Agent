# 채팅에서 TODO 수정 방식 선택 및 캘린더 직접 진입

2026-12-02에 사용자가 보고한 두 화면을 기준으로 확인했다. 채팅은 수정 대상이 정해지지 않았을 때만 선택지를 표시한다. 캘린더는 `agent.readers.editable_todos_on`을 직접 사용한다. 사진으로 확인되는 오류는 실행 중인 `agent.api`에 해당 이름이 없었다는 것이다. 당시 서버가 왜 그 이름을 제공하지 않았는지는 사후에 확정할 수 없다. [대화 처리](../../agent/controller.py) · [채팅 화면](../../app.py) · [캘린더](../../calendar_ui.py)

| 검증 범위 | 최종 결과 | 실행 기록 |
| --- | --- | --- |
| 채팅·캘린더 선택, 직접 탭 진입, 승인·취소, 변경 대상 재검사 | 13/13 PASS | [메모리 DB 로그](../../evaluation_pilot/results/chat-edit-choice-20261202/picker-final.log) |
| 390×844 Chrome 터치, 날짜 이동, 전체 목록 검색 화면, 승인·취소와 채팅 복귀 | 22/22 PASS | [브라우저 결과](../../evaluation_pilot/results/chat-edit-choice-20261202/mobile-final/results.json) · [선택 화면](../../evaluation_pilot/results/chat-edit-choice-20261202/mobile-final/edit-choice-390.png) |
| 기존 마감일·회차 변경 | 12/12 PASS | [마감일 회귀](../../evaluation_pilot/results/chat-edit-choice-20261202/test_deadline_adjustment.log) |
| 대화 계약 및 다중 세션 Streamlit 검사 | 55/55 및 28/28 PASS | [대화 계약](../../evaluation_pilot/results/chat-edit-choice-20261202/contracts.json) · [WebSocket](../../evaluation_pilot/results/chat-edit-choice-20261202/websocket.json) |
| 기존 평가에서 발견한 오류와 승인 전후 DB 비교 | 스크립트 PASS | [회귀 로그](../../evaluation_pilot/results/chat-edit-choice-20261202/test_evaluation_regressions.log) |

채팅 첫 화면과 단순 목록 조회에는 수정 버튼이 없다. 수정 요청 뒤 날짜를 선택하면 지정일의 TODO를, 전체 목록을 선택하면 날짜 미정인 TODO를 포함한 목록을 볼 수 있다. 캘린더 탭 직접 진입 검사는 호환 모듈에서 조회 함수 이름을 제거한 상태로 실행했다. 조회·탐색·변경 제안·취소 단계의 DB 스냅샷이 일치했고, 승인한 수정은 지정한 항목에 반영됐다. [테스트 시나리오](../../tests/test_chat_todo_picker.py) · [모바일 테스트](../../tests/test_mobile_details.cjs)

첫 실행에서 단순 목록 테스트는 픽스처를 변경하기 전의 스냅샷과 비교했고, 브라우저 테스트는 자동 스크롤 도중 두 버튼 위치를 따로 읽었다. 각각 픽스처 준비 직후의 스냅샷과 같은 프레임의 두 버튼 좌표를 사용해 재검사했다. 첫 실행도 보존했다. [초기 위젯 검사](../../evaluation_pilot/results/chat-edit-choice-20261202/picker.log) · [초기 브라우저 검사](../../evaluation_pilot/results/chat-edit-choice-20261202/mobile/results.json)

기존 노트북 Streamlit 서버를 같은 주소와 포트로 재시작했다. 13시 48분에 로컬과 휴대폰용 HTTPS 주소 모두 상태 확인 요청에 HTTP 200과 `ok`를 반환했다. 편집 시나리오는 격리된 테스트 DB에서 실행했다. 실물 iPhone의 로그인 후 화면 확인은 남아 있다. [서버 상태 기록](../../evaluation_pilot/results/chat-edit-choice-20261202/live-health.json)
