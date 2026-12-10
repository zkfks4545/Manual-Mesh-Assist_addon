# 프로젝트 작업 규칙
오타, 단순 조회, 명확한 소규모 작업은 바로 수행한다.
목표, 대상, 성공 기준, 제약 중 누락이 방향을 바꾸면 계획이나 코드보다 먼저 interview-me를 실행한다. 인터뷰 중에는 Spec Kit과 Superpowers를 실행하지 않는다.
사용자가 결과를 확인하면 목표, 핵심 스펙, 제외 범위를 docs/intent/<주제>.md에 저장하고 경로를 안내한 뒤 턴을 끝낸다.
새 세션에서 확정 명세를 읽는다. 명세가 확정됐거나 구현 승인이 있으면 중복 brainstorming을 생략한다. Spec Kit으로 SPEC과 작업 단위를 정리하고 Superpowers writing-plans, 실패 테스트 확인, 최소 구현, 회귀 검사, 코드 리뷰 순으로 진행한다. 목표와 제외 범위에 비춰 검증 증거와 미확인 사항을 보고한다.
개발 및 인수 검증 기준은 Blender 5.2.0 LTS다. 다른 버전 결과로 대체하지 않는다.


<!-- BEGIN SPEC-KIT-DEFAULT SDD-2026-10-28.1 -->
## Spec Kit 기본 개발 절차

신규 프로젝트·AGENTS.md·기획서 작성에는 `.specify/SDD_POLICY.md`를 읽고 적용한다. 사용자가 기획 방향과 주요 동작을 결정하며, 확정 사항은 SPEC.md, 미확정 질문은 OPEN_QUESTIONS.md, 변경 이력은 DECISIONS.md에 기록한다. 현행 명세 버전과 승인 범위에서 구현·검증·보고한다.

Codex와 Antigravity는 동일한 `.agents/skills/speckit-*`를 공유한다. Codex 호출은 `$speckit-...`, Antigravity 호출은 `/speckit-...`이다. 기본 등록 통합은 하나이며 강제 중복 설치하지 않는다. 인계 시 작업 ID·명세 버전·범위·완료 조건·실제 변경·검증·미해결 사항을 전달한다.

작은 버그 수정은 기존 명세와 회귀 검증 안에서 처리한다. 기존 파일 덮어쓰기, 기획 자동 확장, 자동 모델 호출·Git 작업·외부 확장 실행은 이 지침의 권한에 포함되지 않는다.
<!-- END SPEC-KIT-DEFAULT -->
