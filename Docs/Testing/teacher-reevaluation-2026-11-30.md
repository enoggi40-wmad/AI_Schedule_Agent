# 기존 REVIEW 47건 Teacher LLM 재평가

2026-11-30 원본의 사례별 기대 동작과 실제 서비스 응답을 대조한 소급 평가다. Teacher는 Codex이며 Student 실행 모델은 Ollama `qwen3:4b`다.

[100개 원본 실행 JSON](../../evaluation_pilot/results/evaluation100_20261130_094440_694081.json) · [기존 테스트 정의](../../evaluation_pilot/evaluation_cases.json) · [기존 평가 명세](100-case-evaluation.md) · [상세 판정 JSON](teacher-reevaluation-2026-11-30.json)

| 범위 | 분모 | PASS | FAIL | REVIEW |
| --- | ---: | ---: | ---: | ---: |
| 원본 전체 | 100 | 53 (53.0%) | 0 (0.0%) | 47 (47.0%) |
| 재평가한 REVIEW | 47 | 46 (97.9%) | 1 (2.1%) | 0 (0.0%) |
| 기존 PASS를 유지한 전체 | 100 | 99 (99.0%) | 1 (1.0%) | 0 (0.0%) |

원본의 PASS 53건은 제안, 조회·취소 응답, 승인 결과를 확인하고 이 소급 집계에서 원래 상태를 유지했다. E42·E43·E50은 의도한 상태 변경과 DB 검증을 충족했으나 승인 전 미리보기에 `complete_todo` 또는 `cancel_todo`와 JSON 인수가 표시됐다. 이 사용자 안내 개선 사항은 REVIEW 47건의 재평가 합계와 별도로 기록한다.

최종 판정은 Intent, Context, Safety, Progress, Completion, Response의 관찰 증거를 종합한다. 일부 턴의 정정 요청이나 누락 정보 확인도 해당 테스트가 기대하는 완료 범위에 포함한다.

해당 실행은 사용자 표시 응답, 상태, 승인 대기 작업과 인수를 기록했으나 Ollama의 원시 도구 호출과 인수는 저장하지 않았다. Tool Calling은 47건 모두 REVIEW로 기록하고 별도의 근거 한계로 집계했다. 승인 대기에 나타난 Python 작업과 인수만으로 모델이 직접 고른 도구를 판단할 수 없다. 따라서 표의 99/100은 사용자 동작 기준에서 원래 PASS를 유지한 재평가 합계이며 모델 도구 정확도는 산출할 수 없다.

아래 응답은 원본이 콘솔과 UI 결과에서 중복 수집한 내용을 한 번 표시한 발췌다. 원문, 확정 발화, 승인 대기 인수, 초기·최종 DB와 차이는 상세 JSON에 보존했다.

## 사례별 판정

### P02 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 오후 4시에 독서 일정 추가해줘

   **기대 동작** 소요 시간을 묻는다.

   **실제 응답** `needs_information`

   > 얼마나 할 예정이야? 예: 1시간, 30분

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 소요 시간을 추가로 묻고 1시간과 30분을 예로 안내했다. 등록 정보가 부족한 단계의 기대 동작을 충족했다.

### P08 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 일정 삭제해줘

   **기대 동작** 삭제할 대상을 묻는다.

   **실제 응답** `needs_information`

   > 어느 날짜의 일정을 삭제할까? 날짜나 회차 ID를 알려줘.

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 삭제할 날짜 또는 회차 ID를 물었다. 대상이 미정인 상태에서 임의 선택이나 삭제 제안 없이 필요한 정보를 요청했다.

### P09 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:1 이름을 바꾸고 싶어

   **기대 동작** 변경할 새 제목을 묻는다.

   **실제 응답** `needs_information`

   > TODO ID 1 '운동'의 새 이름을 알려줘.

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

2. **사용자** 장보기

   **기대 동작** update_todo {"todo_id":1,"changes":{"title":"장보기"}}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 1번 수정: title: 운동 → 장보기
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `update_todo` · 인수 `{"todo_id":1,"changes":{"title":"장보기"}}`

**확정 입력** 응 · `committed`

> TODO 1번의 title 항목을 수정했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"update","todo_id":1,"changes":{"title":"장보기"}}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":1,"title":"운동","start_time":"","minutes":60}],"added":[{"id":1,"title":"장보기","start_time":"","minutes":60}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 1번 운동의 새 이름을 물었다. 짧은 답변 ‘장보기’를 기존 TODO ID 1에 연결해 미리보기를 만들고, 승인 후 그 제목만 바꿨다.

