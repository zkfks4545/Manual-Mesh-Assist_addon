import json
import bpy
import bmesh

_PREV_SNAP_PROP = "_manual_prev_snap"      # 씬: 첫 리토폴 시작 전 스냅 설정
_ACTIVE_PROP = "_manual_retopo_active"     # 오브젝트: 마무리 전인 리토폴 표시(값 = 자기 이름)


def _is_active_retopo(obj):
    # Shift+D 복제본에는 원래 오브젝트의 이름이 복사되어 자기 이름과 다르므로 세지 않는다.
    # 0.2.6은 이름 대신 True를 기록했다.
    mark = obj.get(_ACTIVE_PROP)
    return mark == obj.name if isinstance(mark, str) else bool(mark)


def _active_retopos(scene, exclude=None):
    """이 씬에서 마무리 전인 리토폴 (스냅 설정·기록이 씬 단위이므로 다른 씬은 세지 않는다)."""
    return [o for o in scene.objects if o is not exclude and _is_active_retopo(o)]


def _restore_snap(scene, raw):
    prev = json.loads(raw)
    ts = scene.tool_settings
    ts.use_snap = prev["use_snap"]
    ts.snap_elements = set(prev["snap_elements"])
    ts.use_snap_backface_culling = prev["use_snap_backface_culling"]


class MANUAL_OT_start_retopo(bpy.types.Operator):
    bl_idname = "manual.start_retopo"
    bl_label = "수동 리토폴 시작"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.mode == 'OBJECT' and c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        source = c.object
        mesh = bpy.data.meshes.new(source.name + "_RetopoMesh")
        bm = bmesh.new()
        center = source.matrix_world.translation
        half = max(min(source.dimensions.x, source.dimensions.y, source.dimensions.z) * 0.1, 0.05)
        use_mirror = bool(getattr(c.scene.manual_assist, "retopo_use_mirror", False))
        # 미러 사용 시 시작 면을 +X 쪽(x=0에서 시작)에만 두어 미러 복제본과 겹치지 않게 한다.
        x_min, x_max = (0.0, 2.0 * half) if use_mirror else (-half, half)
        v0 = bm.verts.new((x_min, -half, 0.0))
        v1 = bm.verts.new((x_max, -half, 0.0))
        v2 = bm.verts.new((x_max, half, 0.0))
        v3 = bm.verts.new((x_min, half, 0.0))
        bm.faces.new((v0, v1, v2, v3))
        bm.to_mesh(mesh)
        bm.free()

        retopo = bpy.data.objects.new(source.name + "_Retopo", mesh)
        retopo.location = center
        retopo["manual_retopo"] = True
        retopo["manual_retopo_source"] = source.name
        retopo.show_in_front = True
        c.collection.objects.link(retopo)

        if use_mirror:
            mirror = retopo.modifiers.new(name="RetopoMirror", type='MIRROR')
            mirror.use_axis[0] = True
            mirror.use_clip = True

        shrink = retopo.modifiers.new(name="RetopoShrinkwrap", type='SHRINKWRAP')
        shrink.target = source
        shrink.wrap_method = 'NEAREST_SURFACEPOINT'
        shrink.wrap_mode = 'ON_SURFACE'

        for obj in c.selected_objects:
            obj.select_set(False)
        retopo.select_set(True)
        c.view_layer.objects.active = retopo

        ts = c.scene.tool_settings
        # 스냅 설정은 씬 전체에 적용된다. 진행 중인 리토폴이 없을 때(첫 시작)의 값만 기록해
        # 여러 리토폴을 동시에 진행해도 마지막 마무리에서 원래 값으로 돌아오게 한다.
        # 기록이 남아 있는데 진행 중인 리토폴이 없으면(마무리 없이 삭제된 경우) 현재 값이 리토폴용
        # 설정 그대로일 때만 이전 기록을 유지하고, 사용자가 바꾼 값이면 새로 기록한다.
        stale_retopo_state = ts.use_snap and set(ts.snap_elements) == {'FACE_PROJECT'}
        if _PREV_SNAP_PROP not in c.scene or (not _active_retopos(c.scene, exclude=retopo) and not stale_retopo_state):
            c.scene[_PREV_SNAP_PROP] = json.dumps({
                "use_snap": ts.use_snap,
                "snap_elements": sorted(ts.snap_elements),
                "use_snap_backface_culling": ts.use_snap_backface_culling,
            })
        retopo[_ACTIVE_PROP] = retopo.name
        ts.use_snap = True
        ts.snap_elements = {'FACE_PROJECT'}
        ts.use_snap_backface_culling = True

        bpy.ops.object.mode_set(mode='EDIT')
        return {'FINISHED'}


class MANUAL_OT_select_non_quads(bpy.types.Operator):
    bl_idname = "manual.select_non_quads"
    bl_label = "삼각·N-gon 면 선택"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return c.mode == 'EDIT_MESH' and c.object is not None and c.object.type == 'MESH'

    def execute(self, c):
        obj = c.object
        c.tool_settings.mesh_select_mode = (False, False, True)
        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        count = 0
        for f in bm.faces:
            is_non_quad = len(f.verts) != 4
            f.select = is_non_quad
            if is_non_quad:
                count += 1
        bm.select_flush_mode()
        bmesh.update_edit_mesh(obj.data)
        self.report({'INFO'}, f"비쿼드 면 {count}개 선택됨")
        return {'FINISHED'}


class MANUAL_OT_finish_retopo(bpy.types.Operator):
    bl_idname = "manual.finish_retopo"
    bl_label = "리토폴 마무리(모디파이어 적용)"
    bl_options = {'UNDO', 'REGISTER'}

    @classmethod
    def poll(cls, c):
        return (
            c.object is not None
            and c.object.type == 'MESH'
            and bool(c.object.get("manual_retopo"))
        )

    def execute(self, c):
        obj = c.object
        if c.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        for mod in list(obj.modifiers):
            bpy.ops.object.modifier_apply(modifier=mod.name)

        obj.show_in_front = False

        was_active = bool(obj.get(_ACTIVE_PROP))
        if _ACTIVE_PROP in obj:
            del obj[_ACTIVE_PROP]
        if _PREV_SNAP_PROP in obj:  # 0.2.5에서 오브젝트에 기록한 값 호환
            if _PREV_SNAP_PROP not in c.scene:
                c.scene[_PREV_SNAP_PROP] = obj[_PREV_SNAP_PROP]
            del obj[_PREV_SNAP_PROP]
            was_active = True
        if was_active and not _active_retopos(c.scene) and _PREV_SNAP_PROP in c.scene:
            _restore_snap(c.scene, c.scene[_PREV_SNAP_PROP])
            del c.scene[_PREV_SNAP_PROP]
        return {'FINISHED'}


classes = (
    MANUAL_OT_start_retopo,
    MANUAL_OT_select_non_quads,
    MANUAL_OT_finish_retopo,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
