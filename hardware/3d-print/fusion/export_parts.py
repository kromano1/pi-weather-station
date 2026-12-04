"""Export every body in the open design as an STL (plus the design as .f3d)
to Documents/Weather station part images/export. Run from Text Commands (Py)
after build_parts.py. The STLs come out Y-up; the copies in ../stl were turned
Z-up and dropped onto the bed so slicers open them flat.
"""
import adsk.core, adsk.fusion, os, re, traceback
app = adsk.core.Application.get()
des = adsk.fusion.Design.cast(app.activeProduct)
root = des.rootComponent
em = des.exportManager
out = os.path.join(os.path.expanduser('~'), 'Documents', 'Weather station part images', 'export')
os.makedirs(out, exist_ok=True)
try:
    for i in range(root.occurrences.count):
        comp = root.occurrences.item(i).component
        name = re.sub(r'[^A-Za-z0-9]+', '-', comp.name).strip('-').lower()
        for j in range(comp.bRepBodies.count):
            p = os.path.join(out, name + '.stl')
            o = em.createSTLExportOptions(comp.bRepBodies.item(j), p)
            o.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
            o.isBinaryFormat = True
            print(em.execute(o), p)
    p = os.path.join(out, 'weather-station-parts.f3d')
    print(em.execute(em.createFusionArchiveExportOptions(p)), p)
except Exception:
    print(traceback.format_exc())
