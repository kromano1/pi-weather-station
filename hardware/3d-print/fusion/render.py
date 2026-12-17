"""Render every part and assembly picture in docs/images/print, without Fusion.

    pip install trimesh manifold3d pyrender pillow     # plus an EGL driver (Mesa: libegl1)
    python3 render.py                    # all pictures
    python3 render.py lite-pod assembled # just these

Builds the parts from parts_v2.py and parts_lite.py with the trimesh backend, so the
pictures always match the STLs. Each picture renders in its own process (pyrender's
EGL context doesn't survive a second renderer).
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'docs', 'images', 'print'))

# Colours: shield white-ish blue, roof orange, mounts salmon, wedges violet,
# Lite pod slate, stand-ins (pole, box, wall) grey-green.
C = {
    'shield-louver': (0.55, 0.80, 0.90), 'shield-cap': (0.95, 0.52, 0.35),
    'shield-base': (0.93, 0.66, 0.30), 'box-bracket': (0.92, 0.62, 0.52),
    'mast-wedge': (0.72, 0.50, 0.85), 'anemometer-adapter': (0.93, 0.66, 0.30),
    'display-tray': (0.55, 0.75, 0.55), 'display-cover': (0.72, 0.88, 0.95), 'lite-base': (0.93, 0.66, 0.30),
    'lite-pod': (0.55, 0.60, 0.70), 'solar-mount': (0.92, 0.62, 0.52),
    'lite-pod-pole': (0.55, 0.60, 0.70), 'solar-mount-pole': (0.92, 0.62, 0.52),
    'lite-box-mount-pole': (0.55, 0.60, 0.70),
    'pole': (0.62, 0.64, 0.66),
    'panel': (0.20, 0.24, 0.32), 'stake': (0.15, 0.15, 0.17), 'stand-in': (0.70, 0.80, 0.55),
}


def part_constants():
    """The cover and tray sizes from parts_v2.py (it can't be imported alone: the build
    scripts give it the geometry functions), so the fitted-cover picture follows them."""
    import re
    ns = {}
    with open(os.path.join(HERE, 'parts_v2.py')) as f:
        for line in f:
            if re.match(r'(COVER_CEIL|COVER_TOP_T|TRAY_OW, TRAY_OL, TRAY_TOP)\s*=', line):
                exec(line.split('#')[0], ns)
    return ns


def jobs():
    """name -> (items, camera). items: list of (part name or mesh key, 4x4 matrix)."""
    import numpy as np
    I4 = np.eye(4)

    def T(y, flip=False):
        M = np.eye(4)
        if flip:
            M[1, 1] = -1
            M[2, 2] = -1
        M[1, 3] = y
        return M

    J = {}
    for p in ('shield-louver', 'shield-cap', 'shield-base', 'box-bracket', 'mast-wedge',
              'anemometer-adapter', 'lite-base'):
        J[p] = ([(p, I4)], dict(az=-40, el=35))
    J['display-tray'] = ([('display-tray', I4)], dict(az=140, el=35))   # from the front-left: both openings
    J['display-cover'] = ([('display-cover', I4)], dict(az=200, el=62))  # as printed: top on the bed
    on = np.eye(4)                                                        # cover turned back over the tray
    k = part_constants()
    on[1, 1], on[2, 2], on[1, 3], on[2, 3] = -1, -1, k["COVER_CEIL"] + k["COVER_TOP_T"], k["TRAY_OL"]
    J['display-covered'] = ([('display-tray', I4), ('display-cover', on)], dict(az=150, el=30))
    J['lite-pod'] = ([('lite-pod', I4)], dict(az=-30, el=40))
    J['solar-mount'] = ([('solar-mount', I4)], dict(az=-40, el=30))
    J['lite-pod-back'] = ([('lite-pod', I4)], dict(az=150, el=25))
    J['lite-pod-pole'] = ([('lite-pod-pole', I4)], dict(az=150, el=30))
    J['solar-mount-pole'] = ([('solar-mount-pole', I4)], dict(az=-140, el=30))
    J['lite-box-mount-pole'] = ([('lite-box-mount-pole', I4)], dict(az=-35, el=25))
    J['lite-box-mount-pole-back'] = ([('lite-box-mount-pole', I4)], dict(az=145, el=25))
    # all full-station parts on a grid, print orientation
    row = []
    grid = (('shield-louver', 0, 0), ('shield-cap', 135, 0), ('shield-base', 300, 0),
            ('box-bracket', 0, 190), ('mast-wedge', 130, 175), ('anemometer-adapter', 230, 190),
            ('display-tray', 345, 190), ('display-cover', 345, 275))
    for p, gx, gz in grid:
        M = np.eye(4)
        M[0, 3], M[2, 3] = gx, gz
        row.append((p, M))
    J['all-parts'] = (row, dict(az=0, el=50, w=1600, h=1100))

    # full station, as placed in the Fusion assembly, with stand-ins
    full = [(name, np.array(M)) for name, M in FULL_INST] + [('mast', I4), ('box', I4)]
    J['assembled'] = (full, dict(target=(0, 180, -30), extent=1400, eye=(1, 0.45, 1), w=1000, h=1300))
    J['assembled-shield'] = (full, dict(target=(0, -70, -110), extent=420, eye=(1, 0.45, -0.4)))
    J['assembled-box'] = (full, dict(target=(0, -20, 10), extent=450, eye=(1, 0.5, 1)))
    J['assembled-anemometer'] = (full, dict(target=(0, 680, -26), extent=220, eye=(1, 0.8, 1)))
    J['assembled-behind'] = (full, dict(target=(0, -40, -60), extent=520, eye=(-1, 0.45, -1)))

    # Lite station
    lite = [('lite-pod', I4), ('lite-base', T(24.0))]
    y = 39.0
    for _ in range(4):
        lite.append(('shield-louver', T(y)))
        y += 21
    lite.append(('shield-cap', T(y + 23, True)))
    J['lite-assembled'] = (lite + [('wall', I4)], dict(az=-50, el=15, w=1000, h=1300))
    J['lite-assembled-back'] = (lite, dict(az=140, el=15, w=1000, h=1300))
    # Lite station with the solar panel on the same post, above and to the side
    sm = np.eye(4)
    sm[1, 3], sm[2, 3] = 360.0, -66.0          # mount plate back flush with the pod's (z = -72)
    J['lite-pole'] = ([('lite-pod-pole', I4)] + lite[1:] + [('solar-mount-pole', sm), ('stake', I4),
                       ('panel', I4), ('pole', I4)], dict(az=-35, el=18, w=1000, h=1500))
    J['lite-solar'] = (lite + [('solar-mount', sm), ('stake', I4), ('panel', I4), ('tall-post', I4)],
                       dict(az=-35, el=18, w=1000, h=1500))
    ex = [('lite-pod', I4), ('lite-base', T(85))]
    y = 85 + 15 + 40
    for _ in range(4):
        ex.append(('shield-louver', T(y)))
        y += 38
    ex.append(('shield-cap', T(y + 23 + 18, True)))
    J['lite-exploded'] = (ex, dict(az=-50, el=12, w=900, h=1500))
    return J


# Placement of each part in the full station (mm, from the Fusion assembly).
FULL_INST = [
    ('box-bracket', [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]),
] + [
    ('shield-louver', [[0, 0, -1, 0], [0, 1, 0, y], [1, 0, 0, -118.2], [0, 0, 0, 1]])
    for y in (-140.0, -119.0, -98.0, -77.0, -56.0, -35.0)
] + [
    ('shield-base', [[0, 0, -1, 0], [0, 1, 0, -155.0], [1, 0, 0, -118.2], [0, 0, 0, 1]]),
    ('shield-cap', [[0, 0, 1, 0], [0, -1, 0, 9.0], [1, 0, 0, -118.2], [0, 0, 0, 1]]),
    ('mast-wedge', [[1, 0, 0, 0], [0, 0.06237828615518053, 0.9980525784828885, -59.742412451361865],
                    [0, -0.9980525784828886, 0.06237828615518053, -46.32140077821012], [0, 0, 0, 1]]),
    ('mast-wedge', [[1, 0, 0, 0], [0, 0.06237828615518053, 0.9980525784828885, 60.257587548638135],
                    [0, -0.9980525784828886, 0.06237828615518053, -46.32140077821012], [0, 0, 0, 1]]),
    ('mast-wedge', [[0, -0.9980525784828886, 0.06237828615518053, -20.121400778210116],
                    [0, 0.06237828615518053, 0.9980525784828885, -129.74241245136187],
                    [-1, 0, 0, -26.200000000000003], [0, 0, 0, 1]]),
    ('anemometer-adapter', [[1, 0, 0, 0], [0, -1, 0, 706.0], [0, 0, -1, -26.2], [0, 0, 0, 1]]),
]


def build_meshes(names):
    import numpy as np
    import backend_trimesh as be
    G = {k: getattr(be, k) for k in ('box', 'cyl', 'U', 'D', 'I', 'xform')}
    exec(open(os.path.join(HERE, 'parts_v2.py')).read(), G)
    exec(open(os.path.join(HERE, 'parts_lite.py')).read(), G)
    fns = {n: f for n, f, _ in G['PARTS'] + G['LITE_PARTS']}
    ARM_L = G['ARM_L']
    out = {}
    for n in names:
        if n == 'mast':
            out[n] = be.cyl((0, -500, -26.2), (0, 700, -26.2), 19.2)
        elif n == 'box':
            out[n] = be.box((0, 0, 45), (160, 160, 90))
        elif n in ('panel', 'stake'):           # the light's own stake in the mount's 45-degree socket,
            p0, d = G['socket_axis']()          # and the 57681 panel (7 x 5 x 1 in) on its far end
            off = np.array((0.0, 360.0, -66.0))  # the mount's place in the lite-solar job
            a = np.array(p0) + np.array(d) * G['FLOOR_T'] + off
            top = np.array(p0) + np.array(d) * (G['FLOOR_T'] + G['STAKE_L']) + off
            if n == 'stake':
                out[n] = be.cyl(tuple(a), tuple(top), 8.9)
            else:
                # shown flat, turned back over the mount: its edge ~12 mm from the wall
                out[n] = be.box(tuple(top + (0, 30, -10)), (178, 127, 25), (0, 0, 1), (1, 0, 0))
        elif n == 'tall-post':                  # a 4x4 post behind the station and the panel
            out[n] = be.box((0, 170, -82), (89, 700, 20))
        elif n == 'pole':                       # a 42 mm (1.25 in mast) pole in both V-blocks
            out[n] = be.cyl((0, -150, -66 - 10 - 21 * 2 ** 0.5), (0, 800, -66 - 10 - 21 * 2 ** 0.5), 21)
        elif n == 'wall':                       # a fence board behind the Lite pod
            out[n] = be.box((0, 40, -82), (160, 400, 20))
        else:
            out[n] = fns[n]()
    return out


def render_one(name):
    os.environ['PYOPENGL_PLATFORM'] = 'egl'
    import numpy as np
    np.infty = np.inf                     # pyrender 0.1.45 still uses the old name
    import pyrender
    from PIL import Image, ImageChops

    items, cam = jobs()[name]
    meshes = build_meshes({n for n, _ in items})
    w, h = cam.get('w', 1200), cam.get('h', 1200)
    sc = pyrender.Scene(bg_color=[1.0, 1.0, 1.0, 1.0], ambient_light=[0.3, 0.3, 0.3])
    pts = []
    for n, M in items:
        m = meshes[n].copy()
        m.apply_transform(M)
        if n not in ('mast', 'box', 'wall'):
            pts.append(m.vertices)
        col = C.get(n, C['stand-in'])
        mat = pyrender.MetallicRoughnessMaterial(baseColorFactor=list(col) + [1.0],
                                                 metallicFactor=0.0, roughnessFactor=0.75)
        sc.add(pyrender.Mesh.from_trimesh(m, material=mat, smooth=False))

    def look_at(eye, target):
        eye, target = np.array(eye, float), np.array(target, float)
        f = target - eye
        f /= np.linalg.norm(f)
        r = np.cross(f, (0, 1, 0))
        r /= np.linalg.norm(r)
        u = np.cross(r, f)
        P = np.eye(4)
        P[:3, 0], P[:3, 1], P[:3, 2], P[:3, 3] = r, u, -f, eye
        return P

    yf = np.radians(30)
    if 'target' in cam:                       # framed like the Fusion views: target + extent
        c = np.array(cam['target'], float)
        d = np.array(cam['eye'], float)
        d /= np.linalg.norm(d)
        dist = cam['extent'] / 2.0 / np.tan(yf / 2) * 0.8
    else:                                     # fit the printed parts
        v = np.vstack(pts)
        lo, hi = v.min(0), v.max(0)
        c = (lo + hi) / 2
        a, e = np.radians(cam['az']), np.radians(cam['el'])
        d = np.array([np.cos(e) * np.sin(a), np.sin(e), np.cos(e) * np.cos(a)])
        dist = np.linalg.norm(hi - lo) / 2 * 1.25 / np.tan(yf / 2) * max(1.0, h / w)
    sc.add(pyrender.PerspectiveCamera(yfov=yf, aspectRatio=w / h, znear=5.0, zfar=20000.0),
           pose=look_at(c + d * dist, c))
    for ld, it in (((0.5, 1, 0.8), 2.2), ((-0.8, 0.5, -0.3), 0.8), ((0.2, -0.6, 0.9), 0.4)):
        sc.add(pyrender.DirectionalLight(color=[1.0, 1.0, 1.0], intensity=it),
               pose=look_at(np.array(ld) * 10, (0, 0, 0)))
    img, _ = pyrender.OffscreenRenderer(w, h).render(sc)
    im = Image.fromarray(img).convert('RGB')
    if 'target' not in cam:                   # trim the white border
        bb = ImageChops.difference(im, Image.new('RGB', im.size, (255, 255, 255))) \
            .convert('L').point(lambda p: 255 if p > 8 else 0).getbbox()
        m = 40
        im = im.crop((max(0, bb[0] - m), max(0, bb[1] - m), min(w, bb[2] + m), min(h, bb[3] + m)))
    os.makedirs(OUT, exist_ok=True)
    im.save(os.path.join(OUT, name + '.jpg'), quality=88)


if __name__ == '__main__':
    sys.path.insert(0, HERE)
    if len(sys.argv) == 3 and sys.argv[1] == '--one':
        render_one(sys.argv[2])
        sys.exit(0)
    names = sys.argv[1:] or list(jobs())
    for n in names:
        r = subprocess.run([sys.executable, __file__, '--one', n], capture_output=True, text=True)
        print(('ok    ' if r.returncode == 0 else 'FAIL  ') + n)
        if r.returncode:
            print(r.stderr[-1500:])
