import json
import math
import bpy
import bmesh

from . import uv_quality
from .ops_material import PREV_MATS_PROP
from .ops_prep import LIBRARY_LINKED_MSG, PROTECTED_ORIGINAL_MSG, is_library_linked, is_protected_original


_CHECKER_IMG_NAME = "ManualAssist_UVChecker"
_CHECKER_MAT_NAME = "ManualAssist_UVChecker_Mat"
_PREV_MATS_PROP = PREV_MATS_PROP


def _get_or_create_checker_material():
    img = bpy.data.images.get(_CHECKER_IMG_NAME)
    if img is None:
        img = bpy.data.images.new(_CHECKER_IMG_NAME, width=1024, height=1024)
        img.generated_type = 'UV_GRID'

    mat = bpy.data.materials.get(_CHECKER_MAT_NAME)
    if mat is None:
        mat = bpy.data.materials.new(_CHECKER_MAT_NAME)
        if mat.node_tree is None:
            mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = img
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    return mat


def _store_materials(obj):
    """체커를 끄면 되돌릴 슬롯 재질을 오브젝트에 기록한다.

    이름만 적어 두면 아무도 쓰지 않는 재질이 저장할 때 버려지므로 재질 자체를 가리켜 붙잡아 둔다.
    """
    slots = obj.material_slots
    record = {"count": len(slots), "object_linked": [i for i, s in enumerate(slots) if s.link == 'OBJECT']}
    record.update({f"mat{i}": s.material for i, s in enumerate(slots) if s.material is not None})
    obj[_PREV_MATS_PROP] = record


def _stored_materials(obj):
    """(슬롯별 재질, 오브젝트에 연결된 슬롯 번호)."""
    record = obj[_PREV_MATS_PROP]
    if hasattr(record, "keys"):
        return [record.get(f"mat{i}") for i in range(record["count"])], set(record["object_linked"])
    # 0.2.9까지는 재질 이름만 저장했다.
    names = json.loads(record) if isinstance(record, str) else list(record)
    linked = {i for i, s in enumerate(obj.material_slots) if s.link == 'OBJECT'}
    return [bpy.data.materials.get(name) if name else None for name in names], linked


def _reveal_all(obj):
    """편집 모드의 숨긴 요소를 모두 표시하고, 되돌릴 때 쓸 숨김 상태를 돌려준다."""
    bm = bmesh.from_edit_mesh(obj.data)
    hidden = [[e.hide for e in seq] for seq in (bm.verts, bm.edges, bm.faces)]
    if not any(map(any, hidden)):
        return None
    bpy.ops.mesh.reveal(select=False)
    return hidden


def _restore_hidden(obj, hidden):
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(obj.data)
    for seq, states in zip((bm.verts, bm.edges, bm.faces), hidden):
        for elem, state in zip(seq, states):
            elem.hide = state
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    bpy.ops.mesh.select_all(action='SELECT')


class MANUAL_OT_mark_seam_by_angle(bpy.types.Operator):
    bl_idname = "manual.mark_seam_by_angle"
    bl_label = "각도 기준 심 초안 지정"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        angle_rad = math.radians(getattr(c.scene.manual_assist, "seam_angle_deg", 45.0))
        prev_mode = obj.mode

        if prev_mode == 'EDIT':
            bm = bmesh.from_edit_mesh(obj.data)
            marked = 0
            for edge in bm.edges:
                if len(edge.link_faces) == 2:
                    ang = edge.calc_face_angle(0.0)
                    if ang >= angle_rad:
                        edge.seam = True
                        marked += 1
                elif len(edge.link_faces) == 1:
                    edge.seam = True
                    marked += 1
            bmesh.update_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            marked = 0
            for edge in bm.edges:
                if len(edge.link_faces) == 2:
                    ang = edge.calc_face_angle(0.0)
                    if ang >= angle_rad:
                        edge.seam = True
                        marked += 1
                elif len(edge.link_faces) == 1:
                    edge.seam = True
                    marked += 1
            bm.to_mesh(obj.data)
            bm.free()
            obj.data.update()

        self.report({'INFO'}, f"심(Seam) {marked}개 엣지에 지정 완료")
        return {'FINISHED'}


