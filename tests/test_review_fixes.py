"""검수 결함 1~5 회귀 테스트 (Blender 5.2.0 LTS 백그라운드 전용)."""
import os
import pathlib
import sys
import tempfile
import numpy as np
import bpy
import bmesh

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

assert bpy.app.version == (5, 2, 0), bpy.app.version_string

import addon  # noqa: E402
from addon import ops_prep  # noqa: E402

C = bpy.context


def _reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _set_active_only(obj):
    if C.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in C.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    C.view_layer.objects.active = obj


def _plane(name, uv_quad=((0, 0), (1, 0), (1, 1), (0, 1))):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))]
    bm.faces.new(vs)
    bm.to_mesh(mesh)
    bm.free()
    uv = mesh.uv_layers.new(name="UVMap")
    for li, co in zip(mesh.polygons[0].loop_indices, uv_quad):
        uv.data[li].uv = co
    obj = bpy.data.objects.new(name, mesh)
    C.collection.objects.link(obj)
    return obj


def _base_color_mat(name, img):
    mat = bpy.data.materials.new(name)
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    return mat


def _pixels(img):
    buf = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape((img.size[1], img.size[0], 4))


def _own(obj, *imgs):
    """애드온이 만든(독립 복제·베이크) 이미지로 표시 — 채우기 보호 규칙 대상이 아닌 테스트용."""
    for img in imgs:
        img["manual_local_owner"] = obj.name


def _fill_all(obj, color):
    _set_active_only(obj)
    bpy.ops.object.mode_set(mode='EDIT')
    C.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='SELECT')
    C.scene.manual_assist.fill_color = color
    result = bpy.ops.manual.fill_faces_solid_color()
    bpy.ops.object.mode_set(mode='OBJECT')
    return result


# 결함 1: 독립 복제 이미지가 원본 파일 경로를 공유하면 저장 시 원본 텍스처가 덮어써지고,
# 재실행 시 재질/이미지가 계속 늘어난다.
def test_local_image_detached_from_original_file_and_idempotent():
    path = os.path.join(tempfile.mkdtemp(), "orig_tex.png")
    gen = bpy.data.images.new("gen", 8, 8)
    gen.pixels.foreach_set(np.full(8 * 8 * 4, 0.5, dtype=np.float32))
    gen.filepath_raw = path
    gen.file_format = 'PNG'
    gen.save()
    file_img = bpy.data.images.load(path)
    obj = _plane("FileBacked")
    obj.data.materials.append(_base_color_mat("FileMat", file_img))
    _set_active_only(obj)

    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    local_mat = obj.material_slots[0].material
    local_img = next(n.image for n in local_mat.node_tree.nodes if n.type == 'TEX_IMAGE')
    assert local_img != file_img
    orig_abs = os.path.normcase(os.path.abspath(bpy.path.abspath(file_img.filepath)))
    if local_img.filepath:
        local_abs = os.path.normcase(os.path.abspath(bpy.path.abspath(local_img.filepath)))
        assert local_abs != orig_abs, local_img.filepath
    assert local_img.packed_file is not None, "복제 이미지는 .blend에 팩되어야 재열기 후에도 유지된다"
    assert np.allclose(_pixels(local_img), _pixels(file_img), atol=1 / 255)

    mats_before = len(bpy.data.materials)
    imgs_before = len(bpy.data.images)
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    assert obj.material_slots[0].material == local_mat
    assert len(bpy.data.materials) == mats_before
    assert len(bpy.data.images) == imgs_before


# 결함 2: 미러를 켠 리토폴 시작 평면이 X=0 양쪽에 걸쳐 겹치는 면을 만든다.
def test_retopo_mirror_has_no_overlapping_geometry():
    bpy.ops.mesh.primitive_uv_sphere_add()
    C.scene.manual_assist.retopo_use_mirror = True
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    retopo = C.object
    assert any(m.type == 'MIRROR' for m in retopo.modifiers)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    positions = [tuple(round(c, 4) for c in v.co) for v in retopo.data.vertices]
    assert len(positions) == len(set(positions)), positions
    assert len(retopo.data.polygons) == 2


