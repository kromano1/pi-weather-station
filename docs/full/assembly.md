# Assembly guide

<sub>[Docs](../README.md) › [Full station](README.md) › Assembly</sub>

How the 3D-printed parts, the electronics and the pole go together. Print the parts first: [hardware/3d-print](../../hardware/3d-print/README.md). Electronics and wiring: [parts and wiring](hardware.md).

![Assembled station](../images/print/assembled.jpg)

Everything slides onto one pole. From the bottom:
1. The radiation shield on its arm.
2. The electronics box on its bracket.
3. The anemometer on its adapter at the top.

Each part on the pole is held by a printed wedge, and the shield stack presses together. The only screws are four for the box and four for the anemometer.

<sub>Renders use a stand-in pole and box.</sub>

## Contents

1. [What you need](#1-what-you-need)
2. [Check the fits](#2-check-the-fits)
3. [Radiation shield](#3-radiation-shield)
4. [Electronics box](#4-electronics-box)
5. [Anemometer](#5-anemometer)
6. [Put it on the pole](#6-put-it-on-the-pole)
7. [Cables](#7-cables)
8. [Indoor display](#8-indoor-display)
9. [Checks](#9-checks)

## 1. What you need

### Printed parts

| Part | Qty |
|---|---|
| Shield louver | 6 |
| Shield cap | 1 |
| Shield base | 1 |
| Box bracket | 1 |
| Wedge | 3 |
| Anemometer adapter | 1 |
| Display tray (indoor) | 1 |
| Display cover (indoor, optional, clear PETG) | 1 |

### Hardware

| Item | Qty | Used for |
|---|---|---|
| 1-1/4" EMT conduit | 1 | The pole. Length to suit your site |
| Raculety 160 × 160 × 90 mm IP65 box (WW2038) | 1 | Electronics, with its glands and vent from [parts and wiring](hardware.md) |
| M4 × 12 pan-head self-tapping screws (or #8 × 1/2"), stainless | 4 | Box to bracket |
| M5 × 12 bolts and nuts, stainless | 4 | Anemometer to adapter. Check the length against your anemometer's base |
| UV-resistant cable ties | a few | Optional, for the Cat6 down the pole |

### Tools

3.3 mm and 10–12 mm drills, a screwdriver, a small mallet or the handle of a screwdriver for the wedges, a hacksaw for the pole and a file.

## 2. Check the fits

Printers differ a little, so test the two press fits before printing everything:

- **Pegs:** press one louver onto the cap's sockets. It should need a firm push and then hold. Too loose: scale the louver to 100.5 %. Too tight to push on: scale it to 99.5 %.
- **Wedge:** slide a ring onto a short offcut of the pole and tap a wedge in. It should go about halfway into the ring before it tightens.

## 3. Radiation shield

![Radiation shield](../images/print/assembled-shield.jpg)

1. **Sensor.** Plug the 400 mm STEMMA QT cable into one end of the BME688 board. Slide the board down between the two rails in the middle of the base, cable end first, so its edges run in the grooves. Feed the cable down through the hole under the board, then press it into the groove under the arm.
2. **Louvers.** Press the first louver onto the four pegs on the base, skirt pointing down. Press the next one onto that, and so on for all six. Push each one straight down at all four pegs until its posts sit on the ones below.
3. **Cap.** Press the cap on top, roof side up (the opposite way to how it printed).

The shield can be pulled apart again by working each louver off evenly.

## 4. Electronics box

![Box on its bracket](../images/print/assembled-box.jpg)

1. Fit the electronics, glands and vent in the box as in [parts and wiring](hardware.md#enclosure). Put the gland for the sensor cable on the bottom, toward the back.
2. Lay the bracket with its pads up and set the box on them, back down and centred. The bracket works either way up; the two rings end up on the side away from the box.
3. Drill **3.3 mm** through each of the box's four corner mounting holes into the bracket pads, about 8 mm deep.
4. Drive the four M4 self-tapping screws from inside the box. Snug, not tight.

## 5. Anemometer

1. Bolt the anemometer to the slotted plate with four M5 bolts, nuts underneath. Slide them along the slots to match its holes.
2. Feed its cable down through the hole in the middle of the plate.

## 6. Put it on the pole

![From behind](../images/print/assembled-behind.jpg)

Everything slides down over the top of the pole, so do this before the anemometer goes on. With the pole lying down it's easiest to work from the top end.

1. **Cable hole.** Drill a 10–12 mm hole through one wall of the pole, just below where the box will sit, facing the box. File it smooth.
2. **Shield.** Slide the shield's ring down the pole to its final height, roughly 3–4 cm below where the box will sit. Turn the shield so the arm points away from where the box will face.
3. **Wedge it.** Push a wedge, thin end first, down into the pointed slot at the top of the ring. Tap it down until it's tight. Check the louvers are level first.
4. **Box.** Slide the bracket's two rings down the pole until the box is just above the shield. The shield sits behind the box, and its cap comes up to about the middle of the box. Tap a wedge into each ring the same way.
5. **Anemometer.** Pull the anemometer cable down the inside of the pole and out of the hole from step 1; stiff wire helps. Then push the adapter down over the top of the pole until the pole end touches the plate. The ribs inside make it a firm push fit.
6. Stand the pole up and fix it plumb in the ground, a post sleeve or brackets. Aim for:
   - the anemometer well above the roofline and nearby obstacles
   - the shield over grass rather than a hot roof, wall or paving, ideally 1.2–2 m above the ground.

To move anything later, tap its wedge up from underneath and slide the part.

## 7. Cables

| Cable | Route |
|---|---|
| BME688 (400 mm STEMMA QT) | Out of the hole under the sensor, along the groove under the shield arm, up the pole and into the box through the bottom gland (V3207). About 340 mm, so the 400 mm cable reaches with some slack |
| Anemometer | Down inside the pole, out of the drilled hole and in through the other bottom gland |
| Cat6 (PoE) | Up the pole to the bottom V3210 gland. Tie it to the pole every 30 cm |

Leave a **drip loop** (a dip below the gland) on every cable so water drips off before it reaches the box. Wiring inside the box: [parts and wiring](hardware.md#wiring).

## 8. Indoor display

![Display tray](../images/print/display-tray.jpg)

Works with a Pi Zero W, Zero WH or Zero 2 W (it needs a GPIO header: the WH has one soldered on). The Zero goes **under** the Rainbow HAT, and the HAT is the lid. "Left" and "right" below are as seen from the front, where the A/B/C touch pads are.

1. Plug the Zero's header into the HAT. If you've screwed the two together through their back corner holes (screws and standoffs, as in Pimoroni's kit), leave them in: the two back posts are rings, so the screw heads sit inside them while the Zero rests on the rims.
2. Hold the pair with the touch pads toward you. The Zero's micro-USB ports then face the wide opening in the front wall, and its SD card the opening in the left wall.
3. Tilt the pair so the front is raised a little (about the thickness of a finger, 6–8 mm, or up to about 15 mm), and slide the HAT's back edge in under the hook along the back wall. It should go in without forcing; the hook's angled lower edge guides it under. (Trays printed from 1.3.0 and earlier are a tight fit here and their snap tabs may not click over the HAT: reprint `display-tray.stl` and `display-cover.stl`.)
4. Swing the front down. The Zero's front holes drop onto the two short pins (2 mm, a loose fit), the HAT's front corners sit on the tall post and the corner block, and the two snap tabs (front-left corner and right side, behind the display) click over the HAT's edges. Check both tabs stand straight with their catch over the HAT: a tab left bent outwards stops the cover going on. The HAT's 14-pin header, its touch pads and the screw heads stay uncovered.
5. Power it through the front opening. The SD card comes straight out through the left opening without taking anything apart.
6. To take it out, push the two snap tabs outwards with a fingernail, lift the front and slide the back edge out from under the hook.
7. Optional clear cover: set it over the tray, open side to the front, and press it straight down until it stands on the tray's base band and its three catches click into the walls. The light tunnel under its top fits down over the 7 LEDs, so each lights its own spot on the top. The top is thinner (0.6 mm) over the display and LEDs so they read clearly. The light tunnel is one solid block with a bore per LED and a flat wall on the display side; it comes down around the LEDs so little light leaks sideways; print it in clear PETG with the top on a smooth plate. The cover leaves the touch pads, USB plugs and SD card free and keeps the HAT's snap tabs closed; to take it off, pull its sides out a little at the bottom and lift.

![Cover on the tray](../images/print/display-covered.jpg)

Software: [install](../software/install.md), role "indoor display".

## 9. Checks

- [ ] Every louver is the same way up and fully pressed down, and the stack doesn't rock.
- [ ] The air gap under the bottom louver and the cable hole are clear.
- [ ] All three wedges are tight, and nothing slides when you pull down on the shield and box.
- [ ] The anemometer spins freely.
- [ ] Every cable has a drip loop, and every gland is tight.
- [ ] `i2cdetect -y 1` on the Pi shows 0x48 (ADS1115) and 0x77 (BME688).
- [ ] The dashboard shows temperature, humidity, pressure and wind.

Check the wedges after the first big wind, and once a year.
