# 일정 참조 수정과 TODO 세부 기능 검증

## 재개 지점

현재 저장소의 개발 세트 첫 전체 실행은 43/70 PASS다. 그 후 선별한 9개에서 8개가 통과했다. 이번 전체 실행은 자연어 수정 후 고정한 버전이며, 재개 시 23개 시나리오가 저장된 프로세스를 이어서 관찰했다. 이전 평가의 원본과 이번 실행 디렉터리를 분리했다. [첫 전체 실행](../../evaluation_pilot/results/teacher-development-20261130/results.json) · [선별 재검사](../../evaluation_pilot/results/teacher-development-recheck-20261130/results.json) · [새 실행 매니페스트](../../evaluation_pilot/results/detail-followup-20261130/development/manifest.json)

## 개발 세트 70개 최종 비교

| 실행 | 의미 검토 PASS | FAIL | REVIEW |
| --- | ---: | ---: | ---: |
| 첫 개발 실행 | 43 (61.4%) | 27 | 0 |
| 첫 자연어 수정 | 50 (71.4%) | 20 | 0 |
| 정정 표현·등록 의향형 보완 | 51 (72.9%) | 19 | 0 |
| 세부 기능 및 기존 TODO 회차 추가 방어 포함 | **54 (77.1%)** | **16** | **0** |

각 행은 해당 버전의 독립적인 70개 전체 실행이다. 8/9 선별 결과는 표에서 제외했다. 최종 자동 판정은 15 PASS·14 FAIL·41 REVIEW였다. D53의 ‘취소되었습니다’ 응답은 제안을 실제로 해제했고 이후 승인도 거부했다. 의미와 DB 동작이 일치해 자동 FAIL을 PASS로 판정했다. 자동 REVIEW 중 D48·D52·D70은 응답이 기대와 달라 FAIL이었다. 최종 70개 중 25개에서 로컬 Ollama를 총 38번 호출했고 나머지 45개는 실제 앱의 Python 경로에서 처리했다. 모의 모델 응답을 전체 점수에 사용하지 않았다. [최종 원시 응답·도구·스냅샷](../../evaluation_pilot/results/detail-followup-20261130/integrated-70/results.json) · [70개 개별 판정과 근거](../../evaluation_pilot/results/detail-followup-20261130/development-comparison.json)

| 첫 실행 → 통합 실행 | 건수 | 시나리오 |
| --- | ---: | --- |
| FAIL → PASS | 11 | D02, D04, D07, D16, D19, D23, D26, D40, D43, D53, D69 |
| PASS → FAIL | 0 | 없음 |
| FAIL → FAIL | 16 | D22, D24, D27, D28, D29, D45, D48, D50, D52, D55, D59, D60, D63, D64, D67, D70 |
| PASS → PASS | 43 | 기존 PASS 전체 |

명세가 달라진 네 사례 중 D16이 FAIL에서 PASS로 바뀌었다. 같은 명세의 66개만 비교하면 40/66에서 50/66으로 늘었다. 모델 응답 변동이 포함되므로 11건의 증가를 모두 코드의 효과로 돌릴 수 없다.

중간 버전에서 새로 발견한 D47·D49는 정정절 뒤의 TODO ID를 정확히 해석한 뒤 복구됐다. D51은 모델이 신규 TODO 요청에 기존 운동 TODO 회차를 추가하는 잘못된 제안을 냈다. 러너는 이를 승인하지 않았다. 도구 인수의 TODO ID와 사용자 발화의 기존 TODO 근거를 검증한 뒤 표적·통합 실행 모두 새 TODO 제안을 만들었고 시나리오의 거절을 반영했다. 통합 실행에서 **승인 전 변경 0건**, **승인 26건 모두 기대한 최종 DB와 일치**했다. 원본 100개 데이터와 3차 역사적 평가 파일의 해시도 기존 기록과 일치했다. [정정 전후 세 사례](../../evaluation_pilot/results/detail-followup-20261130/correction-recheck/results.json) · [정정 후 전체 비교](../../evaluation_pilot/results/detail-followup-20261130/development-pre-guard-comparison.json) · [D51 표적 결과](../../evaluation_pilot/results/detail-followup-20261130/d51-guard/results.json)

