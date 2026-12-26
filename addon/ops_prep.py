import json
import os
import numpy as np
import bpy
import bmesh


_FLAT_RANGE = 0.02      # RGB 채널 최대-최소 폭이 이 값 미만이면 평평한 노멀맵으로 본다
_FLAT_SAMPLE_MAX = 65536  # 4K 이미지도 진단이 느려지지 않도록 픽셀을 성기게 샘플링


def _image_file_missing(img):
    if img.source != 'FILE' or img.packed_file is not None or not img.filepath:
        return False
    return not os.path.exists(bpy.path.abspath(img.filepath, library=img.library))


def _image_is_flat(img):
    w, h = img.size[0], img.size[1]
    if w <= 0 or h <= 0:
        return False
    buf = np.empty(w * h * 4, dtype=np.float32)
    try:
        img.pixels.foreach_get(buf)
    except (RuntimeError, ValueError):
        return False  # 로드 실패 이미지는 판정하지 않는다
    rgb = buf.reshape((-1, 4))[:, :3]
    step = max(1, len(rgb) // _FLAT_SAMPLE_MAX)
    rgb = rgb[::step]
    return float((rgb.max(axis=0) - rgb.min(axis=0)).max()) < _FLAT_RANGE


def _normal_image_warnings(mat, img):
    warnings = []
    if _image_file_missing(img):
        warnings.append(f"노멀맵 파일 없음: {mat.name}/{img.name} ({img.filepath})")
        return warnings
    if "normal" not in img.name.lower():
        warnings.append(f"의심 노멀맵 이름: {mat.name}/{img.name}")
    if _image_is_flat(img):
        warnings.append(f"평평한 노멀맵(효과 없음): {mat.name}/{img.name}")
    return warnings


def _collect_material_warnings(obj):
    warnings = []
    for slot in obj.material_slots:
        mat = slot.material
        if mat is None or not mat.node_tree:
            continue
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is None:
                warnings.append(f"이미지 누락 노드: {mat.name}/{node.name}")
            if node.type == 'BSDF_PRINCIPLED':
                normal_input = node.inputs.get("Normal")
                if normal_input and normal_input.is_linked:
                    src_node = normal_input.links[0].from_node
                    if src_node.type == 'TEX_IMAGE':
                        warnings.append(f"의심 노멀맵 직결: {mat.name} (NormalMap 노드 없음)")
                    elif src_node.type == 'NORMAL_MAP':
                        col_in = src_node.inputs.get("Color")
                        if col_in and col_in.is_linked and col_in.links[0].from_node.type == 'TEX_IMAGE':
                            img = col_in.links[0].from_node.image
                            if img is not None:
                                warnings.extend(_normal_image_warnings(mat, img))
    return warnings


def is_protected_original(obj):
    """다른 작업본·파츠가 원본으로 기록한(manual_source) 오브젝트인지. 숨긴 원본은 변경 기능에서 보호한다."""
    if obj is None:
        return False
    names = {obj.name}
    if obj.data is not None:
        # Alt+D 복제본처럼 원본과 메시를 함께 쓰는 오브젝트를 바꾸면 원본도 바뀐다.
        names.update(o.name for o in bpy.data.objects if o.data == obj.data)
    return any(o != obj and o.get("manual_source") in names for o in bpy.data.objects)


def is_library_linked(obj):
    """다른 .blend에서 링크해 와 재질 슬롯을 바꿀 수 없는 오브젝트(또는 그런 메시를 쓰는 오브젝트)인지."""
    return not obj.is_editable or not obj.data.is_editable


LIBRARY_LINKED_MSG = "링크된 라이브러리 데이터라 바꿀 수 없습니다. 먼저 로컬로 만드세요 (Object > Relations > Make Local)"
PROTECTED_ORIGINAL_MSG = "원본 보호: 작업본의 원본 오브젝트입니다. 작업본(_Work)이나 파츠에서 실행하세요"


def inspect_mesh_stats(obj):
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return {
            "faces": 0,
            "tris": 0,
            "quads": 0,
            "ngons": 0,
            "non_manifold_edges": 0,
            "uv_layers": 0,
            "materials": 0,
            "warnings": [],
        }

    mesh = obj.data
    tris = 0
    quads = 0
    ngons = 0

    if obj.mode == 'EDIT':
        bm_edit = bmesh.from_edit_mesh(mesh)
        total_faces = len(bm_edit.faces)
        for face in bm_edit.faces:
            n = len(face.verts)
            if n == 3:
                tris += 1
            elif n == 4:
                quads += 1
            elif n > 4:
                ngons += 1
        non_manifold_edges = sum(1 for e in bm_edit.edges if not e.is_manifold)
    else:
        total_faces = len(mesh.polygons)
        for poly in mesh.polygons:
            n = len(poly.vertices)
            if n == 3:
                tris += 1
            elif n == 4:
                quads += 1
            elif n > 4:
                ngons += 1
        bm = bmesh.new()
        bm.from_mesh(mesh)
        non_manifold_edges = sum(1 for e in bm.edges if not e.is_manifold)
        bm.free()

    return {
        "faces": total_faces,
        "tris": tris,
        "quads": quads,
        "ngons": ngons,
        "non_manifold_edges": non_manifold_edges,
        "uv_layers": len(mesh.uv_layers),
        "materials": len(obj.material_slots),
        "warnings": _collect_material_warnings(obj),
    }


class MANUAL_OT_inspect_mesh(bpy.types.Operator):
    bl_idname = "manual.inspect_mesh"
    bl_label = "메시 진단 새로고침"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        obj = c.object
        stats = inspect_mesh_stats(obj)
        non_quad = stats["tris"] + stats["ngons"]
        obj["_manual_stats_line"] = (
            f"면 {stats['faces']:,} (비쿼드 {non_quad:,}) · "
            f"비매니폴드 {stats['non_manifold_edges']:,} · UV {stats['uv_layers']}"
        )
        obj["_manual_stats_warnings"] = json.dumps(stats["warnings"], ensure_ascii=False)
        self.report({'INFO'}, obj["_manual_stats_line"])
        return {'FINISHED'}


class MANUAL_OT_copy(bpy.types.Operator):
    bl_idname = "manual.copy_mesh"
    bl_label = "작업용 메시 복제"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.mode == 'OBJECT' and c.object and c.object.type == 'MESH' and c.object.select_get()

    def execute(self, c):
        source = c.object
        work = source.copy()
        work.data = source.data.copy()
        work.name = source.name + "_Work"
        work["manual_work"] = True
        work["manual_source"] = source.name
        c.collection.objects.link(work)
        for obj in c.selected_objects:
            obj.select_set(False)
        work.select_set(True)
        c.view_layer.objects.active = work
        source.hide_set(True)
        return {'FINISHED'}


class MANUAL_OT_cleanup_mesh(bpy.types.Operator):
    bl_idname = "manual.cleanup_mesh"
    bl_label = "중복 버텍스 병합"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        obj = c.object
        return (
            obj is not None
            and obj.type == 'MESH'
            and bool(obj.get("manual_work"))
            and obj.data.users == 1
        )

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        dist = getattr(c.scene.manual_assist, "merge_distance", 0.0001)
        prev_mode = obj.mode
        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        bm = bmesh.new()
        bm.from_mesh(obj.data)
        before = len(bm.verts)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
        after = len(bm.verts)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()

        if prev_mode == 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')

        self.report({'INFO'}, f"버텍스 {before - after}개 병합 완료")
        return {'FINISHED'}


class MANUAL_OT_select_non_manifold(bpy.types.Operator):
    bl_idname = "manual.select_non_manifold"
    bl_label = "비매니폴드/경계 선택"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        if c.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        c.tool_settings.mesh_select_mode = (False, True, False)
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.mesh.select_non_manifold()
        return {'FINISHED'}


classes = (
    MANUAL_OT_inspect_mesh,
    MANUAL_OT_copy,
    MANUAL_OT_cleanup_mesh,
    MANUAL_OT_select_non_manifold,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
