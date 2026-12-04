import adsk.core, adsk.fusion, math, traceback
app = adsk.core.Application.get()
des = adsk.fusion.Design.cast(app.activeProduct)
root = des.rootComponent
T = adsk.fusion.TemporaryBRepManager.get()
BT = adsk.fusion.BooleanTypes


def _P(p):
    return adsk.core.Point3D.create(p[0] / 10.0, p[1] / 10.0, p[2] / 10.0)


def _V(v):
    vec = adsk.core.Vector3D.create(*[float(c) for c in v])
    vec.normalize()
    return vec


def box(c, s, ld=(1, 0, 0), wd=(0, 1, 0)):
    return T.createBox(adsk.core.OrientedBoundingBox3D.create(_P(c), _V(ld), _V(wd), s[0] / 10.0, s[1] / 10.0, s[2] / 10.0))


def cyl(a, b, r, r2=None):
    return T.createCylinderOrCone(_P(a), r / 10.0, _P(b), (r if r2 is None else r2) / 10.0)


def U(a, b):
    T.booleanOperation(a, b, BT.UnionBooleanType)
    return a


def D(a, b):
    T.booleanOperation(a, b, BT.DifferenceBooleanType)
    return a


def I(a, b):
    T.booleanOperation(a, b, BT.IntersectionBooleanType)
    return a


def xform(m, cols, t):
    M = adsk.core.Matrix3D.create()
    M.setWithCoordinateSystem(_P(t), _V(cols[0]), _V(cols[1]), _V(cols[2]))
    T.transform(m, M)
    return m

import os, json
DATA = json.loads('{"inst": [["box-bracket", [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]], ["shield-louver", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -140.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-louver", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -119.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-louver", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -98.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-louver", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -77.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-louver", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -56.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-louver", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -35.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-base", [[0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, -155.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["shield-cap", [[0.0, 0.0, 1.0, 0.0], [0.0, -1.0, 0.0, 9.0], [1.0, 0.0, 0.0, -118.2], [0.0, 0.0, 0.0, 1.0]]], ["mast-wedge", [[1.0, 0.0, 0.0, 0.0], [0.0, 0.06237828615518053, 0.9980525784828885, -59.742412451361865], [0.0, -0.9980525784828886, 0.06237828615518053, -46.32140077821012], [0.0, 0.0, 0.0, 1.0]]], ["mast-wedge", [[1.0, 0.0, 0.0, 0.0], [0.0, 0.06237828615518053, 0.9980525784828885, 60.257587548638135], [0.0, -0.9980525784828886, 0.06237828615518053, -46.32140077821012], [0.0, 0.0, 0.0, 1.0]]], ["mast-wedge", [[0.0, -0.9980525784828886, 0.06237828615518053, -20.121400778210116], [0.0, 0.06237828615518053, 0.9980525784828885, -129.74241245136187], [-1.0, 0.0, 0.0, -26.200000000000003], [0.0, 0.0, 0.0, 1.0]]], ["anemometer-adapter", [[1.0, 0.0, 0.0, 0.0], [0.0, -1.0, 0.0, 706.0], [0.0, 0.0, -1.0, -26.2], [0.0, 0.0, 0.0, 1.0]]]], "orig": {"shield-louver": [-54.0, 0.0], "shield-cap": [-54.0, 0.0], "shield-base": [-54.0, 0.0], "box-bracket": [-79.0, 0.0], "mast-wedge": [-10.785006523132324, 23.56854353483892], "anemometer-adapter": [-50.0, 0.0], "display-tray": [0.0, 31.0]}, "mast": [0.0, 26.2]}')
vp = app.activeViewport
out = os.path.join(os.path.expanduser('~'), 'Documents', 'Weather station part images', 'v2')
os.makedirs(out, exist_ok=True)


def mat(M44, pre=None):
    m = adsk.core.Matrix3D.create()
    m.setWithArray([M44[r][c] / (10.0 if (c == 3 and r < 3) else 1.0) for r in range(4) for c in range(4)])
    return m


occs = [root.occurrences.item(i) for i in range(root.occurrences.count)]
def find(prefix):
    return [o for o in occs if o.component.name.startswith(prefix)][0]


temps = []


def shot(name, target=None, ext=None, eye=(1, 0.75, 1)):
    cam = vp.camera
    if target is None:
        cam.viewOrientation = adsk.core.ViewOrientations.IsoTopRightViewOrientation
        cam.isFitView = True
    else:
        cam.isFitView = False
        cam.target = _P(target)
        d = 1500
        cam.eye = _P((target[0] + d * eye[0], target[1] + d * eye[1], target[2] + d * eye[2]))
        cam.upVector = adsk.core.Vector3D.create(0, 1, 0)
        cam.viewExtents = ext / 10.0
    vp.camera = cam
    vp.refresh()
    adsk.doEvents()
    p = os.path.join(out, name)
    print(vp.saveAsImageFile(p, 1600, 1200), p)


def preview_comp(name):
    po = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    temps.append(po)
    po.component.name = name
    return po.component, po.component.features.baseFeatures.add()


def run():
    made = {}
    for prefix, M in DATA['inst']:
        o = find(prefix)
        src = o.component.bRepBodies.item(0)
        nb = T.copy(src)
        bb = nb.boundingBox
        ox, oz = DATA['orig'][prefix]
        sh = adsk.core.Matrix3D.create()
        sh.translation = adsk.core.Vector3D.create(ox / 10.0 - bb.minPoint.x, 0, oz / 10.0 - (bb.minPoint.z + bb.maxPoint.z) / 2)
        T.transform(nb, sh)
        T.transform(nb, mat(M))
        if prefix not in made:
            made[prefix] = preview_comp('Preview ' + prefix)
        comp, bf = made[prefix]
        bf.startEdit(); comp.bRepBodies.add(nb, bf); bf.finishEdit()
    for o in occs:
        o.isLightBulbOn = False
    comp, bf = preview_comp('Stand-ins: mast and box')
    X, C = DATA['mast']
    mast = cyl((X, -500, -C), (X, 700, -C), 19.2)
    bxb = box((0, 0, 45), (160, 160, 90))
    bf.startEdit(); comp.bRepBodies.add(mast, bf); comp.bRepBodies.add(bxb, bf); bf.finishEdit()
    shot('10 Assembled full.png', (0, 120, 0), 1150, eye=(1, 0.5, 1))
    shot('11 Assembled radiation shield.png', (0, -70, -110), 420, eye=(1, 0.45, -0.4))
    shot('12 Assembled box.png', (0, -20, 10), 450, eye=(1, 0.5, 1))
    shot('13 Assembled top.png', (0, 680, -26), 220, eye=(1, 0.8, 1))
    shot('14 Assembled from behind.png', (0, -40, -60), 520, eye=(-1, 0.45, -1))


try:
    run()
except Exception:
    print(traceback.format_exc())
finally:
    for o in temps:
        try:
            o.deleteMe()
        except Exception:
            pass
    for o in occs:
        o.isLightBulbOn = True
    cam = vp.camera
    cam.viewOrientation = adsk.core.ViewOrientations.IsoTopRightViewOrientation
    cam.isFitView = True
    vp.camera = cam
