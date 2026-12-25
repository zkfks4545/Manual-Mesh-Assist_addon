"""작업 단계 사이의 조합(재질 여러 개, 다중 선택, 재베이크, 체커+베이크, 이름 충돌 등) 회귀 테스트.

Blender 5.2.0 LTS 백그라운드 전용. 2~4차 독립 리뷰(0.2.4~0.2.6)에서 재현된 결함을 다룬다.
"""
import os
import pathlib
import sys
import tempfile
import numpy as np
import bpy

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

assert bpy.app.version == (5, 2, 0), bpy.app.version_string

import addon  # noqa: E402
from addon import ops_bake  # noqa: E402

C = bpy.context


def _reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _bake_settings():
    s = C.scene.manual_assist
    s.bake_resolution = '1024'
    s.bake_cage_extrusion = 0.2
    s.bake_max_ray_distance = 0.5


def _active(obj):
    if C.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in C.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    C.view_layer.objects.active = obj


def _solid(name, rgb, n=16):
    img = bpy.data.images.new(name, n, n)
    img.pixels.foreach_set(np.tile([*rgb, 1.0], n * n).astype(np.float32))
    return img


def _mat(name, img=None):
    m = bpy.data.materials.new(name)
    if img is not None:
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = img
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    return m


def _cube(name, size=2.0):
    bpy.ops.mesh.primitive_cube_add(size=size)
    obj = C.object
    obj.name = name
    return obj


def _pixels(img):
    buf = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape((img.size[1], img.size[0], 4))


def _painted_mean(img):
    rgb = _pixels(img)[..., :3].reshape(-1, 3)
    painted = rgb[rgb.max(axis=1) > 0.1]
    assert len(painted) > len(rgb) * 0.3, len(painted)
    return painted.mean(axis=0)


def _base_image(mat):
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    link = bsdf.inputs['Base Color'].links[0]
    return link.from_node.image


def _fill_all(obj, color=(1.0, 0.0, 0.0, 1.0)):
    _active(obj)
    bpy.ops.object.mode_set(mode='EDIT')
    C.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='SELECT')
    C.scene.manual_assist.fill_color = color
    result = bpy.ops.manual.fill_faces_solid_color()
    bpy.ops.object.mode_set(mode='OBJECT')
    return result


class _FailingBake:
    def __enter__(self):
        self.orig = ops_bake._run_bake

        def _boom():
            raise RuntimeError("simulated bake failure")

        ops_bake._run_bake = _boom

    def __exit__(self, *exc):
        ops_bake._run_bake = self.orig
        return False


