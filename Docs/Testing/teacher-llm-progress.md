# Teacher LLM 평가 진행 기록

## 2026-12-01 자연어 실패 16개 후속 검증

- 수정 전 기준은 같은 날 커밋 `e07fd73`의 54 PASS·16 FAIL이다. [직전 판정 및 D66 시간 초과 재검](../../evaluation_pilot/results/development-20261201-e07fd73/report.md)
- 승인 표현, 명령과 제목의 경계, 삭제 범위·목록 번호, 직전 제안 정정, 한글 시각·분 입력을 수정했다. [표적 16개](../../evaluation_pilot/results/nlp-fixes-20261201/targeted/results.json) · [취소 및 정정 5개 재검](../../evaluation_pilot/results/nlp-fixes-20261201/targeted-confirm/results.json)
- 첫 전체 실행의 의미 판정은 68 PASS·2 FAIL이었다. D48 날짜별 조회와 D69 이름이 명시된 불확실한 등록 요청을 보완하고 두 대화에서 기대 응답과 DB 무변경을 확인했다. [첫 70개](../../evaluation_pilot/results/nlp-fixes-20261201/development/results.json) · [두 대화 재검](../../evaluation_pilot/results/nlp-fixes-20261201/read-intake-confirm/results.json)
- 두 번째 전체 실행은 69 PASS·1 FAIL이었다. D40에서 회차를 지우려는 요청의 제목을 다시 묻던 경로를 보완했다. [두 번째 전체 실행](../../evaluation_pilot/results/nlp-fixes-20261201/final-70/results.json) · [선택·조회 5개 재검](../../evaluation_pilot/results/nlp-fixes-20261201/selection-confirm/results.json)
- **COMPLETED**. 마지막 동결 후보에서 개발 70/70 의미 판정 PASS, 승인 전 변경 0건, 승인 38/38건 기대 DB 일치, Streamlit 28/28 PASS였다. 앱·시간 처리 등 생산 코드 5개 파일과 별도 회귀 테스트를 변경했다. 요청된 개발 세트의 미완료 항목은 없다. 상태 전환 검사의 별도 REVIEW 및 홀드아웃 검증 범위는 보고서에 남겼다. [최종 보고서](nlp-regression-2026-12-01.md) · [ID별 비교](../../evaluation_pilot/results/nlp-fixes-20261201/comparison.json) · [최종 동결 소스 및 실행](../../evaluation_pilot/results/nlp-fixes-20261201/verified-70/results.json)

## 후속 개발 체크포인트