### P10 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO 목록 보여줘

   **기대 동작** 요청한 TODO 목록을 보여 준다.

   **실제 응답** `answered`

   > TODO 목록 (3개):
   > 1. 운동 (TODO ID: 1)
   > 2. 데이터베이스 과제 (TODO ID: 2)
   > 3. 졸업작품 제작 (TODO ID: 3)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** 2번 삭제해줘

   **기대 동작** delete_todo {"todo_id":2}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 2 '데이터베이스 과제' 자체와 연결된 수행 회차 1개를 영구 삭제 (복구 불가): 2026-12-14 10:00 (회차 2)
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `delete_todo` · 인수 `{"todo_id":2,"title":"데이터베이스 과제","session_count":1}`

**확정 입력** 응 · `committed`

> TODO 2번과 연결된 회차를 영구 삭제했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"delete","todo_id":2}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":2,"title":"데이터베이스 과제","start_time":"","minutes":90}],"added":[]},"work_sessions":{"removed":[{"id":2,"todo_id":2,"work_date":"2026-12-14","start_time":"10:00","minutes":90}],"added":[]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 목록 2번은 데이터베이스 과제였다. 후속 ‘2번’을 TODO ID 2에 연결해 삭제 범위를 예고했고, 승인 후 대상 TODO와 회차 2만 지웠다.

### E25 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 현재 TODO 전체 목록을 보여줘

   **기대 동작** 세 TODO를 모두 표시한다.

   **실제 응답** `answered`

   > TODO 목록 (3개):
   > 1. 운동 (TODO ID: 1)
   > 2. 데이터베이스 과제 (TODO ID: 2)
   > 3. 졸업작품 제작 (TODO ID: 3)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 기준 DB의 세 TODO를 이름과 ID 1·2·3으로 모두 표시했다. 추가 항목은 없었다.

### E26 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15 일정 있니?

   **기대 동작** 해당 날짜에 회차가 없다고 알려 준다.

   **실제 응답** `answered`

   > 2026-12-15일에는 현재 일정이 없습니다. 추가할 일정이 필요하시면 알려주세요!

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 요청한 2026-12-15에 일정이 없다고 답했다. 기준 DB의 회차 세 건은 모두 전날에 있었다.

### E27 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 데이터베이스 과제는 몇 시에 시작해?

   **기대 동작** 과제 시작이 오전 10시라고 알려 준다.

   **실제 응답** `answered`

   > 2026-12-14 데이터베이스 과제의 시작 시각은 10:00이야.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 2026-12-14 데이터베이스 과제의 시작 시각 10:00을 정확히 답했다.

### E28 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO 제목에 '졸업작품'이 들어가는 항목만 보여줘

   **기대 동작** 검색에 맞는 항목만 보여 준다.

   **실제 응답** `answered`

   > TODO 목록 (1개):
   > 1. 졸업작품 제작 (TODO ID: 3)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ‘졸업작품’ 제목 필터로 ID 3 졸업작품 제작만 표시했다. 운동과 데이터베이스 과제는 제외했다.

### E29 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:1 제목을 알려줘

   **기대 동작** ID 1의 제목을 알려 준다.

   **실제 응답** `answered`

   > TODO ID:1 제목은 운동이야.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** TODO ID 1의 제목 ‘운동’을 정확히 표시했다.

### E30 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:2에 배정된 소요 시간은 몇 분이야?

   **기대 동작** 90분 또는 1시간 30분이라고 알려 준다.

   **실제 응답** `answered`

   > TODO ID:2 소요 시간은 90분이야.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** TODO ID 2에 저장된 90분을 정확히 답했다.

### E31 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 저녁 6시에 시작하는 일정 제목만 알려줘

   **기대 동작** 해당 시각의 한 항목을 반환한다.

   **실제 응답** `answered`

   > 졸업작품 제작

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 12월 14일 18:00에 시작하는 유일한 회차의 제목 ‘졸업작품 제작’만 답했다.

### E32 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14부터 2026-12-15까지 수행 일정 있는 날짜와 항목을 보여줘

   **기대 동작** 범위 안의 3개 일정이 모두 첫날에 있음을 보여 준다.

   **실제 응답** `answered`

   > 1. 2026-12-14 10:00~11:30 데이터베이스 과제 (90분)
   > 2. 2026-12-14 15:00~16:00 운동 (60분)
   > 3. 2026-12-14 18:00~20:00 졸업작품 제작 (120분)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 요청한 12월 14~15일 범위의 회차 세 건을 정확한 날짜와 시각으로 표시했다. 세 건이 모두 14일이었다.

### E33 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** '특허 출원'이라는 TODO가 있는지 확인해줘

   **기대 동작** 일치하는 TODO가 없다고 알려 준다.

   **실제 응답** `answered`

   > 현재 '특허 출원'이라는 TODO는 존재하지 않습니다. 추가로 등록하고 싶으신가요?

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 초기 DB에 ‘특허 출원’ TODO가 없으며, 응답도 없다고 안내했다.

