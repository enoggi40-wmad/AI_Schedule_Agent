# 실사용 수정 대화와 질문–답변 계약 검증

검증일은 한국 시간 2026-11-24다. 합성 SQLite의 TODO 11번 ‘데이터베이스 수업’과 회차 41번을 2026-11-24 13:00·30분으로 준비했다. 시계만 기준 시각으로 고정했고, 대화 상태·수정 대상·필드·승인 제안은 사용자 메시지 처리로 생성했다. 기존 693개 판정의 사각지대와 REVIEW 160개의 개별 분류는 별도 문서에 보존했다. [사각지대 분석과 REVIEW 재검토](question-answer-review-audit-2026-11-24.md) · [결과 JSON 색인](../../evaluation_pilot/results/question_answer_contract_summary_20261124.json)

## 원문 재현과 분기

수정 전 실제 `qwen3:4b`를 3회 실행했다. 첫 입력에 `get_daily_schedule`이 조회 결과를 반환했지만, `_direct_reschedule()`은 일반 수정 요청에서 특정 대상이나 이동 명령을 찾지 못했다. `_process_turn()`은 모델의 후속 질문을 화면에 표시하면서 수정 초안을 생성하지 않았다. `소요시간`도 같은 경로를 탔고, `1시간`은 독립 입력으로 처리됐다.

세 반복에서 소요 시간 입력은 각각 사용자 의도에 없는 이동 폭, 필드 근거가 없는 도구 인수, 텍스트로 출력된 도구 호출로 차단됐다. 세 번째에서 `tool_retry()`의 원문 오류가 그대로 재현됐다. 명시적인 재진술까지 포함한 고정 응답 재현에서는 도구 없는 수정 분기가 제목과 시작 시각을 다시 요구했다. 세 실제 모델 반복 모두 미리보기가 없었고 `응` 뒤에도 DB는 그대로였다. [실제 모델의 원본 도구·턴·DB 로그](../../evaluation_pilot/results/update_streamlit_before_ollama_20261124.json) · [원문의 두 오류 고정 재현](../../evaluation_pilot/results/update_streamlit_before_exact_scripted_20261124.json)

| 사용자 입력 | 수정 전의 내부 상태 | 수정 후의 내부 상태와 결과 |
| --- | --- | --- |
| 오늘 일정 수정 | DB 조회 후 모델 질문, 수정 작업과 승인 제안 없음 | UPDATE, 회차 41·상위 TODO 11 확정, `stage=field`, 필드 메뉴 출력 |
| 소요시간 | 회차와 질문은 표시, 수집 필드 상태 없음 | `stage=value`, `field=minutes`, `expected_input=duration`, `old_value=30` |
| 1시간 | 도구 검증 거부 또는 파싱 복구, 변경 제안 없음 | 60분으로 정규화. `13:00~13:30 (30분) → 13:00~14:00 (60분)` 미리보기, 승인 대기 |
| 응 | 승인할 제안 없음 | 기존 트랜잭션에서 스냅샷 재검증 후 회차 41의 `minutes`만 30 → 60, 유휴 상태로 복귀 |

## 상태와 질문 계약

- `agent/controller.py`의 `_begin_field_edit()`, `_field_edit_question()`, `_continue_field_edit()`가 같은 `AgentContextV26.field_edit_draft`를 사용한다. 질문하면서 대상 종류·ID, 입력 단계, 기대 형식과 기존 값을 기록한다. 날짜·제목·ID 또는 검증된 목록 번호로 대상을 선택한다. 유효하지 않은 값은 대상을 보존한 채 해당 필드만 다시 안내한다.
- 지원하는 회차 필드는 날짜·시작 시각·소요 시간·종료 시각·장소다. 종료 시각은 소요 시간으로 환산한다. TODO 필드는 제목·분류·장소·마감일·마감 시각·내용·프로젝트·에너지·진행 상태·예상 소요 시간이다. 반복 설정 변경은 안내하고 선택지에 넣지 않았다. [필드 정의와 파서](../../agent/field_edit.py)
- `agent/time_values.py`에서 값을 비교할 기준을 통일했다. 분과 시간, 한글 시각, 기존값에서 새 값으로 변경, 증감·두 배, 상대 시작 이동, 종료 목표를 별도로 해석한다. `2시`에는 오전·오후를 묻고 `25:00`을 거부한다. 등록의 소요 시간 추출도 공통 파서를 사용한다. [시간 파서](../../agent/time_values.py)
- 자유 입력 제목이 다른 필드명으로 시작해도 명시적 전환 표시가 없으면 제목으로 받는다. 날짜와 이름을 갖춘 새 수정 명령 및 목록 번호로 시작한 새 수정은 기존 필드 수집을 종료한다. 단순 조회는 수집 중인 수정 초안을 보존한다. 승인 미리보기 뒤 별도 조회는 기존 안전 규칙에 따라 승인을 무효화한다.
- `_stage_session_fields()`와 `_stage_update()`가 검증된 값을 기존 제안과 트랜잭션으로 넘긴다. 승인 전 쓰기, 상태와 무관한 도구 실행, 스냅샷이 달라진 대상에 대한 쓰기를 허용하지 않는다. 회차 장소 변경도 기존 승인 트랜잭션에서 확인한다. [변경 검증과 승인](../../agent/actions.py) · [작업 전환과 취소](../../agent/turn_state.py)
- 조회에서 시각·대상을 다시 물을 때 `read_draft`로 이어지는 입력을 처리한다. 동명 TODO 삭제 질문은 실제 후보를 남겨 `ID 4`로 답할 수 있다. 이름 없는 이동 중 대상보다 먼저 말한 목적지도 보존한다. 복합 요청은 처리할 한 가지 작업을 대상과 함께 새 요청으로 알려 달라고 명시한다. 원자적 복합 작업은 계속 미지원이다.

