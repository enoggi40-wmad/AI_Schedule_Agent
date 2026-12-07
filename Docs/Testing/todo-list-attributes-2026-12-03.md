# TODO 목록의 속성 정정 검증

저장된 TODO를 펼친 뒤 기본 정보와 추가 속성을 편집하거나, 수행 일정에서 날짜·시각을 확인해 바꿀 회차를 고른다. 매일 반복 TODO에는 반복 시작일·종료일을 편집하는 화면도 있다. 채팅 등록 초안의 일반 속성 11개와 매일 반복 속성 7개를 기준으로 화면을 연결했다. [등록 정정 항목](../../agent/registration_edit.py) · [목록 폼](../../app.py) · [속성과 회차 입력](../../todo_list_schedule_ui.py)

| 확인한 동작 | 최종 결과 | 근거 |
| --- | --- | --- |
| 추가 속성의 미리보기·취소·승인·다시 열기, 선택 회차만 수정, 첫 회차 중복 승인 방지, 고정·충돌·오래된 제안 보호, 반복 기간 편집 및 부분 실패 롤백 | 10/10 PASS | [테스트 코드](../../tests/test_todo_list_attributes.py) · [최종 로그](../../evaluation_pilot/results/todo-list-attributes-20261203/test_todo_list_attributes-final.log) |
| 390×844 Chrome 터치 화면. 새 목록 검사 6개와 기존 검사 29개 | 35/35 PASS | [개별 판정](../../evaluation_pilot/results/todo-list-attributes-20261203/mobile-verified/results.json) · [회차 편집 화면](../../evaluation_pilot/results/todo-list-attributes-20261203/mobile-verified/todo-attributes-390.png) |
| 기존 등록 정정, 채팅 TODO 선택, 마감일 조정, 등록 충돌 | 각각 10/10, 13/13, 12/12, 12/12 PASS | [등록](../../evaluation_pilot/results/todo-list-attributes-20261203/test_registration_edit-final.log) · [선택](../../evaluation_pilot/results/todo-list-attributes-20261203/test_chat_todo_picker-final.log) · [마감](../../evaluation_pilot/results/todo-list-attributes-20261203/test_deadline_adjustment-final.log) · [충돌](../../evaluation_pilot/results/todo-list-attributes-20261203/test_creation_conflict-final.log) |
| 기존 대화 계약 및 Streamlit 다중 세션 | 각각 55/55, 28/28 PASS | [대화 계약](../../evaluation_pilot/results/todo-list-attributes-20261203/test_question_answer_contracts-final.json) · [Streamlit](../../evaluation_pilot/results/todo-list-attributes-20261203/test_streamlit_system-final.json) |
| 기존 목록의 편집·삭제와 평가에서 발견된 오류 회귀 | 두 스크립트 PASS | [목록](../../evaluation_pilot/results/todo-list-attributes-20261203/test_todo_list_edit-final.log) · [평가 회귀](../../evaluation_pilot/results/todo-list-attributes-20261203/test_evaluation_regressions-final.log) |

첫 모바일 실행에서는 시간 구분 기호를 Windows cp949 콘솔에 출력하는 중 예외가 발생해 승인 버튼이 나오지 않았다. 웹에서는 제안 내용을 화면으로 전달하고 콘솔 출력은 CLI에서만 수행하도록 수정했다. 최종 실행에서는 회차 96번의 장소만 바뀌고 다른 DB 값은 모두 일치했다. 이어서 추가 속성 탭에서 프로젝트를 고친 뒤 취소했을 때도 전체 값이 일치했다. [첫 실행의 서버 로그](../../evaluation_pilot/results/todo-list-attributes-20261203/mobile/server.log) · [최종 브라우저 검사](../../tests/test_mobile_details.cjs)

수정·승인 검증에는 메모리 SQLite와 임시 파일 DB를 사용했다. 모바일 화면은 Chrome 터치 에뮬레이션으로 검증했고 실물 iPhone에서의 입력은 이번 실행 범위에 포함하지 않았다. [테스트 데이터와 실행 조건](../../tests/test_todo_list_attributes.py) · [브라우저 실행 조건](../../tests/test_mobile_details.cjs)

기존 노트북 서버의 활성 연결이 없는 것을 확인한 뒤 같은 설정으로 다시 시작했다. 12월 3일 18시 55분(KST)에 노트북과 휴대폰용 HTTPS 주소 모두 HTTP 200과 `ok`를 반환했다. [상태 확인 기록](../../evaluation_pilot/results/todo-list-attributes-20261203/live-health.json)