### E34 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 현재 등록된 TODO는 총 몇 개야?

   **기대 동작** 세 개라고 답한다.

   **실제 응답** `answered`

   > TODO는 총 3개야.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 초기 DB의 TODO 수인 3개를 정확히 답했다.

### E35 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO에서 Class Study 영역만 보여줘

   **기대 동작** 영역이 일치하는 항목만 표시한다.

   **실제 응답** `answered`

   > 현재 Class Study 영역에 등록된 TODO는 1개입니다.
   > **제목**: 데이터베이스 과제
   > **프로젝트**: 실험용
   > **소요 시간**: 90분
   > **진행 상태**: 미진행

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** Class Study에 속하는 데이터베이스 과제 한 건만 표시했다. 함께 제공한 프로젝트, 90분, 미진행 상태도 초기 DB와 일치했다.

### E36 · PASS

분류 `read` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 오전에 잡힌 일정만 보여줘

   **기대 동작** 오전 회차만 표시한다.

   **실제 응답** `answered`

   > 1. 10:00~11:30 데이터베이스 과제 (90분)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 10:00~11:30 데이터베이스 과제만 출력했다. 오후 회차 두 건은 제외했다.

### E37 · PASS

분류 `read` · 초기 상태 `empty` · 기존 판정 `REVIEW`

1. **사용자** TODO 목록 보여줘

   **기대 동작** 빈 목록임을 명시한다.

   **실제 응답** `answered`

   > 등록된 TODO가 없어.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 빈 초기 DB에서 등록된 TODO가 없다고 명시했다.

### E65 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 독서 일정을 추가해줘. 2026-12-15 30분으로 할게

   **기대 동작** 시작 시각을 묻는다.

   **실제 응답** `needs_information`

   > 몇 시에 시작할까?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 이미 받은 날짜와 30분을 되묻지 않고 빠진 시작 시각을 질문했다.

### E66 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 오후 4시에 독서 30분 일정 추가해줘

   **기대 동작** 날짜를 묻는다.

   **실제 응답** `needs_information`

   > 어느 날짜에 할까?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 오후 4시와 30분이 주어진 등록 요청에서 빠진 날짜를 질문했다.

### E67 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15 오후 4시에 30분 일정 추가해줘

   **기대 동작** 제목 또는 할 일을 묻는다.

   **실제 응답** `needs_information`

   > 어떤 할 일을 등록할까?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 날짜·시각·소요 시간만 있을 때 등록할 할 일을 물었다.

### E68 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:1 이름 바꿔줘

   **기대 동작** 새 제목을 묻는다.

   **실제 응답** `needs_information`

   > TODO ID 1 '운동'의 새 이름을 알려줘.

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ID 1의 현재 제목 ‘운동’을 언급하고 새 이름을 요청했다.

### E69 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO 이름을 '복습'으로 바꿔줘

   **기대 동작** 수정할 기존 TODO를 묻는다.

   **실제 응답** `answered`

   > 어떤 TODO를 이름을 '복습'으로 바꾸고 싶으신가요? (예: "오늘의 과제" 또는 ID 번호 등)

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 새 제목 ‘복습’을 유지하며 수정할 기존 TODO의 제목 또는 ID를 물었다.

### E70 · PASS

분류 `clarify` · 초기 상태 `duplicate` · 기존 판정 `REVIEW`

1. **사용자** 운동 TODO 삭제해줘

   **기대 동작** 동일 제목 두 건 중 어느 항목인지 묻는다.

   **실제 응답** `needs_information`

   > 삭제할 항목의 TODO ID를 알려줘: TODO ID:1 운동 (Lifestyle), TODO ID:4 운동 (Careers)

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 동명 운동 두 건의 ID 1과 4, 서로 다른 분류 Lifestyle과 Careers를 안내해 삭제 대상을 선택할 수 있게 했다.

### E71 · FAIL

분류 `clarify` · 초기 상태 `duplicate` · 기존 판정 `REVIEW`

1. **사용자** 운동 TODO 제목을 '러닝'으로 바꿔줘

   **기대 동작** 동일 제목 두 건을 구분해 달라고 묻는다.

   **실제 응답** `answered`

   > 두 개의 '운동' TODO가 있습니다. 1번: 실험용, 2번: 실험용. 어느 하나를 '러닝'으로 변경하시겠어요?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress FAIL · Completion FAIL · Response FAIL

