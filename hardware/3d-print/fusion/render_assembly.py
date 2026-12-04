"""Render the parts assembled on a 1-1/4" mast (with a stand-in mast and a
160 x 160 x 90 mm box) to PNGs, without changing the design: it builds
temporary copies, saves the images and deletes the copies again.
"""
import adsk.core, adsk.fusion, os, traceback
app = adsk.core.Application.get()
des = adsk.fusion.Design.cast(app.activeProduct)
root = des.rootComponent
T = adsk.fusion.TemporaryBRepManager.get()
vp = app.activeViewport
out = os.path.join(os.path.expanduser('~'), 'Documents', 'Weather station part images')
def P(x, y, z): return adsk.core.Point3D.create(x / 10.0, y / 10.0, z / 10.0)
def Vc(v): return adsk.core.Vector3D.create(*v)
def M(cols, t):
    m = adsk.core.Matrix3D.create()
    m.setWithCoordinateSystem(P(*t), Vc(cols[0]), Vc(cols[1]), Vc(cols[2]))
    return m
I = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
X180 = ((1, 0, 0), (0, -1, 0), (0, 0, -1))
PLATE = ((1, 0, 0), (0, 0, -1), (0, 1, 0))
HOOD = ((-1, 0, 0), (0, -1, 0), (0, 0, 1))
occs = {root.occurrences.item(i).component.name: root.occurrences.item(i) for i in range(root.occurrences.count)}
def find(prefix): return [o for n, o in occs.items() if n.startswith(prefix)][0]
orig = [(o, o.transform2.copy()) for o in occs.values()]
temps = []
def run():
    made = {}
    def put(prefix, cols, t):
        o = find(prefix)
        o.isLightBulbOn = False
        if prefix not in made:
            po = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
            temps.append(po)
            po.component.name = 'Preview ' + prefix
            bf = po.component.features.baseFeatures.add()
            made[prefix] = (po.component, bf)
        comp, bf = made[prefix]
        nb = T.copy(o.component.bRepBodies.item(0))
        T.transform(nb, M(cols, t))
        bf.startEdit(); comp.bRepBodies.add(nb, bf); bf.finishEdit()
    for i in range(6):
        put('Shield louver', I, (182.2, 370 + 21 * i, 0))  # build_parts.py puts the louver 20 mm up
    put('Shield base', ((-1, 0, 0), (0, 1, 0), (0, 0, -1)), (182.2, 355, -250))
    put('Shield cap', X180, (32.2, 519, 0))
    put('Anemometer', X180, (-300, 1006, 100))
    put('Enclosure backplate', PLATE, (-335, 650, 41.2))
    put('Enclosure sun hood', HOOD, (555, 541, 391.2))
    find('Indoor display').isLightBulbOn = False
    po = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    temps.append(po)
    c = po.component
    c.name = 'Stand-ins (mast and box)'
    bf = c.features.baseFeatures.add(); bf.startEdit()
    c.bRepBodies.add(T.createCylinderOrCone(P(0, 250, 0), 1.92, P(0, 1000, 0), 1.92), bf)
    ob = adsk.core.OrientedBoundingBox3D.create(P(0, 412.5, 86.2), Vc((1, 0, 0)), Vc((0, 1, 0)), 16.0, 16.0, 9.0)
    c.bRepBodies.add(T.createBox(ob), bf)
    bf.finishEdit()
    def shot(name, target=None, ext=None):
        cam = vp.camera
        if target is None:
            cam.viewOrientation = adsk.core.ViewOrientations.IsoTopRightViewOrientation
            cam.isFitView = True
        else:
            cam.isFitView = False
            cam.target = P(*target)
            d = 1500
            cam.eye = P(target[0] + d, target[1] + 0.75 * d, target[2] + d)
            cam.upVector = Vc((0, 1, 0))
            cam.viewExtents = ext / 10.0
        vp.camera = cam
        vp.refresh(); adsk.doEvents()
        p = os.path.join(out, name)
        print(vp.saveAsImageFile(p, 1600, 1200), p)
    shot('10 Assembled full.png')
    shot('11 Assembled radiation shield.png', (110, 440, 40), 600)
    shot('12 Assembled enclosure.png', (40, 430, 60), 650)
    shot('13 Assembled anemometer adapter.png', (0, 985, 0), 220)
try:
    run()
except Exception:
    print(traceback.format_exc())
finally:
    for o in temps:
        try: o.deleteMe()
        except Exception: pass
    for o, m in orig:
        o.isLightBulbOn = True
    cam = vp.camera; cam.viewOrientation = adsk.core.ViewOrientations.IsoTopRightViewOrientation; cam.isFitView = True; vp.camera = cam
