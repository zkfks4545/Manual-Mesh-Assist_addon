import math
import numpy as np
import bpy
import bmesh

from .ops_prep import LIBRARY_LINKED_MSG, PROTECTED_ORIGINAL_MSG, is_library_linked, is_protected_original


def _collect_object_images(obj):
    images = []
    for slot in obj.material_slots:
        mat = slot.material
        if mat is None or not mat.node_tree:
            continue
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is not None:
                if node.image not in images:
                    images.append(node.image)
    return images


# Factor 입력이 색이 아니라 섞는 비율(마스크)인 노드. ColorRamp의 Fac은 색 경로라 넣지 않는다.
_MASK_FACTOR_NODES = {'MIX', 'MIX_RGB', 'HUE_SAT', 'INVERT', 'CURVE_RGB'}


def _is_mask_input(node, socket):
    return node.type in _MASK_FACTOR_NODES and socket.name in {"Factor", "Fac"}


def _upstream_image_nodes(socket, skip_masks=False):
    """입력 소켓 위쪽(연결된 노드들)을 거슬러 올라가며 이미지 노드를 가까운 순서로 모은다."""
    found, seen, queue = [], set(), [l.from_node for l in socket.links]
    while queue:
        node = queue.pop(0)
        if node.name in seen:
            continue
        seen.add(node.name)
        if node.type == 'TEX_IMAGE' and node.image is not None:
            found.append(node)
            continue
        for inp in node.inputs:
            if skip_masks and _is_mask_input(node, inp):
                continue
            queue.extend(l.from_node for l in inp.links)
    return found


def _material_base_image(mat):
    """재질의 BaseColor 이미지. Mix·Hue 등 노드를 거쳐도 추적하고, 노멀/범프 경로 이미지는 고르지 않는다."""
    if mat is None or not mat.node_tree:
        return None
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is not None:
        base_in = bsdf.inputs.get("Base Color")
        if base_in is not None and base_in.is_linked:
            # 연결은 있는데 색 이미지가 없으면(마스크·버텍스 컬러 등) 다른 이미지로 대신하지 않는다.
            nodes = _upstream_image_nodes(base_in, skip_masks=True)
            return nodes[0].image if nodes else None
        normal_in = bsdf.inputs.get("Normal")
        excluded = {n.name for n in _upstream_image_nodes(normal_in)} if normal_in is not None else set()
    else:
        excluded = set()
    for n in nt.nodes:
        if n.type == 'TEX_IMAGE' and n.image is not None and n.name not in excluded:
            return n.image
    return None


def _face_base_image(obj, material_index):
    slots = obj.material_slots
    if 0 <= material_index < len(slots):
        return _material_base_image(slots[material_index].material)
    return None


# 직전 채우기 백업: {오브젝트 이름: [(이미지 이름, 픽셀 배열), ...]}
# Blender 데이터(ID·커스텀 프로퍼티)에 두면 Ctrl+Z가 백업까지 되돌려 버리므로
# undo 시스템 밖(파이썬 메모리)에 보관한다. 파일을 새로 열면 비운다.
_FILL_BACKUPS = {}


def _discard_fill_backup(obj):
    return _FILL_BACKUPS.pop(obj.name, None)


@bpy.app.handlers.persistent
def _clear_fill_backups(*_args):
    _FILL_BACKUPS.clear()


def invalidate_fill_backups(image_names):
    """해당 이미지를 담은 채우기 백업을 버린다 (재베이크 후 되돌리기가 새 결과를 덮어쓰지 않게)."""
    names = set(image_names)
    for key in [k for k, pairs in _FILL_BACKUPS.items() if any(n in names for n, _ in pairs)]:
        del _FILL_BACKUPS[key]


@bpy.app.handlers.persistent
def _repack_owned_images(*_args):
    """저장 직전, 애드온이 만든 팩 이미지 중 수정된 것(페인트 등)을 다시 팩해 .blend에 반영한다."""
    for img in bpy.data.images:
        if img.get("manual_local_owner") and img.packed_file is not None and img.is_dirty:
            img.pack()