class MANUAL_OT_unwrap_clean(bpy.types.Operator):
    bl_idname = "manual.unwrap_clean"
    bl_label = "UV 언랩 및 정리"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH' and len(c.object.data.polygons) > 0

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        margin = float(getattr(c.scene.manual_assist, "uv_margin", 0.02))
        prev_mode = obj.mode

        # 편집 모드 언랩은 편집 중인 모든 메시에 적용되므로, 활성 오브젝트 하나만 대상으로 한정한다.
        if prev_mode == 'EDIT' and len(c.objects_in_mode) > 1:
            self.report({'WARNING'}, "여러 오브젝트가 함께 편집 모드입니다. 언랩할 오브젝트 하나만 편집 모드로 들어가세요")
            return {'CANCELLED'}

        if not obj.data.uv_layers:
            obj.data.uv_layers.new(name="UVMap")

        prev_selected = [o for o in c.selected_objects if o != obj]
        if prev_mode != 'EDIT':
            for o in prev_selected:
                o.select_set(False)
            obj.select_set(True)
            bpy.ops.object.mode_set(mode='EDIT')

        hidden = quality = None
        try:
            # 숨긴 면은 언랩에서 빠져 예전 UV가 새 UV와 겹치고, 베이크 때 서로 덮어쓴다.
            hidden = _reveal_all(obj)
            bpy.ops.mesh.select_all(action='SELECT')
            obj.update_from_editmode()
            smart = c.scene.manual_assist.unwrap_method == 'SMART'
            if smart:
                result = bpy.ops.uv.smart_project(island_margin=0.0)
                obj.update_from_editmode()
                snapshot = obj.data.copy()  # 편집 모드 메시의 UV는 직접 읽을 수 없다
                try:
                    islands = uv_quality.count_islands(snapshot, by_uv=True)
                finally:
                    bpy.data.meshes.remove(snapshot)
            else:
                islands = uv_quality.count_islands(obj.data)
            # 조각이 많으면 여백이 UV 공간을 다 차지하므로 이번 언랩에만 줄여 쓴다 (설정값은 유지).
            used_margin = uv_quality.effective_margin(margin, islands)
            if smart:
                bpy.ops.uv.select_all(action='SELECT')
                bpy.ops.uv.pack_islands(margin=used_margin)
            else:
                result = bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=used_margin)
            obj.update_from_editmode()
            quality = self._analyze(obj)
        finally:
            if hidden is not None:
                _restore_hidden(obj, hidden)
            if prev_mode != 'EDIT':
                bpy.ops.object.mode_set(mode=prev_mode)
                for o in prev_selected:
                    if o.name in c.view_layer.objects:
                        o.select_set(True)
                c.view_layer.objects.active = obj
        if result == {'FINISHED'}:
            self._report_quality(obj, quality, islands, margin, used_margin, smart, hidden is not None)
        return result

    @staticmethod
    def _analyze(obj):
        # 편집 모드에서는 메시의 UV·숨김 데이터를 읽을 수 없어 임시 사본으로 판정한다.
        snapshot = obj.data.copy()
        try:
            return uv_quality.analyze(snapshot)
        finally:
            bpy.data.meshes.remove(snapshot)

    def _report_quality(self, obj, quality, islands, margin, used_margin, smart, had_hidden):
        line = f"{'Smart UV' if smart else '언랩'}: 조각 {islands:,} · 사용률 {quality['usage']:.0%}"
        if used_margin < margin:
            line += f" · 여백 {used_margin:.2g}로 자동 축소"
        if had_hidden:
            line += " · 숨긴 면 포함"
        obj["_manual_uv_line"] = line
        obj["_manual_uv_warnings"] = json.dumps(quality["warnings"], ensure_ascii=False)
        if quality["warnings"]:
            self.report({'WARNING'}, " / ".join(quality["warnings"]))
        else:
            self.report({'INFO'}, line)


class MANUAL_OT_toggle_uv_checker(bpy.types.Operator):
    bl_idname = "manual.toggle_uv_checker"
    bl_label = "UV 체커 보기 토글"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        obj = c.object
        mesh = obj.data

        if _PREV_MATS_PROP in obj:
            prev_mats, object_linked = _stored_materials(obj)
            if not prev_mats:
                mesh.materials.clear()  # 체커 때문에 생긴 슬롯 하나만 제거 (면 번호는 의미 없음)
            elif len(mesh.materials) <= len(prev_mats):
                # clear()/append()는 모든 면의 material_index를 0으로 만들므로 제자리에서 교체한다.
                for _ in range(len(prev_mats) - len(mesh.materials)):
                    mesh.materials.append(None)
            else:
                # 체커 사용 중 슬롯이 늘어난 드문 경우: 면 번호를 저장해 재구성 후 복원
                # (materials.pop()은 오브젝트 슬롯 수를 갱신하지 않아 사용하지 않는다)
                if obj.mode == 'EDIT':
                    bpy.ops.object.mode_set(mode='OBJECT')
                idx = [p.material_index for p in mesh.polygons]
                mesh.materials.clear()
                for _ in prev_mats:
                    mesh.materials.append(None)
                last = len(prev_mats) - 1
                for p, i in zip(mesh.polygons, idx):
                    p.material_index = min(i, last)
            for i, (slot, mat) in enumerate(zip(obj.material_slots, prev_mats)):
                slot.link = 'OBJECT' if i in object_linked else 'DATA'
                slot.material = mat
            del obj[_PREV_MATS_PROP]
            self.report({'INFO'}, "원래 머티리얼 슬롯으로 복원했습니다")
            return {'FINISHED'}

        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        if is_library_linked(obj):
            self.report({'WARNING'}, LIBRARY_LINKED_MSG)
            return {'CANCELLED'}
        _store_materials(obj)
        checker_mat = _get_or_create_checker_material()
        if len(mesh.materials) == 0:
            mesh.materials.append(checker_mat)
        else:
            for slot in obj.material_slots:
                slot.material = checker_mat
        self.report({'INFO'}, "UV 체커 텍스처를 적용했습니다")
        return {'FINISHED'}


classes = (
    MANUAL_OT_mark_seam_by_angle,
    MANUAL_OT_unwrap_clean,
    MANUAL_OT_toggle_uv_checker,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
