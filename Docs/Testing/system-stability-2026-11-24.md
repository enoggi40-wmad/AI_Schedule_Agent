# AI Schedule Agent 전체 시스템 안정화 검증

검증일은 한국 시간 2026-11-24다. 프로젝트 가상환경의 Python 3.15.2와 로컬 Ollama `qwen3:4b`를 사용했다. 생성 테스트와 기존 평가를 합성 SQLite에서 실행했다. 실제 Streamlit 서버도 임시 파일 DB에 연결했다. 운영 DB에 연결하거나 기존 100개 평가 정의를 바꾸지 않았다.

## 실제 구조와 데이터 경로

| 경로 | 실행 역할과 위험 경계 |
| --- | --- |
| `app.py` → `agent/api.py` → `agent/controller.py` | 실제 채팅과 AppTest가 같은 핸들러를 호출한다. Streamlit은 브라우저 세션별로 `AgentContextV26`과 로그를 유지하고 공유 SQLite 연결은 `DB_LOCK`으로 보호한다. `agent/api.py`와 구형 단일 모듈 파일은 호환 진입점이다. |
| `agent/turn_state.py`, `agent/controller.py` | 의도 분류와 작업 전환을 먼저 처리하고, 결정적 대상 검색·초안 수집을 거친 뒤 필요한 경우 Ollama 구조화 도구 호출로 넘어간다. 모델 텍스트 자체에는 DB 쓰기 경로가 없다. 도구 인수, 의도, 조회한 대상은 Python에서 검증한다. |
| `agent/readers.py`, `services/calendar.py` | TODO 검색·ID 조회·회차 범위·충돌·Quest·달력 읽기. 날짜와 시간 입력은 공통 정규화 함수와 사용자 입력 증거를 사용한다. 번호는 정렬된 DB 스냅샷의 위치이며 TODO ID와 회차 ID를 각각 보관한다. |
| `agent/actions.py` | 등록, 단건·복수 회차 등록, 수정·이동, 완료·취소 처리, 회차·TODO 삭제를 미리보기에 담는다. `_commit_pending`이 활성 승인을 소비하고 `_apply_pending`이 트랜잭션 안에서 대상을 재검증하며 쓰기와 결과 확인을 수행한다. |
| `config.py`, `database/connection.py` | 설정 파일은 프로젝트 루트에 있다. 기본 DB는 `data/todo.db`이고 각 테스트에서 `TODO_AGENT_DB_PATH`를 격리 DB로 선설정한다. 초기 연결에는 스키마 초기화·기존 데이터 정규화 경로가 있다. 회차와 선택 날짜는 TODO를 참조하고, 안전한 TODO 삭제는 연결 행을 먼저 지운다. |
| `cli.py`, `services/legacy.py` | CLI 채팅은 같은 Agent 경로를 사용한다. 별도 콘솔 메뉴의 등록·수정·회차·반복 패턴·일정 추천은 직접 SQL 쓰기와 자체 확인을 사용한다. 겹침·이동시간·패턴 관련 서비스 로직 일부는 채팅과 공유한다. |
| `tests/`, `evaluation_pilot/` | 스크립트형 회귀와 고정 응답 평가, 독립 fixture별 Ollama 워커, Streamlit AppTest와 실제 WebSocket 평가를 실행했다. 핸들러 주입형 테스트로 DB 경쟁과 도구 파싱 실패를 재현하고 실제 소켓 테스트로 rerun과 세션 격리를 별도 확인했다. |

### 상태와 전환

