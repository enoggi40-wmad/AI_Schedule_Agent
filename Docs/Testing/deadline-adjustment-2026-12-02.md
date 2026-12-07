# TODO 마감일과 수행 회차 조정 검증

## 재현과 결과

기존 채팅과 TODO 목록은 마감일을 바꿀 때 기존 회차의 종료 시각부터 검사했다. 한 회차라도 마감을 넘으면 예외가 발생해 승인할 제안이 생기지 않았다. 따라서 후속 요청 “너가 조정해줘”에 연결할 회차 이동 계획도 없었다.

2026-12-02 정오를 기준으로 메모리 SQLite에 마감이 12월 15일인 ‘졸업작품제작’과 별도 ‘면담’을 등록했다. 마감일을 13일로 변경하는 제안을 생성하고 승인 전후 두 테이블의 모든 열을 비교했다. [재현 테스트](../../tests/test_deadline_adjustment.py) · [최종 실행 로그](../../evaluation_pilot/results/deadline-adjustment-20261202/all-final.log)

| 테스트 일정 | 승인 전 | 승인 후 |
| --- | --- | --- |
| 졸업작품제작 마감일 | 12월 15일 | 12월 13일 |
| 수행 회차 10 | 12월 11일 10:00, 60분 | 그대로 |
| 수행 회차 11 | 12월 14일 10:00, 60분 | 12월 12일 10:00, 60분 |
| 수행 회차 12 | 12월 15일 10:00, 60분 | 12월 13일 11:30, 60분 |
| 면담 회차 20 | 12월 13일 10:00~11:00 | 그대로 |

면담 장소에서 작업실로 가는 시간은 30분으로 설정했다. 승인 후에도 회차 ID, 소요 시간, 장소, 노트와 세부 할 일이 보존됐다. [화면 실행 로그](../../evaluation_pilot/results/deadline-adjustment-20261202/streamlit.log)

## 실행 결과

- 신규 테스트 12/12 PASS. 날짜를 묻고 답하는 채팅, 일자만 지정하는 입력, 기존·신규 날짜를 한 번에 말하는 입력, 대상 이름의 중복, 조사처럼 끝나는 제목, 마감 시각 준수, 이동이 필요 없는 마감 연장, 고정·이미 시작한 회차와 빈 시간 부족, 취소·중복 승인, 승인 대기 중 충돌·회차 추가, 저장 중 오류의 전체 롤백을 검증했다. [최종 실행 로그](../../evaluation_pilot/results/deadline-adjustment-20261202/all-final.log)
- 첫 실행에서는 “12월 15일에서 13일로 앞당겨 줘”가 역순 조회 기간 오류로 실패했다. 명시적인 마감 변경 요청을 기간 조회보다 먼저 처리한 뒤 같은 입력이 통과했다. [첫 실행](../../evaluation_pilot/results/deadline-adjustment-20261202/chat-safety.log) · [재실행](../../evaluation_pilot/results/deadline-adjustment-20261202/chat-safety-final.log)
- Streamlit AppTest에서 실제 채팅 입력과 취소 버튼, TODO 목록의 날짜 입력·저장·취소·승인 버튼을 조작했다. 날짜 변경은 명시적인 로컬 처리 경로에서 수행했다. 휴대폰의 운영 세션과 Ollama 모델 평가는 이번 검증 범위 밖이다. [화면 실행 로그](../../evaluation_pilot/results/deadline-adjustment-20261202/streamlit.log)
- 기존 질문·답변 계약 55/55 PASS(249턴). 승인 범위, 조회한 회차 참조, TODO 목록 편집·삭제, 평가 회귀, 세부 할 일·노트, 등록 후 추가 질문 스크립트도 모두 PASS였다. [55개 판정](../../evaluation_pilot/results/deadline-adjustment-20261202/test_question_answer_contracts.log) · [승인 범위](../../evaluation_pilot/results/deadline-adjustment-20261202/test_proposal_scope.log) · [조회 참조](../../evaluation_pilot/results/deadline-adjustment-20261202/test_title_and_session_reference.log) · [목록](../../evaluation_pilot/results/deadline-adjustment-20261202/test_todo_list_edit.log) · [평가 회귀](../../evaluation_pilot/results/deadline-adjustment-20261202/test_evaluation_regressions.log) · [세부 항목](../../evaluation_pilot/results/deadline-adjustment-20261202/test_todo_details-final.log) · [등록 후 질문](../../evaluation_pilot/results/deadline-adjustment-20261202/test_todo_detail_offer-final.log)