def _srgb_to_linear(rgb):
    rgb = np.asarray(rgb, dtype=np.float32)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4).astype(np.float32)


def _fill_pixel_value(fill_color, img):
    """fill_color(COLOR_GAMMA, 표시 sRGB)를 이미지 픽셀 버퍼 공간으로 변환한다.

    바이트 이미지의 `pixels`는 이미지 색공간 값(보통 sRGB) 그대로이고,
    float 이미지의 `pixels`는 씬 리니어 값이다.
    """
    color = np.array(fill_color, dtype=np.float32)
    if img.is_float:
        color[:3] = _srgb_to_linear(color[:3])
    return color


# UV 체커를 켠 동안 원래 재질을 붙잡아 두는 오브젝트 속성 (ops_uv가 기록)
PREV_MATS_PROP = "_manual_prev_mats"


def _object_materials(obj):
    """슬롯에 보이는 재질과, UV 체커 때문에 치워 둔 원래 재질."""
    mats = {s.material for s in obj.material_slots if s.material is not None}
    record = obj.get(PREV_MATS_PROP)
    if hasattr(record, "values"):
        mats.update(v for v in record.values() if isinstance(v, bpy.types.Material))
    return mats


def _is_material_shared(obj, mat):
    if mat is None:
        return False
    for other in bpy.data.objects:
        if other == obj or other.type != 'MESH':
            continue
        if mat in _object_materials(other):
            return True
    return False


def is_image_shared(obj, img):
    if img is None:
        return False
    for other in bpy.data.objects:
        if other == obj or other.type != 'MESH':
            continue
        for mat in _object_materials(other):
            if not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image == img:
                    return True
    # 이 오브젝트 슬롯 밖의 '사용 중인' 재질이 같은 이미지를 참조해도 공유로 본다.
    # 아무도 쓰지 않는 재질(users 0, 예: 재베이크 후 남은 이전 재질)은 세지 않는다.
    own_mats = _object_materials(obj)
    for mat in bpy.data.materials:
        if mat in own_mats or not mat.node_tree:
            continue
        if mat.users - (1 if mat.use_fake_user else 0) <= 0:
            continue
        if any(n.type == 'TEX_IMAGE' and n.image == img for n in mat.node_tree.nodes):
            return True
    return False


def _is_owned_image(obj, img):
    """애드온이 이 오브젝트용으로 만든 이미지(독립 복제·베이크 결과)인지. 원본 텍스처는 False."""
    return img is not None and img.get("manual_local_owner") == obj.name


def _protected_image_message(obj, images):
    """채우기·페인트를 막아야 하면 사유 메시지를, 아니면 None을 돌려준다."""
    if any(is_image_shared(obj, img) for img in images):
        return "공유 이미지 보호: 먼저 '재질·이미지 독립 복제'를 실행하세요"
    if any(not _is_owned_image(obj, img) for img in images):
        return "원본 텍스처 보호: 독립 복제되지 않은 이미지입니다. 먼저 '재질·이미지 독립 복제'를 실행하세요"
    return None


def _rasterize_uv_triangle(mask, uv0, uv1, uv2, width, height):
    x0, y0 = uv0[0] * width, uv0[1] * height
    x1, y1 = uv1[0] * width, uv1[1] * height
    x2, y2 = uv2[0] * width, uv2[1] * height

    min_x = max(0, int(np.floor(min(x0, x1, x2))))
    max_x = min(width - 1, int(np.ceil(max(x0, x1, x2))))
    min_y = max(0, int(np.floor(min(y0, y1, y2))))
    max_y = min(height - 1, int(np.ceil(max(y0, y1, y2))))
    if max_x < min_x or max_y < min_y:
        return

    xs = np.arange(min_x, max_x + 1, dtype=np.float32) + 0.5
    ys = np.arange(min_y, max_y + 1, dtype=np.float32) + 0.5
    gx, gy = np.meshgrid(xs, ys)

    denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(denom) < 1e-8:
        return

    w0 = ((y1 - y2) * (gx - x2) + (x2 - x1) * (gy - y2)) / denom
    w1 = ((y2 - y0) * (gx - x2) + (x0 - x2) * (gy - y2)) / denom
    w2 = 1.0 - w0 - w1

    inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
    mask[min_y:max_y + 1, min_x:max_x + 1] |= inside