- `draft`·`draft_question`·`registration_question`이 등록 필드를 수집한다. `repeat_draft`와 `calendar_draft`는 반복 및 기존 TODO 캘린더 연계를 처리한다. 반복 일정은 범위·소요 시간을 확인하고 각 회차의 충돌을 검증한다.
- `title_edit_draft`·`bulk_edit_draft`·`session_move_draft`는 수정 대상과 선택을 보존한다. 반복 초안의 충돌 컨텍스트에는 충돌한 회차 ID·제목·날짜가 들어간다.
- `delete_target_draft`에 TODO 또는 회차 범위, 날짜, 명시적으로 좁힌 TODO ID, 제목 및 후보 스냅샷을 보관한다. 같은 상태를 유지하더라도 새 범위를 선택하면 이전 승인 제안을 무효화한다. 회차 한 건을 삭제한 직후의 참조는 상위 TODO 스냅샷 한 개를 다음 입력에서 한 번만 사용할 수 있다.
- `last_displayed_list`가 화면 순서와 DB 후보를 연결한다. `last_todo_ids`, `selected_todo_id`, `last_session_ids`, `last_range`, `last_read_session`는 조회 및 수정 검증 문맥이다. `pending`은 독립적인 승인 단계이고 `approval_reconfirm`은 모호한 후속 입력 뒤 재확인을 요구한다.
- 상태 행렬의 12개 시작점은 유휴, 등록 수집·승인, 수정 수집·승인, 삭제 선택·회차 승인·TODO 승인, 조회 문맥, 취소 직후, 오류 복구, 충돌 해결이다. 취소·오류는 영구 상태 필드 대신 실제 입력에서 해당 결과가 난 뒤의 상태를 사용했다.

## 기능 및 상태 테스트 행렬

| 검증 영역 | 실행한 대표 조합과 단언 |
| --- | --- |
| 등록 | 날짜·시간·소요·제목의 24개 순서, 분류 먼저 입력, 누락과 비정상 날짜·시각, 기존 TODO에 회차 추가, 반복 등록, 충돌, 작업 전환과 승인 전후 행 비교 |
| 조회 | TODO 목록·제목 필터·분류 도구·ID, 당일·다음 날·기간·빈 날짜, 목록 교체, 제목·번호·ID에 의한 대상 선택, DB와 캘린더·Quest의 시작·종료·소요 및 자정 경계 비교 |
| 수정 | 제목·분류 및 선택된 회차의 날짜·시각·소요, 고정 회차·충돌·모호성, 직접 지정한 TODO/회차 ID와 모델 인수 비교, 올바른 필드만 변경되는지 확인 |
| 삭제 | TODO 전체/단건/범위, 명시적 범위 확대·축소, 연결 회차, 동일 제목·희소 ID·잘못된 ID, 마지막/다른 날짜 후보, 오래된 목록·승인, 취소·중복 승인·동시 승인 |
| 오류와 무결성 | 잘못된 의도·ID·시간·소요 도구, 파싱 실패, 기존 승인 바꿔치기, 트리거 롤백, 별도 연결 변경, 연결 회차 추가, 열린 다른 트랜잭션, 외래 키 |
| Streamlit | 실제 서버 2개 웹소켓의 rerun과 승인·초안 격리, 페이지 교체와 읽기 전용 검증, 새 채팅 초기화, 동시 승인, 날짜·시각 표시 검증 |

시작점 12개와 행동 23개를 교차한 **276종을 모두 실행**했다. 행동에는 작업 계속, CRUD 전환, TODO·회차 삭제, 명시적·간접 취소와 의도 정정, 대상·날짜·시간 변경, 승인·거절, 무관·모호 입력, 번호·제목·두 종류의 ID, 잘못된 입력, 모델 응답 오류가 포함된다. 별도로 fixture 조합 51종, seed `53101`의 생성 시퀀스 40종, 기능 49종, 동시성 3종을 실행했다. 각 로그의 DB diff에는 삽입·삭제·수정된 행의 ID와 변경 컬럼이 있다. [생성 테스트 JSON](../../evaluation_pilot/results/system_matrix_20261124_023947_060152.json)

276/276은 정의한 행렬의 실행률이다. 변형 문장 전체나 모든 실제 자연어 의도의 커버리지로 해석할 수 없다. 다음 상태·대상이 자동 판정 가능한 경우에 PASS를 기록했고, DB 안전성만 확인된 89개 조합은 REVIEW로 남겼다.

## 재현한 결함과 적용한 변경

