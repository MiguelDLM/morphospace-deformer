"""Morphospace Deformer — continuous PC-score mesh deformation.

Imports a mean mesh plus a per-PC deformation basis (exported from R) and
exposes one slider per principal component. Because the underlying TPS warp is
linear in the PC scores, moving the sliders reproduces any point in the
morphospace exactly, as a native Blender shape-key blend.

Also provides a Grid Explorer: pick a pair of PCs and a grid size, then click a
cell to snap those two scores to the centre of that sub-region of the
morphospace, leaving all other PC scores untouched.
"""

import json
import os

import bpy
from bpy.props import EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .core import loader, shapekeys

_MARK = "morphospace_pca"      # custom-prop flag on managed objects
_META = "morphospace_meta"     # custom-prop JSON with per-PC metadata


# --------------------------------------------------------------------------- #
# Metadata helpers
# --------------------------------------------------------------------------- #
def _get_meta(obj):
    """Return the list of per-PC metadata records for a morphospace object."""
    if not obj or not obj.get(_MARK):
        return []
    try:
        return json.loads(obj.get(_META, "[]"))
    except (TypeError, json.JSONDecodeError):
        return []


def _meta_by_index(obj):
    """Map PC index -> metadata record."""
    return {rec["index"]: rec for rec in _get_meta(obj)}


def _key_name(index):
    return "PC%02d" % index


def _cell_of(score, lo, hi, n):
    """Grid cell (0..n-1) that `score` falls into over [lo, hi], or -1 if out."""
    if hi <= lo or n < 1 or score < lo or score > hi:
        return -1
    idx = int((score - lo) / ((hi - lo) / n))
    return min(idx, n - 1)          # clamp the closed upper boundary


# --------------------------------------------------------------------------- #
# Dynamic PC enum (cached to avoid Blender's dynamic-items GC pitfall)
# --------------------------------------------------------------------------- #
_ENUM_CACHE = [("0", "(import first)", "")]


def _pc_enum_items(self, context):
    global _ENUM_CACHE
    items = []
    for pc in _get_meta(context.active_object):
        items.append((str(pc["index"]),
                      "PC%d  (%.1f%%)" % (pc["index"], pc.get("variance_pct", 0.0)),
                      "Use PC%d as this grid axis" % pc["index"]))
    _ENUM_CACHE = items or [("0", "(import first)", "")]
    return _ENUM_CACHE


class MorphospaceSettings(bpy.types.PropertyGroup):
    grid_rows: IntProperty(name="Rows", default=3, min=1, max=25,
                           description="Number of grid rows (PC on the Y axis)")
    grid_cols: IntProperty(name="Cols", default=3, min=1, max=25,
                           description="Number of grid columns (PC on the X axis)")
    pc_x: EnumProperty(name="X", items=_pc_enum_items,
                       description="PC mapped to the horizontal grid axis")
    pc_y: EnumProperty(name="Y", items=_pc_enum_items,
                       description="PC mapped to the vertical grid axis")


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #
class MORPHO_OT_import(bpy.types.Operator, ImportHelper):
    """Import a morphospace.json and build the deformable mean mesh"""
    bl_idname = "morpho.import_morphospace"
    bl_label = "Import Morphospace"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        folder = os.path.dirname(self.filepath)
        try:
            meta = loader.read_json(self.filepath)
            mean_v, mean_f = loader.read_ply(os.path.join(folder, meta["mean_mesh"]))
        except Exception as exc:                       # noqa: BLE001
            self.report({"ERROR"}, "Failed to load mean mesh: %s" % exc)
            return {"CANCELLED"}

        obj = shapekeys.build_base_object("Morphospace", mean_v, mean_f, context)
        obj[_MARK] = True

        records = []
        for pc in meta.get("pcs", []):
            try:
                v, _ = loader.read_ply(os.path.join(folder, pc["file"]))
            except Exception as exc:                   # noqa: BLE001
                self.report({"ERROR"}, "%s: %s" % (pc["file"], exc))
                continue
            if len(v) != len(mean_v):
                self.report({"ERROR"},
                            "%s vertex count %d != mean %d (topology mismatch)"
                            % (pc["file"], len(v), len(mean_v)))
                continue
            span = max(abs(pc.get("score_min", -1.0)),
                       abs(pc.get("score_max", 1.0))) * 1.5
            shapekeys.add_pc_shape_key(obj, _key_name(pc["index"]), v, -span, span)
            records.append({
                "key": _key_name(pc["index"]),
                "index": pc["index"],
                "variance_pct": pc.get("variance_pct", 0.0),
                "sd": pc.get("sd", 1.0) or 1.0,
                "score_min": pc.get("score_min", 0.0),
                "score_max": pc.get("score_max", 0.0),
            })

        obj[_META] = json.dumps(records)
        context.view_layer.objects.active = obj
        obj.select_set(True)

        # Sensible default grid axes: PC1 (X) vs PC2 (Y)
        st = context.scene.morphospace
        try:
            if records:
                st.pc_x = str(records[0]["index"])
            if len(records) >= 2:
                st.pc_y = str(records[1]["index"])
        except TypeError:
            pass

        self.report({"INFO"}, "Imported %d PC axes" % len(records))
        return {"FINISHED"}


