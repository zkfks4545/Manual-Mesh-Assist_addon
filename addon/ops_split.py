from collections import deque
import math
import numpy as np
import bpy
import bmesh

from .ops_material import _material_base_image
from .ops_prep import PROTECTED_ORIGINAL_MSG, is_protected_original


def _find_base_color_image(obj, mat_index):
    mats = [s.material for s in obj.material_slots]
    if not mats:
        return None
    candidates = []
    if 0 <= mat_index < len(mats) and mats[mat_index] is not None:
        candidates.append(mats[mat_index])
    for m in mats:
        if m is not None and m not in candidates:
            candidates.append(m)

    for mat in candidates:
        img = _material_base_image(mat)  # Mix 등 노드를 거친 BaseColor 추적, 노멀맵 제외
        if img is not None:
            return img
    return None


def _wrap_uv_coord(v):
    if 0.0 <= v <= 1.0:
        return v
    frac = v % 1.0
    if frac == 0.0 and v > 0.0:
        return 1.0
    return frac


def _sample_face_color(face, uv_layer, pixels, width, height):
    if not face.loops:
        return None
    u_sum = 0.0
    v_sum = 0.0
    for loop in face.loops:
        uv = loop[uv_layer].uv
        u_sum += uv.x
        v_sum += uv.y
    n = len(face.loops)
    u = _wrap_uv_coord(u_sum / n)
    v = _wrap_uv_coord(v_sum / n)
    px = min(max(int(u * width), 0), width - 1)
    py = min(max(int(v * height), 0), height - 1)
    return pixels[py, px, :3]


def _color_distance(c1, c2):
    diff = c1 - c2
    return math.sqrt(float(np.dot(diff, diff)))


class MANUAL_OT_split(bpy.types.Operator):
    bl_idname = "manual.split_faces"
    bl_label = "선택 면을 파츠로 분리"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return (
            c.mode == 'EDIT_MESH'
            and len(c.objects_in_mode) == 1
            and c.object is not None
            and bool(c.object.get("manual_work"))
            and c.object.data.users == 1
            and tuple(c.tool_settings.mesh_select_mode) == (False, False, True)
        )

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        mesh = bmesh.from_edit_mesh(obj.data)
        count = sum(f.select for f in mesh.faces)
        if not 0 < count < len(mesh.faces):
            self.report({'WARNING'}, "분리할 면만 일부 선택하세요")
            return {'CANCELLED'}

        before_objs = set(c.scene.objects)
        result = bpy.ops.mesh.separate(type='SELECTED')
        if result == {'FINISHED'}:
            for new_obj in set(c.scene.objects) - before_objs:
                if new_obj.type == 'MESH':
                    new_obj["manual_work"] = True
                    if obj.get("manual_source"):
                        new_obj["manual_source"] = obj.get("manual_source")
        return result


class MANUAL_OT_select_by_color(bpy.types.Operator):
    bl_idname = "manual.select_by_color"
    bl_label = "유사 색상 면 선택"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return (
            c.mode == 'EDIT_MESH'
            and c.object is not None
            and c.object.type == 'MESH'
            and tuple(c.tool_settings.mesh_select_mode) == (False, False, True)
        )

    def execute(self, c):
        obj = c.object
        bm = bmesh.from_edit_mesh(obj.data)
        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None:
            self.report({'WARNING'}, "활성 UV 맵이 없어 색상을 읽을 수 없습니다")
            return {'CANCELLED'}

        bm.faces.ensure_lookup_table()
        seed = bm.faces.active
        if seed is None or not seed.select:
            seed = next((f for f in bm.faces if f.select), None)
        if seed is None:
            self.report({'WARNING'}, "기준이 될 면을 하나 선택하세요")
            return {'CANCELLED'}

        img = _find_base_color_image(obj, seed.material_index)
        if img is None or img.size[0] == 0 or img.size[1] == 0:
            self.report({'WARNING'}, "참조할 BaseColor 이미지가 없습니다")
            return {'CANCELLED'}

        width, height = img.size[0], img.size[1]
        buf = np.empty(width * height * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        pixels = buf.reshape((height, width, 4))

        seed_col = _sample_face_color(seed, uv_layer, pixels, width, height)
        if seed_col is None:
            return {'CANCELLED'}

        settings = c.scene.manual_assist
        tol = float(settings.color_tolerance)
        connected_only = bool(settings.color_connected_only)

        if connected_only:
            visited = {seed}
            queue = deque([seed])
            while queue:
                cur = queue.popleft()
                cur.select = True
                for edge in cur.edges:
                    for nb in edge.link_faces:
                        if nb in visited:
                            continue
                        nb_col = _sample_face_color(nb, uv_layer, pixels, width, height)
                        if nb_col is not None and _color_distance(seed_col, nb_col) <= tol:
                            visited.add(nb)
                            queue.append(nb)
        else:
            for face in bm.faces:
                col = _sample_face_color(face, uv_layer, pixels, width, height)
                if col is not None and _color_distance(seed_col, col) <= tol:
                    face.select = True

        bm.select_flush_mode()
        bmesh.update_edit_mesh(obj.data)
        return {'FINISHED'}


classes = (
    MANUAL_OT_split,
    MANUAL_OT_select_by_color,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
