"""Build every 3D-printed part of the Pi Weather Station in Autodesk Fusion.

How to run (Fusion, any recent version):
  1. File > New Design. Units do not matter; the script works in millimetres.
  2. Utilities > Add-Ins > Scripts and Add-Ins > Create (Python), paste this file
     over the generated one and Run. Or open Text Commands (Ctrl+Alt+C), choose
     "Py" and paste:  exec(open(r'<path to this file>').read())
  3. Each part becomes its own component, modelled in its PRINT orientation:
     the bed is the XZ plane and +Y is up (Fusion's default "Y up" setting).

Geometry is built with the TemporaryBRepManager (boxes, cylinders, cones and
booleans) inside a base feature per part, so it is exact and fast to rebuild.
Change the numbers below and run it again in a new design to make variants.
The mast diameter only matters for the anemometer adapter (MAST_D).
"""
import adsk.core, adsk.fusion, math, traceback
app = adsk.core.Application.get()
des = adsk.fusion.Design.cast(app.activeProduct)
root = des.rootComponent
T = adsk.fusion.TemporaryBRepManager.get()
BT = adsk.fusion.BooleanTypes
B4 = [(45, 0), (-45, 0), (0, 45), (0, -45)]   # M4 rod positions in the shield
MAST_D = 38.4                                  # 1-1/4" EMT outside diameter, mm


def P(x, y, z):
    return adsk.core.Point3D.create(x / 10.0, y / 10.0, z / 10.0)


def V(x, y, z):
    v = adsk.core.Vector3D.create(x, y, z)
    v.normalize()
    return v


def box(c, s, ld=(1, 0, 0), wd=(0, 1, 0)):
    ob = adsk.core.OrientedBoundingBox3D.create(P(*c), V(*ld), V(*wd), s[0] / 10.0, s[1] / 10.0, s[2] / 10.0)
    return T.createBox(ob)


