# 3D-printed parts

Every part the station needs, designed in Autodesk Fusion for a Bambu Lab P1S (256 × 256 mm bed) or any printer that size. All parts print **without supports**: overhangs are 45° or less, and the only flat spans over a gap are the 3 mm roofs of the hose-clamp slots.

![All parts](../../docs/images/print/all-parts.jpg)

Assembly: **[docs/ASSEMBLY.md](../../docs/ASSEMBLY.md)**.

## Files

| STL | Print | Size (mm) | What it is |
|---|---|---|---|
| [shield-louver.stl](stl/shield-louver.stl) | **6** | 108 × 108 × 23 | Radiation shield louver, 45° skirt |
| [shield-cap.stl](stl/shield-cap.stl) | 1 | 108 × 108 × 23 | Shield roof. Prints upside down (bowl up) |
| [shield-base-arm.stl](stl/shield-base-arm.stl) | 1 | 229 × 108 × 50 | Shield floor with BME688 posts, air-gap spacers, cable hole and a 100 mm arm to a mast clamp |
| [enclosure-backplate.stl](stl/enclosure-backplate.stl) | 1 | 170 × 225 × 29 | Mounts the electronics box to the mast. Two V-clamps on the back |
| [enclosure-hood.stl](stl/enclosure-hood.stl) | 1 | 210 × 120 × 32 | Sun and rain hood over the box. Prints upside down |
| [anemometer-adapter.stl](stl/anemometer-adapter.stl) | 1 | Ø100 × 46 | Sleeve over the top of the mast with a slotted plate for the anemometer |
| [display-tray.stl](stl/display-tray.stl) | 1 | 71 × 62 × 19 | Tray for the indoor Pi Zero 2 W + Rainbow HAT. The HAT is the lid |

The STLs are already in print orientation, flat on the bed and in millimetres. The Fusion design is in [fusion/weather-station-parts.f3d](fusion/weather-station-parts.f3d).

## Print settings

| Setting | Value |
|---|---|
| Material | **PETG or ASA** for the outdoor parts (PLA softens in summer sun). Any material for the display tray |
| Colour | **White** for the shield, cap and hood. Dark colours absorb sun and read high |
| Layer height | 0.2 mm |
| Walls | 4 (3 for the louvers and the tray) |
| Infill | 25 % gyroid. **40 %** for the base arm, backplate and anemometer adapter |
| Supports | Off |
| Brim | Only for ASA, or if the hood or backplate corners lift |

After printing, run a 4.5 mm drill through the rod and bolt holes, and tap the three set-screw holes in the adapter with an M5 tap (they are 4.2 mm).

## Fit

| Part | Fits |
|---|---|
| Anemometer adapter | **1-1/4" EMT** (38.4 mm OD). Bore 39.0 mm. Change `MAST_D` in [build_parts.py](fusion/build_parts.py) for another pole |
| Shield arm and backplate clamps | Any pole up to about 44 mm (1-3/4") with hose clamps through the V-blocks |
| Backplate box slots | Box screws 62–102 mm from the box centre, on the diagonals |
| Hood | Boxes up to 200 mm wide and 110 mm deep, like the 160 × 160 × 90 mm box in [HARDWARE.md](../../docs/HARDWARE.md) |
| Display tray | Pi Zero 2 W + Pimoroni Rainbow HAT on a standard 2 × 20 header (HAT about 11 mm above the Zero) |
| Shield base posts | Adafruit BME688 breakout, M2.5 holes 20.3 mm apart |

The anemometer's bolt pattern isn't published, so its plate has radial slots from 27 to 46 mm. Measure your anemometer's base before printing.

## Rebuilding or changing the parts

[fusion/build_parts.py](fusion/build_parts.py) builds every part from numbers in a new Fusion design (instructions at the top of the file). Edit it and run it again for a different pole, box or printer. [fusion/render_assembly.py](fusion/render_assembly.py) renders the assembly pictures and [fusion/export_parts.py](fusion/export_parts.py) exports STLs.

| Louver | Cap | Base and arm |
|---|---|---|
| ![](../../docs/images/print/louver.jpg) | ![](../../docs/images/print/cap.jpg) | ![](../../docs/images/print/base-arm.jpg) |
| **Backplate** | **Hood** | **Anemometer adapter** |
| ![](../../docs/images/print/backplate.jpg) | ![](../../docs/images/print/hood.jpg) | ![](../../docs/images/print/anemometer-adapter.jpg) |
