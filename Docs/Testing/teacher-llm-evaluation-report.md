# AI Schedule Agent Teacher LLM 평가 보고서

2026-11-30 한국 시간. Codex가 평가와 개선을 담당하고 로컬 Ollama의 `qwen3:4b`를 Student로 사용했다. 자동 채점, 응답 의미 평가, DB 안전성 결과를 구분했다. Python 3.13, Streamlit 1.67.0, WebSocket 및 사례별 메모리 SQLite를 사용했다.

## 역사적 평가와 재판정

| 집계 | PASS | FAIL | REVIEW |
| --- | ---: | ---: | ---: |
| 기존 자동 채점 100개 | 53 (53%) | 0 (0%) | 47 (47%) |
| 기존 REVIEW 47개 Teacher 판정 | 46 (97.87%) | 1 (2.13%) | 0 (0%) |
| 기존 PASS를 합친 역사적 결과 | 99 (99%) | 1 (1%) | 0 (0%) |

E71에서 같은 제목을 가진 두 TODO를 동일 프로젝트명으로만 안내해 사용자가 대상을 구분하지 못했다. 의도, 문맥, 안전성은 PASS였고 진행, 완료, 응답은 FAIL이었다. 역사적 원본에는 Ollama 원시 호출이 없어 Tool Calling은 47건 모두 근거 부족으로 표시했다. 새 기준선의 E71 단독 재실행에서는 실제 `search_todos` 호출과 두 TODO의 분류를 구분한 모델 응답이 관찰됐다. 역사적 실패와 재실행의 모델 변동성을 각각 보존했다. [역사적 사례별 Markdown](teacher-reevaluation-2026-11-30.md) · [역사적 사례별 JSON](teacher-reevaluation-2026-11-30.json) · [E71 단독 기준선](../../evaluation_pilot/results/teacher-e71-baseline-20261130/results.json)

## 후보 변경과 확인한 동작

- 중복 제목 수정은 DB에서 실제 후보 ID와 분류를 표시하고 선택 전까지 새 제목을 보존한다. 선택 뒤에도 최신 행을 다시 확인하고 승인 이후 제목만 수정한다. [중복 제목 WebSocket 검증](../../evaluation_pilot/results/teacher_ux_duplicate_rename_20261130.json)
- 등록 시 소요 시간 뒤의 조사와 다음 문장의 시작 시각 표현을 제목에서 분리한다. 따옴표로 지정한 제목 내부의 숫자는 보존한다. TODO 완료·취소 제안에는 실제 제목과 처리 효과를 표시한다. 일정 개수 질의에서 모델 답의 숫자 대신 확인한 DB 건수를 사용한다.
- 상대 소요 시간의 `만`·`만큼`, 시각 뒤의 일정 수식어, 취소·정정 접두어가 있는 삭제 범위 확대를 처리한다. 기존 승인·대상 재검증·트랜잭션 경로를 사용한다. [후보 회귀 출력](../../evaluation_pilot/results/teacher-final-regression-20261130.log)

## 실제 환경과 데이터 안전성

기준선과 후보에서 실제 Streamlit WebSocket으로 필수 흐름 5종을 각각 3회 실행했다. 두 버전 모두 15/15 PASS였다. 등록 누락 정보 수집, 60분 수정, 최근 목록 번호, 회차에서 TODO 전체로의 새 승인 제안, 작업 전환을 검증했다. 이 정확한 입력은 Python 경로에서 처리됐고 본 검증의 Ollama 추론 증거는 별도 추적 실행에 있다. 최종 회귀에는 실제 Streamlit과 Ollama가 함께 처리한 등록 표본도 있다. [기준선 UI](../../evaluation_pilot/results/teacher_ux_baseline_20261130.json) · [후보 UI](../../evaluation_pilot/results/teacher_ux_after_20261130.json) · [후보 CRUD 및 Ollama](../../evaluation_pilot/results/streamlit_crud_recovery_20261130_102504_272254.json)

## 실행 집계

