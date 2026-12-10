import pathlib
import sys
import numpy as np
import bpy
import bmesh

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

assert bpy.app.version == (5, 2, 0), bpy.app.version_string

from addon import properties, ops_prep, ops_split, ops_retopo  # noqa: E402


def _reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _register_all():
    properties.register()
    ops_prep.register()
    ops_split.register()
    ops_retopo.register()


def _unregister_all():
    ops_retopo.unregister()
    ops_split.unregister()
    ops_prep.unregister()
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


def test_inspect_mesh_stats_and_warnings():
    _reset_scene()
    mesh = bpy.data.meshes.new("MixedMesh")
    bm = bmesh.new()
    v0 = bm.verts.new((0.0, 0.0, 0.0))
    v1 = bm.verts.new((1.0, 0.0, 0.0))
    v2 = bm.verts.new((1.0, 1.0, 0.0))
    v3 = bm.verts.new((0.0, 1.0, 0.0))
    v4 = bm.verts.new((2.0, 0.0, 0.0))
    bm.faces.new((v0, v1, v2, v3))  # 1 quad
    bm.faces.new((v1, v4, v2))      # 1 tri (open boundary -> non-manifold)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new("Mixed", mesh)
    bpy.context.collection.objects.link(obj)
    _set_active_only(obj)

    mat = bpy.data.materials.new("BrokenNormalMat")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex_norm = nt.nodes.new('ShaderNodeTexImage')
    norm_img = bpy.data.images.new("Floor_Normal", width=4, height=4)
    tex_norm.image = norm_img
    nt.links.new(tex_norm.outputs['Color'], bsdf.inputs['Normal'])
    obj.data.materials.append(mat)

    stats = ops_prep.inspect_mesh_stats(obj)
    assert stats["faces"] == 2, stats
    assert stats["quads"] == 1, stats
    assert stats["tris"] == 1, stats
    assert stats["ngons"] == 0, stats
    assert stats["non_manifold_edges"] >= 4, stats
    assert stats["uv_layers"] == 0, stats
    assert stats["materials"] == 1, stats
    assert any("노멀" in w or "Normal" in w for w in stats["warnings"]), stats

    # Edit mode live stats + manual.inspect_mesh operator cache
    bpy.ops.object.mode_set(mode='EDIT')
    bm_e = bmesh.from_edit_mesh(obj.data)
    bm_e.verts.ensure_lookup_table()
    v_anchor = bm_e.verts[1]
    v_x = bm_e.verts.new((3.0, 0.0, 0.0))
    v_y = bm_e.verts.new((3.0, 1.0, 0.0))
    bm_e.faces.new((v_anchor, v_x, v_y))
    bmesh.update_edit_mesh(obj.data)
    edit_stats = ops_prep.inspect_mesh_stats(obj)
    assert edit_stats["faces"] == 3, edit_stats
    assert bpy.ops.manual.inspect_mesh() == {'FINISHED'}
    assert "_manual_stats_line" in obj
    assert "_manual_stats_warnings" in obj
    bpy.ops.object.mode_set(mode='OBJECT')


def test_copy_cleanup_and_non_manifold():
    _reset_scene()
    mesh = bpy.data.meshes.new("DupMesh")
    bm = bmesh.new()
    # Two overlapping vertices on an open quad
    bm.verts.new((0.0, 0.0, 0.0))
    bm.verts.new((1.0, 0.0, 0.0))
    bm.verts.new((1.0, 1.0, 0.0))
    bm.verts.new((0.0, 1.0, 0.0))
    bm.verts.new((0.0, 0.0, 0.00001))  # loose duplicate within 0.0001
    bm.verts.ensure_lookup_table()
    bm.faces.new((bm.verts[0], bm.verts[1], bm.verts[2], bm.verts[3]))
    bm.to_mesh(mesh)
    bm.free()

    orig = bpy.data.objects.new("Orig", mesh)
    bpy.context.collection.objects.link(orig)
    _set_active_only(orig)
    orig_vert_count = len(orig.data.vertices)
    assert orig_vert_count == 5

    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = bpy.context.object
    assert work != orig
    assert work.data != orig.data
    assert bool(work.get("manual_work")) is True
    assert orig.hide_get() is True

    bpy.context.scene.manual_assist.merge_distance = 0.0005
    assert bpy.ops.manual.cleanup_mesh() == {'FINISHED'}
    assert len(work.data.vertices) == 4
    assert len(orig.data.vertices) == 5

    assert bpy.ops.manual.select_non_manifold() == {'FINISHED'}
    assert bpy.context.mode == 'EDIT_MESH'
    bm_check = bmesh.from_edit_mesh(work.data)
    selected_edges = [e for e in bm_check.edges if e.select]
    assert len(selected_edges) == 4
    bpy.ops.object.mode_set(mode='OBJECT')