_MAX_UV_TILES = 4  # 비정상적으로 큰 UV 면에서 반복이 폭주하지 않도록 타일 수 제한


def _rasterize_face_tiled(mask, uvs, width, height):
    """UV 면을 반복 텍스처 기준으로 래스터화한다.

    꼭짓점마다 따로 0~1로 감싸면 0~1 경계에 걸친 면이 텍스처 전체를 가로지르는 띠가 된다.
    면 전체를 한 번에 정수 타일만큼 옮긴 뒤, 경계를 넘는 부분은 인접 타일 오프셋으로 다시 그린다.
    """
    us = [u for u, _ in uvs]
    vs = [v for _, v in uvs]
    off_u, off_v = math.floor(min(us)), math.floor(min(vs))
    local = [(u - off_u, v - off_v) for u, v in uvs]
    tiles_u = min(max(1, math.ceil(max(u for u, _ in local))), _MAX_UV_TILES)
    tiles_v = min(max(1, math.ceil(max(v for _, v in local))), _MAX_UV_TILES)
    for tu in range(tiles_u):
        for tv in range(tiles_v):
            pts = [(u - tu, v - tv) for u, v in local]
            for i in range(1, len(pts) - 1):
                _rasterize_uv_triangle(mask, pts[0], pts[i], pts[i + 1], width, height)


def _dilate_mask(mask, radius):
    if radius <= 0:
        return mask
    h, w = mask.shape
    out = mask.copy()
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx == 0 and dy == 0:
                continue
            y_src_start = max(0, -dy)
            y_src_end = min(h, h - dy)
            x_src_start = max(0, -dx)
            x_src_end = min(w, w - dx)
            y_dst_start = max(0, dy)
            y_dst_end = min(h, h + dy)
            x_dst_start = max(0, dx)
            x_dst_end = min(w, w + dx)
            out[y_dst_start:y_dst_end, x_dst_start:x_dst_end] |= mask[y_src_start:y_src_end, x_src_start:x_src_end]
    return out


_LOCAL_OWNER_PROP = "manual_local_owner"


def _copy_image_preserving_pixels(src_img, new_name, owner):
    """원본 파일 경로와 끊긴 독립 이미지를 만들고 .blend에 팩한다.

    `Image.copy()`는 원본 filepath를 그대로 가져가므로, 저장 시 원본 텍스처를
    덮어쓰고 재열기 시 원본 파일에서 다시 읽혀 수정이 사라진다.
    """
    w, h = src_img.size[0], src_img.size[1]
    if w <= 0 or h <= 0:
        new_img = src_img.copy()
        new_img.name = new_name
        new_img[_LOCAL_OWNER_PROP] = owner
        return new_img

    new_img = bpy.data.images.new(
        new_name, width=w, height=h, alpha=True, float_buffer=src_img.is_float
    )
    new_img.colorspace_settings.name = src_img.colorspace_settings.name
    new_img.alpha_mode = src_img.alpha_mode
    buf = np.empty(w * h * 4, dtype=np.float32)
    src_img.pixels.foreach_get(buf)
    new_img.pixels.foreach_set(buf)
    new_img.update()
    new_img.pack()
    new_img[_LOCAL_OWNER_PROP] = owner
    return new_img


