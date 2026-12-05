"""Rebuild every part with trimesh + manifold3d (no Fusion) and check it.
Run from this folder: python3 build_check.py  ->  STLs in ./stl.
Parts are modelled Y-up; the STLs are saved Z-up (what slicers expect), flat on the
bed and centred, so they open in print orientation with no rotating."""
import math, os, time, numpy as np, trimesh
os.makedirs('stl', exist_ok=True)
import backend_trimesh as be
src = open('parts_v2.py').read()
G = {}
G.update({k: getattr(be, k) for k in ('box', 'cyl', 'U', 'D', 'I', 'xform')})
exec(src, G)
exec(open('parts_lite.py').read(), G)
out = {}
for name, fn, n in G['PARTS'] + G['LITE_PARTS']:
    t = time.time()
    m = fn()
    out[name] = m
    b = m.bounds
    ext = b[1] - b[0]
    # overhang: faces whose normal points down more than 45 deg (y is up), not on the bed
    fn_ = m.face_normals
    cen = m.triangles_center
    down = fn_[:, 1] < -math.sin(math.radians(47))
    onbed = cen[:, 1] < b[0][1] + 0.05
    flat = fn_[:, 1] < -0.999
    over = down & ~onbed
    area_over = m.area_faces[over].sum()
    area_flat = m.area_faces[over & flat].sum()
    print(f"{name:20s} ext {np.round(ext,1)} vol {m.volume/1000:6.1f} cm3 wt {m.is_watertight} miny {b[0][1]:.2f} "
          f"overhang>45: {area_over:7.1f} mm2 (flat bridges {area_flat:7.1f})  {time.time()-t:.1f}s")
    z_up = m.copy()
    z_up.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (1, 0, 0)))  # +Y -> +Z
    lo, hi = z_up.bounds
    z_up.apply_translation((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]))
    z_up.export(f'stl/{name}.stl')
