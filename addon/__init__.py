from . import (
    properties,
    ops_prep,
    ops_split,
    ops_retopo,
    ops_uv,
    ops_bake,
    ops_material,
    ui_panel,
)

_MODULES = (
    properties,
    ops_prep,
    ops_split,
    ops_retopo,
    ops_uv,
    ops_bake,
    ops_material,
    ui_panel,
)


def register():
    for mod in _MODULES:
        mod.register()


def unregister():
    for mod in reversed(_MODULES):
        mod.unregister()