def test_split_preserves_uv_and_manual_work():
    _reset_scene()
    cube = _create_cube("SplitSrc")
    # Add UV layer explicitly
    uv_layer = cube.data.uv_layers.new(name="UVMap")
    for loop in cube.data.loops:
        uv_layer.data[loop.index].uv = (0.25, 0.75)

    assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
    work = bpy.context.object

    for p in work.data.polygons:
        p.select = False
    work.data.polygons[0].select = True
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.manual.split_faces() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')

    parts = [o for o in bpy.context.scene.objects if o != cube and o != work and o.type == 'MESH']
    assert len(parts) == 1
    part = parts[0]
    assert bool(part.get("manual_work")) is True
    assert len(part.data.polygons) == 1
    assert len(work.data.polygons) == 5
    assert len(part.data.uv_layers) == 1


def test_select_by_color_connected_and_missing_guards():
    _reset_scene()
    # Build 4 quads in a row: X=[0..1] red, X=[1..2] blue, X=[2..3] red (disconnected), X=[3..4] red
    mesh = bpy.data.meshes.new("ColorGrid")
    bm = bmesh.new()
    faces_coords = [
        [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
        [(1, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0)],
        [(2, 0, 0), (3, 0, 0), (3, 1, 0), (2, 1, 0)],
        [(3, 0, 0), (4, 0, 0), (4, 1, 0), (3, 1, 0)],
    ]
    for quad in faces_coords:
        verts = [bm.verts.new(co) for co in quad]
        bm.faces.new(verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new("ColorStrip", mesh)
    bpy.context.collection.objects.link(obj)
    _set_active_only(obj)

    # First guard: no UV / no image -> CANCELLED
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.manual.select_by_color() == {'CANCELLED'}
    bpy.ops.object.mode_set(mode='OBJECT')

    # Add UV: left half of image (u < 0.5) for faces 0,2,3; right half (u > 0.5) for face 1
    uv_layer = obj.data.uv_layers.new(name="UVMap")
    for idx, poly in enumerate(obj.data.polygons):
        cx = sum(obj.data.vertices[v].co.x for v in poly.vertices) / len(poly.vertices)
        u_base = 0.75 if (1.0 < cx < 2.0) else 0.25
        for li in poly.loop_indices:
            uv_layer.data[li].uv = (u_base, 0.5)

    # Create 8x4 image: left 4 cols = red, right 4 cols = blue
    img = bpy.data.images.new("TwoTone", width=8, height=4)
    arr = np.zeros((4, 8, 4), dtype=np.float32)
    arr[:, :4, :] = (1.0, 0.0, 0.0, 1.0)
    arr[:, 4:, :] = (0.0, 0.0, 1.0, 1.0)
    img.pixels.foreach_set(arr.ravel())

    mat = bpy.data.materials.new("TwoToneMat")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    obj.data.materials.append(mat)

    # Sort polygons by center X to know indices reliably
    sorted_polys = sorted(
        obj.data.polygons,
        key=lambda p: sum(obj.data.vertices[v].co.x for v in p.vertices) / len(p.vertices),
    )
    f0, f1, f2, f3 = [p.index for p in sorted_polys]

    # Connected only = True, select f0 (red) -> only f0 selected (f1 blue blocks f2/f3)
    bpy.ops.object.mode_set(mode='EDIT')
    bm_e = bmesh.from_edit_mesh(obj.data)
    bm_e.faces.ensure_lookup_table()
    for f in bm_e.faces:
        f.select = False
    bm_e.faces[f0].select = True
    bm_e.faces.active = bm_e.faces[f0]
    bmesh.update_edit_mesh(obj.data)

    bpy.context.scene.manual_assist.color_tolerance = 0.15
    bpy.context.scene.manual_assist.color_connected_only = True
    assert bpy.ops.manual.select_by_color() == {'FINISHED'}
    selected_idx = {f.index for f in bm_e.faces if f.select}
    assert selected_idx == {f0}, selected_idx

    # Connected only = False -> selects f0, f2, f3 (all red), excludes f1 (blue)
    bpy.context.scene.manual_assist.color_connected_only = False
    for f in bm_e.faces:
        f.select = False
    bm_e.faces[f0].select = True
    bm_e.faces.active = bm_e.faces[f0]
    bmesh.update_edit_mesh(obj.data)
    assert bpy.ops.manual.select_by_color() == {'FINISHED'}
    selected_idx = {f.index for f in bm_e.faces if f.select}
    assert selected_idx == {f0, f2, f3}, selected_idx
    bpy.ops.object.mode_set(mode='OBJECT')


def test_retopo_lifecycle_mirror_and_non_quads():
    _reset_scene()
    src = _create_cube("HighSrc")
    bpy.context.scene.manual_assist.retopo_use_mirror = False

    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    retopo = bpy.context.object
    assert retopo != src
    assert retopo.name.startswith("HighSrc_Retopo")
    assert bool(retopo.get("manual_retopo")) is True
    assert retopo.get("manual_retopo_source") == src.name
    assert retopo.show_in_front is True
    assert bpy.context.scene.tool_settings.use_snap is True
    assert 'FACE_PROJECT' in bpy.context.scene.tool_settings.snap_elements
    assert any(m.type == 'SHRINKWRAP' and m.target == src for m in retopo.modifiers)
    assert not any(m.type == 'MIRROR' for m in retopo.modifiers)

    # Add a triangle inside retopo mesh and verify select_non_quads finds only the triangle
    bm_e = bmesh.from_edit_mesh(retopo.data)
    bm_e.faces.ensure_lookup_table()
    # Existing starter quad + new triangle
    v_a = bm_e.verts.new((0.5, 0.5, 1.0))
    v_b = bm_e.verts.new((0.8, 0.5, 1.0))
    v_c = bm_e.verts.new((0.5, 0.8, 1.0))
    tri = bm_e.faces.new((v_a, v_b, v_c))
    bmesh.update_edit_mesh(retopo.data)

    assert bpy.ops.manual.select_non_quads() == {'FINISHED'}
    bm_e.faces.ensure_lookup_table()
    non_quads = [f for f in bm_e.faces if f.select]
    assert len(non_quads) == 1 and len(non_quads[0].verts) == 3

    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert bpy.context.mode == 'OBJECT'
    assert retopo.show_in_front is False
    assert len(retopo.modifiers) == 0

    # Also test Mirror ON option
    _set_active_only(src)
    bpy.context.scene.manual_assist.retopo_use_mirror = True
    assert bpy.ops.manual.start_retopo() == {'FINISHED'}
    retopo_m = bpy.context.object
    assert any(m.type == 'MIRROR' for m in retopo_m.modifiers)
    assert bpy.ops.manual.finish_retopo() == {'FINISHED'}
    assert len(retopo_m.modifiers) == 0


def run_all():
    _register_all()
    try:
        test_inspect_mesh_stats_and_warnings()
        test_copy_cleanup_and_non_manifold()
        test_split_preserves_uv_and_manual_work()
        test_select_by_color_connected_and_missing_guards()
        test_retopo_lifecycle_mirror_and_non_quads()
    finally:
        _unregister_all()
    print("PASS_PREP_SPLIT_RETOPO")


if __name__ == "__main__":
    run_all()
