# 인계 패킷: TASK-01 (Codex 담당 — Prep / Split / Retopo)

- **작업 ID**: `TASK-01`
- **프로젝트 절대 경로**: `d:\포트폴리오\블렌더 애드온`
- **명세 버전**: `0.2.0` (`SPEC.md`, `specs/001-manual-mesh-assist/spec.md`)
- **정책 버전**: `SDD-2026-10-28.1`
- **승인 범위**: 6단계 중 앞 3단계(Prep, Split, Retopo) 오퍼레이터 및 진단 유틸리티 구현 + Blender 5.2.0 LTS TDD 테스트.
- **쓰기 허용 파일**:
  - `tests/test_prep_split_retopo.py` (테스트 우선 작성)
  - `addon/ops_prep.py`
  - `addon/ops_split.py`
  - `addon/ops_retopo.py`
- **읽기 의존 파일**:
  - `addon/properties.py` (`Scene.manual_assist`)
  - `addon/__init__.py` (기존 v0.1.0 계약 확인)
  - `tests/smoke.py` (수정 금지, v0.1.0 계약 유지)
- **보호할 기존 동작**:
  - `manual.copy_mesh`: Object 모드, 선택된 MESH 오브젝트에서 `<name>_Work` 독립 복제, `work["manual_work"] = True`, 원본 숨김(`source.hide_set(True)`).
  - `manual.split_faces`: Edit Mesh 단일 오브젝트, `manual_work` 참, `data.users == 1`, 면 선택 모드 `(False, False, True)`에서 일부 면만 선택 시 `bpy.ops.mesh.separate(type='SELECTED')` 실행, UV 보존, 분리된 새 오브젝트에도 `manual_work = True` 보장.
- **구현 규격**:
  1. `addon/ops_prep.py`:
     - `inspect_mesh_stats(obj) -> dict`: keys `faces`, `tris`, `quads`, `ngons`, `non_manifold_edges`, `uv_layers`, `materials`, `warnings` (예: 연결된 이미지 없는 노드/잘못된 노멀맵 의심 진단).
     - `MANUAL_OT_copy` (`manual.copy_mesh`)
     - `MANUAL_OT_cleanup_mesh` (`manual.cleanup_mesh`): `Scene.manual_assist.merge_distance`로 `bmesh.ops.remove_doubles`, `manual_work` 또는 복제 작업본에서 동작(원본 무손상).
     - `MANUAL_OT_select_non_manifold` (`manual.select_non_manifold`): Edit 모드 진입/유지, 엣지 선택 모드 전환 후 `bpy.ops.mesh.select_non_manifold()` 또는 경계/비매니폴드 엣지 선택.
     - `register()`, `unregister()`
  2. `addon/ops_split.py`:
     - `MANUAL_OT_split` (`manual.split_faces`)
     - `MANUAL_OT_select_by_color` (`manual.select_by_color`): Edit Mesh + 면 선택 모드 + 활성 면 존재 시, 활성 머티리얼(또는 첫 BaseColor 이미지) 텍스처에서 각 면의 UV 중심 픽셀(sRGB/선형 무관 일관된 RGB 거리)을 샘플링해 `color_tolerance` 이내의 면들을 선택(`color_connected_only=True`면 활성 면에서 인접 면 BFS 확장). 이미지나 UV가 없으면 `{'CANCELLED'}` 반환.
     - `register()`, `unregister()`
  3. `addon/ops_retopo.py`:
     - `MANUAL_OT_start_retopo` (`manual.start_retopo`): 선택 MESH(`source`)를 기준으로 `<source.name>_Retopo` 빈/단일 쿼드 또는 최소 스타트 메시 생성(단, `manual_retopo = True`, `manual_retopo_source = source.name`), `Shrinkwrap` 모디파이어(`target=source`, `wrap_method='NEAREST_SURFACEPOINT'`) 추가, `retopo_use_mirror=True`면 `Mirror` X 모디파이어 추가(기본 OFF), `show_in_front=True`, `tool_settings.use_snap=True`, `snap_elements={'FACE_PROJECT'}` 설정 후 Edit 모드 전환.
     - `MANUAL_OT_select_non_quads` (`manual.select_non_quads`): Edit Mesh에서 4각형이 아닌 면(`len(f.verts) != 4`) 모두 선택.
     - `MANUAL_OT_finish_retopo` (`manual.finish_retopo`): `manual_retopo` 오브젝트의 Mirror/Shrinkwrap 모디파이어를 Object 모드에서 적용하고 `show_in_front=False` 처리.
     - `register()`, `unregister()`
- **완료 조건 (TDD)**:
  1. `tests/test_prep_split_retopo.py`를 먼저 작성하고 `C:\Program Files\Blender Foundation\Blender 5.2\blender.exe --background --python tests/test_prep_split_retopo.py` 실행 시 실패(RED) 확인.
  2. 최소 구현 작성 후 Blender 5.2.0 LTS에서 `tests/test_prep_split_retopo.py` `PASS` 확인.
  3. `addon/__init__.py`나 `ui_panel.py`는 건드리지 않는다(Step 5에서 통합).
