"""Mesh / metadata loading for the Morphospace Deformer add-on.

Pure numpy (bundled with Blender). PLY is used deliberately instead of STL
because it preserves the explicit vertex list and therefore vertex ORDER,
which is what makes the per-vertex PC basis line up across all meshes.
"""

import json
import struct
import numpy as np

_NPTYPE = {
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
    "uchar": "u1", "uint8": "u1", "char": "i1", "int8": "i1",
    "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
    "short": "i2", "ushort": "u2",
}


def read_ply(path):
    """Read a binary/ASCII PLY. Returns (vertices Nx3 float64, faces Mx3 int64).

    Only x, y, z are extracted from the vertex element; extra properties
    (normals, colors) are skipped. Polygons are triangulated with a fan.
    """
    with open(path, "rb") as f:
        header = b""
        while b"end_header" not in header:
            line = f.readline()
            if not line:
                raise ValueError("Not a valid PLY (no end_header): %s" % path)
            header += line
        htxt = header.decode("latin1")
        is_ascii = "format ascii" in htxt
        end = "<" if "binary_little_endian" in htxt else ">"

        n_v = n_f = 0
        v_types, cur = [], None
        for l in htxt.splitlines():
            tok = l.split()
            if not tok:
                continue
            if tok[0] == "element":
                cur = tok[1]
                if tok[1] == "vertex":
                    n_v = int(tok[2])
                elif tok[1] == "face":
                    n_f = int(tok[2])
            elif tok[0] == "property" and cur == "vertex":
                v_types.append(tok[1])

        if is_ascii:
            verts = np.empty((n_v, 3))
            for i in range(n_v):
                verts[i] = [float(x) for x in f.readline().split()[:3]]
            tris = []
            for _ in range(n_f):
                p = f.readline().split()
                fc = [int(x) for x in p[1:1 + int(p[0])]]
                for k in range(1, len(fc) - 1):
                    tris.append((fc[0], fc[k], fc[k + 1]))
            return verts, np.asarray(tris, dtype=np.int64)

        vdt = np.dtype([(f"p{i}", end + _NPTYPE[t]) for i, t in enumerate(v_types)])
        rec = np.frombuffer(f.read(n_v * vdt.itemsize), dtype=vdt, count=n_v)
        verts = np.stack([rec["p0"], rec["p1"], rec["p2"]], axis=1).astype(np.float64)

        rest = f.read()
        fdt = np.dtype([("c", "u1"), ("v", end + "3i4")])
        if n_f and len(rest) >= n_f * fdt.itemsize:
            recf = np.frombuffer(rest, dtype=fdt, count=n_f)
            if np.all(recf["c"] == 3):
                return verts, recf["v"].astype(np.int64)
        # fallback: variable-length polygon list
        off, tris = 0, []
        for _ in range(n_f):
            cnt = rest[off]
            off += 1
            fc = struct.unpack_from(end + "%di" % cnt, rest, off)
            off += 4 * cnt
            for k in range(1, cnt - 1):
                tris.append((fc[0], fc[k], fc[k + 1]))
        return verts, np.asarray(tris, dtype=np.int64)


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