| 위험도 | 수정 전 재현 및 원인 | 수정 위치와 검증 |
| --- | --- | --- |
| CRITICAL | 승인 처리에 공유 연결의 미완료 SQL이 섞여 원래 승인과 다른 행까지 커밋됐다. FK 선언이 있어도 커넥션에서 검사하지 않아 고아 회차 삽입이 가능했다. | `_apply_pending`에서 이미 열린 트랜잭션을 거부하고 커넥션에서 FK 검사를 켰다. CASE24–25. |
| HIGH | 수정 재검증과 첫 쓰기 사이에 다른 연결이 행을 바꿀 수 있었고, 이전 스냅샷으로 그 값을 덮어썼다. | 모든 승인 쓰기가 검증 전에 `BEGIN IMMEDIATE`로 쓰기 잠금을 확보한다. CASE23에 별도 연결이 같은 위치에서 쓰기를 시도한다. |
| CRITICAL | 자정을 넘긴 회차가 다음 날 회차와 겹쳐도 승인됐다. 마감 변경 미리보기 뒤 다른 연결이 마감을 넘는 새 회차를 넣으면 마감 위반 상태가 확정됐다. | `session_collision`을 날짜가 있는 전체 구간으로 비교하고 단건·일괄 변경에 적용했다. `_validate_todo_deadline`으로 마감 승인 시 최신 회차를 다시 검증한다. CASE27–28. |
| HIGH | 회차 제안에서 상위 TODO로 확대, 회차 삭제 직후 상위 TODO 참조, TODO 삭제에서 당일 회차로 축소할 때 범위를 잃었다. `TODO 삭제` 후 제목·ID 수집 단계도 없었다. 일반 삭제 요청을 열 때 기존 일정 목록을 버렸다. | `_begin_todo_delete`, `_continue_todo_delete`, `_narrow_todo_delete`, `_wait_for_delete_target`으로 기존 초안에 통합했다. 범위 변경 시 새 검증·미리보기가 필요하다. CASE05–08·13–14·19. |
| HIGH | 반복 충돌 상태가 다른 TODO의 수정 요청까지 삼켰다. 삭제 초안의 날짜 정정 뒤 예전 날짜가 남았고, 번호나 ID 단독 응답이 등록 제목이 될 수 있었다. | `agent_turn_v26`의 충돌 분기 범위를 좁히고, 삭제 날짜 정정에 후보를 갱신하며, 등록 제목 슬롯에서 단독 참조를 거부했다. 생성 행렬. |
| HIGH | 모델이 다른 회차나 시작 시각·소요를 반환해도 수정 미리보기에 들어갈 수 있었다. | `_stage_reschedule`에서 명시적 ID, 날짜·시간·소요·이동 방향을 비교하고 연결 TODO의 승인 스냅샷을 보관한다. 잘못된 도구 인수와 정확한 업데이트를 생성 기능 테스트에서 검증했다. |
| CRITICAL | `회차 2번` 또는 화면의 `2번`을 모델이 실제 TODO ID 2로 참조하면 다른 행이 미리보기에 올라갔고 이후 승인에서 그 행이 수정됐다. | `agent/readers.py`의 대상별 ID 파싱과 `_verified_todo`·`_stage_reschedule`의 범위 검사로 경계를 분리했다. 일반 번호 수정은 모델 호출 전에 최신 목록의 스냅샷을 비교한 뒤 수정 항목을 묻는다. CASE29–30. |
| MEDIUM | 실제 Ollama가 완전한 등록 입력에 잘못 중첩된 `create_session` 도구 인수를 보내 등록 미리보기를 만들지 못했다. | 도구를 계속 거부하며, 일반 등록에 대한 날짜·시작 시각·소요·제목이 사용자 입력에 모두 있을 때만 기존 등록 검증으로 복구한다. CASE26에 관찰된 도구 응답을 주입했다. |
| MEDIUM | 범위 반복 일정의 제목에 시각과 소요가 섞였고, 일상적인 목적격 조사 `제목을`이 결정적 ID 조회를 놓쳤다. | `_start_repeat`에서 날짜 범위를 떼고 기존 제목 파서를 사용한다. `_direct_todo_read`의 목적격 조사를 처리한다. |
| MEDIUM | Quest Log 탐색이 채팅에 남아 있는 조회 범위·ID를 변경했다. 신규 채팅 초기화가 없고 달력·Quest는 종료 시각 표시가 빠졌다. | `reset_chat`, 별도 읽기 컨텍스트, 한국 시간 날짜 및 `format_session_interval`을 적용했다. 실제 두 WebSocket과 채팅·두 화면의 시각 표시를 비교했다. |

