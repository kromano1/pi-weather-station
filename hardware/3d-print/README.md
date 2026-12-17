# 3D-printed parts

<sub>[Docs](../../docs/README.md) › 3D-printed parts</sub>

Everything that holds the station together, designed in Autodesk Fusion for a Bambu Lab P1S (256 × 256 mm bed) or any printer that size. The parts **print without supports** and **go together with almost no hardware**:
- The shield louvers press-fit onto each other with pegs.
- The sensor slides into rails.
- Every part on the pole slides over it and is locked with a printed wedge.
- The indoor display snaps together.

The only screws are four for the electronics box and four for the anemometer.

![All parts](../../docs/images/print/all-parts.jpg)

## What's in this folder

| Folder | What's in it |
|---|---|
| [stl/shared](stl/shared) | Parts both builds use: shield louver, shield cap, display tray |
| [stl/full](stl/full) | Full station only: shield base, box bracket, wedges, anemometer adapter |
| [stl/lite](stl/lite) | Lite station only: lite base, pod and solar mount, and their pole versions |
| [plates/full](plates/full), [plates/lite](plates/lite) | Ready-made print plates (3MF) for a 256 × 256 mm bed |
| [fusion](fusion) | The Fusion design and the scripts that build it |

Jump to: [Full station](#full-station) · [Lite station](#lite-station) · [Print settings](#print-settings) · [Fit](#fit)

## Full station

Build steps: **[Assembly guide](../../docs/full/assembly.md)**.

Each build's prints are also in one zip on the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest): `full-station-stl` or `lite-station-stl`, with a PRINT.txt of how many of each and the ready-made plates.

| STL | Print | Size (mm) | What it is |
|---|---|---|---|
| [shield-louver.stl](stl/shared/shield-louver.stl) | **6** | 108 × 108 × 25 | Radiation shield louver, 45° skirt, pegs on top, sockets underneath |
| [shield-cap.stl](stl/shared/shield-cap.stl) | 1 | 108 × 108 × 23 | Shield roof. Prints upside down (bowl up) |
| [shield-base.stl](stl/full/shield-base.stl) | 1 | 172 × 108 × 47 | Shield floor with BME688 rails, cable hole and groove, arm and pole ring |
| [box-bracket.stl](stl/full/box-bracket.stl) | 1 | 158 × 158 × 57 | Screws to the back of the electronics box. Two pole rings |
| [mast-wedge.stl](stl/full/mast-wedge.stl) | **3** | 50 × 22 × 10 | Locks a pole ring (two for the bracket, one for the shield) |
| [anemometer-adapter.stl](stl/full/anemometer-adapter.stl) | 1 | Ø100 × 46 | Push-fit sleeve over the top of the pole, slotted plate for the anemometer |
| [display-tray.stl](stl/shared/display-tray.stl) | 1 | 75 × 66 × 23 | Indoor Pi Zero W, WH or 2 W under a Rainbow HAT; the HAT is the lid. Its back edge tucks under a hook and two snap tabs click over the front. Openings for the micro-USB plugs and the SD card; clear of the HAT's 14-pin header, touch pads and screws |
| [display-cover.stl](stl/shared/display-cover.stl) | 1 (optional) | 75 × 66 × 29 | Clear cover over the HAT and tray, in one piece with a light tunnel: tubes under its top over the HAT's 7 LEDs, so each lights its own spot. Rounded, flush with the tray's base band. Print in **clear PETG, top face down** on a smooth plate, 100% infill. Three catches inside, just above the seam, snap into the tray's walls; open over the touch pads, USB plugs and SD card |

**Ready-made plates** for a 256 × 256 mm bed (Bambu X1, P1, A1), with the parts already arranged. Open one in the slicer and print:

| Plate | Filament | Parts |
|---|---|---|
| [full-plate-1-louvers-white.3mf](plates/full/full-plate-1-louvers-white.3mf) | White | 4 × shield-louver |
| [full-plate-2-louvers-base-white.3mf](plates/full/full-plate-2-louvers-base-white.3mf) | White | 2 × shield-louver, shield-base |
| [full-plate-3-cap-adapter-white.3mf](plates/full/full-plate-3-cap-adapter-white.3mf) | White | shield-cap, anemometer-adapter |
| [full-plate-4-mounts-black.3mf](plates/full/full-plate-4-mounts-black.3mf) | Black | box-bracket, 3 × mast-wedge, display-tray |
| [full-plate-5-display-cover-clear.3mf](plates/full/full-plate-5-display-cover-clear.3mf) | Clear PETG | display-cover (optional) |

The anemometer adapter can be any colour too; it's on a white plate only because it fits there.

The STLs open in print orientation (Z up, flat on the bed, centred), in millimetres, so there is nothing to rotate in the slicer and no supports are needed. The Fusion design is [fusion/weather-station-parts.f3d](fusion/weather-station-parts.f3d).

| Louver | Cap | Shield base |
|---|---|---|
| ![](../../docs/images/print/shield-louver.jpg) | ![](../../docs/images/print/shield-cap.jpg) | ![](../../docs/images/print/shield-base.jpg) |
| **Box bracket** | **Wedge** | **Anemometer adapter** |
| ![](../../docs/images/print/box-bracket.jpg) | ![](../../docs/images/print/mast-wedge.jpg) | ![](../../docs/images/print/anemometer-adapter.jpg) |
| **Display tray** | **Display cover (as printed)** | **Cover on the tray** |
| ![](../../docs/images/print/display-tray.jpg) | ![](../../docs/images/print/display-cover.jpg) | ![](../../docs/images/print/display-covered.jpg) |

## Lite station

The [Lite build](../../docs/lite/README.md) (Pico 2 W + BME688, battery or solar) prints these. All of them are also in `lite-station-stl.zip` on the [Releases page](https://github.com/kromano1/pi-weather-station/releases/latest).

| STL | Print | Size (mm) | What it is |
|---|---|---|---|
| [shield-louver.stl](stl/shared/shield-louver.stl) | **4** | 108 × 108 × 25 | Radiation shield louver, the same part as the full station (which uses 6) |
| [shield-cap.stl](stl/shared/shield-cap.stl) | 1 | 108 × 108 × 23 | Shield roof, the same as the full station. Prints upside down (bowl up) |
| [lite-base.stl](stl/lite/lite-base.stl) | 1 | 108 × 108 × 47 | Shield floor with BME688 rails. Sockets underneath plug onto the pod |
| [lite-pod.stl](stl/lite/lite-pod.stl) | 1 | 136 × 124 × 28 | The shield's mount: an open ring (the electronics go in an IP65 box below it), with a wall plate: two screw ears (120 mm apart, for walls and fences) and two zip-tie tunnels (posts and poles) |
| [solar-mount.stl](stl/lite/solar-mount.stl) | 1 (solar build only) | 60 × 53 × 110 | Wall plate with a socket for the Harbor Freight 57681's own stake tube (18.4 mm bore, 45 mm deep, drain hole, #6 set screw), leaning out at 45° from the plate on a brace; the panel goes on the stake's other end as it came, turned back over the mount. The lean puts the panel about 105 mm out: about 12 mm clear of the wall with the panel flat. Two screws or zip ties hold it to the post |

**Pole option.** For a round pole (25 to 50 mm across: pipe, conduit, a TV mast), print these **instead of** lite-pod and solar-mount. The flat plate becomes a V-block that sits on the pole, held by two ½ in (12.7 mm) hose clamps through the slots across it:

| File | Qty | Size (mm) | What it is |
|---|---|---|---|
| [lite-pod-pole.stl](stl/lite/lite-pod-pole.stl) | 1 | 104 × 148 × 56 | lite-pod with a 56 mm tall V-block behind it instead of the wall plate |
| [solar-mount-pole.stl](stl/lite/solar-mount-pole.stl) | 1 (solar build only) | 50 × 77 × 90 | solar-mount with a 90 mm tall V-block instead of the wall plate; same 45° socket |
| [lite-box-mount-pole.stl](stl/lite/lite-box-mount-pole.stl) | 1 | 60 × 30 × 130 | V-block for the electronics box: the 100 × 68 × 50 mm IP65 box with fixed ears (Otdorpatio, ear holes 114 × 42 mm centre to centre) screws to its flat front with four #8 / M4 self-tapping screws (3.3 mm pilots, 18 mm deep). Two hose-clamp slots, the same as the other pole parts. Change `BOX_HOLES` in `parts_lite.py` for another box |

| Louver (×4) | Lite base | Lite pod | Solar mount | Assembled |
|---|---|---|---|---|
| ![](../../docs/images/print/shield-louver.jpg) | ![](../../docs/images/print/lite-base.jpg) | ![](../../docs/images/print/lite-pod-back.jpg) | ![](../../docs/images/print/solar-mount.jpg) | ![](../../docs/images/print/lite-assembled.jpg) |

| Lite pod (pole) | Solar mount (pole) | Box mount (pole) | Box mount, back | On a pole |
|---|---|---|---|---|
| ![](../../docs/images/print/lite-pod-pole.jpg) | ![](../../docs/images/print/solar-mount-pole.jpg) | ![](../../docs/images/print/lite-box-mount-pole.jpg) | ![](../../docs/images/print/lite-box-mount-pole-back.jpg) | ![](../../docs/images/print/lite-pole.jpg) |

**Ready-made plates** for a 256 × 256 mm bed (Bambu X1, P1, A1), with the parts already arranged. Open one in the slicer and print:

| Plate | Filament | Parts |
|---|---|---|
| [lite-plate-1-louvers-white.3mf](plates/lite/lite-plate-1-louvers-white.3mf) | White | 4 × shield-louver |
| [lite-plate-2-cap-base-white.3mf](plates/lite/lite-plate-2-cap-base-white.3mf) | White | shield-cap, lite-base |
| [lite-plate-3-pod-mount-black.3mf](plates/lite/lite-plate-3-pod-mount-black.3mf) | Any colour (black to match the panel) | lite-pod, solar-mount (leave the mount off for the battery build) |
| [lite-plate-3-pole-pod-mount-black.3mf](plates/lite/lite-plate-3-pole-pod-mount-black.3mf) | Any colour | Pole option, instead of plate 3: lite-pod-pole, solar-mount-pole, lite-box-mount-pole (leave the solar mount off for the battery build) |

Print the louvers, cap and lite-base in white PETG or ASA. The pod and solar mount can be any colour: they hold nothing that is measured. Every part prints without supports.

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
| Display tray | Pi Zero W, WH or 2 W + Pimoroni Rainbow HAT on a standard 2 × 20 header (11 mm board to board) |

The anemometer's bolt pattern isn't published, so its plate has four radial slots, 27–46 mm from the centre, for M5 bolts.

## How the fixings work

- **Pegs and crush ribs:** each louver has four 6 mm pegs on top and four sockets underneath. Three thin ribs in each socket crush slightly as you press the next louver on, so the stack holds without glue.
- **Pole rings and wedges:** each ring has a 45° pointed slot on one side of the bore. The wedge goes into that slot and is tapped down, pressing the pole against the far side of the ring. It's tapered 1 in 16, so it stays put; tap it up from below to release it.
- **Display tray:** the Rainbow HAT's back edge tucks under a hook on the back wall, and two snap tabs, cut free from the walls, click over its front. The clear cover snaps over the tray's base band with three catches. The tray fits the Rainbow HAT only; the other screens have no printed case yet.

## Changing the parts

The parts are code, so every size is a number you can change. Edit the part files, then rebuild what you need:

| File | What it is |
|---|---|
| [fusion/parts_v2.py](fusion/parts_v2.py) | Full-station parts (and the shield the Lite build shares). Change `MAST_D` for another pole, or the pad positions in `box_bracket()` for another box |
| [fusion/parts_lite.py](fusion/parts_lite.py) | The Lite parts, and their pole versions (`lite_pod(pole=True)`, `solar_mount(pole=True)`) |
| [fusion/make_fusion.py](fusion/make_fusion.py) | Writes the two Fusion scripts from the part files: `python3 make_fusion.py` |
| [fusion/build_parts.py](fusion/build_parts.py), [fusion/build_lite_parts.py](fusion/build_lite_parts.py) | The Fusion scripts (generated: don't edit the part code in them). Run one in a new Fusion design, with the instructions at the top of the file |
| [fusion/build_check.py](fusion/build_check.py) | Builds every part without Fusion (`pip install trimesh manifold3d`), writes STLs and reports volume, watertightness and any overhang over 45° |
| [fusion/make_plates.py](fusion/make_plates.py) | Arranges the STLs into the ready-made plates in [plates](plates) and checks each fits a 256 mm bed |
| [fusion/render.py](fusion/render.py) | Makes every picture in `docs/images/print` without Fusion (`pip install pyrender pillow` too) |
| [fusion/export_parts.py](fusion/export_parts.py) | Run in Fusion after `build_parts.py`: saves the `.f3d` |