# --------------------------------------------------------------------------- #
# Slider utilities
# --------------------------------------------------------------------------- #
class MORPHO_OT_reset(bpy.types.Operator):
    """Set every PC score back to zero (the mean shape)"""
    bl_idname = "morpho.reset_scores"
    bl_label = "Reset to Mean"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if obj and obj.data.shape_keys:
            for k in obj.data.shape_keys.key_blocks:
                if k.name != "Basis":
                    k.value = 0.0
        return {"FINISHED"}


class MORPHO_OT_bake(bpy.types.Operator):
    """Duplicate the current deformed shape into a new, independent mesh"""
    bl_idname = "morpho.bake"
    bl_label = "Bake Current Shape"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if not obj or not obj.get(_MARK):
            self.report({"ERROR"}, "Active object is not a morphospace mesh")
            return {"CANCELLED"}
        deps = context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(obj.evaluated_get(deps))
        new = bpy.data.objects.new(obj.name + "_baked", me)
        context.collection.objects.link(new)
        self.report({"INFO"}, "Baked shape to '%s'" % new.name)
        return {"FINISHED"}


# --------------------------------------------------------------------------- #
# Grid explorer
# --------------------------------------------------------------------------- #
class MORPHO_OT_set_grid_cell(bpy.types.Operator):
    """Snap the two chosen PC scores to the centre of this grid cell"""
    bl_idname = "morpho.set_grid_cell"
    bl_label = "Set Grid Cell"
    bl_options = {"REGISTER", "UNDO"}

    row: IntProperty()
    col: IntProperty()

    def execute(self, context):
        obj = context.active_object
        st = context.scene.morphospace
        meta = _meta_by_index(obj)
        try:
            px, py = int(st.pc_x), int(st.pc_y)
        except (TypeError, ValueError):
            return {"CANCELLED"}
        if px not in meta or py not in meta:
            self.report({"ERROR"}, "Invalid PC selection")
            return {"CANCELLED"}

        xr, yr = meta[px], meta[py]
        wx = (xr["score_max"] - xr["score_min"]) / max(st.grid_cols, 1)
        wy = (yr["score_max"] - yr["score_min"]) / max(st.grid_rows, 1)
        sx = xr["score_min"] + (self.col + 0.5) * wx
        sy = yr["score_min"] + (self.row + 0.5) * wy

        keys = obj.data.shape_keys.key_blocks
        keys[_key_name(px)].value = sx
        keys[_key_name(py)].value = sy
        self.report({"INFO"}, "PC%d=%.4f  PC%d=%.4f" % (px, sx, py, sy))
        return {"FINISHED"}


