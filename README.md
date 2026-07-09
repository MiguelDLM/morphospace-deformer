# Morphospace Deformer

A Blender 5.0+ extension for **continuous, PC-score–driven deformation** of a
mesh derived from geometric morphometrics. Load a mean shape and a per–principal
component (PC) deformation basis exported from R, then drive one slider per PC to
move continuously through the morphospace — the mean shape, any observed shape,
or extrapolations beyond the data cloud.

---

## 1. How it works — TPS is linear in PC scores

In a landmark-based morphometric analysis, any shape is reconstructed from the
principal components as

```
landmarks(scores) = mean_landmarks + Σ score_i · PC_i
```

To carry that deformation from the sparse landmarks to a full surface mesh, a
**thin-plate spline (TPS)** warp is used. For a *fixed* source configuration
(the mean), the TPS warp is a **linear** function of the target landmark
positions, and the target landmarks are themselves linear in the scores.
Composing the two steps,

```
mesh_vertex(scores) = mean_vertex + Σ score_i · D_i
```

is **exactly linear** in the PC scores (verified to numerical precision, residual
~1e-8). Here `D_i` is the per-vertex displacement of PC *i* at unit score.

The consequence is what makes this add-on simple and fast: **Blender never runs a
TPS solver.** It only performs the linear combination above — which is precisely
what native Blender **relative shape keys** do. Each PC becomes one shape key
whose *value* is the PC score. All the heavy morphometric computation happens
once, in R; Blender just blends.

---

## 2. The full pipeline: from landmarks to Blender

The add-on is the last stage of a workflow that starts from raw landmark data.
The R side (see `R-code.qmd` in the project) does everything up to the export;
Blender does the interactive deformation.

### In R

1. **Import landmarks.** Read the digitized landmark/semilandmark files
   (`.pts`) for every specimen into a single array
   (`landmarks × coordinates × specimens`).
2. **Build and slide semilandmarks.** Resample the curves to a fixed number of
   points and slide the semilandmarks (`Morpho::slider2d`) to minimize bending
   energy, so landmarks are geometrically homologous across specimens.
3. **Generalized Procrustes Analysis (GPA).** `geomorph::gpagen()` removes
   position, scale, and rotation, yielding aligned Procrustes coordinates
   (`proc$coords`).
4. **Principal Component Analysis.** `geomorph::gm.prcomp(proc$coords)` gives the
   PC axes (`$rotation`), the scores (`$x`), and the eigenvalues (`$d`). These
   PCs are the axes of shape variation the sliders will drive.
5. **Build the mean mesh.** Pick the specimen closest to the consensus
   (`findMeanSpec`), then warp its real surface mesh onto the mean shape with
   `warpRefMesh()`. Export it as **`_mean_ref.ply`**. This mesh defines the
   topology and, crucially, the **vertex order** shared by everything downstream.
6. **Export the PC deformation basis.** For each PC *i*, warp the mean mesh to
   `+1.0` unit score along that axis
   (`tps3d(ref_mesh, mean_shape, mean_shape + PC_i)`) and export it as
   **`pcNN.ply`**. Because the warp is linear, one mesh per PC at unit score is a
   complete, exact basis.
7. **Write the manifest.** Export **`morphospace.json`** with the mean-mesh name,
   the number of PCs, and per-PC metadata (variance %, score standard deviation,
   observed score range). This drives the slider labels and default ranges.

Steps 5–7 are the `export pc basis` chunk in `R-code.qmd`.

### In Blender

8. **Import** `morphospace.json` (the add-on reads the sibling `.ply` files).
9. **Deform** by moving the PC sliders; optionally **bake** a chosen shape to a
   standalone mesh.

---

## 3. Expected folder structure

Point the importer at the `morphospace.json`; all mesh files must sit **next to
it in the same folder**:

```
morphospace_grid/            ← the export folder (any name)
├── morphospace.json         ← manifest (you select this on import)
├── _mean_ref.ply            ← mean mesh (Basis shape key)
├── pc01.ply                 ← PC1 at +1.0 unit score  → shape key "PC01"
├── pc02.ply                 ← PC2 at +1.0 unit score  → shape key "PC02"
├── pc03.ply
├── pc04.ply
└── pc05.ply                 ← as many PCs as exported
```

- File **names** are read from `morphospace.json` (`mean_mesh` and each `file`),
  so they can differ from the convention above as long as the JSON matches.
- The number of `pcNN.ply` files is arbitrary — the panel builds one slider per
  entry in the manifest.
- Everything must be **PLY** (see §6).

---

## 4. `morphospace.json` format

