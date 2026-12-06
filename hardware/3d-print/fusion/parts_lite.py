# Pi Weather Station printed parts: Lite build (Pico 2 W + BME688, battery or solar).
# Runs after parts_v2.py (uses its helpers and shield parts). Same rules: sizes in mm,
# every part in PRINT orientation, bed = XZ plane at y = 0, +Y up.
#
# The Lite station is the full build's radiation shield (4 louvers + cap) on a
# lite-base, which plugs into the lite-pod: an open collar with a wall plate
# behind it. The electronics live in their own IP65 box below it, so the pod is
# only a mount: a thin ring, no floor, and the BME688 cable drops straight
# through. The plate takes two screws (wall, fence board, 6x6 post) or zip
# ties / hose clamps round a 4x4 post or a pole.

def teardrop_z(x, y, z0, z1, r):
    """Hole along Z for a part printed with +Y up: a circle with a 45-degree pointed
    top instead of a round roof, so it prints without support or bridging."""
    tip = box((x, y, (z0 + z1) / 2.0), (2 * r, 2 * r, z1 - z0), (1, 1, 0), (-1, 1, 0))   # half-diagonal r*sqrt2
    return U(cyl((x, y, z0), (x, y, z1), r), I(tip, bx(x - r, x + r, y, y + r * SQ2 + 0.01, z0, z1)))


POD_R = 52.0                  # outside radius (the shield above is 54: a 2 mm drip edge)
POD_WALL = 2.0
POD_H = 24.0                  # just tall enough for the plate's screw ears and zip-tie tunnels
FLANGE_W, FLANGE_T = 8.0, 2.0 # bed flange inside the ring: adhesion and stiffness
PLATE_Z = (-72.0, -66.0)      # wall plate: 12 mm air gap behind the shield (louvers reach z = -54)
PLATE_HALF_W = 68.0           # screw ears clear the pod and shield, so a driver reaches them (120 mm apart:
                              # walls and fences; 4x4 posts and poles use the zip-tie tunnels)
EAR_X = 60.0


def lite_base():
    """Shield floor for the Lite build: same posts, pegs and BME688 rails as shield-base,
    no arm. Sockets underneath (in the posts) take the pod's pegs; the cable hole drops
    straight into the pod."""
    b = yc(0, 0, 0, 3, 54)
    for x, z in B4:
        b = U(b, yc(x, z, 0, 15, 5))
        b = U(b, yc(x, z, 15, 15 + PEG_H, PEG_R))
    for sx in (-1, 1):
        b = U(b, bx(min(sx * 7.6, sx * 12.6), max(sx * 7.6, sx * 12.6), 0, 47, -4, 4))
    for sx in (-1, 1):
        lo, hi = (7.0, 9.1) if sx > 0 else (-9.1, -7.0)
        b = D(b, bx(lo, hi, 21, 48, -1.0, 1.0))
    b = D(b, yc(0, 0, -1, 4, 4.5))                       # cable hole under the board
    for x, z in B4:
        b = socket(b, x, z, 0, False)
    return b


