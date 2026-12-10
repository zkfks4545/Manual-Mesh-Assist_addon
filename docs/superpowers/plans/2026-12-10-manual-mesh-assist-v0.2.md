# Manual Mesh Assist v0.2.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or Codex handoff packets in `.agent-tasks/` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the 6-stage manual-assist Blender 5.2.0 LTS extension (`Prep -> Split -> Retopo -> UV -> Bake -> Material`) while preserving v0.1.0 contracts and source mesh/image immutability.

**Architecture:** Split `addon/` into focused modules sharing `Scene.manual_assist` settings (`addon/properties.py`), with relative imports (`from . import ...`) so both direct `import addon` tests and Blender 5.2 extension packaging (`bl_ext.*`) work identically. All automated features stop at draft/assist level and never mutate original objects or shared textures.

**Tech Stack:** Blender 5.2.0 LTS (`bpy`, `bmesh`, `mathutils`, Cycles CPU bake), Python 3.11+, `numpy` (`foreach_get` / `foreach_set` pixel arrays).

**Spec:** `SPEC.md` and `specs/001-manual-mesh-assist/spec.md` (derived from `docs/intent/blender-manual-assist-addon.md`).

## Global Constraints

- Target runtime and verification baseline is strictly **Blender 5.2.0 LTS** (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe --background --python ...`).
- Preserve v0.1.0 contracts: `manual.copy_mesh`, `manual.split_faces`, and `tests/smoke.py` must pass unmodified.
- Use relative imports inside `addon/` only; no external third-party packages.
- Do not unconditionally assign `mat.use_nodes = True` when `mat.node_tree is not None` (avoids Blender 5.2 `DeprecationWarning`).
- Out of scope (strictly forbidden): full auto-retopology, rigging/weights/animation, automatic hair separation, external paint tool integration, engine-specific export automation.

## Review Focus

- **Shared image corruption before localizing:** Painting or filling solid color while an image is shared with the original object (`image.users > 1` or shared with non-work object) must cancel with `CANCELLED`, never modify original pixels.
- **Hidden source object during bake:** Because `manual.copy_mesh` hides the original object (`hide_set(True)`), `manual.bake_base_color` must temporarily unhide source (`hide_set`, `hide_viewport`, `hide_render`) and restore exact visibility, render engine, and selection in `try...finally`.
- **Checker toggle restoring empty material slots:** `manual.toggle_uv_checker` must preserve empty material slots (`None`) when toggling back off.
- **Split parts losing work flag:** `manual.split_faces` separates selected faces into new objects via `bpy.ops.mesh.separate(type='SELECTED')`; newly created part objects must retain `manual_work = True`.
- **UV-less or image-less inputs:** `manual.select_by_color` without an active UV/BaseColor image and `manual.bake_base_color` without a target UV layer must fail safely with `{'CANCELLED'}` instead of throwing uncaught exceptions.

---

### Task 1: Shared Properties (`addon/properties.py`)
**Files:** Create `addon/properties.py`
**Produces:** `ManualAssistSettings`, `Scene.manual_assist`, `register()`, `unregister()`

### Task 2: Prep / Split / Retopo (`TASK-01`, Codex)
**Files:** Create `tests/test_prep_split_retopo.py`, `addon/ops_prep.py`, `addon/ops_split.py`, `addon/ops_retopo.py`
**Consumes:** `Scene.manual_assist` (`merge_distance`, `color_tolerance`, `color_connected_only`, `retopo_use_mirror`)
**Produces:** `inspect_mesh_stats`, `manual.copy_mesh`, `manual.cleanup_mesh`, `manual.select_non_manifold`, `manual.split_faces`, `manual.select_by_color`, `manual.start_retopo`, `manual.select_non_quads`, `manual.finish_retopo`

### Task 3: UV / Bake / Material (`TASK-02`, Claude slice / Antigravity execution)
**Files:** Create `tests/test_uv_bake_material.py`, `addon/ops_uv.py`, `addon/ops_bake.py`, `addon/ops_material.py`
**Consumes:** `Scene.manual_assist` (`seam_angle_deg`, `uv_margin`, `bake_source`, `bake_resolution`, `bake_margin`, `bake_cage_extrusion`, `bake_max_ray_distance`, `fill_color`, `fill_bleed_px`)
**Produces:** `manual.mark_seam_by_angle`, `manual.unwrap_clean`, `manual.toggle_uv_checker`, `manual.bake_base_color`, `manual.make_material_local`, `manual.clear_normal_link`, `manual.fill_faces_solid_color`, `manual.enter_texture_paint`

### Task 4: UI Integration, E2E Pipeline & Extension Build
**Files:** Create `addon/ui_panel.py`, `tests/test_integration_pipeline.py`; Modify `addon/__init__.py`, `addon/blender_manifest.toml`
**Verification:** Run `smoke.py`, `test_prep_split_retopo.py`, `test_uv_bake_material.py`, `test_integration_pipeline.py`, build `manual_mesh_assist-0.2.0.zip`, and verify ZIP load.

### Task 5: Independent Code Review (`TASK-03`, Codex)
**Files:** Read-only review by Codex + fix any valid defects with TDD and re-verify full suite & ZIP.