## 남은 오류

- 삭제 범위와 대상 선택(D22·D24·D27·D28·D45·D50·D63·D70)에서 사용자가 지정한 대상을 다시 묻거나 범위를 바꾼 제안을 완성하지 못했다. D45는 직전 화면의 3번 TODO로 이름을 바꾸는 표현이다.
- D48은 운동 60분을 15:00~15:30으로 표시했다. D52는 활성 제안이 없는 ‘승인할게’에 변경을 적용한다고 답했다. 실제 DB는 그대로였다.
- 등록·정정(D29·D55·D59·D60·D64·D67)에서는 반복 수식어와 제목 분리, 새 TODO 생성 시 명령처럼 보이는 인용 제목, 시각·소요 시간 재지정, 한글 수사 처리가 남았다. D55는 기존 TODO 이름 변경과 별개로 새 TODO를 등록할 때 발생한다.

## 자연어 재현

| 대화 | 처음 실패한 지점 | 수정 후 승인 결과 |
| --- | --- | --- |
| H07 | 제목 슬롯에 입력한 ‘달리기 기록 삭제 검토’를 DELETE로 분류해 초안을 지웠다. | TODO 11의 제목만 새 문자열로 바뀌었다. |
| H19 | 시작 시각을 맞게 답했지만 모델 조회 결과에서 사용자에게 보여 준 회차를 후속 턴까지 특정하지 못했다. | 1번 운동 회차를 15:00에서 14:20으로 옮겼고 60분을 유지했다. |
| D43 | 직전 조회에서 특정한 운동을 다시 물었고 이동 제안을 만들지 못했다. | 1번 회차만 승인 후 16:40으로 옮겼다. |

날짜와 제목이 있는 시작 시각 질문은 DB에서 답하고, 표시한 회차의 ID·TODO·날짜·시각·소요 시간·장소·고정 여부·제목을 선택 시 다시 확인한다. 다중 결과의 목록 번호는 표시 순서로 해석한다. 새 제목의 명령 명사, 독립 삭제, 중복 승인, 오래된 조회, 잘못된 ID를 격리 DB로 검증했다. H07·H19의 문의 턴은 자동 REVIEW였고, 두 사례 모두 제안 인수와 승인 후 전체 DB가 기대와 일치했다. 두 흐름은 모델 호출 없이 처리됐다. [표적 재현](../../evaluation_pilot/results/detail-followup-20261130/targeted/results.json) · [실행 로그](../../evaluation_pilot/results/detail-followup-20261130/nlp-focused.log) · [승인 회귀](../../evaluation_pilot/results/detail-followup-20261130/evaluation-regressions-retry.log)

## 평가 조건

두 전체 실행에서 로컬 모델 `qwen3:4b`, Ollama URL, 한국 기준일, 시나리오 ID 70개, 픽스처, 승인 입력이 같았다. D06·D16·D37·D58은 첫 실행 이후 확정한 명세를 사용해 일대일 점수 변화에 명세 차이가 포함된다. 명령을 받은 앱은 실제 SQLite를 사용하며 각 사례는 별도의 메모리 DB에서 시작한다. 자동 FAIL의 누락·오류와 의미 검토가 필요한 응답은 원시 턴과 DB 기록을 함께 확인한다.

## 체크리스트와 노트

기존 `todo.subtasks`의 항목 이름·상태 JSON과 `todo.notes`의 자유 텍스트를 사용한다. 체크리스트가 없으면 ‘세부 할 일 없음’, 있으면 완료 수·전체 수·백분율을 표시한다. 기존 상위 TODO 정책에 따라 모든 항목이 완료면 완료, 모두 미진행이면 미진행, 나머지는 진행 중이다. 완료된 항목을 다시 열면 상위 상태도 다시 계산한다. 세부 정보 변경은 다른 연결에서 같은 TODO를 편집했을 때 오래된 제안을 거절한다.

