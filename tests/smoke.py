import bpy, sys, pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
assert bpy.app.version == (5, 2, 0), bpy.app.version_string
import addon
addon.register()
c=bpy.context
o=c.object
def uv(obj, face):
    layer = obj.data.uv_layers.active.data
    return tuple(tuple(layer[i].uv) for i in face.loop_indices)

original = [uv(o, f) for f in o.data.polygons]
assert bpy.ops.manual.copy_mesh()=={'FINISHED'}
w=c.object
assert w.data!=o.data
for p in w.data.polygons: p.select=False
for e in w.data.edges: e.select=False
for v in w.data.vertices: v.select=False
c.tool_settings.mesh_select_mode=(False,False,True)
w.data.polygons[0].select=True
bpy.ops.object.mode_set(mode='EDIT')
assert bpy.ops.manual.split_faces()=={'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert len(o.data.polygons)==6 and len(w.data.polygons)==5
assert any(x.type=='MESH' and len(x.data.polygons)==1 and x.data.uv_layers for x in c.scene.objects)
part = next(x for x in c.scene.objects if x.type=="MESH" and len(x.data.polygons)==1)
assert uv(part, part.data.polygons[0]) == original[0]
assert [uv(o, f) for f in o.data.polygons] == original
assert sorted(uv(w, f) for f in w.data.polygons) == sorted(original[1:])
addon.unregister()
print('PASS')

