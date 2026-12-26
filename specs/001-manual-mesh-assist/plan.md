# Implementation Plan: Manual Mesh Assist v0.2.0

**Branch**: `001-manual-mesh-assist` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

## Summary
Blender 5.2.0 LTS용 확장 애드온 `addon/`을 기능별 8개 모듈(`properties`, `ops_prep`, `ops_split`, `ops_retopo`, `ops_uv`, `ops_bake`, `ops_material`, `ui_panel`)로 구조화하고, `tests/` 아래 단위/슬라이스/E2E 테스트를 모두 Blender 5.2.0 LTS 백그라운드 실행으로 TDD 검증한다.

## Technical Context
- **Language/Version**: Python 3.13 (Blender 5.2.0 LTS 내장 Python 3.13.13) + `numpy`
- **Dependencies**: Blender 5.2.0 LTS 표준 API(`bpy`, `bmesh`, `mathutils`, Cycles 내장 베이크), 외부 서드파티 패키지 없음
- **Blender 5.2 API 주의사항**:
  - `Material.node_tree`는 기본 생성되므로 `use_nodes = True` 강제 호출을 피해 `DeprecationWarning` 방지
  - 베이크 시 숨겨진 소스 오브젝트 임시 표시 후 `try...finally` 원복
  - `image.pixels` 조작은 `numpy` + `foreach_get`/`foreach_set` 사용
  - 모듈 간 import는 상대 import(`from . import ...`)만 사용

## Project Structure
```text
addon/
  __init__.py
  blender_manifest.toml
  properties.py
  ops_prep.py
  ops_split.py
  ops_retopo.py
  ops_uv.py
  bake_source.py
  ops_bake.py
  ops_material.py
  ui_panel.py
tests/
  smoke.py
  test_prep_split_retopo.py
  test_uv_bake_material.py
  test_integration_pipeline.py
  test_review_fixes.py
  test_workflow_combinations.py
  test_uv_quality.py
  test_audit_029.py
  test_bake_distance.py
```
