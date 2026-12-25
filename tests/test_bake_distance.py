"""베이크 거리·해상도 자동 결정 테스트 (Blender 5.2.0 LTS, 백그라운드)"""
import os
import sys
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import bpy

import addon

C = bpy.context
RED, GREEN, BLUE = (1, 0, 0), (0, 1, 0), (0, 0, 1)


def _mesh(name, quads, colors=()):
    """quads: (x0, y0, x1, y1, z, 재질 번호) 목록으로 메시 오브젝트를 만든다."""
    verts, faces = [], []
    for x0, y0, x1, y1, z, _m in quads:
        i = len(verts)
        verts += [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
        faces.append((i, i + 1, i + 2, i + 3))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    for col in colors:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        bsdf.inputs["Base Color"].default_value = (*col, 1)
        me.materials.append(mat)
    for p, q in zip(me.polygons, quads):
        p.material_index = q[5]
    obj = bpy.data.objects.new(name, me)
    C.scene.collection.objects.link(obj)
    return obj


def _target(n=20, scale=1.0, z=0.0005):
    """2x2 크기의 n x n 격자. UV는 위에서 본 위치와 같다."""
    s = 2 / n
    quads = [(-1 + i * s, -1 + j * s, -1 + (i + 1) * s, -1 + (j + 1) * s, 0, 0) for i in range(n) for j in range(n)]
    obj = _mesh("Target", quads)
    uv = obj.data.uv_layers.new(name="UVMap").data
    for loop in obj.data.loops:
        co = obj.data.vertices[loop.vertex_index].co
        uv[loop.index].uv = ((co.x + 1) / 2, (co.y + 1) / 2)
    for v in obj.data.vertices:
        v.co /= scale
    obj.scale = (scale,) * 3
    obj.location.z = z
    return obj


def _bake(source, target, resolution='1024'):
    for o in C.selected_objects:
        o.select_set(False)
    target.select_set(True)
    C.view_layer.objects.active = target
    s = C.scene.manual_assist
    s.bake_source = source
    s.bake_resolution = resolution
    assert bpy.ops.manual.bake_base_color() == {'FINISHED'}
    img = next(n.image for n in target.active_material.node_tree.nodes if n.type == 'TEX_IMAGE')
    px = img.pixels[:]
    size = img.size[0]

    def at(x, y):
        i = (int((y + 1) / 2 * size) * size + int((x + 1) / 2 * size)) * 4
        return tuple(round(v) for v in px[i:i + 3])
    return at


def _layered():
    return _mesh("Layered", [(-1, -1, 1, 1, 0, 0), (-1, -1, 1, 1, 0.03, 1)], (RED, BLUE))


# 바로 위에 다른 면(머리카락 등)이 있어도 실제로 맞닿은 면의 색을 가져온다.
def test_auto_distance_ignores_neighbour_surface():
    at = _bake(_layered(), _target())
    assert at(0.31, 0.31) == RED, at(0.31, 0.31)


# 자동을 끄면 사용자가 넣은 거리를 그대로 쓴다.
def test_manual_distance_is_respected():
    C.scene.manual_assist.bake_auto_distance = False
    at = _bake(_layered(), _target())
    assert at(0.31, 0.31) == BLUE, at(0.31, 0.31)


# 스케일이 적용되지 않은 대상도 같은 결과여야 한다.
def test_auto_distance_with_scaled_target():
    for scale in (0.1, 10.0):
        at = _bake(_layered(), _target(scale=scale))
        assert at(0.31, 0.31) == RED, (scale, at(0.31, 0.31))


# 짧은 거리로 닿지 않는 일부 면은 사용자가 정한 거리의 결과를 유지한다 (검은 구멍 없음).
def test_far_faces_fall_back_to_user_distance():
    s = 0.1
    quads = [(-1 + i * s, -1 + j * s, -1 + (i + 1) * s, -1 + (j + 1) * s,
              *((-0.04, 1) if (i, j) == (10, 10) else (0, 0))) for i in range(20) for j in range(20)]
    at = _bake(_mesh("Recess", quads, (RED, GREEN)), _target())
    assert at(0.05, 0.05) == GREEN, at(0.05, 0.05)
    assert at(0.02, 0.08) == GREEN, at(0.02, 0.08)
    assert at(0.31, 0.31) == RED, at(0.31, 0.31)


# 작은 면이 아무리 많아도 넓은 면의 거리를 무시하지 않는다 (면 개수가 아니라 표면적 기준).
def test_large_faces_count_by_area():
    n, w = 60, 0.2 / 60
    small = [(-1 + i * w, -1 + j * w, -1 + (i + 1) * w, -1 + (j + 1) * w, 0, 0) for i in range(n) for j in range(n)]
    target = _mesh("Uneven", small + [(-0.5, -0.5, 1, 1, 0, 0)])
    uv = target.data.uv_layers.new(name="UVMap").data
    for loop in target.data.loops:
        co = target.data.vertices[loop.vertex_index].co
        uv[loop.index].uv = ((co.x + 1) / 2, (co.y + 1) / 2)
    # 큰 면 자리: 바깥 면(빨강)은 0.02 위, 안쪽 면(파랑)은 0.011 아래
    source = _mesh("Shell", [(-1, -1, -0.8, -0.8, -0.006, 0), (-0.5, -0.5, 1, 1, 0.02, 0),
                             (-0.5, -0.5, 1, 1, -0.011, 1)], (RED, BLUE))
    at = _bake(source, target)
    assert at(0.31, 0.31) == RED, at(0.31, 0.31)
    assert at(-0.9, -0.9) == RED, at(-0.9, -0.9)


# 마진은 조각 바깥으로 설정한 픽셀만큼만, 가장자리 색으로 번진다.
def test_margin_bleeds_edge_colour():
    for margin in (0, 16):
        C.scene.manual_assist.bake_margin = margin
        target = _target()
        for d in target.data.uv_layers.active.data:
            d.uv = (d.uv[0] / 2, d.uv[1])
        at = _bake(_layered(), target)
        assert at(-0.5, 0) == RED
        assert at(10 / 512, 0) == (RED if margin else (0, 0, 0)), (margin, at(10 / 512, 0))
        assert at(40 / 512, 0) == (0, 0, 0)


# 원본이 숨겨져 있어도 되고, 렌더 베이크 설정은 원래대로 돌아온다.
def test_hidden_source_and_settings_restored():
    b = C.scene.render.bake
    b.use_clear = False
    b.cage_extrusion = 0.7
    b.max_ray_distance = 0.9
    src = _layered()
    src.hide_set(True)
    at = _bake(src, _target())
    assert at(0.31, 0.31) == RED, at(0.31, 0.31)
    assert src.hide_get()
    assert (b.use_clear, round(b.cage_extrusion, 3), round(b.max_ray_distance, 3)) == (False, 0.7, 0.9)


def _baked_size(target):
    return next(n.image for n in target.active_material.node_tree.nodes if n.type == 'TEX_IMAGE').size[0]


# 기본 해상도는 원본의 가장 큰 텍스처에 맞춘다 (작게 구우면 속눈썹 같은 가는 선이 깨진다).
def test_auto_resolution_matches_source_texture():
    assert C.scene.manual_assist.bake_resolution == 'AUTO'
    for sizes, expected in (([], 2048), ([64], 1024), ([1024, 1500], 2048), ([2049], 4096), ([5000], 4096)):
        source = _mesh("Tex", [(-1, -1, 1, 1, 0, 0)], (RED,))
        nt = source.active_material.node_tree
        for size in sizes:
            nt.nodes.new("ShaderNodeTexImage").image = bpy.data.images.new("Src", size, 8)
        target = _target(n=2)
        at = _bake(source, target, 'AUTO')
        assert _baked_size(target) == expected, (sizes, _baked_size(target))
        assert at(0.31, 0.31) == RED


# 타일 임시 파일을 쓰지 않는다: 디스크가 가득 차면 결과가 깨져도 Cycles가 오류를 내지 않는다.
def test_bake_does_not_use_tile_files():
    from addon import ops_bake
    seen, run = [], ops_bake._run_bake
    C.scene.cycles.use_auto_tile = True

    def spy():
        seen.append(C.scene.cycles.use_auto_tile)
        run()
    ops_bake._run_bake = spy
    try:
        _bake(_layered(), _target(n=2))
    finally:
        ops_bake._run_bake = run
    assert seen and not any(seen), seen
    assert C.scene.cycles.use_auto_tile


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