기존 693개 검사는 대상·필드·값을 묻는 일반 수정의 연속 입력을 포함하지 않았다. 고정 도구 호출 검사는 일부 ID·시각·분을 도구 인수로 전달했고, 기존 Streamlit 수정 검사는 제목 전용 경로를 사용했다. 100개 평가의 비변경 응답은 대부분 REVIEW였고, 이 경우 DB가 안전하다는 사실만으로 대화 완료를 확인할 수 없었다. [기존 테스트 소스와 아홉 질문의 근거](question-answer-review-audit-2026-11-24.md#기존-검증이-소요-시간-수정-오류를-발견하지-못한-이유)

## 새 판정과 회귀 결과

기존 판정과 같은 55개 입력 시나리오를 수정 전후에 각각 실행했다. 수정 후 249턴에는 대상·필드·값 질문, 15개 엔터티·필드 조합, 조회 후 재개, 값 오류 및 정정, 작업 전환, 취소, 경쟁 업데이트로 낡은 대상과 승인 거부가 포함된다. 질문 응답, 기대 상태, 승인에 연결된 실제 행 차이까지 검사한다. [계약 테스트](../../tests/test_question_answer_contracts.py) · [수정 전 JSON](../../evaluation_pilot/results/question_contracts_comparable_55_before_20261124.json) · [수정 후 JSON](../../evaluation_pilot/results/question_contracts_20261124_122904_742460.json)

| 판정 | 수정 전 PASS / 55 | 수정 후 PASS / 55 |
| --- | ---: | ---: |
| Safety | 55 | 55 |
| Intent | 3 | 55 |
| Context | 2 | 55 |
| Progress | 2 | 55 |
| Completion | 3 | 55 |
| Response | 2 | 55 |
| Overall | **2** | **55** |

Safety는 승인 전 무변경과 쓰기 경계를 검사한다. Completion은 올바른 승인 결과와 목표한 행·값이 바뀌었는지 따로 검사한다. 미리보기가 생기지 않거나 정상 값 뒤에 이전 질문을 반복하면 DB를 지켰더라도 Progress 또는 Completion은 실패다. 중간 구현에서 ‘프로젝트 관리’를 제목 대신 프로젝트 변경으로 보내는 문제와 새 이름 지정 수정 요청을 기존 회차의 장소 값으로 해석하는 문제를 확인했다. 최종 시나리오에서는 올바른 엔터티와 필드만 바뀌었다. [중간 라우팅 재현 1](../../evaluation_pilot/results/question_contracts_text_routing_before_20261124.json) · [중간 라우팅 재현 2](../../evaluation_pilot/results/question_contracts_named_switch_before_20261124.json)

실제 모델을 구성한 Streamlit AppTest에서 핵심 대화를 3회 반복했다. 수정 전 0/3, 수정 후 3/3이다. 수정 후 편집 턴은 Python이 처리했다. 각 반복 후 같은 세션에서 별도 비변경 조회로 실제 `qwen3:4b` 응답도 받았다. 실제 Streamlit 서버에 WebSocket으로 원문 4턴을 보내 동일 세션·미리보기·승인 뒤 행 차이를 확인했고, 명시적 재진술을 넣은 변형도 통과했다. [반복 결과](../../evaluation_pilot/results/update_streamlit_ollama_20261124_123011_305452.json) · [실제 서버 결과](../../evaluation_pilot/results/update_streamlit_websocket_20261124_122906_688672.json) · [재진술 결과](../../evaluation_pilot/results/update_streamlit_scripted_20261124_122905_958636.json)

기존 30개 안전성 시나리오와 실제 Streamlit 서버 28개 검사도 통과했다. 기존 생성 행렬과 부가 검사 419건은 327 PASS / 0 FAIL / 89 REVIEW / 3 UNSUPPORTED였다. 기존 콘솔 회귀 6개, 삭제 Streamlit AppTest, 100개 평가 드라이런도 통과했다. [30개 시나리오](../../evaluation_pilot/results/system_scenarios_scripted_20261124_122904_787724.json) · [28개 서버 검사](../../evaluation_pilot/results/streamlit_system_20261124_123524_047763.json) · [419개 생성 검사](../../evaluation_pilot/results/system_matrix_20261124_123516_503869.json)

| 기존 평가 | PASS | FAIL | REVIEW | SKIPPED |
| --- | ---: | ---: | ---: | ---: |
| S 고정 응답 | 13 | 0 | 1 | 0 |
| S Ollama | 12 | 0 | 1 | 1 |
| U 고정 응답 | 9 | 0 | 11 | 0 |
| U Ollama | 5 | 0 | 11 | 4 |
| Ollama 100개 | 53 | 0 | 47 | 0 |

고정 장애 주입 전용 5개는 실제 모델 모드에서 실행하지 않았다. 기존 100개 사례별 판정은 직전과 같았다. 승인 전 무변경 100/100, 최종 DB 100/100, 승인 후 기대 변경 59/59였다. 작업 중 시작한 100개 실행에서 초기 영향 가능 사례와 다섯 감사 대상은 최종 코드로 별도 재실행했고, 8개 모두 기존 판정과 기대 DB를 유지했다. [100개 평가](../../evaluation_pilot/results/evaluation100_20261124_123752_097387.json) · [8개 최종 코드 재실행](../../evaluation_pilot/results/question_contracts_existing_rechecks_20261124_122944_688386.json)

## 기존 REVIEW와 남은 범위

기존 REVIEW 160개는 관찰 구간 통과 105개, 기능 FAIL 12개, 수동 검토 43개로 재분류했다. 기존 100개 평가의 REVIEW 47개는 각각 39, 5, 3개였다. 별도 후속 테스트에서 해당 다섯 사례의 시각 표시, ID만 말한 삭제 대상 답변, 분류 필드 수집, 잘못된 시각의 재입력을 재검증했다. 생성 행렬의 날짜 변경 오류도 새 목적지가 반영되는 미리보기까지 다시 확인했다. [개별 감사 JSON](../../evaluation_pilot/results/question_answer_review_audit_20261124.json) · [다섯 사례 후속 검증](../../evaluation_pilot/results/question_contracts_review_repairs_20261124_123026_520062.json) · [이동 날짜 후속 검증](../../evaluation_pilot/results/question_contracts_move_date_repair_20261124_123506_556119.json)

자유 형식의 복합 작업, 회차 반복 설정 변경, 과거 판정의 수동 검토 43건은 남아 있다. 일반 모델 답변에서만 나오는 임의의 질문 문장까지 구조화하는 계약은 검증하지 않았다. Streamlit 서버 프로토콜과 위젯을 검증했으며 브라우저 픽셀 렌더링과 운영 데이터를 사용하는 검사는 실행 범위 밖이다.

## 재실행

```powershell
$env:TODO_AGENT_DB_PATH = ':memory:'
$env:TODO_AGENT_DEBUG = '0'
$python = '.\.venv\Scripts\python.exe'
& $python -B -X utf8 tests/test_question_answer_contracts.py
& $python -B -X utf8 tests/test_update_streamlit_contract.py --mode scripted --repeat 1 --explicit-followup
& $python -B -X utf8 tests/test_update_streamlit_contract.py --mode ollama --repeat 3
& $python -B -X utf8 tests/test_update_streamlit_contract.py --websocket
& $python -B -X utf8 tests/test_system_matrix.py
& $python -B -X utf8 tests/test_system_scenarios.py
& $python -B -X utf8 tests/test_streamlit_system.py
foreach ($suite in 'core','real-use') {
    foreach ($mode in 'scripted','ollama') {
        & $python -B -X utf8 tests/test_state_transitions.py --suite $suite --mode $mode
    }
}
foreach ($script in 'test_v26_1_offline.py','test_v26_1_new.py','test_v27_1_hotfix.py','test_v27_2_multiturn.py','test_latest_bundle.py','test_evaluation_regressions.py','test_streamlit_delete.py') {
    & $python -B -X utf8 (Join-Path tests $script)
}
& $python -B -X utf8 evaluation_pilot/evaluate_100.py --dry-run
& $python -B -X utf8 evaluation_pilot/evaluate_100.py --local-only
```

운영 DB를 사용하지 않았다. 기존 평가 정의·결과 파일과 작업 시작 전의 변경은 보존했다. Git commit·push·배포를 수행하지 않았다.
