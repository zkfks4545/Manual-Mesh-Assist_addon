# 알려진 문제 (Known Issues)

기준: 애드온 릴리스 `0.2.6` (명세 0.2.0), Blender 5.2.0 LTS. 마지막 갱신 2026-12-11 (4차 독립 리뷰 반영).
해결된 결함의 이력은 `specs/001-manual-mesh-assist/tasks.md`(T007~T019)와 `DECISIONS.md`에 있다. 항목을 고치면 이 파일에서 "해결됨" 절로 옮기고 해당 T 번호를 적는다.

## 1. 미해결 결함 (4차 독립 리뷰, 수정 대기)

재현 스크립트: `verify_review4.py`(직접 재현), 리뷰어 스크립트 `review4/t1.py`, `review4/t2.py` (세션 scratchpad, 재부팅 시 사라질 수 있음).

| ID | 등급 | 내용 | 재현 조건 / 결과 | 회피 방법 | 수정 방향 |
|---|---|---|---|---|---|
| KI-01 | 높음 | `clear_normal_link`가 원본 재질의 Normal 연결을 끊음 (`ops_material.py`, 원본 보호 가드 없음) | 작업본 `make_material_local` 후 숨긴 원본을 활성화해 실행 → `FINISHED`, 원본 Normal 연결 True→False | 원본을 선택한 채 실행하지 않는다 | `is_protected_original` 가드 추가 |
| KI-02 | 높음 | `cleanup_mesh`·`split_faces`가 보호 대상 오브젝트에서 실행됨 (`ops_prep.py`, `ops_split.py`, `manual_work`만 검사) | 작업본·파츠에 다시 `copy_mesh` → 숨겨진 작업본(보호 대상)에서 둘 다 `FINISHED`, 면 6→5 | 작업본·파츠에 다시 작업본 만들기를 하지 않는다 | 두 기능과 `start_retopo`에 가드 추가 |
| KI-03 | 중간 | 베이크 소스에 UV 체커가 켜져 있으면 체커 무늬가 경고 없이 구워짐 (`ops_bake.py`, 체커 검사는 대상만) | 소스 초록 → 결과 회색 평균 0.172, `FINISHED` | 베이크 전 소스 쪽 체커를 끈다 | 소스 체커도 `CANCELLED` |
| KI-04 | 중간 | Base Color 경로에서 Mix의 Factor 마스크 이미지를 알베도보다 먼저 고름 (`ops_material.py` `_upstream_image_nodes` 너비 우선·입력 순서) | Mix(Factor=DirtMask, A=Albedo) → `DirtMask` 선택, 채우기·색 선택이 마스크 대상 | Base Color에 이미지를 직접 연결한 재질에서 사용 (Chibi 모델은 해당 없음) | Mix의 Factor 입력을 추적에서 제외 |
| KI-05 | 중간 | 진행 중인 `_Retopo`를 Shift+D로 복제하면 스냅 설정이 복원되지 않음 (`ops_retopo.py`, `_manual_retopo_active`가 복제됨) | 복제본을 남긴 채 원본 리토폴 마무리 → 스냅 `(True, {FACE_PROJECT})` 유지 | 복제본을 지운 뒤 마무리하거나 헤더에서 스냅을 직접 끈다 | 진행 표시에 리토폴 오브젝트 이름을 기록해 복제본 구분. 씬별 판정도 함께 정리(다른 씬의 진행 중 리토폴이 복원을 막는 경우, 미검증) |
| KI-06 | 낮음 | 분리 후 재베이크 흐름에서 사용자 0명인 이전 베이크 이미지가 메모리에 남음 (리뷰어 보고, 직접 미재현) | 작업본 베이크→분리→작업본 재베이크→파츠 베이크 | 저장 후 다시 열면 사라짐 | 교체된 이미지의 사용자가 0이면 정리 |
| KI-07 | 낮음·추정 | 원본 이미지 로드 실패 시 독립 복제본이 원본 파일 경로를 유지 (`ops_material.py` `src_img.copy()` 경로) | 이후 경로 복구 + Image > Save 시 원본 텍스처 파일 덮어쓰기 가능 (PLAUSIBLE) | 텍스처 경로가 깨진 상태에서 독립 복제하지 않는다 | 복제본의 filepath 비우기·팩 |

## 2. 알려진 한계 (의도적 보류, 사용자 미승인 설계 변경)

| ID | 내용 | 영향 | 회피 방법 |
|---|---|---|---|
| KL-01 | `unwrap_clean`이 활성 UV 레이어를 덮어쓰고 활성 오브젝트의 모든 면을 선택해 언랩 | 기존 UV를 남기려면 미리 복사 필요 | 언랩 전 UV Maps에서 레이어를 복제하고 활성화 |
| KL-02 | 채우기 되돌리기 백업이 오브젝트마다 이미지 float32 복사본 1개를 RAM에 보관 (되돌리기·파일 로드·재베이크 시 해제) | 4K 이미지 기준 약 256MB | 필요 없으면 파일을 다시 열어 비움 |
| KL-03 | 전체 규모 처리 시간: 124k면·4K 기준 전체 채우기 약 8초, 언랩 약 15초 | 실행 중 UI 멈춤 | 파츠 단위로 나눠 실행 |
| KL-04 | `clear_normal_link`가 대상 재질(공유 아닌 것)의 Normal 연결을 모두 끊음 | 정상 노멀맵도 끊길 수 있음 | 필요한 재질만 남기고 실행하거나 실행 후 다시 연결 |
| KL-05 | `finish_retopo`가 모디파이어를 오류 처리 없이 적용 | 적용 실패 시 중간 상태로 남을 수 있음 (미재현) | 마무리 전 저장 |
| KL-06 | 오브젝트 이름을 바꾸면 소유 표시(`manual_local_owner`)와 원본 보호(`manual_source`)가 이름 기준이라 풀림 | 채우기·페인트 거부, 원본 보호 해제 | 이름을 바꾸지 않는다. 바꿨다면 `make_material_local` 재실행 |
| KL-07 | 원본 보호 가드는 실행 단계에서만 거부하므로 원본에서도 버튼이 활성으로 보임 | 누르면 경고와 함께 `CANCELLED` | 없음 (동작상 문제 없음) |
| KL-08 | 페인트 저장 유지는 픽셀 직접 변경으로만 검증, 실제 붓 칠·Chibi 모델 인수 검증은 사용자 몫 | 미검증 경로 | 인수 검증 시 페인트→저장→재열기 확인 |

## 3. 문서·절차 정비

| ID | 내용 |
|---|---|
| KD-01 | `.specify/memory/constitution.md`가 빈 템플릿(`[PROJECT_NAME]`) 상태 |
| KD-02 | 루트 `blender-manual-assist-addon.md`가 `docs/intent/` 의도 명세와 동일한 중복본 |
| KD-03 | 매니페스트 tagline에 Material 단계가 빠짐 (`Prep, Split, Retopo, UV, Bake`) |
| KD-04 | 애드온 표시 이름 변경 검토 중 (후보 `Handfix Kit`, 미결정) |

## 해결됨

(아직 없음. 이 파일 작성 이전의 결함 이력은 tasks.md T007~T019 참고)