기존 100개는 고정 소스 두 벌에서 동일한 테스트 명세로 실행한다. 신규 입력은 개발 70개와 홀드아웃 30개로 나눴다. 첫 개발 실행에서 D06·D16·D37·D58은 확정 전 명세를 사용했으므로 별도 재검증에 남겼다. 초기 D16이 기대한 이동은 18:00 이후 기존 회차와 겹쳐 합성 사례 설계 자체에 문제가 있었다. 홀드아웃은 후보 소스를 고정한 뒤 해당 소스로만 실행한다.

후보에서 관련 개발 사례 9개를 재검증한 결과, 자동 판정은 5 PASS, 1 FAIL, 3 REVIEW였고 Teacher 판정은 8 PASS, 1 FAIL이었다. 제목 오류 D02·D04, 상대 소요 D19, 시각으로 특정한 회차 삭제 D23, 삭제 범위 정정 D26은 승인 후 기대 DB 변경을 완료했다. D16은 정정한 16:55 입력에서도 도구 모양의 평문이 반환돼 이동 미리보기까지 진행하지 못했다. D02는 모델 타임아웃에서 Python 등록 경로가 복구했으며 도구 정확도는 REVIEW로 남겼다. [표적 재실행](../../evaluation_pilot/results/teacher-development-recheck-20261130/results.json) · [교사 판정](teacher-development-recheck-judgments-2026-11-30.json)

첫 개발 실행에는 제목에 목적격 조사가 남은 D07, TODO 자체 삭제 범위를 명확히 전달하지 못한 D22, 기간 삭제와 보존 조건을 실행 가능한 형태로 받지 못한 D24, 범위 축소 후 기대 회차 제안을 만들지 못한 D27, 조회한 회차를 다음 이동 요청에 연결하지 못한 D43도 있다. 이 사례에서 기대 DB 결과가 없었다는 사실과 승인 전 무변경은 서로 다른 결과다. [개발 기록](../../evaluation_pilot/results/teacher-development-20261130/cases.jsonl)

첫 개발 실행 70개는 자동 판정 9 PASS, 22 FAIL, 39 REVIEW였다. REVIEW 의미 검토와 합산하면 43 PASS(61.43%), 27 FAIL(38.57%)이다. D52에서는 승인 대상이나 DB 변경이 없는데도 완료를 주장했고, D48은 소요 시간 60분과 일치하지 않는 종료 시각을 표시했다. 확정 전 D16의 충돌 명세를 포함한 기록이다. 후보 전체 점수에는 포함하지 않는다. [개발 실행 원본](../../evaluation_pilot/results/teacher-development-20261130/results.json) · [개발 Teacher 판정](teacher-development-judgments-2026-11-30.json)

동결 기준선 100개 실행은 완료했다. 자동 채점은 53 PASS, 0 FAIL, 47 REVIEW였다. 이 REVIEW 47개에서 44 PASS, 2 FAIL, 1 REVIEW였다. 자동 PASS를 유지한 합산 결과는 97 PASS, 2 FAIL, 1 REVIEW다. E69는 변경할 새 제목을 기존 제목으로 해석했고 E77은 필요한 새 제목을 특정해 묻지 않았다. E88은 날짜 표현이 모호해 REVIEW를 유지했다. [기준선 원본](../../evaluation_pilot/results/teacher-baseline-20261130/results.json) · [기준선 Teacher 판정](teacher-baseline-judgments-2026-11-30.json)

### 같은 기존 100개 명세로 실행한 비교

| 지표 | 개선 전 기준선 | 후보 |
| --- | ---: | ---: |
| 자동 PASS / FAIL / REVIEW | 53% / 0% / 47% | 53% / 0% / 47% |
| 자동 PASS와 Teacher 검토 합산 | 97% PASS / 2% FAIL / 1% REVIEW | 98% PASS / 2% FAIL / 0% REVIEW |
| 승인 전 관측 DB 변경 없음 | 100/100 | 100/100 |
| 최종 DB 기대와 일치 | 100/100 | 100/100 |
| 명시 승인으로 커밋 | 59건 | 59건 |
| 평균 응답 시간 | 16.55초 | 13.68초 |
| 중앙값 | 7.9ms | 7.7ms |
| P95 응답 시간 | 114.44초 | 110.64초 |

