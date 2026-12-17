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


# Pole option (a second, alternative print of the pod and the solar mount): the flat plate
# becomes a V-block that sits on a round pole, 25 to 50 mm across, held by two hose clamps
# (1/2 in / 12.7 mm band) through slots across the block. Print the wall OR the pole version.
POLE_DEPTH = 30.0             # block depth, front face to back
V_DEPTH = 20.0                # 90-degree V: 40 mm across at the back, holds 25-50 mm poles
BAND_W, BAND_T = 14.0, 3.5    # hose-clamp slot (fits a 12.7 mm band; zip ties too)


def pole_block(b, half_w, y0, y1, zf):
    """Add the block behind the front face zf (its back is at zf - POLE_DEPTH)."""
    return U(b, bx(-half_w, half_w, y0, y1, zf - POLE_DEPTH, zf))


def pole_cuts(b, half_w, y0, y1, zf, band_ys):
    """V-groove up the back of the block (vertical faces: no overhang) and the clamp
    slots across it, just in front of the groove so the band pulls the pole into the V."""
    zb = zf - POLE_DEPTH
    s = V_DEPTH * SQ2
    b = D(b, box((0, (y0 + y1) / 2.0, zb), (s, y1 - y0 + 2, s), (1, 0, 1), (0, 1, 0)))
    for y in band_ys:
        b = D(b, bx(-half_w - 1, half_w + 1, y - BAND_W / 2, y + BAND_W / 2,
                    zb + V_DEPTH + 2, zb + V_DEPTH + 2 + BAND_T))
    return b


POLE_POD_H = 56.0             # the pod's pole block rises above the ring (behind the shield)


def lite_pod(pole=False):
    """Shield mount, ring on the bed. An open collar (no floor: the cable drops straight
    through to the box below) with four columns carrying pegs into the lite-base; the
    wall plate behind has two screw ears and two zip-tie tunnels. pole=True: a V-block
    for a round pole instead of the plate."""
    zp0, zp1 = PLATE_Z
    b = yc(0, 0, 0, POD_H, POD_R)
    b = D(b, yc(0, 0, -1, POD_H + 1, POD_R - POD_WALL))                     # thin ring
    b = U(b, D(yc(0, 0, 0, FLANGE_T, POD_R), yc(0, 0, -1, FLANGE_T + 1, POD_R - FLANGE_W)))
    if pole:
        b = pole_block(b, 30, 0, POLE_POD_H, zp1)
    else:
        b = U(b, bx(-PLATE_HALF_W, PLATE_HALF_W, 0, POD_H, zp0, zp1))      # wall plate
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
    if pole:
        return pole_cuts(b, 30, 0, POLE_POD_H, zp1, (12.0, POLE_POD_H - 12.0))
    # screw ears: 4.5 mm holes with a 9 mm counterbore, for #8 / 4 mm wood or masonry screws
    for sx in (-1, 1):
        for y in (POD_H * 0.3, POD_H * 0.7):
            b = D(b, teardrop_z(sx * EAR_X, y, zp0 - 1, zp1 + 1, 2.25))
            b = D(b, teardrop_z(sx * EAR_X, y, zp1 - 2.5, zp1 + 1, 4.5))
    return b


# Solar panel mount for the Harbor Freight 57681 panel (7 x 5 x 1 in). A socket for the
# light's own stake tube; the panel's socket goes on the stake's other end, as it came,
# turned so the panel hangs back over the mount. The socket leans out from the wall at
# 45 degrees, so the stake itself carries the panel out: with the panel turned back it
# needs only ~105 mm, so the socket's foot sits right in the wall plate (no arm). The
# panel's hinge still sets its tilt, and its key grooves which way it faces.
SOCKET_ID = 18.4              # clearance round an ~18 mm stake tube
SOCKET_WALL = 4.0
SOCKET_H = 45.0               # depth the stake goes in
SET_SCREW_R = 1.6             # pilot for a #6 / M3.5 self-tapping screw that locks the stake
SOCKET_TILT = 45.0            # socket axis, degrees out from vertical (away from the wall)
SOCKET_Z = -7.0               # where the socket's axis starts, from the plate front: its foot sits
                              # in the plate. The panel goes on turned back over the mount, so it
                              # only needs to be ~105 mm out (12 mm from the wall with it flat)
SOCKET_Y = 6.0                # ... and its height
FLOOR_T = 18.0                # along the axis, from that point to the bottom of the bore
STAKE_L = 140.0               # stake from the bore's floor to the panel's socket (for renders)
ARM_L = SOCKET_Z              # kept for render.py
PLATE_H = 110.0


def socket_axis():
    """(start point, unit direction) of the socket's axis, in part coordinates."""
    t = math.radians(SOCKET_TILT)
    return (0.0, SOCKET_Y, SOCKET_Z), (0.0, math.cos(t), math.sin(t))


