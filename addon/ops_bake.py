import bpy

from .ops_material import _is_material_shared, invalidate_fill_backups, is_image_shared
from .ops_prep import PROTECTED_ORIGINAL_MSG, is_protected_original
from .ops_uv import _CHECKER_MAT_NAME, _PREV_MATS_PROP

_BAKE_NODE_NAME = "ManualAssist_BakeTarget"
_OWNER_PROP = "manual_local_owner"


def _resolve_bake_source(c, target):
    settings = c.scene.manual_assist
    if settings.bake_source is not None and settings.bake_source != target:
        return settings.bake_source
    for key in ("manual_retopo_source", "manual_source"):
        src_name = target.get(key)
        if src_name:
            candidate = bpy.data.objects.get(src_name)
            if candidate is not None and candidate.type == 'MESH' and candidate != target:
                return candidate
    return None


def _previous_bake_image(target):
    """이 대상이 이전에 구운(소유한) 이미지. 같은 이름의 남의 이미지는 무시한다."""
    for slot in target.material_slots:
        mat = slot.material
        if mat is None or not mat.node_tree:
            continue
        node = mat.node_tree.nodes.get(_BAKE_NODE_NAME)
        if node is not None and node.image is not None and node.image.get(_OWNER_PROP) == target.name:
            return node.image
    img = bpy.data.images.get(f"{target.name}_BaseColor")
    if img is not None and img.get(_OWNER_PROP) == target.name:
        return img
    return None


def _bake_image_for(target, res):
    """(베이크할 이미지, 성공 시 교체할 이전 이미지, 새로 만들었는지).

    이전 베이크를 미리 지우지 않으므로 실패해도 이전 결과가 남는다.
    """
    prev = _previous_bake_image(target)
    if prev is not None and is_image_shared(target, prev):
        # 분리된 파츠 등 다른 오브젝트가 함께 쓰는 이전 베이크는 건드리지 않고 새 이미지에 굽는다.
        prev = None
    if prev is not None and tuple(prev.size) == (res, res):
        return prev, None, False
    img = bpy.data.images.new(f"{target.name}_BaseColor", width=res, height=res)
    return img, prev, True


def _is_protected_material(target, mat):
    """베이크 노드를 넣으면 안 되는 재질: 다른 오브젝트(숨긴 원본 포함)와 공유 중이거나 체커 재질."""
    return mat is None or mat.name == _CHECKER_MAT_NAME or _is_material_shared(target, mat)


def _new_baked_material(target):
    mat = bpy.data.materials.new(f"{target.name}_BakedMat")
    if mat.node_tree is None:
        mat.use_nodes = True
    return mat


def _prepare_targets(target, img):
    """모든 슬롯이 이 베이크 이미지에만 굽도록 재질을 준비한다.

    Cycles는 대상의 모든 재질에서 활성 이미지 노드에 굽기 때문에, 슬롯 하나만 바꾸면
    나머지 슬롯의 (원본과 공유된) 재질 이미지에 결과가 덮어써진다.
    반환: (준비된 [(재질, 베이크 노드, BSDF)], 실패 시 원복 기록)
    """
    mats = target.data.materials
    undo = {
        "slot_mats": list(mats),
        "active_index": target.active_material_index,
        "created_mats": [],
        "created_nodes": [],
        "node_images": [],
        "base_links": [],
    }
    baked_mat = None
    if len(mats) == 0:
        baked_mat = _new_baked_material(target)
        undo["created_mats"].append(baked_mat)
        mats.append(baked_mat)
    else:
        for i, mat in enumerate(list(mats)):
            if _is_protected_material(target, mat):
                if baked_mat is None:
                    baked_mat = _new_baked_material(target)
                    undo["created_mats"].append(baked_mat)
                mats[i] = baked_mat

    prepared = []
    for mat in dict.fromkeys(m for m in mats if m is not None):
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
        tex = nt.nodes.get(_BAKE_NODE_NAME)
        if tex is None or tex.type != 'TEX_IMAGE':
            tex = nt.nodes.new('ShaderNodeTexImage')
            tex.name = _BAKE_NODE_NAME
            undo["created_nodes"].append((mat, tex))
        else:
            undo["node_images"].append((tex, tex.image))
        tex.image = img
        for n in nt.nodes:
            n.select = False
        tex.select = True
        nt.nodes.active = tex

        base_in = bsdf.inputs.get("Base Color")
        if base_in is not None:
            undo["base_links"].append((mat, base_in, [l.from_socket for l in base_in.links]))
            for link in list(base_in.links):
                if link.from_node == tex:
                    nt.links.remove(link)
        prepared.append((mat, tex, base_in))
    return prepared, undo