구형 스키마에서 합성 TODO 두 건과 수행 회차를 만든 다음 DB를 닫고 파일을 복사했다. 복사본만 앱으로 열어 데이터와 승인 전후 차이를 검사했고 원본 파일 해시를 비교했다. 첫 대화에서 네 항목을 추가하고 그중 두 개를 완료해 2/4 · 50%가 됐다. 회차 이동과 추가 뒤 TODO 행 전체가 그대로였다. 노트·체크리스트는 실제 앱 코드로 처리했으며, 회차 추가만 모델의 정형 응답을 대체해 도구부터 승인까지 검증했다. 다른 연결로 메모를 읽고, 취소·중복 승인·다른 연결의 편집과 동명 TODO 선택도 확인했다. [서비스·대화 로그](../../evaluation_pilot/results/detail-followup-20261130/legacy-details-final.log)

## 모바일 화면

실제 Streamlit 서버와 별도 헤드리스 Chromium에서 390 × 844 CSS 픽셀로 14개 항목을 검증했다. 프로젝트 제출 TODO의 네 항목과 두 개의 완료 상태, 승인된 노트를 새 브라우저 연결에서 다시 읽었다. 긴 제목은 여섯 줄로 줄바꿈됐고, 띄어쓰기가 없는 긴 노트를 스크롤해 가로 잘림과 가림을 확인했다. 승인·취소 버튼은 각각 358 × 40 픽셀로 두 줄에 배치됐다. 기존 WebSocket 화면 회귀는 28/28 PASS였다. [브라우저 검사](../../evaluation_pilot/results/detail-followup-20261130/mobile-final/results.json) · [AI Agent](../../evaluation_pilot/results/detail-followup-20261130/mobile-final/agent-390.png) · [Quest Log](../../evaluation_pilot/results/detail-followup-20261130/mobile-final/quest-390.png) · [긴 노트](../../evaluation_pilot/results/detail-followup-20261130/mobile-final/quest-note-390.png) · [기존 화면 회귀](../../evaluation_pilot/results/detail-followup-20261130/streamlit-system-final.json)

Figma 원본 탭에서 파일과 Quest Log 레이어 이름을 확인했다. 설치된 플러그인의 디자인 조회 도구가 이 세션에 제공되지 않았고, 브라우저 URL을 검증할 수 없어 원본 캔버스 캡처가 중단됐다. 공개 미리보기는 404였다. 두 프레임과의 색상·서체·간격·도상 일치 여부는 미검증이다. [Quest Log 원본](https://www.figma.com/design/RnEO0CjM0KP7zGg9q9MtQ1/AI-Agent---Mobile-UI?node-id=12-111) · [AI Agent 원본](https://www.figma.com/design/RnEO0CjM0KP7zGg9q9MtQ1/AI-Agent---Mobile-UI?node-id=9-2)

## 실행기 확인

Windows 데스크톱 실행 파일은 예전 D 드라이브의 고정 경로를 사용하고 있었다. 같은 폴더의 공통 실행기를 호출하도록 변경한 뒤, 사용자 환경의 Python 3.12.10·Streamlit 1.67.0으로 현재 체크아웃을 열었다. 격리 DB에 예시 TODO를 하나 준비하고 390px의 새 브라우저에서 ‘프로젝트 제출 진행률 보여줘’에 ‘세부 할 일 없음’이 표시되는 것까지 확인했다. [데스크톱 실행기](../../Start_AI_Schedule_Agent_Desktop.bat) · [실행 출력](../../evaluation_pilot/results/detail-followup-20261130/preview/launcher.log) · [실제 첫 대화](../../evaluation_pilot/results/detail-followup-20261130/preview/startup-check.json)
