# 월간 캘린더 조회·편집 검증

## 재현 결과

격리된 SQLite에 마감이 12월 15일인 ‘졸업 작품 제작’과 같은 날 오전 9시에 시작하는 30분 회차를 등록했다. 채팅에서 `2026-12-15 TODO 수정`을 입력하면 실제 캘린더 탭에서 15일이 선택됐다. 마감을 13일로 바꾸자 미리보기에 TODO ID 6의 마감일과 회차 ID 55의 이동 전후 시각이 함께 표시됐다. 다른 날짜를 눌러 제안을 닫으면 DB는 그대로였고, 다시 제안해서 승인하자 이 두 행만 바뀌었다. [재현 및 화면 테스트](../../tests/test_chat_todo_picker.py) · [실행 로그](../../evaluation_pilot/results/calendar-edit-20261202/verified-ui.log)

다른 사례에서는 12월 11일의 두 회차 중 회차 ID 12의 시작 시각만 10:00에서 14:15로 바꿨다. 승인 후에도 TODO와 나머지 회차는 같았다. 날짜 미정 TODO를 전체 목록에서 찾아 편집하는 흐름과, 외부에서 TODO를 바꾼 뒤 이전 제안을 승인하면 변경을 중단하는 동작도 확인했다. [실행 로그](../../evaluation_pilot/results/calendar-edit-20261202/verified-ui.log)

## 회귀 검사

| 검증 | 결과 | 실행 증거 |
| --- | --- | --- |
| 캘린더·채팅·Streamlit 위젯 | 11/11 PASS | [로그](../../evaluation_pilot/results/calendar-edit-20261202/verified-ui.log) |
| 390×844 Chromium 터치 및 기존 모바일 기능 | 19/19 PASS | [판정 및 버튼 크기](../../evaluation_pilot/results/calendar-edit-20261202/mobile-touch-final/results.json) · [캘린더 화면](../../evaluation_pilot/results/calendar-edit-20261202/mobile-touch-final/calendar-390.png) |
| 두 Streamlit 세션, 조회·승인·동시 처리 | 28/28 PASS | [판정 JSON](../../evaluation_pilot/results/calendar-edit-20261202/verified-ws.json) |
| 기존 질문·답변 계약 | 55/55 PASS | [판정 JSON](../../evaluation_pilot/results/calendar-edit-20261202/contracts.json) |
| 기존 마감일 조정 | 12/12 PASS | [로그](../../evaluation_pilot/results/calendar-edit-20261202/test_deadline_adjustment.log) |
| 기존 TODO 목록 편집·삭제와 평가 오류 회귀 | 두 스크립트 PASS | [목록 편집](../../evaluation_pilot/results/calendar-edit-20261202/test_todo_list_edit.log) · [평가 회귀](../../evaluation_pilot/results/calendar-edit-20261202/test_evaluation_regressions.log) |

## 검증 범위

모바일 검사는 달력을 연 뒤 다른 날짜를 터치해 빈 목록을 확인하고 원래 날짜로 돌아와 TODO 제목 수정을 제안한 뒤 취소했다. 첫 측정에서는 Streamlit이 날짜 버튼을 모두 표시하기 전에 크기를 읽어 실패했다. 달력 아래 목록이 표시된 뒤 한 주의 버튼 일곱 개를 측정하도록 바꿨다. 최종 검사에서 버튼은 같은 줄에 약 47.7×44 CSS 픽셀로 배치됐고 취소 후 DB는 그대로였다. [중간 측정](../../evaluation_pilot/results/calendar-edit-20261202/mobile-verified/results.json) · [최종 검사](../../evaluation_pilot/results/calendar-edit-20261202/mobile-touch-final/results.json)

운영 일정에 변경을 제출하지 않았다. 노트북과 휴대폰용 기존 주소에서는 상태 확인 요청이 모두 HTTP 200으로 응답했다. 실제 사용자의 로그인 세션과 실물 iPhone에서의 최종 확인은 남아 있다.