# 결함 3: 단색 채우기는 선택 면의 재질 이미지를 칠해야 한다.
def test_fill_uses_selected_face_material_image():
    first_img = bpy.data.images.new("FirstImg", 16, 16)
    second_img = bpy.data.images.new("SecondImg", 16, 16)
    obj = _plane("MultiMat")
    obj.data.materials.append(_base_color_mat("First", first_img))
    obj.data.materials.append(_base_color_mat("Second", second_img))
    obj.data.polygons[0].material_index = 1
    _own(obj, first_img, second_img)

    assert _fill_all(obj, (1.0, 0.0, 0.0, 1.0)) == {'FINISHED'}
    assert not (_pixels(first_img)[..., 0] > 0.5).any(), "선택 면이 쓰지 않는 이미지가 바뀌었다"
    assert (_pixels(second_img)[8, 8, :3] > [0.9, -0.1, -0.1]).all()


# 결함 4: 이름에 'normal'이 있어도 평평한(효과 없는) 노멀맵이나 사라진 파일은 경고해야 한다.
def test_inspect_warns_flat_or_missing_normal_map_named_normal():
    obj = _plane("NormalCheck")
    mat = bpy.data.materials.new("FBXMat")
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    flat = bpy.data.images.new("Normal.png", 16, 16)
    flat.pixels.foreach_set(np.tile([0.5, 0.5, 1.0, 1.0], 16 * 16).astype(np.float32))
    tex.image = flat
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nt.links.new(tex.outputs['Color'], nmap.inputs['Color'])
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    obj.data.materials.append(mat)

    warnings = ops_prep.inspect_mesh_stats(obj)["warnings"]
    assert any("평평" in w for w in warnings), warnings

    # 픽셀 변화가 있는 정상 노멀맵은 평평 경고가 없어야 한다
    rng = np.random.default_rng(0)
    flat.pixels.foreach_set(rng.random(16 * 16 * 4).astype(np.float32))
    warnings = ops_prep.inspect_mesh_stats(obj)["warnings"]
    assert not any("평평" in w for w in warnings), warnings

    # 디스크에 없는 외부 경로(예: Unity Floor/Normal.png)는 누락 경고
    missing = bpy.data.images.new("Normal.001.png", 4, 4)
    missing.source = 'FILE'
    missing.filepath = os.path.join(tempfile.gettempdir(), "manual_assist_missing_dir", "Normal.png")
    tex.image = missing
    warnings = ops_prep.inspect_mesh_stats(obj)["warnings"]
    assert any("파일 없음" in w for w in warnings), warnings


# 결함 5: 채우기 색은 UI(sRGB 표시값) 그대로 바이트 sRGB 이미지에 들어가야 하고,
# float(리니어) 이미지에는 리니어로 변환되어야 한다.
def test_fill_color_respects_image_colorspace():
    prop = type(C.scene.manual_assist).bl_rna.properties['fill_color']
    assert prop.subtype == 'COLOR_GAMMA', prop.subtype

    byte_img = bpy.data.images.new("ByteImg", 16, 16)
    obj = _plane("ByteFill")
    obj.data.materials.append(_base_color_mat("ByteMat", byte_img))
    _own(obj, byte_img)
    assert _fill_all(obj, (0.5, 0.5, 0.5, 1.0)) == {'FINISHED'}
    assert abs(_pixels(byte_img)[8, 8, 0] - 0.5) < 0.01, _pixels(byte_img)[8, 8]

    float_img = bpy.data.images.new("FloatImg", 16, 16, float_buffer=True)
    obj2 = _plane("FloatFill")
    obj2.data.materials.append(_base_color_mat("FloatMat", float_img))
    _own(obj2, float_img)
    assert _fill_all(obj2, (0.5, 0.5, 0.5, 1.0)) == {'FINISHED'}
    assert abs(_pixels(float_img)[8, 8, 0] - 0.2140) < 0.005, _pixels(float_img)[8, 8]
    assert abs(_pixels(float_img)[8, 8, 3] - 1.0) < 1e-4


