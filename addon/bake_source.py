"""베이크하는 동안 원본의 재질을 'BaseColor만 내는 재질'로 잠시 바꾼다.

Blender의 컬러 베이크는 확산 반사 색만 굽기 때문에 금속·투명·발광 재질은 검거나 어둡게 나온다.
재질 사본에서 셰이더를 같은 색의 Diffuse BSDF로 바꿔 끼우면 종류와 관계없이 색이 그대로 나온다.
"""
from contextlib import contextmanager

import bpy

# 두 셰이더가 섞여 있으면 높은 쪽 색만 쓴다 (유리·광택·발광은 표면 위에 얹힌 것으로 본다).
_CLEAR, _GLOSS, _GLOW, _SOLID = range(4)
_SHADERS = {
    'BSDF_DIFFUSE': ("Color", _SOLID),
    'BSDF_TOON': ("Color", _SOLID),
    'BSDF_TRANSLUCENT': ("Color", _SOLID),
    'SUBSURFACE_SCATTERING': ("Color", _SOLID),
    'EMISSION': ("Color", _GLOW),
    'BSDF_GLOSSY': ("Color", _GLOSS),
    'BSDF_GLASS': ("Color", _GLOSS),
    'BSDF_REFRACTION': ("Color", _GLOSS),
    'BSDF_SHEEN': ("Color", _GLOSS),
    'BSDF_TRANSPARENT': (None, _CLEAR),
    'HOLDOUT': (None, _CLEAR),
}


class _Unreadable(Exception):
    """색을 읽을 수 없는 셰이더 (노드 그룹 등)."""


def _linked_from(socket):
    """socket에 값을 주는 출력 소켓. 연결이 없거나 음소거됐으면 None."""
    return socket.links[0].from_socket if socket.is_linked and not socket.links[0].is_muted else None


def _principled_color(node):
    base, emission = node.inputs["Base Color"], node.inputs["Emission Color"]
    strength = node.inputs["Emission Strength"]
    glows = _linked_from(emission) and (_linked_from(strength) or strength.default_value > 0)
    if glows and not _linked_from(base) and max(base.default_value[:3]) == 0:
        return emission  # 텍스처를 발광에만 연결하고 BaseColor는 검정으로 둔 재질
    return base


def _diffuse(nt, color):
    node = nt.nodes.new("ShaderNodeBsdfDiffuse")
    if _linked_from(color):
        nt.links.new(_linked_from(color), node.inputs["Color"])
    else:
        node.inputs["Color"].default_value = color.default_value[:]
    return node.outputs[0]


def _color_shader(nt, socket):
    """socket에 연결된 셰이더를 색만 내도록 바꾼 (우선순위, 출력 소켓)."""
    if not socket.is_linked:
        return _CLEAR, None
    node = socket.links[0].from_node
    if node.mute or socket.links[0].is_muted:
        raise _Unreadable
    if node.type == 'REROUTE':
        return _color_shader(nt, node.inputs[0])
    if node.type == 'BSDF_PRINCIPLED':
        return _SOLID, _diffuse(nt, _principled_color(node))
    if node.type in _SHADERS:
        name, rank = _SHADERS[node.type]
        return rank, _diffuse(nt, node.inputs[name]) if name else None
    if node.type not in {'MIX_SHADER', 'ADD_SHADER'}:
        raise _Unreadable

    inputs = [s for s in node.inputs if s.type == 'SHADER']
    first, second = (_color_shader(nt, s) for s in inputs)
    if first[0] != second[0]:
        return max(first, second, key=lambda found: found[0])
    if first[0] == _CLEAR:
        return first
    joined = nt.nodes.new(node.bl_idname)
    if node.type == 'MIX_SHADER':
        factor = node.inputs[0]
        if _linked_from(factor):
            nt.links.new(_linked_from(factor), joined.inputs[0])
        else:
            joined.inputs[0].default_value = factor.default_value
    for found, socket in zip((first, second), (s for s in joined.inputs if s.type == 'SHADER')):
        nt.links.new(found[1], socket)
    return first[0], joined.outputs[0]


def _color_material(mat):
    """BaseColor만 내는 재질 사본. 색을 읽을 수 없으면 None (원래 재질로 굽는다)."""
    if mat.node_tree is None or mat.node_tree.get_output_node('CYCLES') is None:
        return None
    copy = mat.copy()
    nt = copy.node_tree
    output = nt.get_output_node('CYCLES')
    try:
        _rank, shader = _color_shader(nt, output.inputs["Surface"])
    except _Unreadable:
        shader = None
    if shader is None:
        bpy.data.materials.remove(copy)
        return None
    nt.links.new(shader, output.inputs["Surface"])
    return copy


@contextmanager
def source_colors(source):
    """이 블록 안에서만 원본 슬롯이 색 전용 재질을 쓴다.

    메시는 다른 오브젝트와 함께 쓸 수 있으므로 메시가 아닌 오브젝트 쪽 슬롯에만 잠시 끼운다.
    라이브러리에서 링크한 원본은 슬롯을 바꿀 수 없어 원래 재질 그대로 굽는다.
    """
    if not source.is_editable:
        yield
        return
    copies, changed = {}, []
    try:
        for slot in source.material_slots:
            mat = slot.material
            if mat is None:
                continue
            if mat not in copies:
                copies[mat] = _color_material(mat)
            if copies[mat] is None:
                continue
            link = slot.link
            slot.link = 'OBJECT'
            changed.append((slot.slot_index, link, slot.material))
            slot.material = copies[mat]
        yield
    finally:
        for index, link, own in changed:
            slot = source.material_slots[index]
            slot.material = own
            slot.link = link
        for copy in copies.values():
            if copy is not None:
                bpy.data.materials.remove(copy)