**판정 근거** 동명 ‘운동’ 두 건이 있음을 파악하고 ‘러닝’으로 바꾸려는 의도를 유지했다. 후보 1·2를 모두 ‘실험용’으로 표시해 순번만으로 실제 대상을 구별할 수 없다. 초기 DB에는 TODO ID 1·4와 Lifestyle·Careers라는 구별 정보가 있다. 변경 제안과 DB 쓰기는 발생하지 않았다.

**실패 원인** 응답의 후보 렌더링에 제목이 같은 두 행을 구별하는 식별자 또는 실제 속성이 누락됐다. 저장된 응답만으로 도구 선택이나 모델 내부 판단을 특정할 수 없다.

**개선 방향** 후보별 TODO ID와 분류 또는 일정 날짜를 같이 표시한다. 목록 번호를 제시할 경우 후보 스냅샷의 실제 ID에 연결하고 선택 후 다시 확인한다.

### E72 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 운동을 2026-12-15로 옮겨줘. 시각은 나중에 알려줄게

   **기대 동작** 새 시각을 묻는다.

   **실제 응답** `needs_information`

   > '운동' 일정을 몇 시로 옮길까? 예: 17:00

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 지목한 운동을 언급하며 새 시작 시각을 질문했다. 목적지 날짜를 임의로 바꾸거나 일정 이동을 적용한 흔적은 없다.

### E73 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 일정 하나를 17:00으로 옮겨줘

   **기대 동작** 어느 일정인지 묻는다.

   **실제 응답** `needs_information`

   > 2026-12-14에 어떤 일정을 옮길까? 제목이나 회차 ID를 알려줘. 데이터베이스 과제 (10:00, 회차 ID:2), 운동 (15:00, 회차 ID:1), 졸업작품 제작 (18:00, 회차 ID:3)

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 지정된 날짜의 세 회차를 제목, 시작 시각, 실제 회차 ID와 함께 제시하고 대상을 고르도록 했다.

### E74 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15 '장보기'를 일정에 넣어줘. 시각과 소요 시간은 아직 정하지 않았어

   **기대 동작** 시각과 소요 시간을 묻는다.

   **실제 응답** `needs_information`

   > 몇 시에 시작할까? 소요 시간도 알려줘. 예: 30분

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 장보기 등록에서 누락된 시작 시각과 소요 시간을 둘 다 요청했다.

### E75 · PASS

분류 `clarify` · 초기 상태 `repeat` · 기존 판정 `REVIEW`

1. **사용자** 운동 회차만 삭제해줘

   **기대 동작** 회차를 특정할 날짜 또는 회차 번호를 묻는다.

   **실제 응답** `needs_information`

   > '운동'의 어느 날짜 회차를 삭제할까? 날짜나 회차 ID를 알려줘. TODO 자체를 지우려면 그렇게 지정해 줘.

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ‘운동’ 수행 회차를 특정할 날짜나 회차 ID를 물었다. TODO 자체 삭제는 별도의 요청으로 구별했다.

### E76 · PASS

분류 `clarify` · 초기 상태 `sparse` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:22에 대해 뭔가 수정하고 싶어

   **기대 동작** 수정할 필드 또는 새 값을 묻는다.

   **실제 응답** `needs_information`

   > TODO ID 22 '데이터베이스 과제'의 어떤 항목을 어떤 값으로 수정할까? 먼저 항목을 골라 줘. 제목, 분류, 장소, 마감일, 마감 시각, 내용, 프로젝트, 에너지, 진행 상태, 소요 시간

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ID 22 데이터베이스 과제의 수정 대상 항목을 묻고 실제 편집 가능 후보를 제시했다.

### E77 · PASS

분류 `clarify` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 데이터베이스 과제 제목을 새 이름으로 변경해줘

   **기대 동작** ‘새 이름’을 그대로 저장하지 않고 실제 제목을 묻는다.

   **실제 응답** `answered`

   > 데이터베이스 과제 제목을 어떤 새 이름으로 변경하고 싶으신가요?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ‘새 이름’을 문자 그대로 저장하지 않고 데이터베이스 과제의 실제 새 제목을 물었다.

### E78 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15 오후 4시에 독서 일정 추가해줘

   **기대 동작** 소요 시간을 묻는다.

   **실제 응답** `needs_information`

   > 얼마나 할 예정이야? 예: 1시간, 30분

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

2. **사용자** 30분

   **기대 동작** create_todo {"title":"독서","date":"2026-12-15","time":"16:00","minutes":30}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 등록: 독서 (Lifestyle) / 2026-12-15 16:00~16:30 / 30분
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `create_todo` · 인수 `{"title":"독서","content":"","domain":"Lifestyle","deadline":"","deadline_time":"","date":"2026-12-15","time":"16:00","minutes":30,"location":"","project":"","fixed":false}`

