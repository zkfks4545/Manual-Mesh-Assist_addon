# 인계 패킷: TASK-02 (Claude 담당 슬라이스 / Antigravity 대행 — UV / Bake / Material)

- **작업 ID**: `TASK-02`
- **담당 상태**: 본 환경에 `claude` CLI 미설치 확인(`where.exe claude` 없음)으로 인해 Antigravity 실행 에이전트가 Claude 담당 슬라이스를 TDD로 대행 구현하고 Codex(`TASK-03`)가 독립 리뷰함.
- **프로젝트 절대 경로**: `d:\포트폴리오\블렌더 애드온`
- **명세 버전**: `0.2.0` (`SPEC.md`, `specs/001-manual-mesh-assist/spec.md`)
- **쓰기 허용 파일**:
  - `tests/test_uv_bake_material.py`
  - `addon/ops_uv.py`
  - `addon/ops_bake.py`
  - `addon/ops_material.py`
- **읽기 의존 파일**:
  - `addon/properties.py` (`Scene.manual_assist`)
  - `addon/ops_prep.py` (공유 여부 판별 시 `manual_work`/`manual_retopo` 컨벤션 참고)
- **구현 규격**:
  1. `addon/ops_uv.py`:
     - `MANUAL_OT_mark_seam_by_angle` (`manual.mark_seam_by_angle`): `seam_angle_deg` 이상 각도를 가진 날카로운 엣지에 `edge.use_seam = True` 설정 (Edit/Object 모드 안전 지원).
     - `MANUAL_OT_unwrap_clean` (`manual.unwrap_clean`): 활성 UV 맵이 없으면 생성 후 전체 면 선택하여 `bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=uv_margin)` 실행.
     - `MANUAL_OT_toggle_uv_checker` (`manual.toggle_uv_checker`): 체크 텍스처(`ManualAssist_UVChecker`) 생성/재사용해 임시 체커 머티리얼 적용. 적용 전 `obj["_manual_prev_mats"]`에 원래 머티리얼 슬롯 이름 목록(빈 슬롯은 `None`) 저장, 토글 OFF 시 정확히 복원.
  2. `addon/ops_bake.py`:
     - `MANUAL_OT_bake_base_color` (`manual.bake_base_color`): `bake_source`(또는 `manual_retopo_source` 이름 기반 자동 탐색)에서 활성 타깃(`context.object`)으로 BaseColor 베이크. 타깃에 UV 맵이 없거나 소스가 없으면 `{'CANCELLED'}`. `bake_resolution` 크기 이미지(`<target>_BaseColor`) 생성, 타깃에 로컬 머티리얼+Image Texture 노드(활성 선택 상태) 연결 후 Cycles CPU(`samples=1`, `DIFFUSE`, `use_pass_color=True`, `direct/indirect=False`, `use_selected_to_active=True`, `cage_extrusion`, `max_ray_distance`, `margin`) 실행. `try...finally`로 소스 가시성(`hide_set`, `hide_viewport`, `hide_render`), 렌더 엔진, 선택/활성 상태 원복.
  3. `addon/ops_material.py`:
     - 공유 판별 헬퍼 `is_image_shared(obj, img)`: `img.users > 1`이거나 다른 비작업본 오브젝트가 같은 이미지를 참조하는지 확인.
     - `MANUAL_OT_make_material_local` (`manual.make_material_local`): 슬롯 머티리얼과 연결된 BaseColor 이미지를 각각 `.copy()`해 작업본에 할당(원본 머티리얼/이미지 불변).
     - `MANUAL_OT_clear_normal_link` (`manual.clear_normal_link`): `Principled BSDF`의 `Normal` 입력 링크 해제(이미지 데이터 자체는 삭제하지 않음).
     - `MANUAL_OT_fill_faces_solid_color` (`manual.fill_faces_solid_color`): 공유 이미지면 `{'CANCELLED'}`로 거부. Edit Mesh 선택 면(또는 전체 면이 비선택이면 경고 후 `{'CANCELLED'}`)의 UV 삼각형을 래스터화(+ `fill_bleed_px` 확장)하여 `numpy` `foreach_get`/`foreach_set`으로 `fill_color` RGBA 덮어쓰기.
     - `MANUAL_OT_enter_texture_paint` (`manual.enter_texture_paint`): 공유 이미지면 `{'CANCELLED'}` 거부, 로컬 이미지면 `TEXTURE_PAINT` 모드 전환.
- **완료 조건 (TDD)**:
  - `tests/test_uv_bake_material.py` 선작성 → RED 확인 → 최소 구현 → Blender 5.2.0 LTS `PASS`.
