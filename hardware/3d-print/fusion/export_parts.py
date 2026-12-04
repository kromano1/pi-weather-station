import adsk.core, adsk.fusion, os, re, traceback
app = adsk.core.Application.get()
des = adsk.fusion.Design.cast(app.activeProduct)
root = des.rootComponent
vp = app.activeViewport
out = os.path.join(os.path.expanduser('~'), 'Documents', 'Weather station part images', 'v2')
occs = [root.occurrences.item(i) for i in range(root.occurrences.count)]
try:
    for o in occs:
        for p in occs:
            p.isLightBulbOn = (p == o)
        cam = vp.camera
        cam.viewOrientation = adsk.core.ViewOrientations.IsoTopRightViewOrientation
        cam.isFitView = True
        vp.camera = cam
        vp.refresh(); adsk.doEvents()
        name = re.sub(r' x\d+$', '', o.component.name)
        print(vp.saveAsImageFile(os.path.join(out, 'part-' + name + '.png'), 1200, 900))
    for p in occs:
        p.isLightBulbOn = True
    cam = vp.camera
    cam.viewOrientation = adsk.core.ViewOrientations.IsoTopRightViewOrientation
    cam.isFitView = True
    vp.camera = cam
    vp.refresh(); adsk.doEvents()
    print(vp.saveAsImageFile(os.path.join(out, 'part-all.png'), 1600, 1200))
    em = des.exportManager
    print(em.execute(em.createFusionArchiveExportOptions(os.path.join(out, 'weather-station-parts.f3d'))))
except Exception:
    print(traceback.format_exc())