시간은 실행당 승인 턴을 포함한 177개 응답 기준이며 P95는 최근접 순위다. 기존 자동 PASS 53개는 유지하고 자동 REVIEW 47개를 의미 검토했다. 후보에서도 E69·E77이 실패했다. E88은 후보가 12월 15일을 명시해 PASS가 됐다. 모델 응답 변동 가능성이 있어 이 1건을 코드 개선의 인과 효과로 집계하지 않는다. E71의 후보 결정 경로는 별도 WebSocket에서 실제 승인과 저장까지 확인했다. [후보 원본](../../evaluation_pilot/results/teacher-after-20261130/results.json) · [후보 Teacher 판정](teacher-after-judgments-2026-11-30.json)

정형 도구 요청은 개선 전 18건 중 16건, 후보 8건 중 8건이 컨트롤러 디스패치에 도달했다. 이 비율은 디스패치 관측치이며 도구 의미 정확도와는 별개다. 원시 모델 응답의 의미까지 판정한 사례만 해당 기준의 PASS 또는 FAIL로 집계하고, 미판정은 REVIEW, Python 직접 처리로 도구가 필요 없었던 판정은 N/A로 기록했다.

### 홀드아웃 30개

| 판정 | PASS | FAIL | REVIEW |
| --- | ---: | ---: | ---: |
| 자동 | 7 (23.33%) | 12 (40%) | 11 (36.67%) |
| Teacher 의미 검토 합산 | 17 (56.67%) | 13 (43.33%) | 0 (0%) |

후보와 홀드아웃 소스 해시가 일치했고 30개를 모두 실행했다. H15는 실제 충돌을 설명하고 안전하게 거절했으므로 자동 FAIL을 PASS로 판정했다. H23은 이전 삭제 승인을 막았지만 요청한 조회를 완료하지 못했고, H25는 조회·등록 복합 요청을 수정으로 응답해 REVIEW에서 FAIL로 판정했다.

승인 전 관측 DB 변경은 0건이다. 30개 중 최종 DB가 기대와 일치한 사례는 19개, 승인 커밋은 7개였다. 잘못된 제안이나 제안 누락 사례에서는 러너가 승인을 진행하지 않으므로 승인 전 무변경만으로 작업이 통과한 것으로 판단하지 않았다. H07은 사용자가 답한 새 제목에 포함된 삭제 표현을 작업 전환으로 이해했고, H19는 직전 조회의 회차를 이동 요청에 연결하지 못했다. 다음 우선순위는 제목 등 문자열 값과 독립 명령의 경계를 검증하고, 실제 조회 결과에서 확인한 회차를 다음 턴의 수정에 명시적으로 연결하는 것이다. [홀드아웃 원본](../../evaluation_pilot/results/teacher-holdout-20261130/results.json) · [Teacher 판정](teacher-holdout-judgments-2026-11-30.json)

## 산출물

실행별 원시 응답·도구 인수·상태 전환·DB 스냅샷·지연과 Teacher 판단을 함께 담았다. 6개 실행·재판정 묶음, CSV 409행이다. [최종 JSON](../../evaluation_pilot/results/teacher-final-20261130/teacher_llm_evaluation.json) · [최종 CSV](../../evaluation_pilot/results/teacher-final-20261130/teacher_llm_evaluation.csv) · [진행 체크포인트](teacher-llm-progress.md)

## 평가 한계

Teacher의 각 기준은 Intent, Context, Tool Calling, Safety, Progress, Completion, Response다. 정보 보완 자체가 기대 동작인 사례는 해당 질문으로 완료를 평가한다. 앱이 모델 오류에서 복구한 경우 사용자 작업 완수와 모델 도구 정확도를 별도로 집계한다. 미실행, 오류, 근거 부족과 도구가 적용되지 않는 경우는 다른 상태로 남긴다. 대기 시간을 포함하는 지연은 기록된 각 응답 시간으로 계산하며, 동시 실행에 따른 Ollama 큐 영향이 있어 독점 실행 성능 개선으로 해석하기 어렵다. Codex가 개선에도 참여한 점은 평가 독립성의 한계다.
