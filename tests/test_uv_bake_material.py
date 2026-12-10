import pathlib
import sys
import numpy as np
import bpy
import bmesh

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

assert bpy.app.version == (5, 2, 0), bpy.app.version_string

from addon import properties, ops_uv, ops_bake, ops_material  # noqa: E402


def _reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _register_all():
    properties.register()
    ops_uv.register()
    ops_bake.register()
    ops_material.register()


def _unregister_all():
    ops_material.unregister()
    ops_bake.unregister()
    ops_uv.unregister()
    properties.unregister()


def _create_cube(name="Cube", size=2.0):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    return obj


def _set_active_only(obj):
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def test_uv_seam_unwrap_and_checker_restore():
    _reset_scene()
    cube = _create_cube("UVCube")
    # Remove default UV if any
    while cube.data.uv_layers:
        cube.data.uv_layers.remove(cube.data.uv_layers[0])

    # Setup 2 slots: [MatA, None] to verify empty slot restoration
    mat_a = bpy.data.materials.new("MatA")
    cube.data.materials.append(mat_a)
    cube.data.materials.append(None)

    bpy.context.scene.manual_assist.seam_angle_deg = 45.0
    bpy.context.scene.manual_assist.uv_margin = 0.02

    assert bpy.ops.manual.mark_seam_by_angle() == {'FINISHED'}
    assert sum(1 for e in cube.data.edges if e.use_seam) == 12

    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert len(cube.data.uv_layers) >= 1
    uv_data = cube.data.uv_layers.active.data
    assert len(uv_data) > 0
    for d in uv_data:
        assert 0.0 <= d.uv.x <= 1.0 and 0.0 <= d.uv.y <= 1.0, tuple(d.uv)

    # Toggle checker ON then OFF on [MatA, None]
    _set_active_only(cube)
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert cube.data.materials[0].name.startswith("ManualAssist_UVChecker")
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert [s.material for s in cube.material_slots] == [mat_a, None]

    # Toggle checker ON then OFF on object with 0 material slots
    empty_cube = _create_cube("EmptyMatCube")
    empty_cube.data.materials.clear()
    assert len(empty_cube.material_slots) == 0
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert len(empty_cube.material_slots) == 1
    assert bpy.ops.manual.toggle_uv_checker() == {'FINISHED'}
    assert len(empty_cube.material_slots) == 0


def test_bake_base_color_from_hidden_source_and_guards():
    _reset_scene()
    src = _create_cube("BakeSrc", size=2.0)
    # Give src solid red image on Base Color
    img_src = bpy.data.images.new("SrcRed", width=16, height=16)
    arr_src = np.zeros((16, 16, 4), dtype=np.float32)
    arr_src[:, :, :] = (1.0, 0.0, 0.0, 1.0)
    img_src.pixels.foreach_set(arr_src.ravel())

    mat_src = bpy.data.materials.new("SrcMat")
    if mat_src.node_tree is None:
        mat_src.use_nodes = True
    nt = mat_src.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img_src
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    src.data.materials.append(mat_src)
    src.hide_set(True)

    # Target cube without UV -> CANCELLED
    dst = _create_cube("BakeDst", size=2.05)
    while dst.data.uv_layers:
        dst.data.uv_layers.remove(dst.data.uv_layers[0])
    bpy.context.scene.manual_assist.bake_source = src
    bpy.context.scene.manual_assist.bake_resolution = '1024'
    bpy.context.scene.manual_assist.bake_cage_extrusion = 0.2
    bpy.context.scene.manual_assist.bake_max_ray_distance = 0.5
    prev_engine = bpy.context.scene.render.engine

    assert bpy.ops.manual.bake_base_color() == {'CANCELLED'}
    assert src.hide_get() is True

    # Unwrap target and bake
    assert bpy.ops.manual.mark_seam_by_angle() == {'FINISHED'}
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}

    assert bpy.context.scene.render.engine == prev_engine
    assert src.hide_get() is True
    assert bpy.context.object == dst

    baked_img = bpy.data.images.get("BakeDst_BaseColor")
    assert baked_img is not None
    w, h = baked_img.size[0], baked_img.size[1]
    buf = np.empty(w * h * 4, dtype=np.float32)
    baked_img.pixels.foreach_get(buf)
    px = buf.reshape((h, w, 4))
    painted = px[px[:, :, 0] > 0.1][:, :3]
    assert len(painted) > (w * h) * 0.5, len(painted)
    mean_rgb = painted.mean(axis=0)
    assert mean_rgb[0] > 0.7 and mean_rgb[1] < 0.2 and mean_rgb[2] < 0.2, mean_rgb


