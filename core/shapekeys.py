"""Blender mesh + shape-key construction for the Morphospace Deformer.

Each PC axis becomes one relative shape key whose target is the mean mesh
warped to +1.0 unit score along that PC. Blender's native relative shape-key
evaluation then computes, exactly:

    shape = mean + sum_i (value_i * (pc_i - mean))

where value_i is the shape-key value = the PC score. This is exact (not an
approximation) because the TPS warp is linear in the PC scores.
"""

import bpy
import numpy as np


def build_base_object(name, verts, faces, context):
    """Create a mesh object from vertices (Nx3) and triangles (Mx3), fast path."""
    verts = np.ascontiguousarray(verts, dtype=np.float32)
    faces = np.ascontiguousarray(faces, dtype=np.int32)
    n_v, n_f = len(verts), len(faces)

    me = bpy.data.meshes.new(name)
    me.vertices.add(n_v)
    me.vertices.foreach_set("co", verts.ravel())
    me.loops.add(n_f * 3)
    me.loops.foreach_set("vertex_index", faces.ravel())
    me.polygons.add(n_f)
    me.polygons.foreach_set("loop_start", np.arange(0, n_f * 3, 3, dtype=np.int32))
    me.polygons.foreach_set("loop_total", np.full(n_f, 3, dtype=np.int32))
    me.update(calc_edges=True)
    me.validate(verbose=False)

    obj = bpy.data.objects.new(name, me)
    context.collection.objects.link(obj)
    return obj


def add_pc_shape_key(obj, name, verts, slider_min, slider_max):
    """Add a relative shape key holding the PC-axis target positions."""
    if obj.data.shape_keys is None:
        basis = obj.shape_key_add(name="Basis", from_mix=False)
        basis.interpolation = "KEY_LINEAR"
    obj.data.shape_keys.use_relative = True

    sk = obj.shape_key_add(name=name, from_mix=False)
    sk.interpolation = "KEY_LINEAR"
    sk.data.foreach_set("co", np.ascontiguousarray(verts, dtype=np.float32).ravel())
    sk.slider_min = float(slider_min)
    sk.slider_max = float(slider_max)
    sk.value = 0.0
    return sk
