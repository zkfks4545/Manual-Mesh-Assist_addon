# 프로젝트 작업 규칙

- 오타 수정, 단순 조회, 지시가 명확한 소규모 작업은 질문 없이 바로 수행한다.
- 요청에 상위 목표(Why), 대상(Who), 완료 기준(Success), 제약 조건(Constraint) 중 하나라도 빠져 있어 방향이 달라질 수 있다면, 계획·코드 작성 전에 반드시 `interview-me` 스킬을 먼저 실행한다. 인터뷰 중에는 Spec Kit과 Superpowers를 실행하지 않는다.
- 인터뷰로 의도가 확정되면 목표(Why), 핵심 스펙, 하지 않을 것(Out of scope)을 `docs/intent/<주제>.md`(또는 `SPEC.md`)에 저장하고 파일 경로를 안내한 뒤, 새 세션에서 깔끔하게 구현할 수 있도록 그 자리에서 턴을 멈춘다.
- 스펙 파일이 이미 확정되어 있거나 사용자가 구현 시작을 승인한 경우, `superpowers` 워크플로우를 실행한다. 단, `interview-me`로 요구사항 정의는 마쳤으므로 중복 질문(`brainstorming`)은 건너뛰고, 확정된 스펙을 바탕으로 Spec Kit(`SPEC.md`, `specs/`) 정리 후 `writing-plans`, 실패 테스트 확인(TDD), 최소 구현, 회귀 검사, 코드 리뷰 단계를 엄격히 수행한다.
- 개발 및 인수 검증 기준은 **Blender 5.2.0 LTS**다. 다른 버전 결과로 대체하지 않는다.

## 기준 문서
- 의도 명세: `docs/intent/blender-manual-assist-addon.md`
- 제품 명세: `SPEC.md`
- 결정 이력: `DECISIONS.md`
- 기능 명세 및 작업: `specs/001-manual-mesh-assist/`
