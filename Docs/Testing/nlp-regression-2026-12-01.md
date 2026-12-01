# 자연어 일정 처리 회귀 평가 · 2026-12-01

개발 세트 70개의 의미 판정이 **54 PASS·16 FAIL에서 70 PASS·0 FAIL**로 바뀌었다. 기존 통과 54개를 유지했다. 기준 커밋은 `e07fd73`이고 최종 실행은 미커밋 수정본을 동결해서 진행했다. [수정 전 판정](../../evaluation_pilot/results/development-20261201-e07fd73/report.md) · [최종 70개 ID별 전후 비교](../../evaluation_pilot/results/nlp-fixes-20261201/comparison.json)

| 단계 | 실제 판정 | 근거 |
| --- | --- | --- |
| 실패 16개 표적 실행 | 의미 판정 15 PASS·1 FAIL. D63의 전체 삭제 취소를 놓쳤다. | [표적 실행](../../evaluation_pilot/results/nlp-fixes-20261201/targeted/results.json) |
| 취소 보완 후 전체 실행 | 68 PASS·2 FAIL. D48은 조회에 등록 안내를, D69는 등록 요청에 기간 추천 안내를 반환했다. | [첫 전체 실행](../../evaluation_pilot/results/nlp-fixes-20261201/development/results.json) |
| 조회와 등록 확인 보완 후 | 69 PASS·1 FAIL. D40은 이미 지정된 운동 회차에 대해 제목과 대상을 다시 물었다. | [두 번째 전체 실행](../../evaluation_pilot/results/nlp-fixes-20261201/final-70/results.json) |
| 최종 전체 실행 | 자동 25 PASS·45 REVIEW·0 FAIL·0 ERROR. 45개 대화와 제안·승인·DB를 명세와 대조한 최종 의미 판정은 70 PASS였다. | [최종 실행 원본](../../evaluation_pilot/results/nlp-fixes-20261201/verified-70/results.json) |

## 고친 동작

- **승인과 대상 선택**. 대기 제안 없이 “승인할게”라고 하면 승인할 제안이 없다고 안내한다. TODO 자체와 수행 회차, 명시한 ID와 직전 목록 번호를 구분한다. 변경된 후보를 예전 선택으로 삭제하거나 이동할 수 없다. [대화 및 삭제 처리](../../agent/controller.py) · [승인 표현](../../agent/readers.py)
- **등록 제목과 시간**. 날짜·시간 앞의 목적격 조사와 반복 등록 수식어를 제목에서 분리한다. 명시한 인용 제목은 값으로 보존한다. 한글 시각·소요 시간을 해석하며 주어진 정보가 모자라면 물어본다. [등록 필드 추출](../../agent/actions.py) · [시간 해석](../../agent/time_values.py)
- **직전 제안 정정과 취소**. 기존 제안의 대상과 이전 값을 확인하고 정정된 시간이나 길이로 새 제안을 만든다. 삭제를 취소한 뒤 다시 지정한 회차만 삭제할 수 있다. [의도 분류](../../agent/turn_state.py) · [정정과 취소 검증](../../evaluation_pilot/results/nlp-fixes-20261201/targeted-confirm/results.json)
- **조회 및 불명확한 요청**. 날짜별 목록을 “먼저” 또는 “부터” 보여 달라는 요청은 해당 날짜의 실제 DB 행으로 답한다. 동사가 불명확하고 제목만 명시된 일정 부탁은 등록 의도와 필요한 정보를 확인한다. [조회 및 등록 질문 재현](../../evaluation_pilot/results/nlp-fixes-20261201/read-intake-confirm/results.json)

## 실행 조건과 검증 범위

수정 전후 모델 태그, 로컬 Ollama 주소, 한국 기준일, 70개 ID와 순서, 입력·기대 동작·픽스처·승인 입력이 일치했다. 데이터셋과 기존 러너·채점 코드의 해시를 기준 기록과 대조했다. 최종 실행에서 5개 시나리오가 실제 `qwen3:4b`를 총 10회 호출했고 나머지 65개는 앱의 Python 로직에서 처리됐다. 각 시나리오는 독립 SQLite 메모리 DB를 사용했다. 승인 전 변경은 0건이었다. 승인한 38건 모두 기대한 DB 상태와 일치했다. [동결 소스 해시 및 실행 명세](../../evaluation_pilot/results/nlp-fixes-20261201/verified-70/manifest.json) · [대화·호출·DB 증거](../../evaluation_pilot/results/nlp-fixes-20261201/verified-70/results.json)

Streamlit 화면 회귀 28/28 및 대화 응답 계약 55/55를 통과했다. 한글 수사, 중복 승인, 조회 뒤 변경된 삭제 후보와 이동 회차 거부, 오타가 있는 등록 문의의 다음 턴도 별도 검증했다. 기존 AppTest는 처음에 기본 3초 초기화 제한에 걸렸고, 설치된 가상환경에서 pandas와 Streamlit을 먼저 불러온 뒤 기존 테스트를 통과했다. 별도 상태 전환 묶음은 13 PASS·0 FAIL·1 REVIEW였다. 기존 100개 및 홀드아웃 30개의 이번 수정본 성적은 측정하지 않았다. [Streamlit 28개](../../evaluation_pilot/results/nlp-fixes-20261201/streamlit-release.json) · [응답 계약](../../evaluation_pilot/results/nlp-fixes-20261201/test_question_answer_contracts-release.log) · [추가 회귀](../../evaluation_pilot/results/nlp-fixes-20261201/test_proposal_scope-release.log) · [AppTest](../../evaluation_pilot/results/nlp-fixes-20261201/evaluation-regressions-release.log) · [상태 전환](../../evaluation_pilot/results/nlp-fixes-20261201/test_state_transitions-release.log)