# 결함 1 후속: 팩된 독립 이미지에 채운 결과가 .blend 저장·재열기 후에도 남아야 하며 원본 파일은 그대로여야 한다.
def test_fill_on_local_image_survives_save_and_reopen():
    tmp = tempfile.mkdtemp()
    src_path = os.path.join(tmp, "orig.png")
    gen = bpy.data.images.new("gen", 16, 16)
    gen.filepath_raw = src_path
    gen.file_format = 'PNG'
    gen.save()
    obj = _plane("Persist")
    obj.data.materials.append(_base_color_mat("PMat", bpy.data.images.load(src_path)))
    _set_active_only(obj)
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    local_name = next(n.image.name for n in obj.material_slots[0].material.node_tree.nodes if n.type == 'TEX_IMAGE')
    assert _fill_all(obj, (0.0, 1.0, 0.0, 1.0)) == {'FINISHED'}

    blend = os.path.join(tmp, "persist.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    assert _pixels(bpy.data.images[local_name])[8, 8, 1] > 0.9
    original = bpy.data.images.load(src_path, check_existing=False)
    assert _pixels(original)[8, 8, 1] < 0.1


# 베이크 결과 이미지는 자동 팩되어 .blend 저장·재열기 후에도 남아야 하며, 재베이크 결과도 갱신되어야 한다.
def test_baked_image_is_packed_and_survives_save_and_reopen():
    src_img = bpy.data.images.new("BakeSrcImg", 16, 16)
    src_img.pixels.foreach_set(np.tile([1.0, 0.0, 0.0, 1.0], 16 * 16).astype(np.float32))
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    src = C.object
    src.name = "PackSrc"
    src.data.materials.append(_base_color_mat("PackSrcMat", src_img))
    bpy.ops.mesh.primitive_cube_add(size=2.05)
    dst = C.object
    dst.name = "PackDst"
    s = C.scene.manual_assist
    s.bake_source = src
    s.bake_resolution = '1024'
    s.bake_cage_extrusion = 0.2
    s.bake_max_ray_distance = 0.5
    _set_active_only(dst)

    def red_mean(img):
        rgb = _pixels(img)[..., :3].reshape(-1, 3)
        painted = rgb[rgb.max(axis=1) > 0.1]  # 베이크되지 않은 검정 배경 제외
        assert len(painted) > len(rgb) * 0.3, len(painted)
        return painted.mean(axis=0)

    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    baked = bpy.data.images["PackDst_BaseColor"]
    assert baked.packed_file is not None, "베이크 이미지가 팩되지 않았다"

    # 원본을 초록으로 바꾸고 재베이크 → 팩 데이터도 초록으로 갱신돼야 한다
    src_img.pixels.foreach_set(np.tile([0.0, 1.0, 0.0, 1.0], 16 * 16).astype(np.float32))
    _set_active_only(dst)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}

    blend = os.path.join(tempfile.mkdtemp(), "bake_pack.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    reopened = bpy.data.images["PackDst_BaseColor"]
    assert reopened.packed_file is not None
    mean = red_mean(reopened)
    assert mean[1] > 0.7 and mean[0] < 0.2, mean


# 채우기는 Edit 모드 Ctrl+Z로 되돌아가지 않으므로(이미지 픽셀은 메시 undo 대상 아님)
# 직전 채우기 이전 픽셀을 백업하고 manual.undo_fill로 복원할 수 있어야 한다.
def test_undo_fill_restores_previous_pixels():
    img_a = bpy.data.images.new("UndoA", 16, 16)
    img_b = bpy.data.images.new("UndoB", 16, 16)
    img_b.pack()
    obj = _plane("UndoFill")
    obj.data.materials.append(_base_color_mat("UA", img_a))
    obj.data.materials.append(_base_color_mat("UB", img_b))
    _own(obj, img_a, img_b)
    _set_active_only(obj)
    assert not bpy.ops.manual.undo_fill.poll(), "채우기 전에는 되돌릴 것이 없다"

    # 단일 면 → 재질 A 이미지만 칠해짐
    images_before = len(bpy.data.images)
    assert _fill_all(obj, (1.0, 0.0, 0.0, 1.0)) == {'FINISHED'}
    assert _pixels(img_a)[8, 8, 0] > 0.9
    assert bpy.ops.manual.undo_fill.poll()
    assert bpy.ops.manual.undo_fill() == {'FINISHED'}
    assert _pixels(img_a)[8, 8, 0] < 0.01, "되돌리기 후 원래 픽셀이어야 한다"
    assert len(bpy.data.images) == images_before, "복원 후 백업 이미지는 정리되어야 한다"
    assert not bpy.ops.manual.undo_fill.poll()

    # 연속 채우기: 직전 한 번만 되돌린다 (빨강 → 초록 → 되돌리기 = 빨강)
    assert _fill_all(obj, (1.0, 0.0, 0.0, 1.0)) == {'FINISHED'}
    assert _fill_all(obj, (0.0, 1.0, 0.0, 1.0)) == {'FINISHED'}
    assert bpy.ops.manual.undo_fill() == {'FINISHED'}
    px = _pixels(img_a)[8, 8]
    assert px[0] > 0.9 and px[1] < 0.01, px

    # Edit 모드에서도 실행 가능, 팩된 이미지는 복원 결과가 팩에 반영되어 재열기 후 유지
    obj.data.polygons[0].material_index = 1
    assert _fill_all(obj, (0.0, 0.0, 1.0, 1.0)) == {'FINISHED'}
    _set_active_only(obj)
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.manual.undo_fill() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    assert _pixels(img_b)[8, 8, 2] < 0.01
    blend = os.path.join(tempfile.mkdtemp(), "undo_fill.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    assert _pixels(bpy.data.images["UndoB"])[8, 8, 2] < 0.01

    # 백업은 파일을 새로 열면 비워져 다른 파일의 같은 이름 오브젝트에 잘못 적용되지 않는다
    from addon import ops_material
    assert _fill_all(bpy.data.objects["UndoFill"], (0.0, 0.0, 1.0, 1.0)) == {'FINISHED'}
    assert ops_material._FILL_BACKUPS
    bpy.ops.wm.open_mainfile(filepath=blend)
    assert ops_material._FILL_BACKUPS == {}


# 재검수 결함 1: 체커 ON/OFF 후 면별 재질 번호가 보존되어야 한다.
def test_uv_checker_toggle_preserves_face_material_index():
    obj = _plane("CheckerIdx")
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.materials.append(bpy.data.materials.new("M0"))
    obj.data.materials.append(None)
    obj.data.materials.append(bpy.data.materials.new("M2"))
    for i, p in enumerate(obj.data.polygons):
        p.material_index = i % 3
    before = [p.material_index for p in obj.data.polygons]
    _set_active_only(obj)
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert [p.material_index for p in obj.data.polygons] == before
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert [p.material_index for p in obj.data.polygons] == before
    assert [s.material.name if s.material else None for s in obj.material_slots] == ["M0", None, "M2"]


# 재검수 결함 2: 베이크 실패 시 예외 대신 CANCELLED, 작업본 재질·모드·베이크 설정 원복, 임시 재질/이미지 정리.
def test_bake_failure_rolls_back_target_material_and_mode():
    src_img = bpy.data.images.new("FailSrcImg", 8, 8)
    bpy.ops.mesh.primitive_cube_add()
    src = C.object
    src.name = "FailSrc"
    src_mat = _base_color_mat("FailSrcMat", src_img)
    src.data.materials.append(src_mat)
    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = C.object
    coll = bpy.data.collections.new("Excluded")
    C.scene.collection.children.link(coll)
    for col in list(src.users_collection):
        col.objects.unlink(src)
    coll.objects.link(src)
    C.view_layer.layer_collection.children["Excluded"].exclude = True  # 앞부분: 뷰 레이어 사전 검사로 CANCELLED (베이크 전 단계). 롤백 경로는 아래 _run_bake 실패 주입에서 검증
    C.scene.manual_assist.bake_source = src
    C.scene.manual_assist.bake_resolution = '1024'
    C.scene.render.bake.target = 'VERTEX_COLORS'
    mats_before = {m.name for m in bpy.data.materials}
    imgs_before = {i.name for i in bpy.data.images}
    _set_active_only(work)
    bpy.ops.object.mode_set(mode='EDIT')

    assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    assert C.mode == 'EDIT_MESH', C.mode
    assert work.material_slots[0].material == src_mat
    assert {m.name for m in bpy.data.materials} == mats_before
    assert {i.name for i in bpy.data.images} == imgs_before
    assert C.scene.render.bake.target == 'VERTEX_COLORS'
    bpy.ops.object.mode_set(mode='OBJECT')

    # 베이크 자체가 실패하는 경우(뷰 레이어 검사 통과 후)에도 동일하게 원복
    C.view_layer.layer_collection.children["Excluded"].exclude = False
    src.hide_set(True)
    from addon import ops_bake
    original_run = ops_bake._run_bake

    def _boom():
        raise RuntimeError("simulated bake failure")

    ops_bake._run_bake = _boom
    try:
        _set_active_only(work)
        bpy.ops.object.mode_set(mode='EDIT')
        assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    finally:
        ops_bake._run_bake = original_run
    assert C.mode == 'EDIT_MESH', C.mode
    assert work.material_slots[0].material == src_mat
    assert {m.name for m in bpy.data.materials} == mats_before
    assert {i.name for i in bpy.data.images} == imgs_before
    assert C.scene.render.bake.target == 'VERTEX_COLORS'
    assert src.hide_get() is True
    assert not any(n.name == "ManualAssist_BakeTarget" for n in src_mat.node_tree.nodes)
    bpy.ops.object.mode_set(mode='OBJECT')


# 재검수 결함 2 보강: 베이크는 출력 대상 설정과 무관하게 이미지로 굽고 설정은 원복한다.
def test_bake_forces_image_target_and_restores_setting():
    src_img = bpy.data.images.new("TgtSrcImg", 16, 16)
    src_img.pixels.foreach_set(np.tile([1.0, 0.0, 0.0, 1.0], 16 * 16).astype(np.float32))
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    src = C.object
    src.data.materials.append(_base_color_mat("TgtSrcMat", src_img))
    bpy.ops.mesh.primitive_cube_add(size=2.05)
    dst = C.object
    dst.name = "TgtDst"
    s = C.scene.manual_assist
    s.bake_source = src
    s.bake_resolution = '1024'
    s.bake_cage_extrusion = 0.2
    s.bake_max_ray_distance = 0.5
    C.scene.render.bake.target = 'VERTEX_COLORS'
    _set_active_only(dst)
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    assert C.scene.render.bake.target == 'VERTEX_COLORS'
    rgb = _pixels(bpy.data.images["TgtDst_BaseColor"])[..., :3].reshape(-1, 3)
    assert (rgb[:, 0] > 0.7).sum() > len(rgb) * 0.3


# 재검수 결함 3: 애드온이 독립 복제(또는 베이크)하지 않은 이미지는 공유되지 않아도 채우기·페인트를 막는다.
def test_fill_and_paint_blocked_on_non_localized_image():
    img = bpy.data.images.new("OrigOnly", 16, 16)
    obj = _plane("OrigOnlyObj")
    obj.data.materials.append(_base_color_mat("OrigOnlyMat", img))
    assert _fill_all(obj, (1.0, 0.0, 0.0, 1.0)) == {'CANCELLED'}
    assert not (_pixels(img)[..., 0] > 0.5).any()
    _set_active_only(obj)
    assert bpy.ops.manual.enter_texture_paint() == {'CANCELLED'}
    assert C.mode == 'OBJECT'

    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    local = next(n.image for n in obj.material_slots[0].material.node_tree.nodes if n.type == 'TEX_IMAGE')
    assert _fill_all(obj, (1.0, 0.0, 0.0, 1.0)) == {'FINISHED'}
    assert _pixels(local)[8, 8, 0] > 0.9
    assert not (_pixels(img)[..., 0] > 0.5).any()
    _set_active_only(obj)
    assert bpy.ops.manual.enter_texture_paint() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')


# 재검수 결함 4: UV 0~1 경계에 걸친 면은 양쪽 가장자리만 칠하고 가운데를 가로지르는 띠를 만들지 않는다.
def test_fill_face_crossing_uv_tile_boundary():
    img = bpy.data.images.new("WrapImg", 64, 64)
    obj = _plane("WrapObj", uv_quad=((0.95, 0.4), (1.05, 0.4), (1.05, 0.5), (0.95, 0.5)))
    obj.data.materials.append(_base_color_mat("WrapMat", img))
    _own(obj, img)
    C.scene.manual_assist.fill_bleed_px = 0
    assert _fill_all(obj, (1.0, 0.0, 0.0, 1.0)) == {'FINISHED'}
    red = _pixels(img)[..., 0] > 0.5
    assert red.sum() < 80, int(red.sum())
    assert not red[:, 8:56].any(), "텍스처 가운데를 가로지르는 띠가 칠해졌다"
    assert red[:, 61:].any() and red[:, :3].any(), "경계 양쪽이 칠해져야 한다"


TESTS = [
    test_uv_checker_toggle_preserves_face_material_index,
    test_bake_failure_rolls_back_target_material_and_mode,
    test_bake_forces_image_target_and_restores_setting,
    test_fill_and_paint_blocked_on_non_localized_image,
    test_fill_face_crossing_uv_tile_boundary,
    test_undo_fill_restores_previous_pixels,
    test_baked_image_is_packed_and_survives_save_and_reopen,
    test_local_image_detached_from_original_file_and_idempotent,
    test_fill_on_local_image_survives_save_and_reopen,
    test_retopo_mirror_has_no_overlapping_geometry,
    test_fill_uses_selected_face_material_image,
    test_inspect_warns_flat_or_missing_normal_map_named_normal,
    test_fill_color_respects_image_colorspace,
]


def run_all():
    failed = []
    for t in TESTS:
        _reset()
        addon.register()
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
            addon.unregister()
    if failed:
        raise SystemExit(f"FAILED: {failed}")
    print("PASS_REVIEW_FIXES")


if __name__ == "__main__":
    run_all()
