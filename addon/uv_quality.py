"""언랩 여백 조정과 UV 품질 진단 (판정만 하고 메시는 바꾸지 않는다)."""
import numpy as np
import bmesh

# 기준값은 실제 AI 모델(12만~50만 면)과 기본 도형으로 잰 결과다.
# 정상 UV: 찌그러진 면적 5% 미만, 사용률 25% 이상 / 팔다리 색이 뭉개진 UV: 찌그러진 면적 50% 이상
_MARGIN_BUDGET = 4.0      # 여백 x 조각 수가 이 값을 넘으면 조각이 급격히 작아진다
_MIN_USAGE = 0.15
_SQUASH_RATIO = 1 / 16    # 평균 대비 UV 면적(길이로는 1/4)이 이보다 작으면 찌그러진 면
_MAX_SQUASHED = 0.10
_MAX_OVERLAP = 0.05
_GRID = 512
_MAX_SAMPLES = 2_000_000


def effective_margin(margin, islands):
    return min(margin, _MARGIN_BUDGET / max(islands, 1))


def _uv_split(edge, layer):
    """이 모서리에서 양쪽 면의 UV가 이어지지 않는지."""
    uvs = [{loop.vert: loop[layer].uv, loop.link_loop_next.vert: loop.link_loop_next[layer].uv}
           for loop in edge.link_loops]
    return any((uv[v] - uvs[0][v]).length > 1e-6 for uv in uvs[1:] for v in edge.verts)


def count_islands(me, by_uv=False):
    """(숨기지 않은) 면 덩어리 수. 심으로 나누거나, by_uv면 실제 UV가 끊긴 곳으로 나눈다."""
    bm = bmesh.new()
    bm.from_mesh(me)
    layer = bm.loops.layers.uv.active if by_uv else None
    seen, count = set(), 0
    for start in bm.faces:
        if start.hide or start in seen:
            continue
        count += 1
        seen.add(start)
        stack = [start]
        while stack:
            for edge in stack.pop().edges:
                if _uv_split(edge, layer) if by_uv else edge.seam:
                    continue
                for face in edge.link_faces:
                    if not face.hide and face not in seen:
                        seen.add(face)
                        stack.append(face)
    bm.free()
    return count


def _get(coll, attr, count, dtype):
    buf = np.empty(count, dtype=dtype)
    coll.foreach_get(attr, buf)
    return buf


def _visible_triangles(me):
    """숨기지 않은 면의 삼각형별 (3D 면적, UV 좌표)."""
    me.calc_loop_triangles()
    tris = me.loop_triangles
    n = len(tris)
    shown = ~_get(me.polygons, "hide", len(me.polygons), bool)[_get(tris, "polygon_index", n, np.int32)]
    verts = _get(tris, "vertices", n * 3, np.int32).reshape(-1, 3)[shown]
    loops = _get(tris, "loops", n * 3, np.int32).reshape(-1, 3)[shown]
    co = _get(me.vertices, "co", len(me.vertices) * 3, np.float32).reshape(-1, 3).astype(np.float64)[verts]
    uv = _get(me.uv_layers.active.data, "uv", len(me.loops) * 2, np.float32).reshape(-1, 2).astype(np.float64)[loops]
    area = np.linalg.norm(np.cross(co[:, 1] - co[:, 0], co[:, 2] - co[:, 0]), axis=1) / 2
    return area, uv


def _overlap(uv, uv_area, usage):
    """UV 면 위에 고르게 뿌린 점이 차지한 격자 칸 수와 면적 합을 비교한 겹침 비율(근사)."""
    n = min(int(usage * _GRID * _GRID * 8), _MAX_SAMPLES)
    if n == 0:
        return 0.0
    rng = np.random.default_rng(0)
    pick = rng.choice(len(uv), n, p=uv_area / usage)
    r = rng.random((n, 2))
    flip = r.sum(axis=1) > 1
    r[flip] = 1 - r[flip]
    tri = uv[pick]
    pts = tri[:, 0] + (tri[:, 1] - tri[:, 0]) * r[:, :1] + (tri[:, 2] - tri[:, 0]) * r[:, 1:]
    cells = np.unique(np.floor(pts * _GRID).astype(np.int64) @ np.array([1 << 24, 1]))
    return max(0.0, 1 - len(cells) / (usage * _GRID * _GRID))


def analyze(me):
    area, uv = _visible_triangles(me)
    e1, e2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    uv_area = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2
    usage, total = float(uv_area.sum()), float(area.sum())
    squashed = overlap = 0.0
    if usage > 0 and total > 0:
        squashed = float(area[uv_area < area * (usage / total) * _SQUASH_RATIO].sum() / total)
        overlap = _overlap(uv, uv_area, usage)

    warnings = []
    if squashed > _MAX_SQUASHED:
        warnings.append(f"찌그러진 면적 {squashed:.0%}: 팔다리 등 둥근 부분에 세로 심을 추가하거나 Smart UV로 언랩하세요")
    if overlap > _MAX_OVERLAP:
        warnings.append(f"UV 겹침 약 {overlap:.0%}: 심을 추가하거나 Smart UV로 언랩하세요")
    if usage < _MIN_USAGE:
        warnings.append(f"UV 사용률 {usage:.1%}로 낮음: 베이크가 흐리거나 검게 나올 수 있습니다")
    return {"usage": usage, "squashed": squashed, "overlap": overlap, "warnings": warnings}