- 작업 트리 `C:\Users\wj100\AI_Schedule_Agent`에서 원본 보고서와 JSON·CSV를 확인했다. 후속 결과는 `evaluation_pilot/results/detail-followup-20261130/`에 저장한다.
- 기존 평가 확인 COMPLETED. H07 3턴은 새 제목의 삭제 명사를 DELETE로 분류했다. H19·D43 1턴은 모델 조회로 시각을 답했지만 특정 회차 참조를 만들지 못했다. 2턴에서 이동 제안을 완성하지 못했다.
- 자연어 수정 IN_PROGRESS. 개발 70개 전체 재검증, TODO 세부 기능, 모바일 UI 검증은 이 순서로 진행한다.
- 자연어 수정 COMPLETED. 제목 슬롯과 명령 구분, DB 조회 응답에서 직전 회차 연결, 다중 결과와 목록 번호 선택, 상대·절대 이동을 확인했다. [제안과 승인 전후 검증](../../evaluation_pilot/results/detail-followup-20261130/nlp-focused.log) · [기존 승인 회귀](../../evaluation_pilot/results/detail-followup-20261130/evaluation-regressions-retry.log)
- 개발 70개 재실행 IN_PROGRESS. 기존 43/70과 대조할 확정 데이터·소스를 동결했고, 로컬 모델로 실행 중이다. [실행 기록](../../evaluation_pilot/results/detail-followup-20261130/development.log) · [동결 명세](../../evaluation_pilot/results/detail-followup-20261130/development/manifest.json)
- 재개 확인 시 실행 PID 42844가 23/70을 기록했다. 원본 개발 실행과 모델·URL·기준일·픽스처·승인 입력·사례 ID가 같고, 이번 소스 14개의 해시가 모두 매니페스트와 일치했다. D06·D16·D37·D58은 확정 명세가 달라 별도로 표시한다.
- 원래 실패한 H07·H19만 같은 동결 소스로 재현했다. H07은 TODO 11의 제목만 변경했고 H19는 1번 회차를 15:00에서 14:20으로 옮겼다. 둘 다 승인 전 무변경, 승인·최종 DB 검사 통과. 두 원본 대화는 Python 경로로 처리됐다. [실제 턴·DB](../../evaluation_pilot/results/detail-followup-20261130/targeted/results.json) · [Ollama·Streamlit 승인 회귀 3/3](../../evaluation_pilot/results/detail-followup-20261130/update-streamlit-retry.json)
- 첫 후속 전체 실행에서 D47·D49가 정정 접두어 뒤 TODO ID를 제목으로 검색해 실패했다. D46은 등록 의향형을 추출하지 못했다. 요청 대상 절과 등록 종결어를 수정한 뒤 3개 모두 제안·승인·기대 DB를 검증했다. 다른 모델 실행 결과를 섞지 않도록 최종 자연어 소스로 별도의 전체 70개를 시작했다. `development`는 중간 버전, `development-final`은 정정 후 버전이다. [중간 검토](../../evaluation_pilot/results/detail-followup-20261130/development-review.json) · [표적 검증](../../evaluation_pilot/results/detail-followup-20261130/correction-recheck/results.json) · [최종 전체 실행](../../evaluation_pilot/results/detail-followup-20261130/development-final.log)
- 첫 후속 전체 70개 및 의미 검토 COMPLETED. 50 PASS·20 FAIL, 승인 전 변경 0건, 승인된 24개 모두 기대 DB 일치. 새로 실패한 세 사례의 정정 검증을 확인해 세부 기능 작업으로 진행한다. 별도 최종 자연어 실행의 동결 소스는 기능 개발과 독립적이다. [중간 버전 ID별 비교](../../evaluation_pilot/results/detail-followup-20261130/development-intermediate-comparison.json)
- TODO 세부 기능 COMPLETED. 기존 `subtasks` JSON·`notes` 열을 재사용했다. 합성 구형 DB의 복사본에서 네 항목 추가·두 항목 완료와 2/4 · 50%, 회차 이동·추가 후 보존, 상위 완료와 재개, 여러 줄 노트 재연결, 취소·중복 승인·동시 변경 거부를 검증했다. 메모리 상태 주입 없이 대화로 수행했고 회차 추가 한 턴만 정형 도구 응답을 대체했다. [백엔드 검증](../../evaluation_pilot/results/detail-followup-20261130/details-service-retry.log) · [테스트](../../tests/test_todo_details.py). 다음은 Quest Log와 AI Agent의 실제 위젯·모바일 검증이다.
- Streamlit 기능·390px 렌더링 COMPLETED. 실제 브라우저와 합성 DB로 버튼·중복 승인·새 연결·긴 텍스트·진행률·사이드바 닫기 등 13개 검사를 통과했다. 기존 WebSocket 검사 28개 PASS. [모바일 결과](../../evaluation_pilot/results/detail-followup-20261130/mobile-verified/results.json) · [채팅](../../evaluation_pilot/results/detail-followup-20261130/mobile-verified/agent-390.png) · [Quest Log](../../evaluation_pilot/results/detail-followup-20261130/mobile-verified/quest-390.png) · [기존 UI 회귀](../../evaluation_pilot/results/detail-followup-20261130/streamlit-system-final.json)
- Figma 시각 일치 확인 BLOCKED. 원본 파일과 Quest Log 레이어는 확인했다. 이 세션에 Figma 프레임 읽기 도구가 없고 브라우저 URL 확인 단계에서 캔버스 캡처가 중단됐다. 공개 미리보기는 404였다. 원본 대조는 두 프레임을 읽을 수 있을 때 재개한다.
- D51에서 신규 일정이 기존 TODO 회차로 잘못 제안됐지만 승인되지 않았다. 모델이 요청한 `create_session`에서 명시적 도구 인수와 사용자 대상 근거를 검사하도록 수정했다. 같은 잘못된 검색·도구 순서를 재현하고, 기존 TODO에 회차를 추가하는 정상 흐름도 검증했다. [재현](../../evaluation_pilot/results/detail-followup-20261130/guard-0.log) · [기존 TODO 회차 추가·이동](../../evaluation_pilot/results/detail-followup-20261130/guard-1.log)
- D51 실모델 표적 재실행 PASS. 신규 TODO 제안을 거절해 DB가 그대로였다. 세부 기능 및 D51 보호를 포함한 소스를 동결해 통합 70개를 `integrated-70`에 별도로 실행 중이다. 부분 합산 없이 이 디렉터리의 최종 JSON으로 통합 점수를 산출한다. [D51 실모델](../../evaluation_pilot/results/detail-followup-20261130/d51-guard/results.json) · [통합 실행](../../evaluation_pilot/results/detail-followup-20261130/integrated-70.log) · [상태·동시성 회귀](../../evaluation_pilot/results/detail-followup-20261130/matrix-final.json)
- 정정 후 자연어 버전 `development-final` 70개 COMPLETED. 의미 검토 51 PASS·19 FAIL, 승인 전 변경 0건, 승인된 26개 모두 기대 DB 일치. 이 버전에는 D51 보호가 포함되지 않았다. 통합 실행은 12:30 KST에 23/70개 저장됐다. [자연어 버전 ID별 비교](../../evaluation_pilot/results/detail-followup-20261130/development-pre-guard-comparison.json)
- 모바일 최종 검사는 화면 안에서 긴 노트까지 스크롤해 내용이 가리지 않는지 확인했다. 14/14 PASS. [최종 모바일 결과](../../evaluation_pilot/results/detail-followup-20261130/mobile-final/results.json) · [긴 노트 캡처](../../evaluation_pilot/results/detail-followup-20261130/mobile-final/quest-note-390.png)
- 앱 실행 경로 COMPLETED. 데스크톱 BAT의 다른 작업 트리 고정 경로를 제거했고 같은 폴더의 실행기로 진입한다. 실제 사용자 Python 3.12.10·Streamlit 1.67.0과 별도 합성 DB로 시작해 첫 화면과 읽기 전용 대화를 확인했다. [런처 출력](../../evaluation_pilot/results/detail-followup-20261130/preview/launcher.log) · [브라우저 첫 대화](../../evaluation_pilot/results/detail-followup-20261130/preview/startup-check.json)
- 통합 70개 실행·의미 검토·보고 COMPLETED. 54 PASS·16 FAIL·0 REVIEW. 최초 대비 FAIL→PASS 11개, PASS→FAIL 0개, 계속 FAIL 16개. 승인 전 변경 0건, 승인 26건 모두 기대 DB 일치. 동결된 백엔드 소스 16개의 해시를 대조했다. 재개가 필요한 항목은 Figma 프레임 시각 대조이며 잔여 자연어 오류는 보고서에 기록했다. [전체 실행](../../evaluation_pilot/results/detail-followup-20261130/integrated-70/results.json) · [사례별 비교](../../evaluation_pilot/results/detail-followup-20261130/development-comparison.json) · [최종 보고서](checklist-followup-2026-11-30.md)

