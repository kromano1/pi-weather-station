# Assembly guide

How the 3D-printed parts, the electronics and the mast go together. Print the parts first: [hardware/3d-print](../hardware/3d-print/README.md). Electronics, wiring and the box: [HARDWARE.md](HARDWARE.md).

![Assembled station](images/print/assembled.jpg)

From the top down: the anemometer on its adapter at the top of the mast, then the electronics box on the backplate with the hood over it, and the radiation shield on its arm beside the box.

<sub>Renders use a stand-in mast and box.</sub>

## Contents

1. [What you need](#1-what-you-need)
2. [Prepare the printed parts](#2-prepare-the-printed-parts)
3. [Radiation shield](#3-radiation-shield)
4. [Enclosure](#4-enclosure)
5. [Anemometer adapter](#5-anemometer-adapter)
6. [Put it on the mast](#6-put-it-on-the-mast)
7. [Cables](#7-cables)
8. [Indoor display](#8-indoor-display)
9. [Checks](#9-checks)

## 1. What you need

### Printed parts

| Part | Qty |
|---|---|
| Shield louver | 6 |
| Shield cap | 1 |
| Shield base and arm | 1 |
| Enclosure backplate | 1 |
| Enclosure hood | 1 |
| Anemometer adapter | 1 |
| Display tray (indoor) | 1 |

### Hardware

Use stainless steel (A2 or 304) for everything outdoors.

| Item | Qty | Used for |
|---|---|---|
| 1-1/4" EMT conduit, 10 ft | 1 | Mast. Any pole up to 44 mm works with the clamps, but the anemometer adapter is sized for 1-1/4" EMT |
| M4 threaded rod, cut to 190 mm | 4 | Shield stack |
| M4 nuts (4 plain, 4 nyloc) and M4 washers | 8 + 8 | Shield stack |
| Hose clamps, SAE #32 (about 40–64 mm) | 4 | Shield arm (2) and backplate (2) |
| M4 × 16 bolts, nuts and washers | 6 | Box to backplate (4), hood to backplate (2) |
| M4 × 12 bolts and nuts | 4 | Anemometer to adapter. Check the length against your anemometer's base |
| M5 × 10 set screws | 3 | Adapter to mast |
| M2.5 × 6 screws | 2 | BME688 to the shield base |
| M2.5 × 11 male–female standoffs and M2.5 × 5 screws | 4 + 6 | Indoor display |
| Rubber or neoprene washers, M4 | 4 | Seal the box bolts |
| UV-resistant cable ties | ~10 | Cables along the arm and mast |
| Cable gland PG7 | 1 | The Qwiic cable to the shield (Heyco V3207 in HARDWARE.md) |

### Tools

4.5 mm drill, M5 tap, hex keys, 7 mm and 8 mm spanners, a flat screwdriver or 7 mm nut driver for the hose clamps, a hacksaw for the rod and mast, a file, and a 10–12 mm drill for the cable hole in the mast.

## 2. Prepare the printed parts

1. Remove any brim and clean the bed side with a deburring tool.
2. Run a **4.5 mm drill** through the four rod holes in each louver, the cap and the base, and through the bolt holes in the backplate and hood. This takes off the slight undersize most printers leave on small holes.
3. Tap the three side holes in the anemometer adapter with an **M5 tap**.
4. Cut the threaded rod into four 190 mm lengths and file the ends so nuts start easily.

## 3. Radiation shield

![Radiation shield on the mast](images/print/assembled-shield.jpg)

1. **Sensor.** Screw the BME688 breakout onto the two tall posts in the middle of the base with M2.5 × 6 screws. Plug the 400 mm STEMMA QT cable into it and feed the cable down through the round cable hole beside the posts.
2. **Rods.** Push the four rods up through the spacer posts on the base. Put a washer and plain nut on each from underneath, with about 3 mm of rod showing.
3. **Louvers.** Slide the six louvers down the rods, all with the skirt pointing down. Their round bosses sit on each other, so the spacing sets itself. There is a 12 mm gap under the bottom louver for air to come in.
4. **Cap.** Put the cap on top, roof side up (the opposite way to how it printed). Add a washer and nyloc nut to each rod.
5. Tighten the top nuts **evenly and only until snug**. The bosses carry the load, so crushing them doesn't make the stack stronger, and it can crack a louver.
6. Cut the rods about 5 mm above the nuts if they stick up further.

## 4. Enclosure

![Enclosure on the mast](images/print/assembled-enclosure.jpg)

1. **Box to backplate.** Hold the box against the flat front of the backplate (the side without the V-blocks), centred. Use the box's own mounting holes if it has them (usually in the corners under the lid). Otherwise drill four 4.5 mm holes in the back wall, never the floor. Push M4 × 16 bolts from inside the box, with a rubber washer under each head, through the box and the diagonal slots. Slide each bolt along its slot until it lines up. Put a washer and nut on the back.
2. **Hood.** Bolt the hood's back flange to the two holes at the top of the backplate with M4 × 16 bolts, nuts on the back. The roof sits about 4 cm above the box and overhangs the front. The small lip on the front edge points down and acts as a drip edge.
3. Fit the cable glands, vent and electronics as in [HARDWARE.md](HARDWARE.md#enclosure). Keep the ADS1115 near the bottom of the box so the 400 mm sensor cable reaches the shield.

## 5. Anemometer adapter

![Anemometer adapter on the mast](images/print/assembled-anemometer.jpg)

1. Bolt the anemometer to the slotted plate with M4 bolts, nuts underneath. Slide the bolts along the slots to match its holes.
2. Feed the anemometer cable down through the hole in the middle of the plate.
3. Thread the three M5 set screws in until they just show inside the sleeve. Leave them loose for now.

## 6. Put it on the mast

It's easier to fit everything with the mast lying across two trestles, then stand it up. If the mast is already up, do the same steps from a ladder.

1. **Cable hole.** Decide where the bottom of the box will be. Drill a 10–12 mm hole through one wall of the mast about 5 cm below that point, facing the back of the box. File the edges smooth so they don't cut the cable.
2. **Anemometer cable.** Push the anemometer cable down the inside of the mast and pull it out through that hole. A length of stiff wire as a fish tape helps.
3. **Adapter.** Slide the adapter's sleeve down over the top of the mast until the mast end touches the plate. Tighten the three set screws evenly. Point the anemometer's north mark (if it has one) where you want it before tightening.
4. **Enclosure.** Put the backplate's two V-blocks against the mast. Push a hose clamp through the slot in each block, wrap it round the mast and tighten. The clamp's screw housing should sit at the side, not behind the backplate. The bottom of the box sits above the cable hole from step 1.
5. **Shield.** Clamp the shield arm to the mast **between the backplate's two clamps**, pointing to the side, so the shield sits beside the box rather than in front of it. Use the same hose-clamp method through the two slots in the arm's block. Turn the shield to the side of the box that gets the least sun. Check the louvers are level.
6. Stand the mast up and set it in the ground, a post sleeve or brackets, as plumb as you can. The anemometer should be well above the roofline and nearby obstacles. The shield should be over grass rather than a hot roof, wall or paving, ideally 1.2–2 m above the ground.

## 7. Cables

| Cable | Route |
|---|---|
| BME688 (400 mm STEMMA QT) | Out of the shield base's cable hole, along the underside of the arm, across to the box and in through the bottom PG7 gland (V3207) to the ADS1115. Tie it to the arm every 5 cm |
| Anemometer | Down inside the mast, out of the drilled hole and in through the other bottom PG7 gland |
| Cat6 (PoE) | Up the mast to the bottom V3210 gland. Tie it to the mast every 30 cm |

Leave a **drip loop** (a dip below the gland) on every cable so water drips off before it reaches the box. Wiring inside the box: [HARDWARE.md](HARDWARE.md#wiring).

## 8. Indoor display

![Display tray](images/print/display-tray.jpg)

1. Screw four M2.5 × 11 male–female standoffs through the Pi Zero 2 W's mounting holes into the four short posts in the tray. The male threads cut their own thread in the plastic. Go gently.
2. Put the micro-USB ports toward the wide notch in the front wall, and the SD card toward the notch in the left wall.
3. Push the Rainbow HAT onto the Zero's GPIO header. It sits on the two tall posts at the front and the standoffs at the back.
4. Screw it down with M2.5 × 5 screws into the standoffs at the back and into the two tall posts at the front.
5. Power it through the notch. Software: [README](../README.md#install), role "indoor display".

## 9. Checks

- [ ] The shield stack is snug and doesn't rock, and every louver is the same way up.
- [ ] The shield's cable hole and air gap at the bottom are not blocked.
- [ ] The box bolts have rubber washers inside, and every gland is tight.
- [ ] All four hose clamps are tight, and nothing slides when you pull down on the shield and box.
- [ ] The anemometer spins freely and its set screws are tight.
- [ ] Every cable has a drip loop.
- [ ] `i2cdetect -y 1` on the Pi shows 0x48 (ADS1115) and 0x77 (BME688).
- [ ] The dashboard shows temperature, humidity, pressure and wind.

Check the clamps and the shield stack again after the first big wind, and once a year.