def _rollback_targets(target, undo):
    """베이크 실패 시 대상의 재질 슬롯·노드·링크를 베이크 이전 상태로 되돌린다."""
    for mat, base_in, sockets in undo["base_links"]:
        nt = mat.node_tree
        for link in list(base_in.links):
            nt.links.remove(link)
        for sock in sockets:
            if sock.node.name in nt.nodes:
                nt.links.new(sock, base_in)
    for tex, prev_img in undo["node_images"]:
        tex.image = prev_img
    created = set(undo["created_mats"])
    for mat, node in undo["created_nodes"]:
        if mat not in created:
            mat.node_tree.nodes.remove(node)

    mats = target.data.materials
    prev = undo["slot_mats"]
    if not prev:
        mats.clear()  # materials.pop()은 오브젝트 슬롯 수를 갱신하지 않으므로 clear() 사용
    else:
        for i, m in enumerate(prev):
            if i < len(mats):
                mats[i] = m
    target.active_material_index = min(undo["active_index"], max(len(mats) - 1, 0))
    for mat in undo["created_mats"]:
        bpy.data.materials.remove(mat)


def _run_bake():
    bpy.ops.object.bake(type='DIFFUSE')


class MANUAL_OT_bake_base_color(bpy.types.Operator):
    bl_idname = "manual.bake_base_color"
    bl_label = "원본 BaseColor 베이크"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        target = c.object
        if is_protected_original(target):
            self.report({'WARNING'}, PROTECTED_ORIGINAL_MSG)
            return {'CANCELLED'}
        if not target.data.uv_layers:
            self.report({'WARNING'}, "타깃 메시에 UV 맵이 없어 베이크할 수 없습니다")
            return {'CANCELLED'}
        if _PREV_MATS_PROP in target:
            self.report({'WARNING'}, "UV 체커가 켜져 있습니다. 체커를 끈 뒤 베이크하세요")
            return {'CANCELLED'}

        source = _resolve_bake_source(c, target)
        if source is None:
            self.report({'WARNING'}, "베이크 원본(Bake Source) 메시를 지정하세요")
            return {'CANCELLED'}
        if c.view_layer.objects.get(source.name) is None:
            self.report({'WARNING'}, f"베이크 원본 '{source.name}'이 현재 뷰 레이어에 없습니다 (컬렉션 제외 해제 필요)")
            return {'CANCELLED'}

        if _PREV_MATS_PROP in source or any(
            s.material is not None and s.material.name == _CHECKER_MAT_NAME for s in source.material_slots
        ):
            self.report({'WARNING'}, f"베이크 원본 '{source.name}'에 UV 체커가 켜져 있습니다. 끈 뒤 베이크하세요")
            return {'CANCELLED'}

        settings = c.scene.manual_assist
        res = int(settings.bake_resolution)
        img, replaced_img, created_img = _bake_image_for(target, res)
        prepared, target_undo = _prepare_targets(target, img)

        scene = c.scene
        prev_mode = target.mode
        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        prev_engine = scene.render.engine
        prev_device = scene.cycles.device if hasattr(scene, "cycles") else 'CPU'
        prev_samples = scene.cycles.samples if hasattr(scene, "cycles") else 1
        prev_src_hide = source.hide_get()
        prev_src_vp = source.hide_viewport
        prev_src_render = source.hide_render
        prev_tgt_hide = target.hide_get()
        prev_tgt_vp = target.hide_viewport
        prev_tgt_render = target.hide_render
        prev_selected = list(c.selected_objects)
        prev_active = c.view_layer.objects.active

        bake_settings = scene.render.bake
        prev_sel_to_act = bake_settings.use_selected_to_active
        prev_direct = bake_settings.use_pass_direct
        prev_indirect = bake_settings.use_pass_indirect
        prev_color = bake_settings.use_pass_color
        prev_margin = bake_settings.margin
        prev_extrusion = bake_settings.cage_extrusion
        prev_ray = bake_settings.max_ray_distance
        prev_target = bake_settings.target

        error = None
        try:
            source.hide_set(False)
            source.hide_viewport = False
            source.hide_render = False
            target.hide_set(False)
            target.hide_viewport = False
            target.hide_render = False

            scene.render.engine = 'CYCLES'
            scene.cycles.device = 'CPU'
            scene.cycles.samples = 1

            bake_settings.target = 'IMAGE_TEXTURES'
            bake_settings.use_selected_to_active = True
            bake_settings.use_pass_direct = False
            bake_settings.use_pass_indirect = False
            bake_settings.use_pass_color = True
            bake_settings.margin = int(settings.bake_margin)
            bake_settings.cage_extrusion = float(settings.bake_cage_extrusion)
            bake_settings.max_ray_distance = float(settings.bake_max_ray_distance)

            for o in c.selected_objects:
                o.select_set(False)
            source.select_set(True)
            target.select_set(True)
            c.view_layer.objects.active = target

            _run_bake()
        except Exception as exc:  # noqa: BLE001 - 어떤 실패든 대상을 원복하고 CANCELLED로 보고
            error = exc
            _rollback_targets(target, target_undo)
            if created_img:
                bpy.data.images.remove(img)
        finally:
            bake_settings.target = prev_target
            bake_settings.use_selected_to_active = prev_sel_to_act
            bake_settings.use_pass_direct = prev_direct
            bake_settings.use_pass_indirect = prev_indirect
            bake_settings.use_pass_color = prev_color
            bake_settings.margin = prev_margin
            bake_settings.cage_extrusion = prev_extrusion
            bake_settings.max_ray_distance = prev_ray

            scene.render.engine = prev_engine
            if hasattr(scene, "cycles"):
                scene.cycles.device = prev_device
                scene.cycles.samples = prev_samples

            source.hide_set(prev_src_hide)
            source.hide_viewport = prev_src_vp
            source.hide_render = prev_src_render
            target.hide_set(prev_tgt_hide)
            target.hide_viewport = prev_tgt_vp
            target.hide_render = prev_tgt_render

            for o in c.selected_objects:
                o.select_set(False)
            for o in prev_selected:
                if o.name in bpy.data.objects:
                    o.select_set(True)
            if prev_active is not None and prev_active.name in bpy.data.objects:
                c.view_layer.objects.active = prev_active

        if error is None:
            for mat, tex, base_in in prepared:
                if base_in is not None:
                    mat.node_tree.links.new(tex.outputs['Color'], base_in)
            if replaced_img is not None:
                keep_name = replaced_img.name
                replaced_img.user_remap(img)
                bpy.data.images.remove(replaced_img)
                img.name = keep_name
            img.pack()  # 내부 이미지를 .blend에 팩: 저장·재열기 후에도 베이크 결과 유지
            invalidate_fill_backups({img.name})  # 이전 채우기 백업으로 새 베이크를 덮어쓰지 않게
            img[_OWNER_PROP] = target.name  # 애드온이 만든 이미지: 채우기·페인트 허용

        if prev_mode != 'OBJECT':
            c.view_layer.objects.active = target
            bpy.ops.object.mode_set(mode=prev_mode)
        if error is not None:
            msg = str(error).strip().splitlines()[-1] if str(error).strip() else type(error).__name__
            self.report({'WARNING'}, f"베이크 실패, 대상을 원래대로 되돌렸습니다: {msg}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"'{img.name}' 베이크 완료 (.blend에 팩됨)")
        return {'FINISHED'}


classes = (MANUAL_OT_bake_base_color,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