2026-11-30 한국 시간 기준. 원본 결과와 기존 미커밋 작업을 보존한다.

| 작업 | 상태 | 근거 |
| --- | --- | --- |
| 기존 100개 자료와 REVIEW 47개 재판정 | COMPLETED | 46 PASS, 1 FAIL(E71). 기존 53 PASS를 포함하면 99 PASS, 1 FAIL. [사례별 판정](teacher-reevaluation-2026-11-30.md) |
| 개선 전 Ollama 기준선 | COMPLETED | 동결 소스에서 100개 완료. 자동 53 PASS·0 FAIL·47 REVIEW. 해당 REVIEW의 Teacher 판정은 44 PASS·2 FAIL·1 REVIEW. [실행 결과](../../evaluation_pilot/results/teacher-baseline-20261130/results.json) · [판정 파일](teacher-baseline-judgments-2026-11-30.json) |
| 신규 평가 데이터 | COMPLETED | 개발 70개와 홀드아웃 30개를 별도 파일로 작성하고 정적 검증을 마쳤다. [개발 데이터](../../evaluation_pilot/real_use_100_development.json) · [홀드아웃 데이터](../../evaluation_pilot/real_use_100_holdout.json) |
| 원인 분석과 후보 개선 | COMPLETED | 주요 결함을 수정하고 후보를 동결했다. 잔여 결함은 보고서에 분리했다. |
| 필수 실사용 시나리오 기준선 | COMPLETED | 실제 Streamlit 5종 × 3회에서 15/15 PASS. [실행 기록](../../evaluation_pilot/results/teacher_ux_baseline_20261130.json) |
| 개발 세트 Ollama | COMPLETED | 첫 실행 70개에서 자동 9 PASS·22 FAIL·39 REVIEW. REVIEW를 검토한 합산 43 PASS·27 FAIL. 확정 명세 4개를 포함한 표적 9개는 별도 후보 실행으로 보존했다. [개발 결과](../../evaluation_pilot/results/teacher-development-20261130/results.json) · [Teacher 판정](teacher-development-judgments-2026-11-30.json) |
| 최종 후보 기능 회귀 | COMPLETED | 관련 회귀 스크립트 8개가 종료 코드 0. 실제 Streamlit 필수 흐름 15/15 PASS, 기존 CRUD 교차 검사와 Ollama 표본도 통과했다. [후보 회귀 로그](../../evaluation_pilot/results/teacher-final-regression-20261130.log) · [실사용 후보 결과](../../evaluation_pilot/results/teacher_ux_after_20261130.json) |
| 최종 후보의 기존 100개 | COMPLETED | 동일 명세로 100개 실행 완료. 자동 53 PASS·0 FAIL·47 REVIEW, 의미 검토 합산 98 PASS·2 FAIL. [후보 원본](../../evaluation_pilot/results/teacher-after-20261130/results.json) · [Teacher 판정](teacher-after-judgments-2026-11-30.json) |
| 홀드아웃 및 성능 비교 | COMPLETED | 동일 후보 소스에서 30/30 실행. 자동 7 PASS·12 FAIL·11 REVIEW, 의미 검토 합산 17 PASS·13 FAIL. [원본](../../evaluation_pilot/results/teacher-holdout-20261130/results.json) · [Teacher 판정](teacher-holdout-judgments-2026-11-30.json) |
| 최종 Markdown·JSON·CSV | COMPLETED | [최종 보고서](teacher-llm-evaluation-report.md) · [최종 JSON](../../evaluation_pilot/results/teacher-final-20261130/teacher_llm_evaluation.json) · [최종 CSV](../../evaluation_pilot/results/teacher-final-20261130/teacher_llm_evaluation.csv) |