def bx(x0, x1, y0, y1, z0, z1):
    return box(((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0), (x1 - x0, y1 - y0, z1 - z0))


def cyl(a, b, r, r2=None):
    return T.createCylinderOrCone(P(*a), r / 10.0, P(*b), (r if r2 is None else r2) / 10.0)


def yc(x, z, y0, y1, r):
    return cyl((x, y0, z), (x, y1, z), r)


def U(a, *bs):
    for b in bs:
        T.booleanOperation(a, b, BT.UnionBooleanType)
    return a


def D(a, *bs):
    for b in bs:
        T.booleanOperation(a, b, BT.DifferenceBooleanType)
    return a


def slot(cx, cz, ang, length, w, y0, y1):
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    s = box((cx, (y0 + y1) / 2.0, cz), (length, y1 - y0, w), (ca, 0, sa), (0, 1, 0))
    h = length / 2.0
    U(s, yc(cx + h * ca, cz + h * sa, y0, y1, w / 2.0), yc(cx - h * ca, cz - h * sa, y0, y1, w / 2.0))
    return s


# ---------- parts (all modelled in PRINT orientation: bed = XZ plane, +Y up) ----------

def louver():
    # one shield louver; print 6. 45 deg skirt, 3 mm thick, bosses stack at a 21 mm pitch.
    b = cyl((0, -20, 0), (0, 3, 0), 54, 31)
    D(b, cyl((0, -21, 0), (0, 0, 0), 52, 31))
    D(b, yc(0, 0, -30, 10, 31))
    for x, z in B4:
        U(b, yc(x, z, -20, 1, 5))
    for x, z in B4:
        D(b, yc(x, z, -25, 10, 2.25))
    return b


def cap():
    # flipped roof: 3 mm top, 45 deg skirt, rod bosses. Print as-is (upside down vs. in use).
    b = cyl((0, 0, 0), (0, 23, 0), 31, 54)
    D(b, cyl((0, 3, 0), (0, 24, 0), 31, 52))
    for x, z in B4:
        U(b, yc(x, z, 0, 23, 5))
    for x, z in B4:
        D(b, yc(x, z, -1, 30, 2.25))
    return b


def base():
    b = yc(0, 0, 0, 3, 54)                       # floor disk
    for x, z in B4:
        U(b, yc(x, z, 0, 15, 5))                 # 12 mm air gap spacers
    U(b, bx(40, 150, 0, 12, -12, 12))            # arm
    U(b, bx(140, 175, 0, 50, -25, 25))           # mast block
    U(b, box((140, 12, 0), (40, 40, 8), (1, 1, 0), (-1, 1, 0)))   # 45 deg gusset
    for sx in (-10.16, 10.16):
        U(b, yc(sx, 10, 0, 30, 3.5))             # BME688 standoffs
    D(b, bx(-100, 300, -60, 0, -100, 100))       # trim below bed
    for x, z in B4:
        D(b, yc(x, z, -1, 60, 2.25))             # M4 rod holes
    for sx in (-10.16, 10.16):
        D(b, yc(sx, 10, 4, 31, 1.1))             # M2.5 self-tap
    D(b, yc(0, -15, -1, 10, 5))                  # cable hole
    for a in (45, 135, 225, 315):
        D(b, yc(30 * math.cos(math.radians(a)), 30 * math.sin(math.radians(a)), -1, 10, 6))
    D(b, box((175, 25, 0), (28.284, 28.284, 60), (1, 0, 1), (1, 0, -1)))   # 90 deg V for mast
    for y0 in (6, 30):
        D(b, bx(144, 147, y0, y0 + 14, -30, 30))  # hose clamp tunnels
    return b


def plate():
    W, H = 170, 225
    cx = W / 2.0
    b = bx(0, W, 0, 6, 0, H)
    for zc in (35, 190):
        U(b, bx(cx - 15, cx + 15, 6, 30, zc - 15, zc + 15))
    for zc in (35, 190):
        D(b, box((cx, 30, zc), (22.63, 22.63, 40), (1, 1, 0), (-1, 1, 0)))
        D(b, bx(cx - 40, cx + 40, 8, 11, zc - 7, zc + 7))
    r = 82.5 / math.sqrt(2)
    for sx in (-1, 1):
        for sz in (-1, 1):
            ang = math.degrees(math.atan2(sz, sx))
            D(b, slot(cx + sx * r, H / 2.0 + sz * r, ang, 40, 4.5, -1, 7))
    for hx in (40, 130):
        D(b, yc(hx, 215, -1, 7, 2.25))
    return b


def hood():
    b = bx(0, 210, 0, 3, 0, 120)
    U(b, bx(0, 210, 0, 32, 0, 4))
    U(b, bx(0, 210, 0, 8, 116, 120))
    for gx in (0, 206):
        U(b, box((gx + 2, 0, 0), (4, 45, 45), (1, 0, 0), (0, 1, 1)))
    D(b, bx(-10, 220, -60, 0, -60, 130))
    D(b, bx(-10, 220, -10, 60, -60, 0))
    for hx in (60, 150):
        D(b, cyl((hx, 26, -1), (hx, 26, 6), 2.25))
    return b


def anemo():
    b = yc(0, 0, 0, 6, 50)
    U(b, yc(0, 0, 6, 46, 25))
    D(b, yc(0, 0, 6, 47, MAST_D / 2 + 0.3))      # sleeve bore, 0.6 mm clearance
    D(b, yc(0, 0, -1, 7, 12.5))
    for a in (0, 90, 180, 270):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        D(b, slot(36.5 * ca, 36.5 * sa, a, 19, 4.5, -1, 7))
    for a in (45, 165, 285):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        D(b, cyl((15 * ca, 30, 15 * sa), (30 * ca, 30, 30 * sa), 2.1))
    return b


def disp():
    wt, fl, IW, IL, top = 2, 2, 67, 58, 19.4
    b = bx(0, IW + 2 * wt, 0, top, 0, IL + 2 * wt)
    D(b, bx(wt, wt + IW, fl, top + 1, wt, wt + IL))
    ox, oz = wt + 1, wt + 1
    zero = ((3.5, 29.5), (61.5, 29.5), (3.5, 52.5), (61.5, 52.5))
    hat = ((3.5, 3.5), (61.5, 3.5))
    for hx, hz in zero:
        U(b, yc(ox + hx, oz + hz, fl, fl + 5, 3))
    for hx, hz in hat:
        U(b, yc(ox + hx, oz + hz, fl, top, 3))
    for hx, hz in zero + hat:
        D(b, yc(ox + hx, oz + hz, 1, top + 1, 1.1))
    D(b, bx(ox + 35.4, ox + 60, fl + 4, top + 1, -1, wt + 1))   # one notch for both micro-USB ports, front wall
    D(b, bx(-1, wt + 1, fl + 3, top + 1, oz + 41 - 7, oz + 41 + 7))        # SD notch, left wall
    return b


def add(name, body, off):
    m = adsk.core.Matrix3D.create()
    m.translation = adsk.core.Vector3D.create(off[0] / 10.0, off[1] / 10.0, off[2] / 10.0)
    T.transform(body, m)
    occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    c = occ.component
    c.name = name
    bf = c.features.baseFeatures.add()
    bf.startEdit()
    nb = c.bRepBodies.add(body, bf)
    nb.name = name
    bf.finishEdit()


def run():
    des.activateRootComponent()
    parts = [
        ('Shield louver (print 6)', louver, (0, 20, 0)),
        ('Shield cap', cap, (150, 0, 0)),
        ('Shield base + mast arm', base, (0, 0, -250)),
        ('Enclosure backplate', plate, (250, 0, -350)),
        ('Enclosure sun hood', hood, (450, 0, -350)),
        ('Anemometer mast adapter', anemo, (300, 0, 100)),
        ('Indoor display tray', disp, (450, 0, 50)),
    ]
    for name, fn, off in parts:
        try:
            add(name, fn(), off)
            print('OK ' + name)
        except Exception:
            print('FAIL ' + name + ' ' + traceback.format_exc())
    app.activeViewport.fit()


run()