def lite_pod():
    """Shield mount, ring on the bed. An open collar (no floor: the cable drops straight
    through to the box below) with four columns carrying pegs into the lite-base; the
    wall plate behind has two screw ears and two zip-tie tunnels."""
    zp0, zp1 = PLATE_Z
    b = yc(0, 0, 0, POD_H, POD_R)
    b = D(b, yc(0, 0, -1, POD_H + 1, POD_R - POD_WALL))                     # thin ring
    b = U(b, D(yc(0, 0, 0, FLANGE_T, POD_R), yc(0, 0, -1, FLANGE_T + 1, POD_R - FLANGE_W)))
    b = U(b, bx(-PLATE_HALF_W, PLATE_HALF_W, 0, POD_H, zp0, zp1))          # wall plate
    b = U(b, bx(-16, 16, 0, POD_H, zp1 - 1, -POD_R + 6))                   # stand-off block
    for sx in (-1, 1):                                                      # 45-degree gussets
        g = box((sx * 16, POD_H / 2.0, zp1), (14 * SQ2, POD_H, 14 * SQ2), (1, 0, 1), (0, 1, 0))
        b = U(b, I(g, bx(-40, 40, 0, POD_H, zp1 - 1, -40)))
    for x, z in B4:
        b = U(b, yc(x, z, 0, POD_H, 5))
        b = U(b, yc(x, z, POD_H, POD_H + PEG_H, PEG_R))
    # zip-tie tunnels through the stand-off block (diamond section: prints without support)
    for y in (POD_H * 0.25, POD_H * 0.75):
        b = D(b, diamond_x(y, (zp1 - 1 + (-POD_R + 6)) / 2.0, -20, 20, 3.5))
    # screw ears: 4.5 mm holes with a 9 mm counterbore, for #8 / 4 mm wood or masonry screws
    for sx in (-1, 1):
        for y in (POD_H * 0.3, POD_H * 0.7):
            b = D(b, teardrop_z(sx * EAR_X, y, zp0 - 1, zp1 + 1, 2.25))
            b = D(b, teardrop_z(sx * EAR_X, y, zp1 - 2.5, zp1 + 1, 4.5))
    return b


# Solar panel mount for the Harbor Freight 57681 panel (7 x 5 x 1 in). The panel's
# back has an 18 mm (inside) split socket with a wing-nut clamp and a key tab, which
# normally slides onto its ground stake. This part is a stake on an arm: screw or
# zip-tie the plate to the post above the station, slide the socket onto the spigot,
# tighten the wing nut. The panel's own hinge sets the tilt; the four key grooves set
# which way it faces, in 90-degree steps.
SPIGOT_D = 17.5               # socket is 18 mm inside: 0.25 mm clearance all round
SPIGOT_H = 45.0
KEY_W, KEY_D = 6.0, 3.0       # grooves for the socket's key tab (file the tab if it's wider)
ARM_L = 75.0                  # post face to spigot centre: room for the panel to swing clear
PLATE_H = 110.0


def solar_mount():
    """Printed as used: arm flat on the bed, plate rising at the back, spigot rising at
    the front. No supports."""
    zc = ARM_L
    b = bx(-30, 30, 0, PLATE_H, -6, 0)                                    # plate (back at z = -6)
    b = U(b, bx(-15, 15, 0, 10, -6, zc))                                  # arm
    b = U(b, yc(0, zc, 0, 10, 15))                                        # rounded arm end
    g = box((0, 10, 0), (12, 40 * SQ2, 40 * SQ2), (0, 1, 1), (0, 1, -1))  # 45-degree gusset
    b = U(b, I(g, bx(-6, 6, 10, 50, 0, 40)))
    r = SPIGOT_D / 2.0
    b = U(b, yc(0, zc, 10, 10 + SPIGOT_H - 2, r))                         # spigot
    b = U(b, yc(0, zc, 10 + SPIGOT_H - 2, 10 + SPIGOT_H, r, r - 1.5))     # chamfered tip
    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):                     # key grooves
        cx, cz = dx * (r - KEY_D / 2.0 + 0.5), zc + dz * (r - KEY_D / 2.0 + 0.5)
        hx, hz = (KEY_D + 1) / 2.0 if dx else KEY_W / 2.0, (KEY_D + 1) / 2.0 if dz else KEY_W / 2.0
        b = D(b, bx(cx - hx, cx + hx, 14, 10 + SPIGOT_H + 1, cz - hz, cz + hz))
    # two screws (#8 / 4 mm, counterbored) above the gusset, where a driver can reach
    for y in (68.0, 98.0):
        b = D(b, teardrop_z(0, y, -7, 1, 2.25))
        b = D(b, teardrop_z(0, y, -2.5, 1, 4.5))
    # zip-tie or hose-clamp holes either side, for a 4x4 post or a pole
    for sx in (-1, 1):
        for y in (60.0, 95.0):
            b = D(b, diamond_z(sx * 21, y, -7, 1, 4.0))
    return b


LITE_PARTS = [
    ('lite-base', lite_base, 1),
    ('lite-pod', lite_pod, 1),
    ('solar-mount', solar_mount, 1),
]
