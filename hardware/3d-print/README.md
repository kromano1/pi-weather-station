# 3D-printed parts

Everything that holds the station together, designed in Autodesk Fusion for a Bambu Lab P1S (256 × 256 mm bed) or any printer that size. The parts **print without supports** and **go together with almost no hardware**:
- The shield louvers press-fit onto each other with pegs.
- The sensor slides into rails.
- Every part on the pole slides over it and is locked with a printed wedge.
- The indoor display snaps together.

The only screws are four for the electronics box and four for the anemometer.

![All parts](../../docs/images/print/all-parts.jpg)

Build steps: **[docs/ASSEMBLY.md](../../docs/ASSEMBLY.md)**.

## Files

| STL | Print | Size (mm) | What it is |
|---|---|---|---|
| [shield-louver.stl](stl/shield-louver.stl) | **6** | 108 × 108 × 25 | Radiation shield louver, 45° skirt, pegs on top, sockets underneath |
| [shield-cap.stl](stl/shield-cap.stl) | 1 | 108 × 108 × 23 | Shield roof. Prints upside down (bowl up) |
| [shield-base.stl](stl/shield-base.stl) | 1 | 172 × 108 × 47 | Shield floor with BME688 rails, cable hole and groove, arm and pole ring |
| [box-bracket.stl](stl/box-bracket.stl) | 1 | 158 × 158 × 57 | Screws to the back of the electronics box. Two pole rings |
| [mast-wedge.stl](stl/mast-wedge.stl) | **3** | 50 × 22 × 10 | Locks a pole ring (two for the bracket, one for the shield) |
| [anemometer-adapter.stl](stl/anemometer-adapter.stl) | 1 | Ø100 × 46 | Push-fit sleeve over the top of the pole, slotted plate for the anemometer |
| [display-tray.stl](stl/display-tray.stl) | 1 | 71 × 62 × 23 | Indoor Pi Zero 2 W + Rainbow HAT. The HAT is the lid |

The STLs are in print orientation, flat on the bed, in millimetres. The Fusion design is [fusion/weather-station-parts.f3d](fusion/weather-station-parts.f3d).

| Louver | Cap | Shield base |
|---|---|---|
| ![](../../docs/images/print/shield-louver.jpg) | ![](../../docs/images/print/shield-cap.jpg) | ![](../../docs/images/print/shield-base.jpg) |
| **Box bracket** | **Wedge** | **Anemometer adapter** |
| ![](../../docs/images/print/box-bracket.jpg) | ![](../../docs/images/print/mast-wedge.jpg) | ![](../../docs/images/print/anemometer-adapter.jpg) |

## Print settings

| Setting | Value |
|---|---|
| Material | **PETG or ASA** for everything outdoors (PLA softens in summer sun). Anything for the display tray |
| Colour | **White** for the louvers, cap and base. Dark colours absorb sun and read high |
| Layer height | 0.2 mm |
| Walls | 4 (3 for the louvers and the tray) |
| Infill | 25 % gyroid. **40 %** for the box bracket, shield base and wedges |
| Supports | Off |
| Brim | Only for ASA, or if the bracket pads lift |

Print one louver, the cap and one wedge first to check the peg and wedge fits on your printer.

## Fit

| Part | Fits |
|---|---|
| Pole rings and wedges | **1-1/4" EMT** (38.4 mm OD). The wedges take up anything from about 36.8 to 39.4 mm |
| Anemometer adapter | 1-1/4" EMT. Six crush ribs make it a snug push fit |
| Box bracket | The **Raculety 160 × 160 × 90 mm** box (WW2038). The corner pads cover holes 34–79 mm from the centre each way |
| BME688 rails | Adafruit BME688 breakout (#5046), 25.5 × 17.6 mm |
| Display tray | Pi Zero 2 W + Pimoroni Rainbow HAT on a standard 2 × 20 header |

The anemometer's bolt pattern isn't published, so its plate has four radial slots, 27–46 mm from the centre, for M5 bolts.

## How the fixings work

- **Pegs and crush ribs:** each louver has four 6 mm pegs on top and four sockets underneath. Three thin ribs in each socket crush slightly as you press the next louver on, so the stack holds without glue.
- **Pole rings and wedges:** each ring has a 45° pointed slot on one side of the bore. The wedge goes into that slot and is tapped down, pressing the pole against the far side of the ring. It's tapered 1 in 16, so it stays put; tap it up from below to release it.
- **Snap-fit tray:** the Rainbow HAT pushes past small lips on the tray walls, which hold it and the Zero underneath.

## Changing the parts

[fusion/build_parts.py](fusion/build_parts.py) builds every part from numbers. Run it in a new Fusion design (instructions at the top of the file; it replaces any components already in the design). Change `MAST_D` for another pole, or the pad positions in `box_bracket()` for another box.
- [render_assembly.py](fusion/render_assembly.py) makes the assembly pictures.
- [export_parts.py](fusion/export_parts.py) saves the part pictures and the `.f3d`.
- [parts_v2.py](fusion/parts_v2.py) is the same part code on its own. With `pip install trimesh manifold3d`, [build_check.py](fusion/build_check.py) rebuilds every part without Fusion. It writes STLs and reports volume, watertightness and any overhang over 45°.