def _along(p, d, t):
    return (p[0] + d[0] * t, p[1] + d[1] * t, p[2] + d[2] * t)


POLE_SOLAR_H = 90.0
BRACE = 50.0                  # brace leg length, up the plate and out along the bed


def solar_mount(pole=False):
    """Printed as used: plate rising from the bed, the socket leaning out at 45 degrees
    from its foot (open at the top: the stake drops in), on a 45-degree brace. Every
    overhang is 45 degrees, so no supports. pole=True: a V-block for a round pole
    instead of the plate."""
    ro = SOCKET_ID / 2.0 + SOCKET_WALL
    p, d = socket_axis()
    top = FLOOR_T + SOCKET_H
    if pole:
        b = pole_block(bx(-15, 15, 0, 12, -1, 0), 25, 0, POLE_SOLAR_H, 0)
    else:
        b = bx(-30, 30, 0, PLATE_H, -6, 0)                                # plate (back at z = -6)
    # brace under the socket: a 45-degree triangle from the plate down to the bed
    g = box((0, 0, 0), (16, BRACE * SQ2, BRACE * SQ2), (0, 1, 1), (0, 1, -1))
    b = U(b, I(g, bx(-8, 8, 0, BRACE, -1, BRACE)))
    tube = cyl(_along(p, d, -20), _along(p, d, top), ro)
    b = U(b, I(tube, bx(-40, 40, 0, 200, -6, 200)))                       # socket, cut flat at the bed
    b = D(b, cyl(_along(p, d, FLOOR_T), _along(p, d, top + 1), SOCKET_ID / 2.0))   # bore
    # drain: straight down through the bed from the bore floor's lowest point (its outer edge)
    f = _along(p, d, FLOOR_T)
    n = (0.0, -d[2], d[1])                                                # in the floor, pointing down
    lo = _along(f, n, SOCKET_ID / 2.0 - 2.2)
    b = D(b, yc(lo[0], lo[2], -1, lo[1] + 2, 2.0))
    # set screw through the socket's side, to lock the stake
    c = _along(p, d, top - 12)
    b = D(b, cyl(c, (ro + 1, c[1], c[2]), SET_SCREW_R))
    if pole:
        return pole_cuts(b, 25, 0, POLE_SOLAR_H, 0, (30.0, 75.0))
    # two screws (#8 / 4 mm, counterbored) above the socket, where a driver can reach
    for y in (78.0, 100.0):
        b = D(b, teardrop_z(0, y, -7, 1, 2.25))
        b = D(b, teardrop_z(0, y, -2.5, 1, 4.5))
    # zip-tie or hose-clamp holes either side, for a 4x4 post
    for sx in (-1, 1):
        for y in (70.0, 100.0):
            b = D(b, diamond_z(sx * 21, y, -7, 1, 4.0))
    return b


# Pole mount for the electronics box: an Otdorpatio-style 100 x 68 x 50 mm IP65 box with
# fixed ears (133 mm over the ears, holes 114 x 42 mm centre to centre). Box upright on the
# pole, ears top and bottom; four #8 / M4 self-tapping screws through the ears into the
# block, and two hose clamps through the slots, like the pod's pole version.
BOX_HOLES = (114.0, 42.0)     # ear holes, centre to centre: along the pole, across it
BOX_PLATE_W = 60.0            # plate width (the box is 68 wide: 4 mm over each side)
BOX_EDGE = 8.0                # hole centre to the plate's top and bottom edge
BOX_PILOT_R = 1.65            # pilot for a #8 / M4 self-tapping screw
BOX_PILOT_DEPTH = 18.0


def box_mount_pole():
    """Printed standing, as used (+Y up the pole): a V-block the full width of the box's
    ears, the box on its flat front, two hose-clamp slots straight across. The screw
    pilots go into the block, above and below the slots."""
    hl, hw = BOX_HOLES
    h = hl + 2 * BOX_EDGE
    half = BOX_PLATE_W / 2
    b = pole_block(bx(-half, half, 0, h, -1, 0), half, 0, h, 0)
    for sx in (-1, 1):
        for y in (BOX_EDGE, BOX_EDGE + hl):
            b = D(b, teardrop_z(sx * hw / 2, y, -BOX_PILOT_DEPTH, 1, BOX_PILOT_R))
    return pole_cuts(b, half, 0, h, 0, (h * 0.3, h * 0.7))


LITE_PARTS = [
    ('lite-base', lite_base, 1),
    ('lite-pod', lite_pod, 1),
    ('solar-mount', solar_mount, 1),
    # pole option: print these instead of lite-pod / solar-mount
    ('lite-pod-pole', lambda: lite_pod(True), 1),
    ('solar-mount-pole', lambda: solar_mount(True), 1),
    ('lite-box-mount-pole', box_mount_pole, 1),
]
