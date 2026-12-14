"""Rebuild every part with trimesh + manifold3d (no Fusion) and check it.
Run from this folder: python3 build_check.py  ->  STLs in ../stl/{shared,full,lite}.
Parts are modelled Y-up; the STLs are saved Z-up (what slicers expect), flat on the
bed and centred, so they open in print orientation with no rotating."""
import math, os, time, numpy as np, trimesh
STL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'stl')

# Parts printed attached to another part: their STL keeps that part's position, so the
# two files load lined up (in the slicer, as one object with two filaments).
ATTACHED = {'display-light-tunnel': 'display-cover'}
MOVES = {}


def stl_folder(name):
    """Which stl/ subfolder a part lives in: shared (both builds), lite or full."""
    if name in ('shield-louver', 'shield-cap', 'display-tray', 'display-cover', 'display-light-tunnel'):
        return 'shared'
    return 'lite' if name.startswith(('lite-', 'solar-')) else 'full'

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
    move = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
    if name in ATTACHED:            # printed as one piece with another part: same move
        move = MOVES[ATTACHED[name]]
    MOVES[name] = move
    z_up.apply_translation(move)
    os.makedirs(os.path.join(STL, stl_folder(name)), exist_ok=True)
    z_up.export(os.path.join(STL, stl_folder(name), f'{name}.stl'))
