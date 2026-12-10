# 인계 패킷: TASK-03 (Codex 담당 — 독립 코드 리뷰)

- **작업 ID**: `TASK-03`
- **프로젝트 절대 경로**: `d:\포트폴리오\블렌더 애드온`
- **검토 대상**:
  - `SPEC.md`, `docs/intent/blender-manual-assist-addon.md`, `specs/001-manual-mesh-assist/spec.md`
  - `addon/*.py`, `addon/blender_manifest.toml`
  - `tests/*.py`
- **검수 관점**:
  1. 목표(Why) 및 제외 범위(Out of scope) 준수 여부 (자동 리토폴/리깅/머리카락 분리/외부 툴/익스포트 미포함 확인)
  2. Blender 5.2.0 LTS API 호환성 및 `DeprecationWarning` 유발 코드 점검
  3. 원본 메시·원본 머티리얼·원본 이미지 보호(공유 상태 가드, `try...finally` 원복)
  4. 엣지 케이스(UV 없음, 이미지 없음, 빈 머티리얼 슬롯, 비매니폴드, `addon/` 상대 import)
  5. 테스트 정직성(실제 동작 검증 여부, 회귀 공백)
