import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
)


def _poll_mesh_object(self, obj):
    return obj is not None and obj.type == 'MESH'


class ManualAssistSettings(bpy.types.PropertyGroup):
    merge_distance: FloatProperty(
        name="병합 거리",
        description="중복 버텍스 병합 임계 거리",
        default=0.0001,
        min=0.0,
        max=0.1,
        precision=5,
    )
    color_tolerance: FloatProperty(
        name="색상 허용 오차",
        description="선택 기준 면과 유사한 색으로 판단할 유클리드 RGB 거리",
        default=0.15,
        min=0.0,
        max=1.0,
        precision=3,
    )
    color_connected_only: BoolProperty(
        name="인접 영역만 확장",
        description="활성 면과 맞닿은 영역 안에서만 유사 색상 면을 선택",
        default=True,
    )
    retopo_use_mirror: BoolProperty(
        name="좌우 미러(X)",
        description="리토폴 작업 오브젝트에 X축 Mirror 모디파이어를 추가",
        default=False,
    )
    seam_angle_deg: FloatProperty(
        name="심 각도(°)",
        description="이 각도 이상 꺾인 엣지를 UV 심 초안으로 지정",
        default=45.0,
        min=1.0,
        max=179.0,
        precision=1,
    )
    unwrap_method: EnumProperty(
        name="언랩 방식",
        description="메시를 UV로 펼치는 방식",
        items=[
            ('SEAM', "심 기준", "표시한 심을 따라 펼칩니다. 조각이 적어 UV를 보며 칠하기 좋습니다"),
            ('SMART', "Smart UV", "심 없이 면 각도로 나눠 펼칩니다. 색이 덜 뭉개지지만 조각이 많아집니다. 심은 바꾸지 않습니다"),
        ],
        default='SEAM',
    )
    uv_margin: FloatProperty(
        name="UV 여백",
        description="UV 언랩 시 아일랜드 간 여백. 조각이 많으면 언랩할 때 자동으로 줄여 씁니다",
        default=0.02,
        min=0.0,
        max=0.2,
        precision=3,
    )
    bake_source: PointerProperty(
        name="베이크 원본",
        description="색상을 가져올 원본 하이폴/AI 메시",
        type=bpy.types.Object,
        poll=_poll_mesh_object,
    )
    bake_resolution: EnumProperty(
        name="해상도",
        description="새로 베이크할 BaseColor 이미지 크기",
        items=[
            ('AUTO', "원본에 맞춤", "원본의 가장 큰 텍스처 크기에 맞춥니다 (1024~4096)"),
            ('1024', "1024", "1024 x 1024"),
            ('2048', "2048", "2048 x 2048"),
            ('4096', "4096", "4096 x 4096"),
        ],
        default='AUTO',
    )
    bake_margin: IntProperty(
        name="베이크 마진(px)",
        description="UV 아일랜드 경계 번짐 방지 픽셀 여백",
        default=16,
        min=0,
        max=64,
    )
    bake_auto_distance: BoolProperty(
        name="거리 자동",
        description="원본까지의 거리를 재서 한 번 더 베이크해 옆에 있는 다른 면의 색이 섞이지 않게 합니다. "
                    "닿지 않는 부분은 아래 거리로 구운 색을 씁니다",
        default=True,
    )
    bake_cage_extrusion: FloatProperty(
        name="케이지 확장",
        description="Selected-to-Active 베이크 시 광선 시작 오프셋",
        default=0.05,
        min=0.0,
        max=1.0,
        precision=3,
    )
    bake_max_ray_distance: FloatProperty(
        name="최대 레이 거리",
        description="원본 표면을 탐색할 최대 거리 (0은 무제한)",
        default=0.1,
        min=0.0,
        max=5.0,
        precision=3,
    )
    fill_color: FloatVectorProperty(
        name="채우기 색상",
        description="선택한 면의 UV 영역을 덮어쓸 단색 RGBA (표시 sRGB 값, 텍스처 페인트 브러시와 동일)",
        subtype='COLOR_GAMMA',
        size=4,
        min=0.0,
        max=1.0,
        default=(0.8, 0.2, 0.2, 1.0),
    )
    fill_bleed_px: IntProperty(
        name="경계 확장(px)",
        description="UV 래스터화 경계 이음새 방지를 위한 픽셀 확장",
        default=2,
        min=0,
        max=8,
    )


def register():
    bpy.utils.register_class(ManualAssistSettings)
    bpy.types.Scene.manual_assist = PointerProperty(type=ManualAssistSettings)


def unregister():
    if hasattr(bpy.types.Scene, "manual_assist"):
        del bpy.types.Scene.manual_assist
    bpy.utils.unregister_class(ManualAssistSettings)