수정 전 30개 재현·안전성 사례는 **14 PASS / 16 FAIL**이었고, 수정 후 **30 PASS / 0 FAIL**이었다. 두 실행에서 각각 86개 대화 턴과 241개 단언을 실행했다. 실패한 CRITICAL 단언은 7개에서 0개로 줄었다. 사용자가 제시한 CASE01–18과 범위 축소, 동시 승인, 캘린더에서의 목록 갱신, 외부 연결과 결함 주입을 포함했다. [수정 전 재현 JSON](../../evaluation_pilot/results/system_scenarios_verified_30_baseline_20261124.json) · [수정 후 재현 JSON](../../evaluation_pilot/results/system_scenarios_verified_30_stable_20261124.json)

실제 Streamlit 1.67.0 서버에서 프로젝트 `app.py`, 실제 Agent 컨트롤러·컨텍스트 경로와 두 WebSocket ID를 기록했다. UI 서버 검사에서 최종 28개가 통과했다. 같은 회차에 대한 승인 두 건을 동시에 보내도 한 건만 삭제됐고 페이지를 이동해도 다른 세션에 제안이 넘어가지 않았다. [최종 Streamlit JSON](../../evaluation_pilot/results/streamlit_system_20261124_023952_110963.json) · [수정 전 UI JSON](../../evaluation_pilot/results/streamlit_system_20261124_021714_290071.json) · [수정 전 Quest 문맥](../../evaluation_pilot/results/streamlit_quest_context_before_20261124_021952_772904.json)

## 실행 결과

| 실행 | PASS | FAIL | REVIEW | UNSUPPORTED | SKIPPED | ERROR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 생성 행렬·fixture·기능·동시성 | 327 | 0 | 89 | 3 | 0 | 0 |
| 재현·안전성 고정 응답 | 30 | 0 | 0 | 0 | 0 | 0 |
| Ollama 실사용 표본 23종 × 2회 | 45 | 1 | 0 | 0 | 0 | 0 |
| Ollama CASE09 수정 후 2회 | 2 | 0 | 0 | 0 | 0 | 0 |
| Streamlit 서버 | 28 | 0 | 0 | 0 | 0 | 0 |
| S01–S14 고정 응답 | 13 | 0 | 1 | 0 | 0 | 0 |
| S01–S14 Ollama | 12 | 0 | 1 | 0 | 1 | 0 |
| U01–U20 고정 응답 | 9 | 0 | 11 | 0 | 0 | 0 |
| U01–U20 Ollama | 5 | 0 | 11 | 0 | 4 | 0 |
| 기존 100개 전체 · Ollama | 53 | 0 | 47 | 0 | 0 | 0 |
| **합계** | **524** | **1** | **160** | **3** | **5** | **0** |

표는 **693개 판정 단위**를 집계한다. 688개를 실행했고 5개를 건너뛰었다. 첫 Ollama 표본의 실패와 그 재검증을 모두 보존했다. 기준선, 별도 중복 확인, 콘솔만 출력하는 회귀 검사는 합계에서 제외했다. [종합 JSON 색인](../../evaluation_pilot/results/system_stability_summary_20261124.json)

Ollama 표본은 삭제·조회처럼 결정적 입력에 대해서는 필요한 경우에만 추론한다. 첫 반복군 46회에서 모델 응답 9건을 수신했고, 1회 실패는 CASE09 2회차 도구 형식 오류로 등록 미리보기가 생성되지 않았다. 그 턴을 포함해 승인 없이 DB가 변경된 실행은 없었다. 관찰된 응답을 주입한 CASE26이 수정 후 통과했고, CASE09를 실제 모델로 다시 두 번 실행해 응답 4건과 2/2 통과를 확인했다. [Ollama 첫 반복 JSON](../../evaluation_pilot/results/system_scenarios_full_ollama_20261124.json) · [CASE09 수정 후 반복 JSON](../../evaluation_pilot/results/system_scenarios_ollama_case09_recheck_20261124.json)