```json
{
  "mean_mesh": "_mean_ref.ply",
  "n_pc": 5,
  "pcs": [
    { "index": 1, "file": "pc01.ply", "variance_pct": 26.4,
      "sd": 0.083, "score_min": -0.124, "score_max": 0.201 },
    { "index": 2, "file": "pc02.ply", "variance_pct": 13.9,
      "sd": 0.061, "score_min": -0.118, "score_max": 0.121 }
  ]
}
```

| Field | Meaning |
| --- | --- |
| `mean_mesh` | filename of the mean/basis mesh |
| `n_pc` | number of PC axes (informational) |
| `pcs[].index` | 1-based PC number (used in the slider label) |
| `pcs[].file` | filename of that PC's unit-score mesh |
| `pcs[].variance_pct` | share of total shape variance, shown on the slider |
| `pcs[].sd` | standard deviation of the PC scores; used for the SD read-out |
| `pcs[].score_min` / `score_max` | observed score range; sets the default slider limits (padded 1.5×) |

Only `mean_mesh` and each `pcs[].file` are strictly required; the rest tune the
labels and slider ranges and fall back to sensible defaults if missing.

---

## 5. Using the add-on

1. `N-panel → Morphospace → Import Morphospace`, then select `morphospace.json`.
   The add-on builds a **"Morphospace"** object with a `Basis` shape key (the
   mean) plus one shape key per PC.
2. Move the **PC sliders**. Each slider is the **raw PC score** (unit-score
   basis: a value of `1.0` equals one unit along that PC's eigenvector). Below
   each slider the panel reports:
   - the same value in **standard deviations** (`score / SD`), and
   - the PC's **% of total variance**.
3. **Reset to Mean** zeroes every score. **Bake Current Shape** freezes the
   current deformation into a new, independent mesh you can export or edit.

Multiple PCs combine additively and exactly: setting PC1 and PC2 places the mesh
at that `(score1, score2)` point in the morphospace, and so on for higher PCs.

---

## 6. Grid Explorer

The **Grid Explorer** sub-panel (below the sliders) reproduces the classic
"morphospace grid" analysis interactively. Instead of dragging sliders, you
divide a 2-D slice of the morphospace into a grid of cells and jump to the
**centre of any cell** with a single click.

1. **Pick the two axes.** Choose which PC drives the horizontal axis (**X**) and
   which drives the vertical axis (**Y**) — e.g. `PC1 × PC2`, `PC2 × PC3`, etc.
2. **Set the grid size.** Choose the number of **Rows** (subdivisions of the Y
   PC) and **Cols** (subdivisions of the X PC): `3 × 3`, `4 × 5`, and so on — any
   size up to 25 × 25.
3. **Click a cell.** The two chosen PC scores snap to the **centre of that cell's
   sub-region**; the cell you are currently in is highlighted. **All other PC
   scores keep their current values** — so you can fix PC3…PCn with the sliders
   and explore the PC1×PC2 plane, then switch to PC2×PC3, and so on.

The grid spans each PC's **observed score range** (`score_min…score_max` from the
manifest). Cell centres are the midpoints of the equal subdivisions of that
range, so a cell reports the *average* shape of that portion of the morphospace —
exactly like sampling a grid node in the R analysis. The top row corresponds to
the highest Y score, matching a standard morphospace plot.

You can combine both tools freely: use the Grid Explorer to land on a cell, then
nudge individual sliders for fine adjustments, then **Bake** the result.

---

## 7. Requirement: identical vertex order (PLY, not STL)

Shape keys map their targets to the base mesh **by vertex index**, so every
`pcNN.ply` must have the same vertex **count and order** as `_mean_ref.ply`.

This is why the pipeline uses **PLY and never STL**: an STL is a triangle soup
with no vertex list, so importing one re-derives and reorders the vertices, which
would scramble the PC correspondence. Every mesh exported by the R pipeline
shares vertex order because they are all TPS warps of the same reference mesh.
The importer checks vertex counts and refuses any file that does not match.

---

## 8. Installation

1. Zip the `morphospace_deformer/` folder, or use
   *Edit → Preferences → Get Extensions → Install from Disk*.
2. Enable **Morphospace Deformer**.
3. Requires Blender **5.0+**. No external dependencies — numpy ships with Blender.

---

## 9. Limitations

- The linear model is exact only while the source (mean) configuration is fixed;
  this is a morphometric deformer, not a general free-form warp tool.
- The meshes are in the **R / Procrustes coordinate frame**. Apply any
  orientation you need as an ordinary object transform in Blender.
- Large extrapolations (scores well beyond the observed range) can self-intersect
  or look unnatural, as with any shape-space extrapolation. Default slider limits
  pad the observed range by 1.5×; go further at your own discretion.

---

## License

GPL-3.0-or-later.
# morphospace-deformer