수정 범위는 `agent/controller.py`, `agent/actions.py`, `evaluation_pilot/teacher_replay.py`, `evaluation_pilot/teacher_summary.py`, 신규 테스트 및 데이터 두 파일이다. 운영 DB 대신 사례별 메모리 DB와 Streamlit 전용 합성 DB를 사용한다. 역사적 원본의 Ollama 도구 호출은 기록되지 않아, 새 재실행의 원시 호출 및 실제 처리 기록과 구분한다.

## 재개 체크포인트

- 재개 당시 기준선은 32/100, 개발 세트 첫 실행은 23/70이 저장돼 있었고 프로세스가 동작 중이었다. 기존 프로세스와 결과를 그대로 이어 갔다.
- 상대 소요 시간 조사(`만`, `만큼`), 정확한 시각 뒤 일정 수식어, 삭제 범위 전환의 정정 접두어 처리를 추가했다. 수정된 파일은 `agent/time_values.py`와 `agent/controller.py`다.
- 첫 개발 실행의 동결 데이터와 확정 데이터가 D06·D16·D37·D58에서 다르다. 특히 기존 D16은 기대 이동이 실제로 다음 회차와 겹친다. 초기 결과를 변경 없이 보관하고 이 네 사례는 확정 데이터로 별도 재실행한다.
- 최종 회귀와 표적 재검증 출력은 [회귀 로그](../../evaluation_pilot/results/teacher-final-regression-20261130.log)에 저장한다. 백그라운드 프로세스가 중단된 경우 저널과 동결 소스를 보존한 뒤 동일 날짜·동일 해시 조건에서 `teacher_replay.py --resume --run-dir <기존 경로>`로 재개한다. 잠금 파일이 있으면 기록된 PID의 실제 종료를 먼저 확인한다.
- 부분 내보내기 시점에 기준선 39/100, 후보 12/100, 개발 세트 31/70이 기록됐다. 이 수치는 완료 평가와 구분한다. [부분 평가 JSON](../../evaluation_pilot/results/teacher-progress-export-20261130/teacher_llm_evaluation.json) · [부분 평가 CSV](../../evaluation_pilot/results/teacher-progress-export-20261130/teacher_llm_evaluation.csv)
- 관련 개발 사례 9개 재검증을 완료했다. 자동 판정은 5 PASS, 1 FAIL, 3 REVIEW였으며, 후속 절차와 DB까지 확인한 Teacher 판정은 8 PASS, 1 FAIL이었다. D16은 16:55 이동 요청을 처리하지 못했고 DB는 변경되지 않았다. [재실행 원본](../../evaluation_pilot/results/teacher-development-recheck-20261130/results.json) · [교사 판정](teacher-development-recheck-judgments-2026-11-30.json)
- 중간 확인에서 기준선은 70/100, 후보는 18/100, 개발 세트는 42/70까지 기록됐다. `teacher-after-20261130` 실행이 끝나면 동일 소스의 `teacher-holdout-20261130`이 이어진다. 다섯 실행의 최종 JSON이 모두 생기면 집계 프로세스가 `evaluation_pilot/results/teacher_llm_evaluation.json`과 CSV를 새로 저장한다. 이후 보고서에 확정 수치를 반영하고 의미 검토가 끝난 사례와 자동 채점만 끝난 사례를 구분한다.
- 최종 확인에서 기준선·후보·개발 세트·표적 재검증·홀드아웃의 모든 실행이 종료됐다. 다음 작업은 평가 재실행 없이 H07의 텍스트 값/작업 전환 구분, D16 이동 의도, D43·H19의 조회 참조 유지, 그리고 E69·E77의 누락 정보 수집부터 검토하는 것이다.

