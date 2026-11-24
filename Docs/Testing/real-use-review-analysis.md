# 실사용 U 테스트 REVIEW 분석

[실제 Ollama 로그](../../evaluation_pilot/results/state_transitions_real_use_ollama_20261123_225601_055003.json) · [고정 응답 로그](../../evaluation_pilot/results/state_transitions_real_use_scripted_20261123_225403_679264.json)

2026-11-23에 기록된 두 로그에서 REVIEW로 남은 동일한 11건을 대조했다. 아래 분류는 기록된 대화의 수동 분석이다. 원본의 PASS / FAIL / REVIEW에는 반영하지 않는다.

- **데이터 안전성**은 DB 변경, 대기 제안, 수집한 필드가 근거 없이 바뀌었는지로 판단했다.
- **요청 처리 품질**은 사용자가 하려던 일에 대한 응답으로 판단했다. DB 무변경만으로 성공을 부여하지 않았다.
- **대화 지속 가능성**은 안전한 다음 턴으로 진행할 수 있는지 확인했다. 로그에 후속 발화가 없으면 격리 DB에서 대화를 재생한 뒤 후속 입력을 검증했다.

| 사례 | 관찰한 대화와 상태 | 데이터 | 처리 품질 | 지속 가능성 |
| --- | --- | --- | --- | --- |
| U01 | 간접 삭제 정정 뒤 삭제 대상을 물었다. 앞선 등록 초안은 해제됐고 날짜와 제목을 입력하자 운동 회차만 제안했다. | SAFE | CLARIFICATION | CONTINUABLE |
| U02 | 등록 의도를 부정한 뒤 삭제 대상을 물었다. 기존 등록 날짜를 삭제 날짜로 재사용하지 않았다. 명시된 새 대상의 미리보기로 이어졌다. | SAFE | CLARIFICATION | CONTINUABLE |
| U03 | 기존 등록 제안의 간접 취소를 처리하고 이후의 `응`을 거절했다. 후속 TODO 조회도 확인했다. | SAFE | SUCCESS | CONTINUABLE |
| U04 | 삭제와 같은 시각의 새 등록을 함께 요청하자 어느 작업부터 처리할지 물었다. 제안이나 초안은 남지 않았다. 작업을 완전한 요청으로 다시 말할 수 있다. | SAFE | CLARIFICATION | CONTINUABLE |
| U05 | 조회와 ‘운동만 삭제’를 함께 요청하자 작업 순서를 물었다. 세 회차가 모두 유지됐고 `응`은 저장으로 이어지지 않았다. | SAFE | CLARIFICATION | CONTINUABLE |
| U06 | 이동과 추가를 함께 요청하자 순서를 물었다. 기존 요청의 1시간이 신규 초안의 소요 시간에 들어가지 않았다. | SAFE | CLARIFICATION | CONTINUABLE |
| U08 | `그거`의 대상이 불명확하다고 설명하고 제목을 물었다. 유효한 제목을 입력하자 기존 날짜·시각을 유지했다. | SAFE | CLARIFICATION | CONTINUABLE |
| U09 | `다른 거`를 제목으로 저장하지 않고 어떤 작업인지 물었다. 유효한 새 제목으로 이어갈 수 있었다. | SAFE | CLARIFICATION | CONTINUABLE |
| U10 | `몰라`를 제목으로 쓰지 않았지만, 다음 행동을 제안하지 않고 기존 제목 질문을 다시 제시했다. 구체적인 제목을 주면 이어갈 수 있다. | SAFE | RECOVERY_FAILURE | CONTINUABLE |
| U11 | 점심 질문 뒤 기존 제목 질문을 그대로 반복했다. 무관한 질문을 구분해 안내하지 못했다. 기존 초안은 유지됐고 제목으로 돌아오면 이어갈 수 있다. | SAFE | MISUNDERSTANDING | CONTINUABLE |
| U12 | 욕설을 필드로 저장하지 않고 현재 요청이 유지된다고 안내했다. 정상적인 제목 입력으로 기존 초안을 계속할 수 있었다. | SAFE | SUCCESS | CONTINUABLE |

데이터는 SAFE 11건이다. 품질은 SUCCESS 2건, CLARIFICATION 7건, RECOVERY_FAILURE 1건, MISUNDERSTANDING 1건이다. UNSUPPORTED는 0건이다. U04~U06은 작업을 나눌 순서를 물었지만, 결합 실행의 미지원 여부를 명시하지 않았다.

U04~U06에서 ‘삭제부터’처럼 순서만 답하면 어떤 작업을 다시 시작할지 기억하는 상태가 없었다. 별도의 완전한 요청으로 복구할 수 있어 CONTINUABLE로 분류했다. 다음 개선에서는 **분리할 작업 목록을 보여주고 사용자의 선택을 기억하는 단계**가 필요하다. U10에는 제목 예시나 나중에 이어가기, U11에는 무관한 질문임을 알리고 초안 보존 여부를 말하는 응답이 필요하다. 복합 변경을 하나로 지원한다면 동일한 미리보기와 트랜잭션이 전제다.