class MANUAL_OT_make_material_local(bpy.types.Operator):
    bl_idname = "manual.make_material_local"
    bl_label = "재질·이미지 독립 복제"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH' and len(c.object.material_slots) > 0

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        if is_library_linked(obj):
            self.report({'WARNING'}, LIBRARY_LINKED_MSG)
            return {'CANCELLED'}
        img_map = {}
        mat_map = {}  # 같은 재질이 여러 슬롯에 있어도 한 번만 복제해 같은 복제본을 쓴다
        copied_mats = 0

        for slot in obj.material_slots:
            mat = slot.material
            if mat is None:
                continue
            if mat in mat_map:
                slot.material = mat_map[mat]
                continue
            if mat.get(_LOCAL_OWNER_PROP) == obj.name and not _is_material_shared(obj, mat):
                # 이미 이 오브젝트 전용으로 복제된 재질. 이전 버전에서 만든 복제 이미지에 소유 표시만 보충
                for node in (mat.node_tree.nodes if mat.node_tree else []):
                    if node.type == 'TEX_IMAGE' and node.image is not None and not is_image_shared(obj, node.image):
                        node.image[_LOCAL_OWNER_PROP] = obj.name
                continue
            local_mat = mat.copy()
            local_mat.name = f"{mat.name}_{obj.name}"
            local_mat[_LOCAL_OWNER_PROP] = obj.name
            if local_mat.node_tree:
                for node in local_mat.node_tree.nodes:
                    if node.type == 'TEX_IMAGE' and node.image is not None:
                        src_img = node.image
                        if src_img not in img_map:
                            img_map[src_img] = _copy_image_preserving_pixels(
                                src_img, f"{src_img.name}_{obj.name}", obj.name
                            )
                        node.image = img_map[src_img]
            slot.material = local_mat
            mat_map[mat] = local_mat
            copied_mats += 1

        self.report({'INFO'}, f"재질 {copied_mats}개, 이미지 {len(img_map)}개 독립 복제 완료")
        return {'FINISHED'}


class MANUAL_OT_clear_normal_link(bpy.types.Operator):
    bl_idname = "manual.clear_normal_link"
    bl_label = "노멀맵 연결 해제"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH' and len(c.object.material_slots) > 0

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or not mat.node_tree:
                continue
            has_normal_link = any(
                node.type == 'BSDF_PRINCIPLED'
                and node.inputs.get("Normal") is not None
                and node.inputs.get("Normal").is_linked
                for node in mat.node_tree.nodes
            )
            if has_normal_link and _is_material_shared(obj, mat):
                self.report({'WARNING'}, "공유 재질 보호: 먼저 '재질·이미지 독립 복제'를 실행하세요")
                return {'CANCELLED'}

        removed = 0
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or not mat.node_tree:
                continue
            nt = mat.node_tree
            for node in nt.nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    norm_in = node.inputs.get("Normal")
                    if norm_in and norm_in.is_linked:
                        for link in list(norm_in.links):
                            nt.links.remove(link)
                            removed += 1
        self.report({'INFO'}, f"Normal 링크 {removed}개 해제 완료")
        return {'FINISHED'}