def test_material_local_normal_clear_fill_and_paint_guard():
    _reset_scene()
    # Create plane (1 quad) and split into 2 quads via mesh: left u=[0..0.5], right u=[0.5..1.0]
    mesh = bpy.data.meshes.new("TwoQuadMesh")
    bm = bmesh.new()
    v0 = bm.verts.new((0, 0, 0))
    v1 = bm.verts.new((1, 0, 0))
    v2 = bm.verts.new((1, 1, 0))
    v3 = bm.verts.new((0, 1, 0))
    v4 = bm.verts.new((2, 0, 0))
    v5 = bm.verts.new((2, 1, 0))
    bm.faces.new((v0, v1, v2, v3))
    bm.faces.new((v1, v4, v5, v2))
    bm.to_mesh(mesh)
    bm.free()

    orig = bpy.data.objects.new("OrigMatObj", mesh)
    bpy.context.collection.objects.link(orig)
    _set_active_only(orig)

    uv = orig.data.uv_layers.new(name="UVMap")
    for p in orig.data.polygons:
        cx = sum(orig.data.vertices[v].co.x for v in p.vertices) / 4.0
        u0, u1 = (0.05, 0.45) if cx < 1.0 else (0.55, 0.95)
        coords = [(u0, 0.05), (u1, 0.05), (u1, 0.95), (u0, 0.95)]
        for li, uv_co in zip(p.loop_indices, coords):
            uv.data[li].uv = uv_co

    shared_img = bpy.data.images.new("SharedTex", width=32, height=16)
    arr = np.ones((16, 32, 4), dtype=np.float32)  # pure white
    shared_img.pixels.foreach_set(arr.ravel())

    norm_img = bpy.data.images.new("SharedNormal", width=4, height=4)
    shared_mat = bpy.data.materials.new("SharedMat")
    if shared_mat.node_tree is None:
        shared_mat.use_nodes = True
    nt = shared_mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex_base = nt.nodes.new('ShaderNodeTexImage')
    tex_base.image = shared_img
    nt.links.new(tex_base.outputs['Color'], bsdf.inputs['Base Color'])

    tex_norm = nt.nodes.new('ShaderNodeTexImage')
    tex_norm.image = norm_img
    norm_node = nt.nodes.new('ShaderNodeNormalMap')
    nt.links.new(tex_norm.outputs['Color'], norm_node.inputs['Color'])
    nt.links.new(norm_node.outputs['Normal'], bsdf.inputs['Normal'])
    orig.data.materials.append(shared_mat)

    # Duplicate mesh manually like manual.copy_mesh (shares material & image)
    work = orig.copy()
    work.data = orig.data.copy()
    work.name = "OrigMatObj_Work"
    work["manual_work"] = True
    bpy.context.collection.objects.link(work)
    _set_active_only(work)

    # Shared material/image guard: fill, enter_texture_paint, clear_normal_link must CANCEL
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    assert bpy.ops.manual.fill_faces_solid_color() == {'CANCELLED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    assert bpy.ops.manual.enter_texture_paint() == {'CANCELLED'}
    assert bpy.ops.manual.clear_normal_link() == {'CANCELLED'}
    orig_bsdf_check = next(n for n in shared_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    assert orig_bsdf_check.inputs['Normal'].is_linked

    # Make material local
    assert bpy.ops.manual.make_material_local() == {'FINISHED'}
    local_mat = work.data.materials[0]
    assert local_mat != shared_mat
    assert orig.data.materials[0] == shared_mat

    local_bsdf = next(n for n in local_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    local_img = local_bsdf.inputs['Base Color'].links[0].from_node.image
    assert local_img != shared_img

    # Clear normal link on work only; orig keeps its Normal link
    assert bpy.ops.manual.clear_normal_link() == {'FINISHED'}
    assert not local_bsdf.inputs['Normal'].is_linked
    orig_bsdf = next(n for n in shared_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    assert orig_bsdf.inputs['Normal'].is_linked
    assert orig_bsdf.inputs['Base Color'].is_linked

    # Fill only left quad with blue (0.0, 0.2, 0.9, 1.0)
    left_idx = next(
        p.index for p in work.data.polygons
        if sum(work.data.vertices[v].co.x for v in p.vertices) / 4.0 < 1.0
    )
    bpy.ops.object.mode_set(mode='EDIT')
    bm_e = bmesh.from_edit_mesh(work.data)
    bm_e.faces.ensure_lookup_table()
    for f in bm_e.faces:
        f.select = (f.index == left_idx)
    bmesh.update_edit_mesh(work.data)

    bpy.context.scene.manual_assist.fill_color = (0.0, 0.2, 0.9, 1.0)
    bpy.context.scene.manual_assist.fill_bleed_px = 1
    assert bpy.ops.manual.fill_faces_solid_color() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')

    # Verify left pixels became blue, right pixels stayed white, shared_img stayed white
    buf = np.empty(32 * 16 * 4, dtype=np.float32)
    local_img.pixels.foreach_get(buf)
    px = buf.reshape((16, 32, 4))
    left_sample = px[8, 8, :3]
    right_sample = px[8, 24, :3]
    assert left_sample[0] < 0.05 and left_sample[2] > 0.85, left_sample
    assert np.allclose(right_sample, [1.0, 1.0, 1.0], atol=1e-4), right_sample

    orig_buf = np.empty(32 * 16 * 4, dtype=np.float32)
    shared_img.pixels.foreach_get(orig_buf)
    assert np.allclose(orig_buf, 1.0, atol=1e-5)

    # Enter texture paint succeeds now that image is local
    assert bpy.ops.manual.enter_texture_paint() == {'FINISHED'}
    assert bpy.context.mode == 'PAINT_TEXTURE'
    bpy.ops.object.mode_set(mode='OBJECT')

    # Full [0.0, 1.0] quad UV fill must not collapse 1.0 % 1.0 == 0.0
    full_uv_obj = _create_cube("FullUVQuad")
    bm_q = bmesh.new()
    v0 = bm_q.verts.new((0, 0, 0))
    v1 = bm_q.verts.new((1, 0, 0))
    v2 = bm_q.verts.new((1, 1, 0))
    v3 = bm_q.verts.new((0, 1, 0))
    bm_q.faces.new((v0, v1, v2, v3))
    bm_q.to_mesh(full_uv_obj.data)
    bm_q.free()
    uv_q = full_uv_obj.data.uv_layers.new(name="UVMap")
    for li, uv_co in zip(full_uv_obj.data.polygons[0].loop_indices, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]):
        uv_q.data[li].uv = uv_co
    q_img = bpy.data.images.new("FullUVImg", width=16, height=16)
    q_img.pixels.foreach_set(np.zeros((16, 16, 4), dtype=np.float32).ravel())
    q_mat = bpy.data.materials.new("FullUVMat")
    q_bsdf = next(n for n in q_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    q_tex = q_mat.node_tree.nodes.new('ShaderNodeTexImage')
    q_tex.image = q_img
    q_mat.node_tree.links.new(q_tex.outputs['Color'], q_bsdf.inputs['Base Color'])
    full_uv_obj.data.materials.append(q_mat)
    # 이 검사는 UV 1.0 경계 래스터화가 목적이므로 애드온 소유 이미지로 표시 (원본 보호 가드는 test_review_fixes에서 검증)
    q_img["manual_local_owner"] = full_uv_obj.name
    _set_active_only(full_uv_obj)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.context.scene.manual_assist.fill_color = (0.0, 1.0, 0.0, 1.0)
    assert bpy.ops.manual.fill_faces_solid_color() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    q_buf = np.empty(16 * 16 * 4, dtype=np.float32)
    q_img.pixels.foreach_get(q_buf)
    q_px = q_buf.reshape((16, 16, 4))
    assert q_px[8, 8, 1] > 0.9, q_px[8, 8]


def run_all():
    _register_all()
    try:
        test_uv_seam_unwrap_and_checker_restore()
        test_bake_base_color_from_hidden_source_and_guards()
        test_material_local_normal_clear_fill_and_paint_guard()
    finally:
        _unregister_all()
    print("PASS_UV_BAKE_MATERIAL")


if __name__ == "__main__":
    run_all()
