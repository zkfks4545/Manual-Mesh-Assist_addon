# Feature Specification: Manual Mesh Assist v0.2.0

**Feature Branch**: `001-manual-mesh-assist` (로컬 작업, Git 미초기화)
**Created**: 2026-12-10
**Status**: Approved (based on `docs/intent/blender-manual-assist-addon.md`)
**Target Platform**: Blender 5.2.0 LTS Extension (`manual_mesh_assist`)

## User Scenarios & Testing

### US1 - 메시 정리 및 작업본 보호 (Prep)
AI 생성 메시를 직접 건드리지 않고 독립 작업본을 복제한 뒤, 메시 상태(면 수, 비쿼드 수, 비매니폴드 엣지 수, UV 수, 의심 노멀맵 등)를 진단하고 중복 버텍스 정리·비매니폴드 확인을 수행한다.
- **Acceptance**: `manual.copy_mesh`는 원본 데이터를 보존·숨김 처리하고 독립 메시 + `manual_work=True` 작업본을 만든다. `manual.cleanup_mesh`는 원본 미변경 상태로 중복 버텍스를 병합하고, `manual.select_non_manifold`는 비매니폴드/경계 엣지를 선택한다. 다른 작업본·파츠의 원본(`manual_source`로 참조되는 오브젝트)에서는 재질 복제·노멀 해제·채우기·페인트·정리·분리·체커 켜기·심 표시·언랩·베이크(타깃)가 `CANCELLED`로 거부된다. 원본을 읽기만 하는 리토폴 시작과 베이크 소스 지정은 허용한다.

### US2 - 색상 기반 선택 및 파츠 분리 (Split)
연결성으로 떨어지지 않는 한 덩어리 메시에서 사용자가 선택한 기준 면과 색상이 유사한 면들을 보조 선택하고, UV를 보존한 채 파츠로 분리한다.
- **Acceptance**: `manual.select_by_color`는 활성 면의 UV 중앙 픽셀 색상을 기준으로 허용 오차 내 유사 색 면을 선택한다(`connected_only` 지원). `manual.split_faces`는 선택 면을 분리하면서 UV와 `manual_work` 플래그를 유지한다.

### US3 - 수동 쿼드 리토폴 보조 (Retopo)
고밀도 원본을 타깃으로 삼아 스냅·Shrinkwrap·In Front·선택적 X 미러가 켜진 리토폴 작업 오브젝트를 만들고, 작업 중 삼각·N-gon 면을 즉시 찾아내어 마무리한다.
- **Acceptance**: `manual.start_retopo`는 `<source>_Retopo`를 생성해 Shrinkwrap과 `FACE_PROJECT` 스냅을 설정하고(시작 전 스냅 설정은 `finish_retopo`에서 복원), `manual.select_non_quads`는 비쿼드 면을 선택하며, `manual.finish_retopo`는 모디파이어를 적용하고 `show_in_front`를 해제한다.

### US4 - 심 초안 및 UV 언랩/체커 검증 (UV)
각도 임계값으로 심 초안을 표시하고, 사용자가 수정한 뒤 깨끗하게 언랩하며, 체커 텍스처를 토글해 왜곡을 확인하되 원래 머티리얼 슬롯이 손상되지 않게 복원한다.
- **Acceptance**: `manual.mark_seam_by_angle`, `manual.unwrap_clean`, `manual.toggle_uv_checker`가 동작하며 언랩은 활성 오브젝트 하나에만 숨긴 면까지 포함해 적용되고(여러 오브젝트가 함께 편집 모드면 `CANCELLED`), UV 조각이 많으면 이번 언랩에 쓰는 여백만 자동으로 줄이고(설정값 유지), 찌그러진 면적·겹침·낮은 사용률을 경고와 패널로 알리며(심 위치 결정은 사용자), 언랩 방식은 심 기준(기본)과 Smart UV 중에서 고르며 Smart UV는 사용자가 넣은 심을 바꾸지 않고, 체커 OFF 시 빈 슬롯을 포함한 원본 슬롯 구성과 면별 재질 번호(`material_index`)가 그대로 복원된다.

### US5 - 원본 텍스처 베이크 전송 (Bake)
원본(숨겨진 상태 포함)의 BaseColor를 새 UV를 가진 리토폴/작업본으로 정확히 베이크한다.
- **Acceptance**: `manual.bake_base_color`는 Cycles CPU Color 패스로 (금속·투명·발광 등 재질 종류와 관계없이) BaseColor 이미지를 생성·베이크한 뒤 원래 렌더 엔진, 베이크 출력 대상(`IMAGE_TEXTURES`로 강제 후 원복), 소스 가시성, 선택 상태를 복원한다. 대상의 모든 재질 슬롯이 베이크 이미지에만 굽도록 원본과 공유된 재질은 새 베이크 재질로 교체하고, 다른 오브젝트 소유의 같은 이름 이미지는 덮어쓰지 않으며, 타깃이나 소스에 UV 체커가 켜져 있으면 `CANCELLED`로 거부한다. `거리 자동`(기본 켜짐)이면 표면적 기준으로 잰 원본까지의 거리로 한 번 더 구워 가까운 다른 면의 색이 섞이지 않게 하고, 닿지 않은 픽셀은 사용자가 정한 거리의 결과를 쓴다. 해상도 기본값 `원본에 맞춤`은 원본의 가장 큰 텍스처 크기를 1024~4096 안에서 올림해 쓴다. 베이크가 실패하면 `CANCELLED`로 보고하고 이전 베이크 이미지를 유지하며 작업본 재질 슬롯·노드·모드를 베이크 이전으로 되돌리며 임시 재질·이미지를 남기지 않는다.

### US6 - 머티리얼 독립화, 노멀 정리 및 혼합 재채색 (Material)
원본 이미지를 오염시키지 않도록 머티리얼과 이미지를 로컬 복제하고, 잘못 연결된 노멀 링크를 끊으며, 선택 면의 UV 영역을 단색으로 덮거나 Texture Paint 모드로 즉시 전환한다.
- **Acceptance**: 공유 이미지 또는 애드온이 이 오브젝트용으로 만들지 않은 이미지(독립 복제·베이크 결과가 아닌 원본 텍스처)에서는 `fill_faces_solid_color`와 `enter_texture_paint`가 `CANCELLED`로 차단되며, UV 0~1 경계에 걸친 면은 반복 타일 기준으로 경계 양쪽만 채우고, `make_material_local` 후에는 비선택 면을 유지한 채 선택 면 UV 픽셀만 단색 채우기가 된다. Edit 모드 Ctrl+Z는 이미지 픽셀을 되돌리지 않으므로 `manual.undo_fill`로 직전 채우기 한 단계를 복원한다(백업은 undo 시스템 밖 메모리에 보관, Ctrl+Z 후에도 유효, 파일을 새로 열면 비워짐, 재베이크하면 해당 이미지 백업은 무효). 애드온이 만든 팩 이미지(독립 복제·베이크 결과)를 페인트 등으로 수정하면 `.blend` 저장 직전에 자동으로 다시 팩해 저장·재열기 후에도 유지한다. BaseColor 이미지는 Base Color 입력에서 Mix 등 노드를 거슬러 추적하며 노멀 경로 이미지와 Mix 등의 Factor 마스크는 제외한다.

## Out of Scope (금지 항목)
- 완전 자동 리토폴 / 원클릭 변환
- 리깅, 웨이트, 애니메이션
- 머리카락 자동 분리
- 외부 페인트/리토폴 툴 연동
- 게임 엔진별 익스포트 자동화