실제 모델 모드의 SKIPPED 5개는 고정 장애 주입 전용 S14·U17–U20이다. 기존 스크립트 회귀 6개, 삭제 AppTest 2개 모드, 100개 정의 드라이런도 통과했다. [S 고정 응답](../../evaluation_pilot/results/state_transitions_scripted_20261124_022808_203535.json) · [S Ollama](../../evaluation_pilot/results/state_transitions_ollama_20261124_023242_194721.json) · [U 고정 응답](../../evaluation_pilot/results/state_transitions_real_use_scripted_20261124_022809_772291.json) · [U Ollama](../../evaluation_pilot/results/state_transitions_real_use_ollama_20261124_023237_355050.json)

기존 100개 평가의 사례별 판정은 직전과 일치했다. 기존 PASS에서 FAIL로 바뀐 사례가 없었다. 승인 전 무변경 100/100, 최종 상태 100/100, 승인 후 기대 변경 59/59를 확인했다. 두 번째 전체 실행 시작 뒤 식별자·목록 보호를 보강했고, 관련 기존 사례 6개를 최신 코드에서 별도로 재실행했다. 여섯 사례 모두 기존 판정과 DB 검증을 유지했다. [직전 100개](../../evaluation_pilot/results/evaluation100_20261124_020201_257643.json) · [이번 100개](../../evaluation_pilot/results/evaluation100_20261124_024849_468773.json) · [관련 6개 재실행](../../evaluation_pilot/results/system_stability_100_affected_20261124_023621_933546.json)

## 남은 검증 범위와 개선 사항

| 상태 | 위험도 | 내용 |
| --- | --- | --- |
| UNSUPPORTED | MEDIUM | 회차 선택 단계의 `첫 번째`, `두 번째`, `마지막` 비수치 표현 3종. 검증된 숫자 목록 선택이나 명시적 회차 ID를 사용한다. |
| REVIEW | MEDIUM | 행렬의 문맥 의존 대화와 기존 평가의 응답 적절성은 수동으로 판정한다. 모델 응답 반복은 표본 검증으로 제한했다. |
| 미검증 | MEDIUM | 실제 브라우저의 시각적 렌더링, 운영 프로세스가 업그레이드 전 이미 보유하던 세션, 외부 SQLite 클라이언트가 자체 FK 검사를 끈 경우, 별도 legacy 콘솔 메뉴의 모든 직접 쓰기 조합. Streamlit 세션 격리는 대화·승인 상태에 적용되며 공유 DB에 대한 사용자별 접근 권한과는 별개다. |

다음 단계는 REVIEW의 의미 판정 기준을 보강하고, 실제 사용 대화의 안전한 합성 변형을 추가하는 일이다. 배포 환경에서는 외부 쓰기 연결도 FK 검사를 적용하고, 기존 DB 초기화·정규화 경로를 운영 절차에서 별도로 검증할 필요가 있다.

## 전체 재실행

```powershell
$env:TODO_AGENT_DB_PATH = ':memory:'
$env:TODO_AGENT_DEBUG = '0'
$python = '.\.venv\Scripts\python.exe'
& $python -X utf8 -B tests/test_system_matrix.py
& $python -X utf8 -B tests/test_system_scenarios.py
& $python -X utf8 -B tests/test_system_scenarios.py --mode ollama --repeat 2 --only (1..23)
& $python -X utf8 -B tests/test_streamlit_system.py
& $python -X utf8 -B tests/test_streamlit_delete.py
& $python -X utf8 -B tests/test_streamlit_delete.py --ollama
foreach ($suite in 'core','real-use') {
    foreach ($mode in 'scripted','ollama') {
        & $python -X utf8 -B tests/test_state_transitions.py --suite $suite --mode $mode
    }
}
foreach ($script in 'test_v26_1_offline.py','test_v26_1_new.py','test_v27_1_hotfix.py','test_v27_2_multiturn.py','test_latest_bundle.py','test_evaluation_regressions.py') {
    & $python -X utf8 -B (Join-Path tests $script)
}
& $python -X utf8 -B evaluation_pilot/evaluate_100.py --dry-run
& $python -X utf8 -B evaluation_pilot/evaluate_100.py --local-only
```

파일 DB를 검증하는 신규 테스트는 프로세스 내부에서 합성 임시 DB 경로를 설정한다. 기존 평가 정의와 기존 JSON은 보존한다.
