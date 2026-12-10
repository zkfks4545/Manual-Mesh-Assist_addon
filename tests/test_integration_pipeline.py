import pathlib
import sys
import numpy as np
import bpy
import bmesh

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

assert bpy.app.version == (5, 2, 0), bpy.app.version_string

import addon  # noqa: E402


def _set_active_only(obj):
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def run_e2e():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    try:
        # 0. Setup AI-like source mesh: 2-quad strip with shared red/green texture + suspicious normal link
        mesh = bpy.data.meshes.new("SourceAIMesh")
        bm = bmesh.new()
        v0 = bm.verts.new((-1, -1, 0))
        v1 = bm.verts.new((0, -1, 0))
        v2 = bm.verts.new((0, 1, 0))
        v3 = bm.verts.new((-1, 1, 0))
        v4 = bm.verts.new((1, -1, 0))
        v5 = bm.verts.new((1, 1, 0))
        bm.faces.new((v0, v1, v2, v3))
        bm.faces.new((v1, v4, v5, v2))
        bm.to_mesh(mesh)
        bm.free()

        src = bpy.data.objects.new("ChibiLike_Src", mesh)
        bpy.context.collection.objects.link(src)
        _set_active_only(src)

        uv_src = src.data.uv_layers.new(name="UVMap")
        for p in src.data.polygons:
            cx = sum(src.data.vertices[v].co.x for v in p.vertices) / 4.0
            u = 0.25 if cx < 0.0 else 0.75
            for li in p.loop_indices:
                uv_src.data[li].uv = (u, 0.5)

        src_img = bpy.data.images.new("SrcBaseColor", width=16, height=8)
        arr = np.zeros((8, 16, 4), dtype=np.float32)
        arr[:, :8, :] = (1.0, 0.0, 0.0, 1.0)
        arr[:, 8:, :] = (0.0, 1.0, 0.0, 1.0)
        src_img.pixels.foreach_set(arr.ravel())

        norm_img = bpy.data.images.new("Unity_Floor_Normal", width=4, height=4)
        src_mat = bpy.data.materials.new("SrcMat")
        nt = src_mat.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        t_base = nt.nodes.new('ShaderNodeTexImage')
        t_base.image = src_img
        nt.links.new(t_base.outputs['Color'], bsdf.inputs['Base Color'])

        t_norm = nt.nodes.new('ShaderNodeTexImage')
        t_norm.image = norm_img
        n_map = nt.nodes.new('ShaderNodeNormalMap')
        nt.links.new(t_norm.outputs['Color'], n_map.inputs['Color'])
        nt.links.new(n_map.outputs['Normal'], bsdf.inputs['Normal'])
        src.data.materials.append(src_mat)

        # 1. Prep: copy_mesh
        assert bpy.ops.manual.copy_mesh() == {'FINISHED'}
        work = bpy.context.object
        assert src.hide_get() is True

        # 2. Split: select_by_color + split_faces
        left_face_idx = next(
            p.index for p in work.data.polygons
            if sum(work.data.vertices[v].co.x for v in p.vertices) / 4.0 < 0.0
        )
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.context.tool_settings.mesh_select_mode = (False, False, True)
        bm_e = bmesh.from_edit_mesh(work.data)
        bm_e.faces.ensure_lookup_table()
        for f in bm_e.faces:
            f.select = (f.index == left_face_idx)
        bm_e.faces.active = bm_e.faces[left_face_idx]
        bmesh.update_edit_mesh(work.data)

        assert bpy.ops.manual.select_by_color() == {'FINISHED'}
        assert bpy.ops.manual.split_faces() == {'FINISHED'}
        bpy.ops.object.mode_set(mode='OBJECT')

        part = next(o for o in bpy.context.scene.objects if o not in (src, work) and o.type == 'MESH')
        assert bool(part.get("manual_work")) is True
        assert len(part.data.polygons) == 1

        # 3. Retopo on part
        _set_active_only(part)
        assert bpy.ops.manual.start_retopo() == {'FINISHED'}
        retopo = bpy.context.object
        # Replace starter quad with clean quad covering part region
        bm_r = bmesh.from_edit_mesh(retopo.data)
        bm_r.faces.ensure_lookup_table()
        for v in bm_r.verts:
            if v.co.x < 0:
                v.co.x = -0.45
            else:
                v.co.x = 0.45
            if v.co.y < 0:
                v.co.y = -0.9
            else:
                v.co.y = 0.9
            v.co.z = 0.02
        bmesh.update_edit_mesh(retopo.data)
        retopo.location = (-0.5, 0.0, 0.0)
        assert bpy.ops.manual.finish_retopo() == {'FINISHED'}

        # 4. UV
        assert bpy.ops.manual.mark_seam_by_angle() == {'FINISHED'}
        assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}

        # 5. Bake from part (red) -> retopo
        bpy.context.scene.manual_assist.bake_source = part
        bpy.context.scene.manual_assist.bake_resolution = '1024'
        bpy.context.scene.manual_assist.bake_cage_extrusion = 0.2
        bpy.context.scene.manual_assist.bake_max_ray_distance = 0.5
        assert bpy.ops.manual.bake_base_color() == {'FINISHED'}

        # 6. Material cleanup & solid fill on half
        assert bpy.ops.manual.make_material_local() == {'FINISHED'}
        assert bpy.ops.manual.clear_normal_link() == {'FINISHED'}

        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.context.scene.manual_assist.fill_color = (0.1, 0.3, 0.9, 1.0)
        assert bpy.ops.manual.fill_faces_solid_color() == {'FINISHED'}
        bpy.ops.object.mode_set(mode='OBJECT')

        # Verify source mesh & source image completely intact
        assert len(src.data.polygons) == 2
        src_buf = np.empty(16 * 8 * 4, dtype=np.float32)
        src_img.pixels.foreach_get(src_buf)
        src_px = src_buf.reshape((8, 16, 4))
        assert np.allclose(src_px[4, 4, :3], [1.0, 0.0, 0.0], atol=1e-5)
        assert np.allclose(src_px[4, 12, :3], [0.0, 1.0, 0.0], atol=1e-5)
        src_bsdf = next(n for n in src_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        assert src_bsdf.inputs['Normal'].is_linked
    finally:
        addon.unregister()
    print("PASS_INTEGRATION_E2E")


if __name__ == "__main__":
    run_e2e()