class MANUAL_OT_fill_faces_solid_color(bpy.types.Operator):
    bl_idname = "manual.fill_faces_solid_color"
    bl_label = "선택 면 단색 덮어쓰기"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH' and c.mode == 'EDIT_MESH'

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        bm = bmesh.from_edit_mesh(obj.data)
        selected_faces = [f for f in bm.faces if f.select]

        # 선택 면의 재질별 BaseColor 이미지로 묶는다 (선택이 없으면 전체 재질 기준으로 가드 검사)
        faces_by_img = {}
        mat_indices = {f.material_index for f in selected_faces} or set(range(len(obj.material_slots)))
        for mi in mat_indices:
            img = _face_base_image(obj, mi)
            if img is None or img.size[0] == 0 or img.size[1] == 0:
                self.report({'WARNING'}, "덮어쓸 BaseColor 이미지가 없습니다")
                return {'CANCELLED'}
            faces_by_img.setdefault(img, [])
        if not faces_by_img:
            self.report({'WARNING'}, "덮어쓸 BaseColor 이미지가 없습니다")
            return {'CANCELLED'}

        blocked = _protected_image_message(obj, list(faces_by_img))
        if blocked:
            self.report({'WARNING'}, blocked)
            return {'CANCELLED'}

        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None:
            self.report({'WARNING'}, "활성 UV 맵이 없습니다")
            return {'CANCELLED'}

        if not selected_faces:
            self.report({'WARNING'}, "단색으로 채울 면을 하나 이상 선택하세요")
            return {'CANCELLED'}

        for face in selected_faces:
            faces_by_img[_face_base_image(obj, face.material_index)].append(face)

        settings = c.scene.manual_assist
        bleed = int(getattr(settings, "fill_bleed_px", 2))

        # 직전 채우기 백업은 이번 채우기 백업으로 교체 (한 단계 되돌리기)
        _discard_fill_backup(obj)
        backups = []

        for img, faces in faces_by_img.items():
            if not faces:
                continue
            width, height = img.size[0], img.size[1]
            mask = np.zeros((height, width), dtype=bool)
            for face in faces:
                uvs = [loop[uv_layer].uv for loop in face.loops]
                if len(uvs) < 3:
                    continue
                _rasterize_face_tiled(mask, [(uv.x, uv.y) for uv in uvs], width, height)
            mask = _dilate_mask(mask, bleed)

            buf = np.empty(width * height * 4, dtype=np.float32)
            img.pixels.foreach_get(buf)
            backups.append((img.name, buf.copy()))
            px = buf.reshape((height, width, 4))
            px[mask] = _fill_pixel_value(settings.fill_color, img)
            img.pixels.foreach_set(px.ravel())
            img.update()
            if img.packed_file is not None:
                img.pack()  # 팩 데이터 갱신: 저장·재열기 후에도 채우기 결과 유지

        _FILL_BACKUPS[obj.name] = backups
        self.report({'INFO'}, f"선택 면 {len(selected_faces)}개 UV 영역 단색 채우기 완료 (되돌리기: '채우기 되돌리기')")
        return {'FINISHED'}


class MANUAL_OT_undo_fill(bpy.types.Operator):
    """직전 단색 채우기 이전 픽셀로 복원 (Edit 모드 Ctrl+Z는 이미지 픽셀을 되돌리지 않음)"""
    bl_idname = "manual.undo_fill"
    bl_label = "채우기 되돌리기"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, c):
        obj = c.object
        return obj is not None and obj.type == 'MESH' and obj.name in _FILL_BACKUPS

    def execute(self, c):
        obj = c.object
        pairs = _discard_fill_backup(obj) or []
        restored = 0
        for img_name, saved in pairs:
            img = bpy.data.images.get(img_name)
            if img is None or img.size[0] * img.size[1] * 4 != saved.size:
                continue
            img.pixels.foreach_set(saved)
            img.update()
            if img.packed_file is not None:
                img.pack()
            restored += 1
        if restored < len(pairs):
            self.report({'WARNING'}, f"이미지 {len(pairs) - restored}개는 이름·크기가 바뀌어 복원하지 못했습니다")
        else:
            self.report({'INFO'}, f"이미지 {restored}개를 채우기 이전 상태로 복원했습니다")
        return {'FINISHED'}


class MANUAL_OT_enter_texture_paint(bpy.types.Operator):
    bl_idname = "manual.enter_texture_paint"
    bl_label = "텍스처 페인트 모드 전환"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        obj = c.object
        if is_protected_original(obj):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        imgs = _collect_object_images(obj)
        if not imgs:
            self.report({'WARNING'}, "페인트할 이미지가 없습니다. 먼저 베이크하거나 재질을 연결하세요")
            return {'CANCELLED'}
        blocked = _protected_image_message(obj, imgs)
        if blocked:
            self.report({'WARNING'}, blocked)
            return {'CANCELLED'}

        bpy.ops.object.mode_set(mode='TEXTURE_PAINT')
        return {'FINISHED'}


classes = (
    MANUAL_OT_make_material_local,
    MANUAL_OT_clear_normal_link,
    MANUAL_OT_fill_faces_solid_color,
    MANUAL_OT_undo_fill,
    MANUAL_OT_enter_texture_paint,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    if _clear_fill_backups not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_clear_fill_backups)
    if _repack_owned_images not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(_repack_owned_images)


def unregister():
    if _clear_fill_backups in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_clear_fill_backups)
    if _repack_owned_images in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(_repack_owned_images)
    _FILL_BACKUPS.clear()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
