"""언랩 여백 자동 조정과 UV 품질 경고 테스트. Blender 5.2.0 LTS 백그라운드 전용."""
import json
import pathlib
import sys
import traceback
import numpy as np
import bpy

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
assert bpy.app.version == (5, 2, 0), bpy.app.version_string

import addon  # noqa: E402
from addon import uv_quality  # noqa: E402

C = bpy.context


def _mesh_object(name, verts, faces):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new(name, me)
    C.collection.objects.link(obj)
    for o in C.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    C.view_layer.objects.active = obj
    return obj


def _loose_quads(n):
    verts, faces = [], []
    for i in range(n * n):
        x, y = (i % n) * 2.0, (i // n) * 2.0
        verts += [(x, y, 0), (x + 1, y, 0), (x + 1, y + 1, 0), (x, y + 1, 0)]
        faces.append(tuple(range(i * 4, i * 4 + 4)))
    return _mesh_object("Loose", verts, faces)


def _uv_area(me):
    total = 0.0
    uv = me.uv_layers.active.data
    for p in me.polygons:
        q = np.array([uv[i].uv[:] for i in p.loop_indices])
        total += abs(np.dot(q[:, 0], np.roll(q[:, 1], 1)) - np.dot(q[:, 1], np.roll(q[:, 0], 1))) / 2
    return total


def _warnings(obj):
    return json.loads(obj["_manual_uv_warnings"])


# 조각이 수천 개여도 여백이 UV 공간을 다 차지하지 않는다. 사용자 설정값은 바꾸지 않는다.
def test_margin_shrinks_for_many_islands():
    obj = _loose_quads(60)
    s = C.scene.manual_assist
    s.uv_margin = 0.02
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    area = _uv_area(obj.data)
    assert area > 0.2, area
    assert abs(s.uv_margin - 0.02) < 1e-6
    assert _warnings(obj) == []


def test_margin_unchanged_for_few_islands():
    assert uv_quality.effective_margin(0.02, 6) == 0.02
    assert uv_quality.effective_margin(0.0, 5000) == 0.0
    assert uv_quality.effective_margin(0.02, 4000) < 0.02


# 세로 심이 없는 긴 원통은 찌그러져 펴진다 → 심 추가 경고. 세로 심을 넣으면 경고가 없다.
def test_missing_limb_seam_warns_and_seam_clears_it():
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.2, depth=4.0)
    obj = C.object
    assert bpy.ops.manual.mark_seam_by_angle() == {'FINISHED'}
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert any("심" in w for w in _warnings(obj)), _warnings(obj)
    side = next(e for e in obj.data.edges
                if abs(obj.data.vertices[e.vertices[0]].co.z - obj.data.vertices[e.vertices[1]].co.z) > 1)
    side.use_seam = True
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert _warnings(obj) == []


def test_overlap_and_empty_uv_warn():
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=10, y_subdivisions=10)
    me = C.object.data
    assert uv_quality.analyze(me)["warnings"] == []
    uv = me.uv_layers.active.data
    for p in me.polygons:  # 모든 면을 같은 자리에 겹친다
        for i, co in zip(p.loop_indices, ((0, 0), (1, 0), (1, 1), (0, 1))):
            uv[i].uv = co
    assert any("겹" in w for w in uv_quality.analyze(me)["warnings"])
    for d in uv:
        d.uv = (0.0, 0.0)
    assert uv_quality.analyze(me)["warnings"]


# 편집 모드에서 실행해도 방금 만든 UV로 판정하고, 숨긴 면은 판정에서 뺀다.
def test_edit_mode_and_hidden_faces():
    bpy.ops.mesh.primitive_cube_add()
    obj = C.object
    obj.data.uv_layers.remove(obj.data.uv_layers[0])
    bpy.ops.manual.mark_seam_by_angle()
    obj.data.polygons[0].hide = True
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert C.mode == 'EDIT_MESH'
    assert _warnings(obj) == [], _warnings(obj)
    assert [m for m in bpy.data.meshes if m.users == 0] == [], "판정용 사본이 남았다"
    # 편집 모드에서 방금 바꾼 심도 반영된다 (저장된 이전 상태로 판정하지 않는다)
    bpy.ops.mesh.mark_seam(clear=True)
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert "조각 1 " in obj["_manual_uv_line"], obj["_manual_uv_line"]
    bpy.ops.object.mode_set(mode='OBJECT')



# Smart UV 방식: 세로 심이 없어도 찌그러지지 않고, 사용자가 넣은 심은 그대로 남는다. 기본값은 심 방식이다.
def test_smart_method_unwraps_without_seams():
    s = C.scene.manual_assist
    assert s.unwrap_method == 'SEAM'
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.2, depth=4.0)
    obj = C.object
    obj.data.edges[0].use_seam = True
    seams = [e.use_seam for e in obj.data.edges]
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert any("Smart UV" in w for w in _warnings(obj)), _warnings(obj)
    s.unwrap_method = 'SMART'
    for mode in ('OBJECT', 'EDIT'):
        bpy.ops.object.mode_set(mode=mode)
        assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
        assert _warnings(obj) == [], (mode, _warnings(obj))
        assert "Smart UV" in obj["_manual_uv_line"], obj["_manual_uv_line"]
    bpy.ops.object.mode_set(mode='OBJECT')
    assert [e.use_seam for e in obj.data.edges] == seams


# Smart UV도 조각이 많으면 여백을 줄인다. 조각 수는 심이 아니라 실제 UV로 센다.
def test_smart_method_limits_margin_by_uv_islands():
    obj = _loose_quads(60)
    s = C.scene.manual_assist
    s.unwrap_method = 'SMART'
    s.uv_margin = 0.02
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert "조각 3,600 " in obj["_manual_uv_line"], obj["_manual_uv_line"]
    assert _uv_area(obj.data) > 0.2, _uv_area(obj.data)
    bpy.ops.mesh.primitive_cube_add()
    cube = C.object
    assert bpy.ops.manual.unwrap_clean() == {'FINISHED'}
    assert "조각 6 " in cube["_manual_uv_line"], cube["_manual_uv_line"]


TESTS = [v for k, v in list(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    addon.register()
    failed = []
    for t in TESTS:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        try:
            t()
            print("ok  ", t.__name__)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            failed.append(t.__name__)
            print("FAIL", t.__name__)
    addon.unregister()
    if failed:
        raise SystemExit(f"FAILED: {failed}")
    print("PASS_UV_QUALITY")
