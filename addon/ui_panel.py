import json
import bpy


def _draw_warnings(box, obj, key):
    try:
        for warn in json.loads(obj.get(key) or "[]"):
            box.label(text=warn, icon='ERROR')
    except ValueError:
        pass


class MANUAL_PT_tools(bpy.types.Panel):
    bl_label = "메시 수동 수정"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Manual Assist"

    def draw(self, context):
        ui = self.layout
        settings = context.scene.manual_assist
        obj = context.object

        # 1. 정리 (Prep)
        box = ui.box()
        box.label(text="1. 정리 (Prep)", icon='MESH_DATA')
        box.label(text="원본은 숨겨지며 재질과 이미지는 공유됩니다.")
        box.operator("manual.copy_mesh")
        if obj and obj.type == 'MESH':
            box.label(
                text=f"면 {len(obj.data.polygons):,} · UV 맵 {len(obj.data.uv_layers)}"
            )
            box.operator("manual.inspect_mesh")
            stats_line = obj.get("_manual_stats_line")
            if stats_line:
                box.label(text=stats_line)
            _draw_warnings(box, obj, "_manual_stats_warnings")
        row = box.row(align=True)
        row.prop(settings, "merge_distance")
        row.operator("manual.cleanup_mesh", text="병합")
        box.operator("manual.select_non_manifold")

        # 2. 파츠 분리 (Split)
        box = ui.box()
        box.label(text="2. 파츠 분리 (Split)", icon='MOD_EXPLODE')
        box.label(text="작업본에서 Tab → 3 → C로 면을 선택하세요.")
        row = box.row(align=True)
        row.prop(settings, "color_tolerance")
        row.prop(settings, "color_connected_only", text="인접만")
        box.operator("manual.select_by_color")
        box.operator("manual.split_faces")

        # 3. 수동 리토폴 (Retopo)
        box = ui.box()
        box.label(text="3. 수동 리토폴 (Retopo)", icon='MOD_SHRINKWRAP')
        box.prop(settings, "retopo_use_mirror")
        row = box.row(align=True)
        row.operator("manual.start_retopo", text="리토폴 시작")
        row.operator("manual.finish_retopo", text="마무리")
        box.operator("manual.select_non_quads")

        # 4. UV (Seam / Unwrap)
        box = ui.box()
        box.label(text="4. UV (Seam/Unwrap)", icon='UV')
        row = box.row(align=True)
        row.prop(settings, "seam_angle_deg")
        row.prop(settings, "uv_margin")
        box.prop(settings, "unwrap_method")
        row = box.row(align=True)
        row.operator("manual.mark_seam_by_angle", text="심 초안")
        row.operator("manual.unwrap_clean", text="언랩")
        if obj is not None and obj.get("_manual_uv_line"):
            box.label(text=obj["_manual_uv_line"])
            _draw_warnings(box, obj, "_manual_uv_warnings")
        box.operator("manual.toggle_uv_checker")

        # 5. 베이크 (Bake)
        box = ui.box()
        box.label(text="5. 베이크 (Bake)", icon='RENDER_STILL')
        box.prop(settings, "bake_source")
        row = box.row(align=True)
        row.prop(settings, "bake_resolution", text="해상도")
        row.prop(settings, "bake_margin", text="마진")
        box.prop(settings, "bake_auto_distance")
        row = box.row(align=True)
        row.prop(settings, "bake_cage_extrusion")
        row.prop(settings, "bake_max_ray_distance")
        box.operator("manual.bake_base_color")

        # 6. 머티리얼 · 재채색 (Material)
        box = ui.box()
        box.label(text="6. 머티리얼 수정 (Material)", icon='MATERIAL')
        row = box.row(align=True)
        row.operator("manual.make_material_local", text="재질/이미지 복제")
        row.operator("manual.clear_normal_link", text="노멀 해제")
        row = box.row(align=True)
        row.prop(settings, "fill_color", text="")
        row.prop(settings, "fill_bleed_px", text="확장")
        row = box.row(align=True)
        row.operator("manual.fill_faces_solid_color")
        row.operator("manual.undo_fill", text="", icon='LOOP_BACK')
        box.operator("manual.enter_texture_paint")


classes = (MANUAL_PT_tools,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