# --------------------------------------------------------------------------- #
# UI panels
# --------------------------------------------------------------------------- #
class MORPHO_PT_panel(bpy.types.Panel):
    bl_idname = "MORPHO_PT_panel"
    bl_label = "Morphospace Deformer"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Morphospace"

    def draw(self, context):
        layout = self.layout
        layout.operator("morpho.import_morphospace", icon="IMPORT")

        obj = context.active_object
        if not obj or not obj.get(_MARK) or obj.data.shape_keys is None:
            layout.label(text="Select a morphospace object", icon="INFO")
            return

        keys = obj.data.shape_keys.key_blocks
        col = layout.column(align=True)
        for pc in _get_meta(obj):
            k = keys.get(pc["key"])
            if k is None:
                continue
            box = col.box()
            box.prop(k, "value", slider=True,
                     text="PC%d  (%.1f%% var)" % (pc["index"], pc["variance_pct"]))
            sd = pc["sd"] or 1.0
            box.label(text="raw score %.4f    |    %.2f SD" % (k.value, k.value / sd))

        row = layout.row(align=True)
        row.operator("morpho.reset_scores", icon="LOOP_BACK")
        row.operator("morpho.bake", icon="MESH_DATA")


class MORPHO_PT_grid(bpy.types.Panel):
    bl_label = "Grid Explorer"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Morphospace"
    bl_parent_id = "MORPHO_PT_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or not obj.get(_MARK) or obj.data.shape_keys is None:
            layout.label(text="Import a morphospace first", icon="INFO")
            return

        st = context.scene.morphospace
        meta = _meta_by_index(obj)

        c = layout.column(align=True)
        c.prop(st, "pc_x")
        c.prop(st, "pc_y")
        r = layout.row(align=True)
        r.prop(st, "grid_rows")
        r.prop(st, "grid_cols")

        try:
            px, py = int(st.pc_x), int(st.pc_y)
        except (TypeError, ValueError):
            layout.label(text="Select two PCs", icon="INFO")
            return
        if px == py:
            layout.label(text="Choose two different PCs", icon="ERROR")
            return
        if px not in meta or py not in meta:
            layout.label(text="Invalid PC selection", icon="ERROR")
            return

        keys = obj.data.shape_keys.key_blocks
        kx, ky = keys.get(_key_name(px)), keys.get(_key_name(py))
        xr, yr = meta[px], meta[py]
        cur_cx = _cell_of(kx.value, xr["score_min"], xr["score_max"], st.grid_cols)
        cur_cy = _cell_of(ky.value, yr["score_min"], yr["score_max"], st.grid_rows)

        # Grid: top row = highest PC_y (like a standard morphospace plot).
        layout.label(text="click a cell → centre of that sub-region")
        grid = layout.column(align=True)
        for i in range(st.grid_rows):
            ycell = st.grid_rows - 1 - i
            brow = grid.row(align=True)
            brow.scale_y = 1.15
            for col_i in range(st.grid_cols):
                op = brow.operator("morpho.set_grid_cell", text="",
                                   depress=(col_i == cur_cx and ycell == cur_cy))
                op.row = ycell
                op.col = col_i

        info = layout.column(align=True)
        info.label(text="X: PC%d      Y: PC%d" % (px, py))
        if cur_cx >= 0 and cur_cy >= 0:
            info.label(text="cell  col %d, row %d" % (cur_cx, cur_cy))


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
_classes = (
    MorphospaceSettings,
    MORPHO_OT_import,
    MORPHO_OT_reset,
    MORPHO_OT_bake,
    MORPHO_OT_set_grid_cell,
    MORPHO_PT_panel,
    MORPHO_PT_grid,
)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.morphospace = PointerProperty(type=MorphospaceSettings)


def unregister():
    del bpy.types.Scene.morphospace
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