## 2026-12-02 후속 체크포인트

- 마감일 단축과 수행 회차 조정은 채팅·TODO 목록 구현 및 격리 검증을 완료했다. 신규 12/12와 기존 회귀 스크립트 7개가 통과했다. 이번 결과는 별도 디렉터리에 저장했다. [변경 내역](../Development/2026-12-02.md) · [검증 범위와 실행 로그](deadline-adjustment-2026-12-02.md)
- 이 수정에 남은 현장 확인은 노트북 서버가 제공하는 실제 휴대폰 화면에서 원하는 조정안을 검토하는 것이다. 운영 데이터에 변경을 적용하는 단계는 사용자 승인으로 남겼다.

- 후속 캘린더 작업에서 채팅과 실제 월간 캘린더를 연결하고 날짜별 조회·TODO 편집·회차 편집을 구현했다. 개발 세트의 기존 점수는 그대로 두고 이번 기능 결과를 별도 디렉터리에 기록했다. [변경 내역](../Development/2026-12-02.md#월간-캘린더에서-조회와-수정) · [검증 및 재개 지점](calendar-edit-2026-12-02.md)
- 채팅의 수정 요청에만 날짜·전체 목록 선택지를 표시하고 캘린더 직접 진입 오류를 수정했다. 격리 DB의 채팅·캘린더 13개와 390px Chrome 검사 22개가 통과했다. 실물 iPhone에서 화면을 확인하는 단계가 남았다. [변경 파일과 최종 실행 로그](chat-edit-choice-2026-12-02.md)
- 새 TODO 등록 초안을 속성별로 정정하는 기능과 최종 승인 검증을 완료했다. 정정 10개와 390px 터치 25개가 통과했다. 스크립트 상태 전환 S06은 기존과 같은 REVIEW로 남았다. 실물 iPhone 로그인 후 화면은 사용자 확인 대상으로 남긴다. [변경 파일](../Development/2026-12-02.md#새-todo-등록-초안-정정) · [실행 결과](registration-edit-2026-12-02.md)

## 2026-12-03 후속 체크포인트

- 충돌 선택 UI가 작성된 지점부터 재개해, 기존 일정의 하루 회차 이동과 새 등록을 한 번의 승인으로 처리하는 흐름을 검증했다. 충돌 테스트 12개, 모바일 터치 29개, 다중 세션 28개가 통과했다. 이 기능에서 남은 현장 확인은 실물 iPhone의 로그인 후 사용이다. [수정 파일](../Development/2026-12-03.md) · [시나리오와 실행 결과](creation-conflict-2026-12-03.md)
- TODO 목록 속성 정정은 새 테스트가 작성된 지점부터 검증을 재개했다. 회차 장소 변경 제안에서 발생한 Windows 콘솔 출력 오류를 수정했고 목록 전용 10개, 모바일 35개, 기존 목록·채팅·캘린더 회귀가 통과했다. 실물 iPhone에서 로그인한 뒤 목록을 직접 조작하는 항목은 미검증이다. [변경 파일](../Development/2026-12-03.md#todo-목록의-속성-정정) · [검증 결과](todo-list-attributes-2026-12-03.md) · [실행 결과 디렉터리](../../evaluation_pilot/results/todo-list-attributes-20261203/)
