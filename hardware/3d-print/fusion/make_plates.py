"""Arrange the STLs into ready-to-print plates (3MF) for a 256 x 256 mm bed
(Bambu X1, P1, A1). Run from this folder after build_check.py has written ../stl:
plates go to ../plates/full or ../plates/lite by name.

    python3 make_plates.py

Checks every plate: parts inside the bed with a 10 mm margin, at least 3 mm apart.
"""
import os
import sys

import numpy as np
import trimesh

HERE = os.path.dirname(os.path.abspath(__file__))
STL = os.path.join(HERE, '..', 'stl')
OUT = os.path.join(HERE, '..', 'plates')
BED, MARGIN, GAP = 256.0, 10.0, 3.0

def stl_folder(name):
    """Which stl/ subfolder a part lives in: shared (both builds), lite or full."""
    if name in ('shield-louver', 'shield-cap', 'display-tray', 'display-cover'):
        return 'shared'
    return 'lite' if name.startswith(('lite-', 'solar-')) else 'full'

C = BED / 2

# name: [(part, x, y, rotation degrees)], x/y = centre of the part's outline on the bed
PLATES = {
    # Full station
    'full-plate-1-louvers-white': [('shield-louver', C - 56, C - 56, 0), ('shield-louver', C + 56, C - 56, 0),
                                   ('shield-louver', C - 56, C + 56, 0), ('shield-louver', C + 56, C + 56, 0)],
    'full-plate-2-louvers-base-white': [('shield-louver', C - 56, C + 56, 0), ('shield-louver', C + 56, C + 56, 0),
                                        ('shield-base', C, C - 56, 0)],
    'full-plate-3-cap-adapter-white': [('shield-cap', C - 58, C, 0), ('anemometer-adapter', C + 62, C, 0)],
    'full-plate-4-mounts-black': [('box-bracket', C - 39, C, 0), ('display-tray', C + 83, C + 52, 90),
                                  ('mast-wedge', C + 54.8, C - 45, 0), ('mast-wedge', C + 80.4, C - 45, 0),
                                  ('mast-wedge', C + 106, C - 45, 0)],
    # clear PETG: the cover for the indoor display (fits the Lite's display too)
    'full-plate-5-display-cover-clear': [('display-cover', C, C, 0)],
    # Lite station
    'lite-plate-1-louvers-white': [('shield-louver', C - 56, C - 56, 0), ('shield-louver', C + 56, C - 56, 0),
                                   ('shield-louver', C - 56, C + 56, 0), ('shield-louver', C + 56, C + 56, 0)],
    'lite-plate-2-cap-base-white': [('shield-cap', C - 57, C, 0), ('lite-base', C + 57, C, 0)],
    'lite-plate-3-pod-mount-black': [('lite-pod', C - 30, C, 0), ('solar-mount', C + 85, C, 0)],
    # pole option: print this plate instead of plate 3
    'lite-plate-3-pole-pod-mount-black': [('lite-pod-pole', C - 45, C, 0), ('solar-mount-pole', C + 70, C - 20, 0),
                                          ('lite-box-mount-pole', C + 70, C + 70, 0)],
}


def place(part, x, y, rot):
    m = trimesh.load(os.path.join(STL, stl_folder(part), part + '.stl'))
    if rot:
        m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rot), (0, 0, 1)))
    lo, hi = m.bounds
    off = (x - (lo[0] + hi[0]) / 2, y - (lo[1] + hi[1]) / 2, -lo[2])
    m.apply_translation(off)
    return m, off


def main():
    os.makedirs(OUT, exist_ok=True)
    ok = True
    for name, items in PLATES.items():
        # (part, x, y, rotation), or (part, other part) for a part printed attached to
        # another: its STL is already in that part's coordinates, so it gets the same move
        meshes, moved, own = [], {}, []
        for it in items:
            if len(it) == 2:
                p, parent = it
                m = trimesh.load(os.path.join(STL, stl_folder(p), p + '.stl'))
                m.apply_translation(moved[parent])
            else:
                p, x, y, r = it
                m, moved[p] = place(p, x, y, r)
                own.append(m)
            meshes.append((p, m))
        outlines = [trimesh.path.polygons.projected(m, normal=(0, 0, 1)) for m in own]
        lo = np.min([m.bounds[0] for _, m in meshes], axis=0)
        hi = np.max([m.bounds[1] for _, m in meshes], axis=0)
        gaps = [a.distance(b) for i, a in enumerate(outlines) for b in outlines[i + 1:]]
        gap = min(gaps) if gaps else float('inf')
        inside = lo[0] >= MARGIN and lo[1] >= MARGIN and hi[0] <= BED - MARGIN and hi[1] <= BED - MARGIN
        good = inside and gap >= GAP
        ok &= good
        sc = trimesh.Scene()
        for i, (p, m) in enumerate(meshes):
            sc.add_geometry(m, node_name=f'{p}-{i + 1}', geom_name=f'{p}-{i + 1}')
        os.makedirs(os.path.join(OUT, name.split('-')[0]), exist_ok=True)
        sc.export(os.path.join(OUT, name.split('-')[0], name + '.3mf'))
        print(f"{'ok ' if good else 'BAD'} {name:34} x {lo[0]:5.1f}-{hi[0]:5.1f}  y {lo[1]:5.1f}-{hi[1]:5.1f}  "
              f"min gap {gap:5.1f} mm  ({len(meshes)} parts)")
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
