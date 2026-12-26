# Blender Manual Assist
- 의도 명세: [docs/intent/blender-manual-assist-addon.md](docs/intent/blender-manual-assist-addon.md)
- 현행 명세 버전: `0.2.0`
- 애드온 릴리스: `0.2.10` (명세 0.2.0 범위 내 버그 수정 + 베이크 이미지 자동 팩 + 채우기 되돌리기 + 1~4차 독립 리뷰 결함 수정 + 언랩 품질 경고·여백 자동 조정 + Smart UV 선택 + 베이크 거리·해상도 자동 결정 + 0.2.9 검수 결함 수정, `manual_mesh_assist-0.2.10.zip`)
- 기능 명세: [specs/001-manual-mesh-assist/spec.md](specs/001-manual-mesh-assist/spec.md)
- 구현 계획: [specs/001-manual-mesh-assist/plan.md](specs/001-manual-mesh-assist/plan.md)
- 작업 목록: [specs/001-manual-mesh-assist/tasks.md](specs/001-manual-mesh-assist/tasks.md)

## v0.1.0 요약 (기존 계약 보존)
첫 버전은 Blender 5.2에서 원본을 보존하며 독립 작업본을 만들고 선택 면을 분리한다. 공유 메시와 UV 보존을 검사한다.

## v0.2.0 6단계 수동 보조 파이프라인
기준 버전은 **Blender 5.2.0 LTS**다. 모든 자동 기능은 초안·보조까지만 수행하며, 최종 판단은 수동으로 남긴다.
1. **정리 (Prep)**: 메시 진단(면/비쿼드/비매니폴드/UV/재질·노멀맵 경고), 독립 작업본 복제(`manual.copy_mesh`), 중복 버텍스 병합(`manual.cleanup_mesh`), 비매니폴드 선택(`manual.select_non_manifold`).
2. **파츠 분리 (Split)**: 샘플링한 면 색상 기반 유사 영역 선택(`manual.select_by_color`), 선택 면 파츠 분리(`manual.split_faces`, UV 보존 및 `manual_work` 플래그 유지).
3. **수동 리토폴 (Retopo)**: `<source>_Retopo` 작업 오브젝트 + Shrinkwrap 타깃 + `FACE_PROJECT` 스냅 + 선택적 X 미러 준비(`manual.start_retopo`), 삼각·N-gon 강조(`manual.select_non_quads`), 리토폴 마무리(`manual.finish_retopo`).
4. **UV (Seam/Unwrap)**: 각도 기반 심 초안(`manual.mark_seam_by_angle`), UV 언랩·정리(심 기준 또는 Smart UV 선택)와 품질 경고·여백 자동 조정(`manual.unwrap_clean`), 체커 텍스처 토글(`manual.toggle_uv_checker`, 원복 보장).
5. **베이크 (Bake)**: 원본(숨겨진 상태 포함)에서 리토폴 타깃으로 BaseColor 색상 베이크 전송(`manual.bake_base_color`, 원본까지의 거리 자동 측정, 원본 텍스처에 맞춘 해상도).
6. **머티리얼 수정 (Material)**: 재질·이미지 독립 복제(`manual.make_material_local`), 잘못 연결된 노멀 링크 해제(`manual.clear_normal_link`), 선택 면 UV 영역 단색 채우기(`manual.fill_faces_solid_color`) 및 직전 채우기 되돌리기(`manual.undo_fill`), 텍스처 페인트 전환(`manual.enter_texture_paint`).

공통 보호 규칙: 숨긴 원본(작업본의 `manual_source` 대상)과 원본의 메시를 함께 쓰는 복제본은 변경 기능에서 거부하고, 애드온이 만든 팩 이미지의 수정분은 저장 직전 자동 재팩한다.

최종 판정은 예시 모델(`Polygonal Chibi Girl`)로 사용자가 직접 수행한다.

미해결 결함·알려진 한계·문서 정비 항목은 `docs/known-issues.md`에서 관리한다.