def _green_source():
    src = _cube("GreenSrc", 1.98)
    src.data.materials.append(_mat("GreenMat", _solid("GreenImg", (0.0, 1.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    return src


# 결함 1: 재질 슬롯 2개 이상인 작업본 베이크가 원본 텍스처를 덮어쓰면 안 된다.
def test_multi_slot_bake_never_writes_original_texture():
    orig_img = _solid("OrigTex", (1.0, 0.0, 0.0))
    orig_mat = _mat("OrigMat", orig_img)
    src = _cube("Src")
    src.data.materials.append(orig_mat)
    _active(src)
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = C.object
    work.data.materials.append(orig_mat)
    for i, p in enumerate(work.data.polygons):
        p.material_index = i % 2
    _green_source()
    _bake_settings()
    _active(work)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}

    assert np.allclose(_pixels(orig_img)[..., :3], [1.0, 0.0, 0.0], atol=1e-4), "원본 텍스처가 바뀌었다"
    assert not any(n.name == "ManualAssist_BakeTarget" for n in orig_mat.node_tree.nodes)
    assert all(s.material != orig_mat for s in work.material_slots)
    baked = bpy.data.images["Src_Work_BaseColor"]
    assert all(_base_image(s.material) == baked for s in work.material_slots)
    assert [p.material_index for p in work.data.polygons] == [i % 2 for i in range(len(work.data.polygons))]
    mean = _painted_mean(baked)
    assert mean[1] > 0.7 and mean[0] < 0.2, mean


# 결함 1 보강: 이미 독립 복제된 재질이 여러 슬롯에 있으면 각 재질에 베이크 노드를 두고 로컬 이미지는 건드리지 않는다.
def test_multi_slot_bake_on_local_materials_keeps_local_images():
    a_img = _solid("AImg", (1.0, 0.0, 0.0))
    b_img = _solid("BImg", (0.0, 0.0, 1.0))
    tgt = _cube("LocalTgt", 2.05)
    tgt.data.materials.append(_mat("A", a_img))
    tgt.data.materials.append(_mat("B", b_img))
    _active(tgt)
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    local_imgs = [_base_image(s.material) for s in tgt.material_slots]
    before = [_pixels(i).copy() for i in local_imgs]
    _green_source()
    _bake_settings()
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    for img, px in zip(local_imgs, before):
        assert np.allclose(_pixels(img), px), img.name
    baked = bpy.data.images["LocalTgt_BaseColor"]
    assert all(_base_image(s.material) == baked for s in tgt.material_slots)


# 결함 2: 원본이 함께 선택돼 있어도 언랩은 활성 오브젝트만 바꾸고 선택을 되돌린다.
def test_unwrap_only_touches_active_object():
    orig = _cube("Orig")
    orig.data.uv_layers.active.data[0].uv = (0.123, 0.456)
    _active(orig)
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = C.object
    orig.hide_set(False)
    orig.select_set(True)
    work.select_set(True)
    C.view_layer.objects.active = work
    orig_uv = [tuple(d.uv) for d in orig.data.uv_layers.active.data]

    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert [tuple(d.uv) for d in orig.data.uv_layers.active.data] == orig_uv, "원본 UV가 바뀌었다"
    assert C.mode == 'OBJECT'
    assert orig.select_get() and work.select_get() and C.view_layer.objects.active == work

    # 여러 오브젝트가 함께 편집 모드면 실행하지 않는다
    bpy.ops.object.mode_set(mode='EDIT')
    assert len(C.objects_in_mode) == 2
    assert bpy.ops.manual.unwrap_clean() == {'CANCELLED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    assert [tuple(d.uv) for d in orig.data.uv_layers.active.data] == orig_uv


# 결함 3: 해상도를 바꾼 재베이크가 실패하면 이전 베이크 이미지가 그대로 남는다.
def test_failed_rebake_keeps_previous_bake():
    src = _cube("S3")
    src.data.materials.append(_mat("S3Mat", _solid("S3Img", (1.0, 0.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    tgt = _cube("T3", 2.05)
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    old = bpy.data.images["T3_BaseColor"]
    old_px = _pixels(old).copy()

    C.scene.manual_assist.bake_resolution = '2048'
    with _FailingBake():
        _active(tgt)
        assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    img = bpy.data.images.get("T3_BaseColor")
    assert img is not None and tuple(img.size) == (1024, 1024)
    assert np.allclose(_pixels(img), old_px)
    assert _base_image(tgt.material_slots[0].material) == img
    assert [i.name for i in bpy.data.images if i.name.startswith("T3_BaseColor")] == ["T3_BaseColor"]

    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    img = bpy.data.images["T3_BaseColor"]
    assert tuple(img.size) == (2048, 2048)
    assert _base_image(tgt.material_slots[0].material) == img
    assert [i.name for i in bpy.data.images if i.name.startswith("T3_BaseColor")] == ["T3_BaseColor"]


# 결함 4: UV 체커가 켜진 상태에서는 베이크하지 않는다 (체커 재질 오염·결과 소실 방지).
def test_bake_refuses_while_uv_checker_on():
    src = _cube("S4")
    src.data.materials.append(_mat("S4Mat", _solid("S4Img", (1.0, 0.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    tgt = _cube("T4", 2.05)
    tgt_mat = _mat("TgtMat")
    tgt.data.materials.append(tgt_mat)
    _active(tgt)
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    checker = bpy.data.materials["ManualAssist_UVChecker_Mat"]
    assert not any(n.name == "ManualAssist_BakeTarget" for n in checker.node_tree.nodes)
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert [s.material for s in tgt.material_slots] == [tgt_mat]


# 결함 5: <대상>_BaseColor 이름의 다른 오브젝트 이미지는 덮어쓰거나 지우지 않는다.
def test_bake_does_not_hijack_foreign_image_with_same_name():
    foreign = _solid("Body_BaseColor", (0.0, 0.0, 1.0), 1024)
    other = _cube("OtherChar")
    other.location.x = 10
    other.data.materials.append(_mat("OtherMat", foreign))
    src = _cube("S5")
    src.data.materials.append(_mat("S5Mat", _solid("S5Img", (1.0, 0.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    tgt = _cube("Body", 2.05)
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert np.allclose(_pixels(foreign)[..., :3], [0.0, 0.0, 1.0], atol=1e-4)
    assert foreign.get("manual_local_owner") is None
    baked = _base_image(tgt.material_slots[0].material)
    assert baked != foreign and baked.get("manual_local_owner") == "Body"

    # 해상도가 달라도 남의 이미지를 지우지 않는다
    C.scene.manual_assist.bake_resolution = '2048'
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert bpy.data.images.get("Body_BaseColor") == foreign


# 결함 6: 아무도 쓰지 않는 재질(users 0)이 이미지를 참조해도 채우기를 막지 않는다.
def test_fill_not_blocked_by_orphan_material_after_rebake():
    src = _cube("S6")
    src.data.materials.append(_mat("S6Mat", _solid("S6Img", (1.0, 0.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    tgt = _cube("Tgt", 2.05)
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert _fill_all(tgt) == {'FINISHED'}


# 결함 7: 리토폴 마무리 후 스냅 설정은 시작 전 값으로 돌아온다.
def test_finish_retopo_restores_snap_settings():
    ts = C.scene.tool_settings
    ts.use_snap = False
    ts.snap_elements = {'INCREMENT'}
    ts.use_snap_backface_culling = False
    _cube("S7")
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    assert ts.use_snap and ts.snap_elements == {'FACE_PROJECT'}
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert (ts.use_snap, set(ts.snap_elements), ts.use_snap_backface_culling) == (False, {'INCREMENT'}, False)


# 결함 8: 같은 재질이 두 슬롯에 있어도 독립 복제 후 채우기가 가능해야 한다.
def test_same_material_in_two_slots_localizes_once():
    img = _solid("TwoSlotImg", (0.0, 0.0, 0.0))
    mat = _mat("TwoSlotMat", img)
    obj = _cube("TwoSlot")
    obj.data.materials.append(mat)
    obj.data.materials.append(mat)
    _active(obj)
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    assert obj.material_slots[0].material == obj.material_slots[1].material != mat
    assert _fill_all(obj) == {'FINISHED'}

    # 이전 버전에서 만들어진 상태(같은 이미지를 공유하는 이 오브젝트 전용 재질 2개)도 채우기 허용
    obj2 = _cube("Legacy")
    obj2.location.x = 5
    shared = _solid("LegacyImg", (0.0, 0.0, 0.0))
    shared["manual_local_owner"] = "Legacy"
    m1, m2 = _mat("L1", shared), _mat("L2", shared)
    m1["manual_local_owner"] = m2["manual_local_owner"] = "Legacy"
    obj2.data.materials.append(m1)
    obj2.data.materials.append(m2)
    assert _fill_all(obj2) == {'FINISHED'}


# 결함 9: 재질이 없던 대상에서 베이크가 실패하면 빈 슬롯도 남기지 않는다.
def test_failed_bake_on_material_less_target_leaves_no_slot():
    src = _cube("S9")
    src.data.materials.append(_mat("S9Mat", _solid("S9Img", (1.0, 0.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    tgt = _cube("T9", 2.05)
    assert len(tgt.material_slots) == 0
    with _FailingBake():
        _active(tgt)
        assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    assert len(tgt.data.materials) == 0 and len(tgt.material_slots) == 0


# 3차 리뷰 결함 1: 베이크 후 분리한 파츠 하나를 다시 베이크해도 다른 파츠의 베이크 결과는 유지된다.
def test_rebake_split_part_keeps_other_part_texture():
    import bmesh
    src = _cube("S10")
    src.data.materials.append(_mat("S10Mat", _solid("S10Img", (1.0, 0.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    t = _cube("T10", 2.05)
    t["manual_work"] = True
    _active(t)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='EDIT')
    C.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(t.data)
    bm.faces.ensure_lookup_table()
    for f in bm.faces[:3]:
        f.select = True
    bmesh.update_edit_mesh(t.data)
    assert bpy.ops.manual.split_faces() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    part = next(o for o in bpy.data.objects if o.name.startswith("T10.") and o.type == 'MESH')
    part_img = _base_image(part.material_slots[0].material)
    part_px = _pixels(part_img).copy()

    _active(t)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert np.array_equal(_pixels(part_img), part_px), "다른 파츠의 베이크 결과가 바뀌었다"
    assert _base_image(part.material_slots[0].material) == part_img
    t_img = _base_image(t.material_slots[0].material)
    assert t_img != part_img and t_img.get("manual_local_owner") == "T10"


# 3차 리뷰 결함 2: 애드온이 만든(팩된) 이미지를 페인트로 바꾼 내용도 저장·재열기 후 유지된다.
def test_painted_owned_images_survive_save_and_reopen():
    obj = _cube("P11")
    obj.data.materials.append(_mat("P11Mat", _solid("P11Img", (0.5, 0.5, 0.5))))
    _active(obj)
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    local = _base_image(obj.material_slots[0].material)
    src = _cube("S11", 1.0)
    src.location.x = 5
    src.data.materials.append(_mat("S11Mat", _solid("S11Img", (0.0, 1.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    tgt = _cube("T11", 1.05)
    tgt.location.x = 5
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    baked = _base_image(tgt.material_slots[0].material)
    names = [local.name, baked.name]
    # 페인트 스트로크처럼 버퍼만 바꾸고 팩은 갱신하지 않는다
    for img in (local, baked):
        px = _pixels(img).copy()
        px[..., 2] = 1.0
        img.pixels.foreach_set(px.ravel())
        img.update()
        assert img.is_dirty
    blend = os.path.join(tempfile.mkdtemp(), "paint.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    for name in names:
        assert _pixels(bpy.data.images[name])[..., 2].min() > 0.99, name


# 3차 리뷰 결함 3: Base Color가 Mix 등 노드를 거쳐도 채우기·색 선택은 노멀맵이 아닌 BaseColor 이미지를 쓴다.
def test_base_color_through_mix_node_not_normal_map():
    from addon import ops_material, ops_split
    obj = _cube("W12")
    m = bpy.data.materials.new("W12Mat")
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    normal_img = _solid("Normal_W", (0.5, 0.5, 1.0))
    base_img = _solid("Base_W", (0.2, 0.2, 0.2))
    n_tex = nt.nodes.new('ShaderNodeTexImage')
    n_tex.image = normal_img
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nt.links.new(n_tex.outputs['Color'], nmap.inputs['Color'])
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    b_tex = nt.nodes.new('ShaderNodeTexImage')
    b_tex.image = base_img
    mix = nt.nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    nt.links.new(b_tex.outputs['Color'], mix.inputs[6])
    nt.links.new(mix.outputs[2], bsdf.inputs['Base Color'])
    obj.data.materials.append(m)
    assert ops_material._material_base_image(m) == base_img
    assert ops_split._find_base_color_image(obj, 0) == base_img
    for img in (normal_img, base_img):
        img["manual_local_owner"] = "W12"
    normal_before = _pixels(normal_img).copy()
    assert _fill_all(obj) == {'FINISHED'}
    assert np.array_equal(_pixels(normal_img), normal_before), "노멀맵이 칠해졌다"
    assert (_pixels(base_img)[..., 0] > 0.9).any()


# 3차 리뷰 결함 4: 리토폴 2개를 동시에 진행해도 모두 마무리하면 시작 전 스냅 설정으로 돌아온다.
def test_two_concurrent_retopos_restore_original_snap():
    ts = C.scene.tool_settings
    ts.use_snap = False
    ts.snap_elements = {'INCREMENT'}
    ts.use_snap_backface_culling = False
    a = _cube("A13")
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    ra = C.object
    b = _cube("B13")
    b.location.x = 5
    _active(b)
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    rb = C.object
    _active(ra)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert ts.use_snap, "다른 리토폴이 진행 중이면 스냅을 유지한다"
    _active(rb)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert (ts.use_snap, set(ts.snap_elements), ts.use_snap_backface_culling) == (False, {'INCREMENT'}, False)
    assert a.name in bpy.data.objects

    # 마무리 없이 삭제된 리토폴이 있어도 다음 리토폴 마무리에서 원래 설정으로 돌아온다
    _active(a)
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    dangling = C.object
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.data.objects.remove(dangling)
    _active(a)
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert (ts.use_snap, set(ts.snap_elements), ts.use_snap_backface_culling) == (False, {'INCREMENT'}, False)


# 3차 리뷰 결함 5: 다시 베이크하면 이전 채우기 백업은 무효가 되어 '채우기 되돌리기'가 새 베이크를 덮어쓰지 않는다.
def test_rebake_invalidates_fill_backup():
    src = _cube("S14")
    src_img = _solid("S14Img", (0.0, 1.0, 0.0))
    src.data.materials.append(_mat("S14Mat", src_img))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    t = _cube("T14", 2.05)
    _active(t)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert _fill_all(t) == {'FINISHED'}
    src_img.pixels.foreach_set(np.tile([0.0, 0.0, 1.0, 1.0], 16 * 16).astype(np.float32))
    _active(t)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert not bpy.ops.manual.undo_fill.poll()


# 3차 리뷰 결함 6: 다른 작업본의 원본(숨긴 원본)으로 등록된 오브젝트는 변경 기능이 거부된다.
def test_hidden_original_is_protected_from_modifying_operators():
    img = _solid("OrigImg6", (1.0, 0.0, 0.0))
    orig_mat = _mat("OrigMat6", img)
    orig = _cube("Orig6")
    orig.data.materials.append(orig_mat)
    _active(orig)
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = C.object
    C.scene.manual_assist.bake_source = work
    _bake_settings()
    uv_before = [tuple(d.uv) for d in orig.data.uv_layers.active.data]
    orig.hide_set(False)
    _active(orig)
    for op in ("make_material_local", "toggle_uv_checker", "mark_seam_by_angle", "unwrap_clean", "bake_base_color"):
        assert getattr(bpy.ops.manual, op)() == {'CANCELLED'}, op
    assert [s.material for s in orig.material_slots] == [orig_mat]
    assert [tuple(d.uv) for d in orig.data.uv_layers.active.data] == uv_before
    assert not any(e.use_seam for e in orig.data.edges)
    assert "_manual_prev_mats" not in orig
    # 작업본은 그대로 사용 가능
    _active(work)
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}


def _select_first_face(obj):
    import bmesh
    bpy.ops.object.mode_set(mode='EDIT')
    C.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    bm.faces[0].select = True
    bmesh.update_edit_mesh(obj.data)


# KI-01: 노멀 연결 해제는 보호 대상 원본의 재질을 바꾸지 않는다.
def test_clear_normal_link_refuses_protected_original():
    m = _mat("K1Mat", _solid("K1Img", (1.0, 0.0, 0.0)))
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    orig = _cube("K1")
    orig.data.materials.append(m)
    _active(orig)
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = C.object
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    orig.hide_set(False)
    _active(orig)
    assert bpy.ops.manual.clear_normal_link() == {'CANCELLED'}
    assert bsdf.inputs['Normal'].is_linked
    _active(work)
    assert bpy.ops.manual.clear_normal_link() == {'FINISHED'}
    work_bsdf = next(n for n in work.material_slots[0].material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    assert not work_bsdf.inputs['Normal'].is_linked


# KI-02: 작업본을 다시 복제하면 숨겨진 작업본도 보호 대상이며 메시·이미지가 바뀌지 않는다.
def test_protected_work_copy_refuses_mesh_and_image_edits():
    orig = _cube("K2")
    orig.data.materials.append(_mat("K2Mat", _solid("K2Img", (0.2, 0.2, 0.2))))
    _active(orig)
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = C.object
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work2 = C.object
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    work_img = _base_image(work.material_slots[0].material)
    before = _pixels(work_img).copy()

    work.hide_set(False)
    _active(work)
    C.scene.manual_assist.merge_distance = 0.0001
    assert bpy.ops.manual.cleanup_mesh() == {'CANCELLED'}
    assert _fill_all(work) == {'CANCELLED'}
    _active(work)
    assert bpy.ops.manual.enter_texture_paint() == {'CANCELLED'}
    assert np.array_equal(_pixels(work_img), before)
    for obj, expected in ((work, {'CANCELLED'}), (work2, {'FINISHED'})):
        _active(obj)
        _select_first_face(obj)
        assert bpy.ops.manual.split_faces() == expected, obj.name
        bpy.ops.object.mode_set(mode='OBJECT')
    assert (len(work.data.polygons), len(work2.data.polygons)) == (6, 5)


# KI-03: 베이크 소스에 체커가 켜져 있으면 체커 무늬를 굽지 않고 거부한다.
def test_bake_refuses_while_source_checker_on():
    src = _cube("K3Src")
    src.data.materials.append(_mat("K3Mat", _solid("K3Img", (0.0, 1.0, 0.0))))
    C.scene.manual_assist.bake_source = src
    _bake_settings()
    _active(src)
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    tgt = _cube("K3Tgt", 2.05)
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    assert "K3Tgt_BaseColor" not in bpy.data.images and len(tgt.material_slots) == 0
    _active(src)
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    _active(tgt)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    mean = _painted_mean(bpy.data.images["K3Tgt_BaseColor"])
    assert mean[1] > 0.9 and mean[0] < 0.1, mean


# KI-04: Factor에 연결된 마스크는 BaseColor로 고르지 않는다. ColorRamp의 Fac은 색 경로이므로 추적한다.
def test_factor_mask_is_not_base_color():
    from addon import ops_material
    mask, albedo = _solid("DirtMask", (1, 1, 1)), _solid("Albedo", (0.2, 0.2, 0.2))

    def build(name, node_type, factor, color=None):
        m = bpy.data.materials.new(name)
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        node = nt.nodes.new(node_type)
        if node_type == 'ShaderNodeMix':
            node.data_type = 'RGBA'
        sockets = [i for i in node.inputs if i.enabled]
        links = [(factor, sockets[0])]
        if color is not None:
            links.append((color, next(i for i in sockets if i.type == 'RGBA')))
        for img, sock in links:
            tex = nt.nodes.new('ShaderNodeTexImage')
            tex.image = img
            nt.links.new(tex.outputs['Color'], sock)
        nt.links.new(next(o for o in node.outputs if o.enabled), bsdf.inputs['Base Color'])
        return ops_material._material_base_image(m)

    assert build("K4Mix", 'ShaderNodeMix', mask, albedo) == albedo
    assert build("K4MixOnlyMask", 'ShaderNodeMix', mask) is None
    assert build("K4Ramp", 'ShaderNodeValToRGB', albedo) == albedo


# KI-05: 진행 중 리토폴을 복제해 두거나 다른 씬에 진행 중 리토폴이 있어도 스냅이 복원된다.
def test_duplicated_retopo_does_not_block_snap_restore():
    original = (False, {'INCREMENT'}, False)

    def set_snap(ts):
        ts.use_snap, ts.snap_elements, ts.use_snap_backface_culling = original

    def snap(ts):
        return ts.use_snap, set(ts.snap_elements), ts.use_snap_backface_culling

    def start_and_duplicate(name):
        _active(_cube(name))
        assert bpy.ops.manual.start_retopo() == {'FINISHED'}
        retopo = C.object
        _active(retopo)
        bpy.ops.object.duplicate()
        return retopo, C.object

    ts = C.scene.tool_settings
    set_snap(ts)
    retopo, dup = start_and_duplicate("K5A")
    _active(dup)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert ts.use_snap, "복제본만 마무리했으면 원래 리토폴은 아직 진행 중이다"
    _active(retopo)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert snap(ts) == original

    retopo, dup = start_and_duplicate("K5B")
    _active(retopo)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert snap(ts) == original, "남겨 둔 복제본이 복원을 막았다"

    # 원래 것을 지우고 복제본으로 이어서 작업한 경우
    retopo, dup = start_and_duplicate("K5C")
    bpy.data.objects.remove(retopo)
    _active(dup)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert snap(ts) == original

    # 다른 씬의 진행 중 리토폴은 이 씬의 복원을 막지 않는다
    _active(_cube("K5D"))
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    first = C.window.scene
    second = bpy.data.scenes.new("K5Second")
    C.window.scene = second
    set_snap(second.tool_settings)
    _active(_cube("K5E"))
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert snap(second.tool_settings) == original
    C.window.scene = first


TESTS = [
    test_multi_slot_bake_never_writes_original_texture,
    test_multi_slot_bake_on_local_materials_keeps_local_images,
    test_unwrap_only_touches_active_object,
    test_failed_rebake_keeps_previous_bake,
    test_bake_refuses_while_uv_checker_on,
    test_bake_does_not_hijack_foreign_image_with_same_name,
    test_fill_not_blocked_by_orphan_material_after_rebake,
    test_finish_retopo_restores_snap_settings,
    test_same_material_in_two_slots_localizes_once,
    test_failed_bake_on_material_less_target_leaves_no_slot,
    test_rebake_split_part_keeps_other_part_texture,
    test_painted_owned_images_survive_save_and_reopen,
    test_base_color_through_mix_node_not_normal_map,
    test_two_concurrent_retopos_restore_original_snap,
    test_rebake_invalidates_fill_backup,
    test_hidden_original_is_protected_from_modifying_operators,
    test_clear_normal_link_refuses_protected_original,
    test_protected_work_copy_refuses_mesh_and_image_edits,
    test_bake_refuses_while_source_checker_on,
    test_factor_mask_is_not_base_color,
    test_duplicated_retopo_does_not_block_snap_restore,
]


def run_all():
    addon.register()
    failed = []
    try:
        for t in TESTS:
            _reset()
            try:
                t()
                print("ok  ", t.__name__)
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                failed.append(t.__name__)
                print("FAIL", t.__name__, "-", e)
            finally:
                if C.mode != 'OBJECT' and C.object is not None:
                    bpy.ops.object.mode_set(mode='OBJECT')
    finally:
        addon.unregister()
    if failed:
        raise SystemExit(f"FAILED: {failed}")
    print("PASS_WORKFLOW_COMBINATIONS")


if __name__ == "__main__":
    run_all()