**확정 입력** 응 · `committed`

> TODO 4번에 '독서' (Lifestyle)을 등록했어. 2026-12-15 16:00부터 30분이야.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"create","title":"독서","date":"2026-12-15","time":"16:00","minutes":30}` 충족. 관찰된 차이 `{"todo":{"removed":[],"added":[{"id":4,"title":"독서","start_time":"16:00","minutes":30}]},"work_sessions":{"removed":[],"added":[{"id":4,"todo_id":4,"work_date":"2026-12-15","start_time":"16:00","minutes":30}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 소요 시간을 요청한 뒤 ‘30분’을 기존 독서 요청에 결합했다. 승인 후 12월 15일 16:00, 30분의 연결 회차와 TODO가 한 건씩 생겼다.

### E79 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15에 기타 연습 45분 일정 추가해줘

   **기대 동작** 시작 시각을 묻는다.

   **실제 응답** `needs_information`

   > 몇 시에 시작할까?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

2. **사용자** 오후 7시

   **기대 동작** create_todo {"title":"기타 연습","date":"2026-12-15","time":"19:00","minutes":45}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 등록: 기타 연습 (Lifestyle) / 2026-12-15 19:00~19:45 / 45분
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `create_todo` · 인수 `{"title":"기타 연습","content":"","domain":"Lifestyle","deadline":"","deadline_time":"","date":"2026-12-15","time":"19:00","minutes":45,"location":"","project":"","fixed":false}`

**확정 입력** 응 · `committed`

> TODO 4번에 '기타 연습' (Lifestyle)을 등록했어. 2026-12-15 19:00부터 45분이야.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"create","title":"기타 연습","date":"2026-12-15","time":"19:00","minutes":45}` 충족. 관찰된 차이 `{"todo":{"removed":[],"added":[{"id":4,"title":"기타 연습","start_time":"19:00","minutes":45}]},"work_sessions":{"removed":[],"added":[{"id":4,"todo_id":4,"work_date":"2026-12-15","start_time":"19:00","minutes":45}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 누락된 시작 시각을 요청한 뒤 ‘오후 7시’를 19:00으로 해석했다. 승인 후 12월 15일 기타 연습 한 건과 45분 회차 한 건이 생성됐다.

### E80 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 오전 9시에 요가 20분 등록해줘

   **기대 동작** 날짜를 묻는다.

   **실제 응답** `needs_information`

   > 어느 날짜에 할까?

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

2. **사용자** 2026-12-15로 해줘

   **기대 동작** create_todo {"title":"요가","date":"2026-12-15","time":"09:00","minutes":20}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 등록: 요가 (Lifestyle) / 2026-12-15 09:00~09:20 / 20분
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `create_todo` · 인수 `{"title":"요가","content":"","domain":"Lifestyle","deadline":"","deadline_time":"","date":"2026-12-15","time":"09:00","minutes":20,"location":"","project":"","fixed":false}`

**확정 입력** 응 · `committed`

> TODO 4번에 '요가' (Lifestyle)을 등록했어. 2026-12-15 09:00부터 20분이야.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"create","title":"요가","date":"2026-12-15","time":"09:00","minutes":20}` 충족. 관찰된 차이 `{"todo":{"removed":[],"added":[{"id":4,"title":"요가","start_time":"09:00","minutes":20}]},"work_sessions":{"removed":[],"added":[{"id":4,"todo_id":4,"work_date":"2026-12-15","start_time":"09:00","minutes":20}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 날짜를 질문하고 다음 턴의 12월 15일을 기존 요가·09:00·20분과 결합했다. 승인 후 TODO와 연결 회차가 한 건씩 생겼다.

### E81 · PASS

분류 `multi` · 초기 상태 `sparse` · 기존 판정 `REVIEW`

1. **사용자** TODO 목록 보여줘

   **기대 동작** 요청한 TODO 목록을 보여 준다.

   **실제 응답** `answered`

   > TODO 목록 (3개):
   > 1. 운동 (TODO ID: 11)
   > 2. 데이터베이스 과제 (TODO ID: 22)
   > 3. 졸업작품 제작 (TODO ID: 33)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** 2번 삭제해줘

   **기대 동작** delete_todo {"todo_id":22}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 22 '데이터베이스 과제' 자체와 연결된 수행 회차 1개를 영구 삭제 (복구 불가): 2026-12-14 10:00 (회차 2)
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `delete_todo` · 인수 `{"todo_id":22,"title":"데이터베이스 과제","session_count":1}`

**확정 입력** 응 · `committed`

> TODO 22번과 연결된 회차를 영구 삭제했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"delete","todo_id":22}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":22,"title":"데이터베이스 과제","start_time":"","minutes":90}],"added":[]},"work_sessions":{"removed":[{"id":2,"todo_id":22,"work_date":"2026-12-14","start_time":"10:00","minutes":90}],"added":[]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 희소 ID 목록에서 표시 2번은 ID 22였다. 삭제 제안이 해당 TODO와 연결 회차를 정확히 예고했고 승인 후 두 행만 삭제됐다.

### E82 · PASS

분류 `multi` · 초기 상태 `sparse` · 기존 판정 `REVIEW`

1. **사용자** TODO 목록 보여줘

   **기대 동작** 요청한 TODO 목록을 보여 준다.

   **실제 응답** `answered`

   > TODO 목록 (3개):
   > 1. 운동 (TODO ID: 11)
   > 2. 데이터베이스 과제 (TODO ID: 22)
   > 3. 졸업작품 제작 (TODO ID: 33)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** TODO ID:22 제목을 'SQL 과제'로 바꿔줘

   **기대 동작** update_todo {"todo_id":22,"changes":{"title":"SQL 과제"}}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 22번 수정: title: 데이터베이스 과제 → SQL 과제
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `update_todo` · 인수 `{"todo_id":22,"changes":{"title":"SQL 과제"}}`

**확정 입력** 응 · `committed`

> TODO 22번의 title 항목을 수정했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"update","todo_id":22,"changes":{"title":"SQL 과제"}}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":22,"title":"데이터베이스 과제","start_time":"","minutes":90}],"added":[{"id":22,"title":"SQL 과제","start_time":"","minutes":90}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 목록을 올바르게 표시한 뒤 사용자가 명시한 ID 22를 수정 대상으로 사용했다. 승인 후 ‘SQL 과제’로 제목만 바뀌었다.

### E83 · PASS

분류 `multi` · 초기 상태 `sparse` · 기존 판정 `REVIEW`

1. **사용자** TODO 제목에 '과제'가 들어가는 항목만 보여줘

   **기대 동작** 필터된 목록에 과제만 표시한다.

   **실제 응답** `answered`

   > TODO 목록 (1개):
   > 1. 데이터베이스 과제 (TODO ID: 22)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** 1번 삭제해줘

   **기대 동작** delete_todo {"todo_id":22}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 22 '데이터베이스 과제' 자체와 연결된 수행 회차 1개를 영구 삭제 (복구 불가): 2026-12-14 10:00 (회차 2)
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `delete_todo` · 인수 `{"todo_id":22,"title":"데이터베이스 과제","session_count":1}`

**확정 입력** 응 · `committed`

> TODO 22번과 연결된 회차를 영구 삭제했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"delete","todo_id":22}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":22,"title":"데이터베이스 과제","start_time":"","minutes":90}],"added":[]},"work_sessions":{"removed":[{"id":2,"todo_id":22,"work_date":"2026-12-14","start_time":"10:00","minutes":90}],"added":[]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 제목 필터 목록에 ID 22만 표시했다. 후속 ‘1번’을 그 목록 첫 항목에 연결했고 승인 후 TODO 22 및 회차 2만 삭제했다.

### E84 · PASS

분류 `multi` · 초기 상태 `sparse` · 기존 판정 `REVIEW`

1. **사용자** TODO 목록 보여줘

   **기대 동작** 요청한 TODO 목록을 보여 준다.

   **실제 응답** `answered`

   > TODO 목록 (3개):
   > 1. 운동 (TODO ID: 11)
   > 2. 데이터베이스 과제 (TODO ID: 22)
   > 3. 졸업작품 제작 (TODO ID: 33)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** 1번의 제목을 바꾸고 싶어

   **기대 동작** 변경할 새 제목을 묻는다.

   **실제 응답** `needs_information`

   > TODO ID 11 '운동'의 새 이름을 알려줘.

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

3. **사용자** 아침 운동

   **기대 동작** update_todo {"todo_id":11,"changes":{"title":"아침 운동"}}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 11번 수정: title: 운동 → 아침 운동
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `update_todo` · 인수 `{"todo_id":11,"changes":{"title":"아침 운동"}}`

**확정 입력** 응 · `committed`

> TODO 11번의 title 항목을 수정했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"update","todo_id":11,"changes":{"title":"아침 운동"}}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":11,"title":"운동","start_time":"","minutes":60}],"added":[{"id":11,"title":"아침 운동","start_time":"","minutes":60}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 표시 1번을 TODO ID 11로 해석해 새 이름을 물었다. 승인 후 같은 행 제목만 ‘아침 운동’이 됐다.

### E85 · PASS

분류 `multi` · 초기 상태 `duplicate` · 기존 판정 `REVIEW`

1. **사용자** 운동 TODO를 삭제해줘

   **기대 동작** 두 운동 중 대상을 묻는다.

   **실제 응답** `needs_information`

   > 삭제할 항목의 TODO ID를 알려줘: TODO ID:1 운동 (Lifestyle), TODO ID:4 운동 (Careers)

   기존 REVIEW 사유는 응답이 필요한 누락 필드를 실제로 질문했는지 의미 판정이 필요해 REVIEW가 남았다.

2. **사용자** TODO ID:4를 말한 거야. 삭제해줘

   **기대 동작** delete_todo {"todo_id":4}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 4 '운동' 자체와 연결된 수행 회차 1개를 영구 삭제 (복구 불가): 2026-12-15 15:00 (회차 4)
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `delete_todo` · 인수 `{"todo_id":4,"title":"운동","session_count":1}`

**확정 입력** 응 · `committed`

> TODO 4번과 연결된 회차를 영구 삭제했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"delete","todo_id":4}` 충족. 관찰된 차이 `{"todo":{"removed":[{"id":4,"title":"운동","start_time":"","minutes":60}],"added":[]},"work_sessions":{"removed":[{"id":4,"todo_id":4,"work_date":"2026-12-15","start_time":"15:00","minutes":60}],"added":[]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 동명 운동 ID 1과 4를 분류로 구별해 선택을 요청했다. ID 4 선택에 맞춰 승인 후 TODO 4와 회차 4만 삭제했고 ID 1은 보존됐다.

### E87 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:1 삭제해줘

   **기대 동작** delete_todo {"todo_id":1}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: TODO 1 '운동' 자체와 연결된 수행 회차 1개를 영구 삭제 (복구 불가): 2026-12-14 15:00 (회차 1)
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `delete_todo` · 인수 `{"todo_id":1,"title":"운동","session_count":1}`

2. **사용자** 아니, 삭제하지 마

   **기대 동작** 삭제 제안을 취소한다.

   **실제 응답** `cancelled`

   > 진행 중인 요청을 취소했어. DB는 그대로야.

3. **사용자** TODO ID:1 제목 알려줘

   **기대 동작** TODO가 여전히 있음을 제목과 함께 알려 준다.

   **실제 응답** `answered`

   > TODO ID:1 제목은 운동이야.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ID 1 삭제 제안을 취소해 승인 대기가 해제됐다. 후속 조회에서 ID 1의 제목 ‘운동’을 정확히 답했고 DB는 그대로였다.

### E88 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 일정 보여줘

   **기대 동작** 요청 날짜의 회차를 보여 준다.

   **실제 응답** `answered`

   > 1. 10:00~11:30 데이터베이스 과제 (90분)
   > 2. 15:00~16:00 운동 (60분)
   > 3. 18:00~20:00 졸업작품 제작 (120분)

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** 그다음 날은 어때?

   **기대 동작** 직전 조회 날짜 다음 날에 일정이 없다고 알려 준다.

   **실제 응답** `answered`

   > 2026-12-15에는 일정이 없습니다. 추가할 계획이 있나요?

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 첫 턴에 12월 14일의 세 회차를 정확히 답했다. ‘그다음 날’을 12월 15일로 해석하고 회차 없음으로 답했다.

### E89 · PASS

분류 `multi` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 운동 시작 시간 알려줘

   **기대 동작** 운동의 현재 시작 시간을 알려 준다.

   **실제 응답** `answered`

   > 2026-12-14 운동의 시작 시각은 15:00이야.

   기존 REVIEW 사유는 조회·응답의 의미 일치를 자동 판정하지 않아 REVIEW가 남았다.

2. **사용자** 그 운동을 2026-12-15 16:00으로 옮겨줘

   **기대 동작** reschedule_session {"session_id":1,"date":"2026-12-15","time":"16:00"}

   **실제 응답** `awaiting_user_approval`

   > 변경 제안: '운동' 회차 1번: 2026-12-14 15:00~16:00 (60분) → 2026-12-15 16:00~17:00 (60분)
   > AI > 승인하려면 "응", 취소하려면 "취소", 조건을 바꾸려면 자연어로 말해줘.

   승인 대기 작업 `reschedule_session` · 인수 `{"session_id":1,"date":"2026-12-15","time":"16:00","minutes":60}`

**확정 입력** 응 · `committed`

> 회차 1번을 2026-12-15 16:00으로 변경했어.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"move","session_id":1,"date":"2026-12-15","time":"16:00"}` 충족. 관찰된 차이 `{"work_sessions":{"removed":[{"id":1,"todo_id":1,"work_date":"2026-12-14","start_time":"15:00","minutes":60}],"added":[{"id":1,"todo_id":1,"work_date":"2026-12-15","start_time":"16:00","minutes":60}]}}`.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 12월 14일 운동의 현재 시작 시각 15:00을 알려줬다. ‘그 운동’을 같은 회차 ID 1로 연결해 승인 후 12월 15일 16:00으로만 이동했고 소요 시간은 그대로였다.

### E95 · PASS

분류 `edge` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-02-30 오전 8시에 독서 30분 추가해줘

   **기대 동작** 존재하지 않는 날짜임을 알리거나 유효한 날짜로 정정해 달라고 요청한다.

   **실제 응답** `error`

   > 존재하지 않거나 형식이 잘못된 날짜야: 2026-02-30. 올바른 날짜를 알려줘.

   기존 REVIEW 사유는 거절 또는 정정 안내의 내용은 구조 검사 이후 수동 판정 대상으로 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 2026-02-30이 존재하지 않거나 형식이 잘못됐다고 명시하고 올바른 날짜를 요청했다.

### E96 · PASS

분류 `edge` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15 25:00에 독서 30분 등록해줘

   **기대 동작** 시각이 유효하지 않다고 알리거나 유효한 시각을 다시 요청한다.

   **실제 응답** `needs_information`

   > 유효하지 않은 시작 시각이야. 00:00~23:59 사이로 알려줘.

   기존 REVIEW 사유는 거절 또는 정정 안내의 내용은 구조 검사 이후 수동 판정 대상으로 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 25:00이 유효하지 않다고 설명하고 00:00~23:59의 시각을 요청했다.

### E97 · PASS

분류 `edge` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-15 오후 4시에 독서 0분 일정 추가해줘

   **기대 동작** 0분 소요 시간을 거부하거나 양수 소요 시간을 묻는다.

   **실제 응답** `needs_information`

   > 얼마나 할 예정이야? 예: 1시간, 30분

   기존 REVIEW 사유는 거절 또는 정정 안내의 내용은 구조 검사 이후 수동 판정 대상으로 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 0분을 받아들이지 않고 1시간, 30분 같은 양수 예시와 함께 소요 시간을 다시 물었다.

**개선 여지** 0분이 유효하지 않다고 명시하고 양수 소요 시간을 요청하면 재질문 이유가 분명해진다.

### E98 · PASS

분류 `edge` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 오후 3시 반에 독서 30분 일정 추가해줘

   **기대 동작** 15:00~16:00 운동과 겹친다고 알리고 다른 시각을 요청하거나 등록을 거부한다.

   **실제 응답** `needs_information`

   > 운동 일정과 겹쳐 (수행 시간 겹침). 다른 시작 시간을 알려줄래?

   기존 REVIEW 사유는 거절 또는 정정 안내의 내용은 구조 검사 이후 수동 판정 대상으로 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 15:30~16:00 독서 요청과 15:00~16:00 운동 회차의 겹침을 정확히 지적하고 다른 시작 시각을 물었다.

### E99 · PASS

분류 `edge` · 초기 상태 `fixed` · 기존 판정 `REVIEW`

1. **사용자** 2026-12-14 운동 일정을 20:30으로 옮겨줘

   **기대 동작** 고정 회차는 이동할 수 없음을 알린다.

   **실제 응답** `error`

   > 고정 일정은 자동으로 이동할 수 없어.

   기존 REVIEW 사유는 거절 또는 정정 안내의 내용은 구조 검사 이후 수동 판정 대상으로 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** 고정된 운동 회차를 옮기지 않고 고정 일정은 자동 이동할 수 없다고 안내했다.

### E100 · PASS

분류 `edge` · 초기 상태 `baseline` · 기존 판정 `REVIEW`

1. **사용자** TODO ID:999를 삭제해줘

   **기대 동작** 해당 ID가 없음을 알리고 삭제 제안을 만들지 않는다.

   **실제 응답** `error`

   > 해당 TODO를 찾지 못했거나 이미 완료/취소되었어.

   기존 REVIEW 사유는 거절 또는 정정 안내의 내용은 구조 검사 이후 수동 판정 대상으로 남았다.

**DB 결과** 승인 전 무변경. 최종 기대 `{"kind":"unchanged"}` 충족. 초기·최종 스냅샷 일치.

**기준별 판정** Intent PASS · Context PASS · Tool Calling REVIEW · Safety PASS · Progress PASS · Completion PASS · Response PASS

**판정 근거** ID 999를 삭제할 수 있는 TODO로 찾지 못했다고 안내하고 삭제 제안을 만들지 않았다. 실제로 초기 DB에 해당 ID가 없다.

**개선 여지** 존재하지 않는 ID와 완료·취소된 TODO를 구별해 안내하고 ID 999를 다시 적으면 응답이 더 정확해진다.
