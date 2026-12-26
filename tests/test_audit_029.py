"""0.2.9 검수에서 나온 우선 결함 7건 회귀 테스트 (Blender 5.2.0 LTS, 백그라운드)"""
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import bpy
import numpy as np

import addon
from addon import ops_bake

M = bpy.ops.manual
RED, GREEN, BLUE = (1, 0, 0), (0, 1, 0), (0, 0, 1)
FULL = (-1, -1, 1, 1)


def _settings():
    return bpy.context.scene.manual_assist


def _activate(obj):
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _material(name, color, textured=False):
    """BaseColor가 color인 재질. textured면 단색 이미지로 연결한다."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    if textured:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.new(f"{name}_tex", 64, 64)
        tex.image.generated_color = (*color, 1)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def _mesh(name, quads, mats=()):
    """quads: (x0, y0, x1, y1, z, 재질 번호). UV는 위에서 본 위치와 같다."""
    verts, faces = [], []
    for x0, y0, x1, y1, z, _m in quads:
        i = len(verts)
        verts += [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
        faces.append((i, i + 1, i + 2, i + 3))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    for mat in mats:
        me.materials.append(mat)
    for p, q in zip(me.polygons, quads):
        p.material_index = q[5]
    uv = me.uv_layers.new(name="UVMap").data
    for loop in me.loops:
        co = me.vertices[loop.vertex_index].co
        uv[loop.index].uv = ((co.x + 1) / 2, (co.y + 1) / 2)
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    _activate(obj)
    return obj


def _bake(source, target):
    s = _settings()
    s.bake_source = source
    s.bake_resolution = '1024'
    _activate(target)
    return M.bake_base_color()


def _image(obj):
    return next(n.image for n in obj.active_material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image)


def _pixels(img):
    buf = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(img.size[1], img.size[0], 4)


def _at(img, x, y):
    w, h = img.size
    px = _pixels(img)[int((y + 1) / 2 * h), int((x + 1) / 2 * w)]
    return tuple(round(float(v), 2) for v in px[:3])


def _uvs(obj):
    return [tuple(round(v, 4) for v in d.uv) for d in obj.data.uv_layers[0].data]


def _reopen():
    path = os.path.join(tempfile.mkdtemp(), "audit.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)


# 1. 체커를 켠 채 두 번 저장·재열기해도 칠한 재질과 이미지가 남는다.
def test_checker_survives_save_and_reopen():
    source = _mesh("S", [(*FULL, 0, 0)], [_material("s", RED)])
    target = _mesh("T", [(*FULL, 0.001, 0)])
    assert _bake(source, target) == {'FINISHED'}
    name = target.active_material.name
    assert M.toggle_uv_checker() == {'FINISHED'}
    _reopen()
    _reopen()
    target = bpy.data.objects["T"]
    _activate(target)
    assert M.toggle_uv_checker() == {'FINISHED'}
    assert target.active_material is not None and target.active_material.name == name
    assert _at(_image(target), 0, 0) == RED


# 1-2. 체커를 켠 동안 재질 이름이 바뀌어도, 빈 슬롯이 있어도 그대로 복원한다.
def test_checker_restores_renamed_and_empty_slots():
    a, b = _material("a", RED), _material("b", BLUE)
    obj = _mesh("O", [(-1, -1, 0, 1, 0, 0), (0, -1, 1, 1, 0, 2)], [a, None, b])
    M.toggle_uv_checker()
    a.name = "renamed"
    M.toggle_uv_checker()
    assert [s.material for s in obj.material_slots] == [a, None, b]
    assert [p.material_index for p in obj.data.polygons] == [0, 2]


# 1-3. 다른 오브젝트가 체커 때문에 치워 둔 재질도 공유 중으로 본다.
def test_material_held_by_checker_counts_as_shared():
    mat = _material("o", GREEN, textured=True)
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    _mesh("O", [(*FULL, 0, 0)], [mat])
    M.toggle_uv_checker()
    M.copy_mesh()
    M.toggle_uv_checker()
    assert bpy.context.object.active_material == mat
    assert M.clear_normal_link() == {'CANCELLED'}
    assert bsdf.inputs["Normal"].is_linked


# 2. 보호된 원본과 메시를 함께 쓰는 복제본(Alt+D)에서도 원본을 바꾸지 않는다.
def test_linked_duplicate_of_original_is_protected():
    orig = _mesh("O", [(-1, -1, 0, 1, 0, 0), (0, -1, 1, 1, 0.5, 0)], [_material("o", GREEN, textured=True)])
    source = _mesh("S", [(*FULL, 0.001, 0)], [_material("s", RED)])
    _activate(orig)
    M.copy_mesh()
    work = bpy.context.object
    dup = orig.copy()
    bpy.context.scene.collection.objects.link(dup)
    uvs, mats = _uvs(orig), [s.material for s in orig.material_slots]
    _activate(dup)
    for op in (M.unwrap_clean, M.mark_seam_by_angle, M.make_material_local, M.toggle_uv_checker, M.clear_normal_link):
        assert op() == {'CANCELLED'}, op
    assert _bake(source, dup) == {'CANCELLED'}
    assert _uvs(orig) == uvs and [s.material for s in orig.material_slots] == mats
    assert not any(e.use_seam for e in orig.data.edges)
    _activate(work)
    assert M.unwrap_clean() == {'FINISHED'}  # 작업본은 계속 쓸 수 있다


# 3. 재질 슬롯이 오브젝트에 연결돼 있어도 원본 이미지에 굽지 않고, 보이는 슬롯을 바꾼다.
def test_object_linked_slots():
    source = _mesh("S", [(*FULL, 0.001, 0)], [_material("s", RED)])
    orig = _mesh("O", [(*FULL, 0, 0)], [None])
    mat = _material("o", GREEN, textured=True)
    orig.material_slots[0].link = 'OBJECT'
    orig.material_slots[0].material = mat
    img = _image(orig)
    M.copy_mesh()
    work = bpy.context.object
    assert M.toggle_uv_checker() == {'FINISHED'}
    assert work.material_slots[0].material != mat
    assert M.toggle_uv_checker() == {'FINISHED'}
    assert work.material_slots[0].material == mat
    assert _bake(source, work) == {'FINISHED'}
    assert _at(img, 0, 0) == GREEN, _at(img, 0, 0)
    assert orig.material_slots[0].material == mat
    assert _at(_image(work), 0, 0) == RED
    _activate(orig)
    M.copy_mesh()
    work2 = bpy.context.object
    assert M.make_material_local() == {'FINISHED'}
    assert work2.material_slots[0].material != mat and _image(work2) != img


# 4. 다시 굽다가 중간에 실패하면 이전 베이크(칠한 내용 포함)가 그대로 남는다.
def test_failed_rebake_keeps_previous_pixels():
    source = _mesh("S", [(*FULL, 0, 0)], [_material("s", RED)])
    target = _mesh("T", [(*FULL, 0.001, 0)])
    _bake(source, target)
    img = _image(target)
    img.pixels.foreach_set(np.tile(np.array([0, 1, 0, 1], np.float32), 1024 * 1024))
    run, calls, images = ops_bake._run_bake, [], set(bpy.data.images)

    def fail_second(*args):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("테스트 실패")
        run(*args)
    ops_bake._run_bake = fail_second
    try:
        assert _bake(source, target) == {'CANCELLED'}
    finally:
        ops_bake._run_bake = run
    assert len(calls) == 2
    assert _image(target) == img and _at(img, 0, 0) == GREEN
    assert set(bpy.data.images) == images
    assert _bake(source, target) == {'FINISHED'}
    assert _at(_image(target), 0, 0) == RED
    assert set(i.name for i in bpy.data.images) == set(i.name for i in images if i)


# 5. 원본에 없는 면(막은 구멍 등)이 넓어도 나머지 면은 바로 맞닿은 면의 색을 쓴다.
def test_uncovered_area_does_not_inflate_distance():
    for far in (0.02, 0.05, 0.3):
        cover = 1 - 2 * far
        source = _mesh("S", [(-1, -1, cover, 1, 0, 0), (-1, -1, cover, 1, 0.07, 1), (4, 4, 5, 5, 0, 0)],
                       [_material("s", RED), _material("b", BLUE)])
        target = _mesh("T", [(-1 + i * 0.02, -1, -1 + (i + 1) * 0.02, 1, 0.001, 0) for i in range(100)])
        assert _bake(source, target) == {'FINISHED'}
        assert _at(_image(target), -0.31, 0.1) == RED, (far, _at(_image(target), -0.31, 0.1))


def test_capped_tube():
    def tube(radius, fill, mat=None, verts=48):
        bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=1, end_fill_type=fill)
        if mat:
            bpy.context.object.data.materials.append(mat)
        return bpy.context.object
    source, outer = tube(0.1, 'NOTHING', _material("s", RED)), tube(0.17, 'NOTHING', _material("b", BLUE))
    source.select_set(True)
    bpy.context.view_layer.objects.active = source
    outer.select_set(True)
    bpy.ops.object.join()
    target = tube(0.1, 'NGON', verts=24)
    _settings().unwrap_method = 'SMART'
    M.unwrap_clean()
    assert _bake(source, target) == {'FINISHED'}
    px = _pixels(_image(target))
    assert (px[..., 0] > 0.5).mean() > 0.3 and (px[..., 2] > 0.5).mean() < 0.01


# 6. 금속·투명·발광 등 재질 종류와 관계없이 BaseColor를 그대로 옮기고, 원본 재질은 바꾸지 않는다.
def test_bake_reads_base_color_of_any_material():
    def principled(**values):
        def setup(nt, bsdf, tex):
            for key, value in values.items():
                bsdf.inputs[key.replace("_", " ")].default_value = value
        return setup

    def emission(nt, bsdf, tex):
        node = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(tex.outputs["Color"], node.inputs["Color"])
        return node

    def unlit(nt, bsdf, tex):
        nt.links.new(emission(nt, bsdf, tex).outputs[0], nt.get_output_node('ALL').inputs["Surface"])

    def unlit_mix(nt, bsdf, tex):  # glTF unlit 가져오기 형태
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(nt.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], mix.inputs[0])
        nt.links.new(nt.nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
        nt.links.new(emission(nt, bsdf, tex).outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], nt.get_output_node('ALL').inputs["Surface"])

    def principled_emission(nt, bsdf, tex):
        nt.links.remove(bsdf.inputs["Base Color"].links[0])
        bsdf.inputs["Base Color"].default_value = (0, 0, 0, 1)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 3

    cases = {
        "plain": principled(), "metal": principled(Metallic=1.0), "half metal": principled(Metallic=0.5),
        "glass": principled(Transmission_Weight=1.0), "clear": principled(Alpha=0.0),
        "half clear": principled(Alpha=0.5), "unlit": unlit, "unlit mix": unlit_mix, "emissive": principled_emission,
    }
    for name, setup in cases.items():
        mat = _material(name, (0.8, 0.4, 0.2), textured=True)
        nt = mat.node_tree
        setup(nt, next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'),
              next(n for n in nt.nodes if n.type == 'TEX_IMAGE'))
        source = _mesh("S", [(*FULL, 0, 0)], [mat])
        target = _mesh("T", [(*FULL, 0.001, 0)])
        links = sorted((l.from_node.name, l.to_node.name, l.to_socket.name) for l in nt.links)
        before = set(bpy.data.objects), set(bpy.data.materials), set(bpy.data.meshes)
        assert _bake(source, target) == {'FINISHED'}
        got = _at(_image(target), 0, 0)
        assert np.allclose(got, (0.8, 0.4, 0.2), atol=0.006), (name, got)
        assert source.material_slots[0].material == mat and source.material_slots[0].link == 'DATA'
        assert sorted((l.from_node.name, l.to_node.name, l.to_socket.name) for l in nt.links) == links
        assert set(bpy.data.objects) == before[0] and set(bpy.data.meshes) == before[2]
        assert set(bpy.data.materials) - before[1] == {target.active_material}


# 6-2. 재질 슬롯이 비었거나 색을 찾을 수 없는 재질(노드 그룹)은 이전 방식대로 굽는다.
def test_bake_sources_without_readable_color():
    empty = _mesh("S", [(*FULL, 0, 0)], [None])
    target = _mesh("T", [(*FULL, 0.001, 0)])
    assert _bake(empty, target) == {'FINISHED'}
    assert min(_at(_image(target), 0, 0)) > 0.5
    bare = _mesh("S2", [(*FULL, 0, 0)])
    assert _bake(bare, target) == {'FINISHED'}
    assert min(_at(_image(target), 0, 0)) > 0.5
    group = bpy.data.node_groups.new("G", 'ShaderNodeTree')
    group.interface.new_socket("Out", in_out='OUTPUT', socket_type='NodeSocketShader')
    diffuse, out = group.nodes.new("ShaderNodeBsdfDiffuse"), group.nodes.new("NodeGroupOutput")
    diffuse.inputs["Color"].default_value = (*GREEN, 1)
    group.links.new(diffuse.outputs[0], out.inputs[0])
    mat = _material("g", RED)
    node = mat.node_tree.nodes.new("ShaderNodeGroup")
    node.node_tree = group
    mat.node_tree.links.new(node.outputs[0], mat.node_tree.get_output_node('ALL').inputs["Surface"])
    assert _bake(_mesh("S3", [(*FULL, 0, 0)], [mat]), target) == {'FINISHED'}
    assert _at(_image(target), 0, 0) == GREEN


# 7. 숨긴 면도 함께 펼쳐 서로 덮지 않게 하고, 숨김 상태는 유지한다.
def test_hidden_faces_are_unwrapped_without_overlap():
    for method in ('SEAM', 'SMART'):
        for mode in ('OBJECT', 'EDIT'):
            _settings().unwrap_method = method
            source = _mesh("S", [(-1, -1, 0, 1, 0, 0), (0, -1, 1, 1, 0, 1)], [_material("s", RED), _material("b", BLUE)])
            target = _mesh("T", [(-1, -1, 0, 1, 0.001, 0), (0, -1, 1, 1, 0.001, 0)])
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')
            target.data.polygons[0].select = True
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.hide(unselected=False)
            bpy.ops.object.mode_set(mode=mode)
            assert M.unwrap_clean() == {'FINISHED'}
            assert "조각 2 " in target["_manual_uv_line"], target["_manual_uv_line"]
            bpy.ops.object.mode_set(mode='OBJECT')
            assert [p.hide for p in target.data.polygons] == [True, False], (method, mode)
            assert [v.hide for v in target.data.vertices] == [True] * 4 + [False] * 4
            assert _bake(source, target) == {'FINISHED'}
            uv, img = target.data.uv_layers.active.data, _image(target)
            for poly, color in zip(target.data.polygons, (RED, BLUE)):
                u, v = np.mean([uv[i].uv[:] for i in poly.loop_indices], axis=0)
                assert _at(img, u * 2 - 1, v * 2 - 1) == color, (method, mode, color)


# 리뷰 1·5. 라이브러리로 링크한 오브젝트: 원본으로 두 번 구워도 그대로이고, 변경 기능은 안내만 한다.
def test_library_linked_objects():
    source = _mesh("S", [(*FULL, 0, 0)], [_material("s", RED, textured=True)])
    path = os.path.join(tempfile.mkdtemp(), "lib.blend")
    bpy.data.libraries.write(path, {source})
    bpy.ops.wm.read_homefile(use_empty=True)
    with bpy.data.libraries.load(path, link=True) as (_src, dst):
        dst.objects = ["S"]
    source = dst.objects[0]
    bpy.context.scene.collection.objects.link(source)
    target = _mesh("T", [(*FULL, 0.001, 0)])
    before = source.material_slots[0].link, source.material_slots[0].material
    for _ in range(2):
        assert _bake(source, target) == {'FINISHED'}
        assert _at(_image(target), 0, 0)[0] > 0.9 and _at(_image(target), 0, 0)[1] == 0
        assert (source.material_slots[0].link, source.material_slots[0].material) == before
    _activate(source)
    for op in (M.toggle_uv_checker, M.make_material_local):
        assert op() == {'CANCELLED'}, op
    local = _mesh("L", [(*FULL, 0, 0)])
    local.data = source.data
    assert M.toggle_uv_checker() == {'CANCELLED'}
    assert _bake(source, local) == {'CANCELLED'}
    assert "_manual_prev_mats" not in local and "_manual_prev_mats" not in source


# 리뷰 2. 평평한 면으로 덮은 깊은 홈은 옆 모서리가 더 가까워도 바닥까지 닿는다.
def test_covered_recess_reaches_the_floor():
    for width, depth in ((0.2, 0.09), (0.2, 0.15), (0.3, 0.2)):
        quads, x = [], -1.0
        for i in range(4):
            left = -1 + (i + 0.5) * 0.5 - width / 2
            quads += [(x, -1, left, 1, 0, 0), (left, -1, left + width, 1, -depth, 1)]
            x = left + width
        quads.append((x, -1, 1, 1, 0, 0))
        source = _mesh("S", quads, [_material("s", RED), _material("b", BLUE)])
        target = _mesh("T", [(*FULL, 0.001, 0)])
        assert _bake(source, target) == {'FINISHED'}
        assert _at(_image(target), -0.75, 0.1) == BLUE, (width, depth, _at(_image(target), -0.75, 0.1))
        assert _at(_image(target), -0.98, 0.1) == RED


# 리뷰 3·4. 섞인 셰이더는 연결 순서와 관계없이 표면 색을 쓰고, 음소거한 연결은 무시한다.
def test_mixed_shaders_and_muted_links():
    def bake(name, setup, color=RED, textured=False):
        mat = _material(name, color, textured)
        nt = mat.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        shader = setup(nt, bsdf)
        if shader:
            nt.links.new(shader.outputs[0], nt.get_output_node('ALL').inputs["Surface"])
        target = _mesh("T", [(*FULL, 0.001, 0)])
        assert _bake(_mesh("S", [(*FULL, 0, 0)], [mat]), target) == {'FINISHED'}
        return _at(_image(target), 0, 0)

    def node(nt, kind, color, strength=None):
        n = nt.nodes.new(kind)
        n.inputs["Color"].default_value = (*color, 1)
        if strength is not None:
            n.inputs["Strength"].default_value = strength
        return n

    def join(nt, kind, a, b):
        n = nt.nodes.new(kind)
        for sock, src in zip([s for s in n.inputs if s.type == 'SHADER'], (a, b)):
            nt.links.new(src.outputs[0], sock)
        return n

    add, mix, em = "ShaderNodeAddShader", "ShaderNodeMixShader", "ShaderNodeEmission"
    for color in ((0, 0, 0), BLUE):
        assert bake("a", lambda nt, b: join(nt, add, node(nt, em, color), b)) == RED
        assert bake("b", lambda nt, b: join(nt, add, b, node(nt, em, color))) == RED
    assert bake("c", lambda nt, b: join(nt, mix, b, node(nt, em, (1, 1, 1), 0))) == RED
    assert bake("d", lambda nt, b: join(nt, add, node(nt, "ShaderNodeBsdfDiffuse", BLUE),
                                        node(nt, "ShaderNodeBsdfTranslucent", RED))) == (1, 0, 1)

    def mute(nt, bsdf):
        bsdf.inputs["Base Color"].default_value = (*BLUE, 1)
        bsdf.inputs["Base Color"].links[0].is_muted = True
    assert bake("e", mute, textured=True) == BLUE


TESTS = [v for k, v in list(globals().items()) if k.startswith("test_")]


def main():
    addon.register()
    failed = []
    for test in TESTS:
        bpy.ops.wm.read_homefile(use_empty=True)
        try:
            test()
            print(f"ok   {test.__name__}")
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            print(f"FAIL {test.__name__}")
            failed.append(test.__name__)
    addon.unregister()
    if failed:
        raise SystemExit(f"FAILED: {failed}")
    print("ALL PASSED")


main()
