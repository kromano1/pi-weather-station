"""Pi Weather Station 3D-printed parts, v2 (hardware-light), for Autodesk Fusion.

Builds every part from numbers into the open design (it first deletes the
components already in it, so use a new design). Each part becomes a component,
modelled in its print orientation: bed = XZ plane, +Y up (Fusion's "Y up").

Run: Utilities > Add-Ins > Scripts and Add-Ins > Create (Python), paste this
file over the generated one and Run. Or Text Commands (Ctrl+Alt+C), "Py":
    exec(open(r'<path to this file>').read())

Edit the sizes near the top (MAST_D, BOX_W/H/D ...) for another pole or box.
"""
import adsk.core, adsk.fusion, math, traceback
app = adsk.core.Application.get()
des = adsk.fusion.Design.cast(app.activeProduct)
root = des.rootComponent
T = adsk.fusion.TemporaryBRepManager.get()
BT = adsk.fusion.BooleanTypes


def _P(p):
    return adsk.core.Point3D.create(p[0] / 10.0, p[1] / 10.0, p[2] / 10.0)


def _V(v):
    vec = adsk.core.Vector3D.create(*[float(c) for c in v])
    vec.normalize()
    return vec


def box(c, s, ld=(1, 0, 0), wd=(0, 1, 0)):
    return T.createBox(adsk.core.OrientedBoundingBox3D.create(_P(c), _V(ld), _V(wd), s[0] / 10.0, s[1] / 10.0, s[2] / 10.0))


def cyl(a, b, r, r2=None):
    return T.createCylinderOrCone(_P(a), r / 10.0, _P(b), (r if r2 is None else r2) / 10.0)


def U(a, b):
    T.booleanOperation(a, b, BT.UnionBooleanType)
    return a


def D(a, b):
    T.booleanOperation(a, b, BT.DifferenceBooleanType)
    return a


def I(a, b):
    T.booleanOperation(a, b, BT.IntersectionBooleanType)
    return a


def xform(m, cols, t):
    M = adsk.core.Matrix3D.create()
    M.setWithCoordinateSystem(_P(t), _V(cols[0]), _V(cols[1]), _V(cols[2]))
    T.transform(m, M)
    return m

# Pi Weather Station printed parts, v2: hardware-light.
# Part code only. Needs a backend that defines box, cyl, U, D, I, xform
# (see backend_trimesh.py for checking and the Fusion script header).
# All sizes in mm. Every part is returned in PRINT orientation: bed = XZ plane at y = 0, +Y up.
import math

SQ2 = math.sqrt(2)

# ---- shared sizes -------------------------------------------------------------
MAST_D = 38.4                 # 1-1/4" EMT outside diameter
MAST_R = MAST_D / 2
RB = MAST_R + 0.5             # collar bore radius (1 mm diametral clearance)
APEX = RB * SQ2               # teardrop apex distance from the bore centre
B4 = [(45, 0), (-45, 0), (0, 45), (0, -45)]   # shield peg positions
PEG_R, SOCK_R, SOCK_D, PEG_H = 3.0, 3.25, 5.0, 4.0


WEDGE_L, WEDGE_B0, WEDGE_SLOPE = 50.0, 20.2, 0.0625   # wedge: bottom from 20.2 to 17.075 mm off the bore centre
SHIELD_ARM = 92.0                              # shield centre to mast centre
SHIELD_Z = -155.0                              # shield collar bottom, below the box (box centre = 0)


# ---- helpers -----------------------------------------------------------------

def bx(x0, x1, y0, y1, z0, z1):
    return box(((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0), (x1 - x0, y1 - y0, z1 - z0))


def yc(x, z, y0, y1, r, r2=None):
    return cyl((x, y0, z), (x, y1, z), r, r2)


def rbox(x0, x1, y0, y1, z0, z1, r, top=0.0, bottom=0.0):
    """Upright box with its four vertical edges rounded to radius r, and its top and
    bottom outside edges chamfered at 45 degrees by `top` / `bottom` (0 = square)."""
    b = U(bx(x0 + r, x1 - r, y0, y1, z0, z1), bx(x0, x1, y0, y1, z0 + r, z1 - r))
    for y, c in ((y1, top), (y0, bottom)):
        if c > 0:
            b = D(b, diamond_z(x0, y, z0 - 1, z1 + 1, c))
            b = D(b, diamond_z(x1, y, z0 - 1, z1 + 1, c))
            b = D(b, diamond_x(y, z0, x0 - 1, x1 + 1, c))
            b = D(b, diamond_x(y, z1, x0 - 1, x1 + 1, c))
    for cx in (x0 + r, x1 - r):
        for cz in (z0 + r, z1 - r):
            ya, yb = y0 + bottom, y1 - top
            b = U(b, yc(cx, cz, ya, yb, r))
            if bottom > 0:
                b = U(b, yc(cx, cz, y0, ya + 0.001, r - bottom, r))
            if top > 0:
                b = U(b, yc(cx, cz, yb - 0.001, y1, r, r - top))
    return b


def _add(p, v, k=1.0):
    return (p[0] + v[0] * k, p[1] + v[1] * k, p[2] + v[2] * k)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _n(v):
    l = math.sqrt(sum(c * c for c in v))
    return tuple(c / l for c in v)


def slot(cx, cz, ang, length, w, y0, y1):
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    s = box((cx, (y0 + y1) / 2.0, cz), (length, y1 - y0, w), (ca, 0, sa), (0, 1, 0))
    h = length / 2.0
    s = U(s, yc(cx + h * ca, cz + h * sa, y0, y1, w / 2.0))
    s = U(s, yc(cx - h * ca, cz - h * sa, y0, y1, w / 2.0))
    return s


def diamond_z(x, y, z0, z1, hd):
    """Square prism along Z, rotated 45 deg, centred (x, y), half-diagonal hd."""
    s = hd * SQ2
    return box((x, y, (z0 + z1) / 2.0), (s, s, z1 - z0), (1, 1, 0), (-1, 1, 0))


def diamond_x(y, z, x0, x1, hd):
    s = hd * SQ2
    return box(((x0 + x1) / 2.0, y, z), (s, s, x1 - x0), (0, 1, 1), (0, 1, -1))


def teardrop(c, a, u, L):
    """Collar bore: a circle of radius RB plus a 45-degree roof pointing along u (the wedge slot).
    c = start of the bore on its axis, a = axis (unit), L = length."""
    w = _cross(a, u)
    mid = _add(c, a, L / 2.0)
    body = cyl(c, _add(c, a, L), RB)
    sq = box(mid, (2 * RB, 2 * RB, L), _n(_add(u, w)), _n(_add(u, w, -1)))
    u0 = RB / SQ2                       # roof starts where its 45-degree sides touch the circle
    half = box(_add(mid, u, (u0 + APEX + 1) / 2.0), (APEX + 1 - u0, 2 * APEX + 2, L), u, w)
    return U(body, I(sq, half))


def collar_shell(c, a, u, L, r_out):
    """Outside of a vertical collar: a cylinder plus a 3 mm wall around the wedge roof."""
    w = _cross(a, u)
    mid = _add(c, a, L / 2.0)
    s = cyl(c, _add(c, a, L), r_out)
    hd = APEX + 3 * SQ2
    sq = box(mid, (hd * SQ2, hd * SQ2, L), _n(_add(u, w)), _n(_add(u, w, -1)))
    half = box(_add(mid, u, (hd + 10) / 2.0), (hd - 10, 2 * hd, L), u, w)
    return U(s, I(sq, half))


def socket(b, x, z, y_mouth, opens_up):
    """Peg socket with three crush ribs (0.15 mm interference on a 6 mm peg)."""
    if opens_up:
        y0, y1, ry0, ry1 = y_mouth - SOCK_D, y_mouth + 1, y_mouth - SOCK_D, y_mouth - 0.6
    else:
        y0, y1, ry0, ry1 = y_mouth - 1, y_mouth + SOCK_D, y_mouth + 0.6, y_mouth + SOCK_D
    b = D(b, yc(x, z, y0, y1, SOCK_R))
    if not opens_up:
        # Pointed (45-degree) ceiling instead of a flat one, so it prints without bridging.
        b = D(b, yc(x, z, y1 - 0.01, y1 + SOCK_R - 0.2, SOCK_R, 0.2))
    for ang in (90, 210, 330):
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        rib = box((x + 3.25 * ca, (ry0 + ry1) / 2.0, z + 3.25 * sa), (0.8, ry1 - ry0, 0.8), (ca, 0, sa), (0, 1, 0))
        b = U(b, rib)
    return b


# ---- radiation shield -----------------------------------------------------------

def louver():
    """Print 6. Skirt foot on the bed, pegs up, sockets underneath."""
    b = cyl((0, -20, 0), (0, 3, 0), 54, 31)
    b = D(b, cyl((0, -21, 0), (0, 0, 0), 52, 31))
    b = D(b, yc(0, 0, -30, 10, 31))
    for x, z in B4:
        b = U(b, yc(x, z, -20, 1, 5))
        b = U(b, yc(x, z, 1, 1 + PEG_H, PEG_R))
    for x, z in B4:
        b = socket(b, x, z, -20, False)
    return xform(b, ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 20, 0))


def cap():
    """Shield roof, printed upside down (bowl up). Sockets take the top louver's pegs."""
    b = cyl((0, 0, 0), (0, 23, 0), 31, 54)
    b = D(b, cyl((0, 3, 0), (0, 24, 0), 31, 52))
    for x, z in B4:
        # the post's underside follows the 45-degree bowl so nothing hangs in the air
        b = U(b, I(yc(x, z, 0, 23, 5), cyl((0, 1, 0), (0, 24, 0), 31, 54)))
    for x, z in B4:
        b = socket(b, x, z, 23, True)
    return b


def shield_base():
    """Floor, air-gap posts with pegs, BME688 slide-in rails, cable groove, arm and mast collar."""
    L = SHIELD_ARM
    b = yc(0, 0, 0, 3, 54)
    for x, z in B4:
        b = U(b, yc(x, z, 0, 15, 5))
        b = U(b, yc(x, z, 15, 15 + PEG_H, PEG_R))
    # BME688 rails: the 25.5 x 17.6 mm board slides down edge-first into 2 mm grooves
    for sx in (-1, 1):
        b = U(b, bx(min(sx * 7.6, sx * 12.6), max(sx * 7.6, sx * 12.6), 0, 47, -4, 4))
    # arm, collar and gusset
    b = U(b, bx(40, L - 22, 0, 12, -12, 12))
    col = collar_shell((L, 0, 0), (0, 1, 0), (0, 0, 1), 40, 26)
    b = U(b, col)
    b = U(b, diamond_z(L - 26, 12, -4, 4, 10))
    b = D(b, bx(-200, 300, -60, 0, -100, 100))
    # cuts
    for sx in (-1, 1):
        lo, hi = (7.0, 9.1) if sx > 0 else (-9.1, -7.0)
        b = D(b, bx(lo, hi, 21, 48, -1.0, 1.0))
    b = D(b, yc(0, 0, -1, 4, 4.5))                       # cable hole under the board
    b = D(b, bx(38, L - 27, -1, 5, -1.6, 1.6))           # cable groove under the arm
    for a in (45, 135, 225, 315):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        b = D(b, yc(30 * ca, 30 * sa, -1, 10, 6))       # vents
    b = D(b, teardrop((L, -1, 0), (0, 1, 0), (0, 0, 1), 42))
    return b


# ---- wedge ------------------------------------------------------------------------

def wedge_in_place():
    """Wedge along +Z (thin end at z = 0), roof (apex) along +Y, centred on the bore axis."""
    L = WEDGE_L
    b = box((0, 0, L / 2.0), (2 * RB, 2 * RB, L), (1, 1, 0), (-1, 1, 0))
    m = WEDGE_SLOPE
    n = _n((0, 1, m))
    p0 = (0, WEDGE_B0 - m * L / 2.0, L / 2.0)
    b = D(b, box(_add(p0, n, -50), (100, 100, 300), (1, 0, 0), n))
    b = D(b, bx(-50, 50, APEX - 0.6, APEX + 10, -1, L + 1))           # blunt the ridge
    return b


def wedge():
    """Print 3, lying on the flat (mast) face."""
    th = -math.atan(WEDGE_SLOPE)
    c, s = math.cos(th), math.sin(th)
    b = xform(wedge_in_place(), ((1, 0, 0), (0, c, s), (0, -s, c)), (0, 0, 0))
    return xform(b, ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, -WEDGE_B0 * c, 0))


# ---- anemometer and indoor display ------------------------------------------------

def anemometer_adapter():
    """Platform down. The sleeve slips over the mast top; six crush ribs make it a snug push fit."""
    b = yc(0, 0, 0, 6, 50)
    b = U(b, yc(0, 0, 6, 46, 23.5))
    b = D(b, yc(0, 0, 6, 47, RB))
    for i in range(6):
        a = math.radians(60 * i)
        ca, sa = math.cos(a), math.sin(a)
        rib = box((19.475 * ca, 26.0, 19.475 * sa), (0.85, 39.0, 1.2), (ca, 0, sa), (0, 1, 0))
        b = U(b, rib)
    b = D(b, yc(0, 0, -1, 7, 12.5))
    for a in (0, 90, 180, 270):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        b = D(b, slot(36.5 * ca, 36.5 * sa, a, 19, 5.5, -1, 7))
    return b


PIN_R = 1.0          # locating pins for the 2.75 mm holes: 2.0 mm, loose enough as printed
SCREW_HEAD_R = 3.1   # clears an M2.5 pan or cheese head (up to ~5.5 mm across, 2.5 mm tall)
HOOK_GAP = 0.8       # back hook underside above the HAT: room to tuck the edge in at an angle,
                     # allowing for the underside sagging a little as it prints (was 0.3: too tight)
HOOK_DEPTH = 1.8     # how far the hook reaches in from the back wall (over 1.3 mm of the HAT)
HOOK_LEAD = 1.0      # 45-degree lead-in on the hook's lower front edge
SNAP_CATCH = 2.2     # snap tab catch depth: reaches 1.2 mm over the HAT's edge
SNAP_SLOT = 1.2      # slots that free the snap tabs from the wall
SNAP_GAP = 0.7       # snap tab catch underside above the HAT: room for the edge to get under,
                     # allowing for the underside sagging as it prints (was 0.2: the catch
                     # ended up resting on the HAT's edge instead of clicking over it)


def display_tray():
    """Pi Zero W / WH / 2 W under a Pimoroni Rainbow HAT, the HAT on top as the lid.

    Tray coordinates: +Y up, the front wall (the HAT's A/B/C touch pads) at z = 0,
    the GPIO header at the back. Seen from the front, the Zero's SD card is on the left
    (+x wall here, since +x is to the viewer's left) and its micro-USB ports face the
    front wall, right of centre. The Zero hangs from the HAT on the screws through the
    two back corner holes; the two front posts pin the Zero, rings under the back
    holes carry it around the screw heads, and two front supports carry the HAT.
    The HAT goes in back edge first under a hook on the back wall, then the front is
    pressed down until two snap tabs (front-left corner, right side) click over it."""
    wt, fl, IW, IL = 2.0, 2.0, 67.0, 58.0
    hat_bottom = fl + 5 + 1.4 + 11.0            # 19.4: Zero on 5 mm posts, 11 mm header stack
    hat_top = hat_bottom + 1.6                  # 21.0
    top = hat_top + 2.4
    OW, OL = IW + 2 * wt, IL + 2 * wt
    ox, oz = wt + 1, wt + 1                     # Zero and HAT origin (both 65 mm wide)

    def zx(x):                                  # Zero x (from its SD-card end) -> tray x
        return ox + 65 - x

    # walls with rounded corners, inset by the cover's wall, on a base band that
    # lines up with the cover's outside (the chamfers on both make the seam line)
    E = COVER_GAP + COVER_WALL
    b = U(rbox(0, OW, 0, top, 0, OL, COVER_R - E),
          rbox(-E, OW + E, 0, BASE_H, -E, OL + E, COVER_R, top=SEAM_C, bottom=0.4))
    b = D(b, bx(wt, wt + IW, fl, top + 1, wt, wt + IL))
    # Zero: two front posts with locating pins, and two back posts that are rings: the
    # screws joining the Zero to the HAT go through its back holes, and their heads sit
    # in the middle of the ring while the Zero rests on the rim
    for hx in (3.5, 61.5):
        b = U(b, yc(ox + hx, oz + 29.5, fl, fl + 5, 3))
        b = U(b, yc(ox + hx, oz + 29.5, fl + 5, fl + 8, PIN_R))
        b = U(b, yc(ox + hx, oz + 52.5, fl, fl + 5, 4.4))
        b = D(b, yc(ox + hx, oz + 52.5, fl + 0.6, fl + 6, SCREW_HEAD_R))
    # HAT front corners: a post and pin on the left (seen from the front), a corner block
    # on the right that leaves room for the power plug beside it
    b = U(b, yc(ox + 61.5, oz + 3.5, fl, hat_bottom, 3))
    b = U(b, yc(ox + 61.5, oz + 3.5, hat_bottom, hat_bottom + 1.5, PIN_R))
    b = U(b, bx(wt, ox + 2.3, fl, hat_bottom, wt, oz + 8))
    # Fitting: tuck the HAT's back edge under the back hook, then press the front down
    # until the two snap tabs click over it. To take it out, push the tabs outwards.
    # Back hook: flat underside just above the HAT, the full width of the back wall, with
    # a lead-in on its lower front edge so the HAT's edge rides in under it.
    back_z = wt + IL
    hook_y, hook_z = hat_top + HOOK_GAP, back_z - HOOK_DEPTH
    b = U(b, D(bx(wt, wt + IW, hook_y, top, hook_z, back_z),
               diamond_x(hook_y, hook_z, wt - 1, wt + IW + 1, HOOK_LEAD)))
    # Snap tabs: a piece of wall cut free on both sides by slots, so it bends outwards,
    # with a 45-degree catch at the top: the HAT's edge pushes the ramp out of the way,
    # then the flat underside holds it down.
    y0, c = hat_top + SNAP_GAP, SNAP_CATCH
    slot_y = fl + 4                                  # tabs bend from here up (17 mm)
    # front, left corner (seen from the front): past the C pad, clear of the corner
    fx0, fx1 = ox + 57, ox + 64                      # tab wall
    for sx in (fx0 - SNAP_SLOT, fx1):
        b = D(b, bx(sx, sx + SNAP_SLOT, slot_y, top + 1, -1, wt + 0.5))
    catch = D(bx(ox + 59.5, fx1, y0, y0 + c, wt - 0.01, wt + c),
              diamond_x(y0 + c, wt + c, fx0 - 1, fx1 + 1, c))
    b = U(b, catch)
    # right side (seen from the front), behind the 4-digit display that runs almost to
    # the HAT's edge (front 9-33 mm) and in front of the back corner screw
    rz0, rz1 = oz + 34, oz + 46
    for sz in (rz0 - SNAP_SLOT, rz1):
        b = D(b, bx(-1, wt + 0.5, slot_y, top + 1, sz, sz + SNAP_SLOT))
    catch = D(bx(wt - 0.01, wt + c, y0, y0 + c, rz0, rz1),
              diamond_z(wt + c, y0 + c, rz0 - 1, rz1 + 1, c))
    b = U(b, catch)
    # grooves for the clear cover's catches, just above the base band
    for c in cover_catches():
        b = D(b, c["groove"])
    # room for the screw heads on the HAT's two back corners
    for hx in (3.5, 61.5):
        b = D(b, yc(ox + hx, oz + 52.5, hat_top, top + 1, 3.8))
    # micro-USB cable exit, front wall: both ports (power at 54 mm, data at 41.4 mm from the
    # SD end), wide and low enough for the plugs' overmoulds
    b = D(b, bx(zx(62), zx(33), fl + 1, top + 1, -1, wt + 0.01))
    # SD card, left wall (seen from the front): the card sits ~17 mm from the Zero's port
    # edge and sticks out past the board; a 22 mm opening down to the floor leaves room for
    # a finger and thumb to pull it straight out without lifting the HAT
    b = D(b, bx(wt + IW - 0.01, OW + COVER_GAP + COVER_WALL + 1, fl, top + 1, oz + 42.9 - 11, oz + 42.9 + 11))
    return b


# ---- box bracket (replaces the frame and hood) ------------------------------------
BR_T = 6.0                                     # bracket thickness
BR_C = BR_T + 0.5 + RB                         # mast centre height above the box back (26.2)
BR_COLLAR_Z = (-75, 45)                        # collar bottoms, in-use height from the box centre


def box_bracket():
    """Screws to the back of the 160 x 160 mm box through its four inside-corner holes
    (drill through them into the solid corner pads, then M4 self-tapping screws) and
    slides over the mast on two wedge-locked collars. Box side on the bed; +Y points away from the box (toward
    the mast); +Z is up in use."""
    b = bx(-12, 12, 0, BR_T, -78, 78)                                   # spine
    for ang in (45, 135):
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        b = U(b, box((0, BR_T / 2, 0), (2 * 64 * SQ2, BR_T, 16), (ca, 0, sa), (0, 1, 0)))
    top_c = BR_C + APEX + 3
    for z0 in BR_COLLAR_Z:
        b = U(b, bx(-24.7, 24.7, 0, top_c, z0, z0 + 30))
    for z0 in BR_COLLAR_Z:
        b = D(b, teardrop((0, BR_C, z0 - 1), (0, 0, 1), (0, 1, 0), 32))
    for sx in (-1, 1):
        for sz in (-1, 1):
            # solid 8 mm corner pad covering 34-79 mm from the centre each way: drill through
            # the box's own corner hole into it, then drive an M4 self-tapping screw
            b = U(b, bx(min(sx * 34, sx * 79), max(sx * 34, sx * 79), 0, 8, min(sz * 34, sz * 79), max(sz * 34, sz * 79)))
    return b


# ---- clear cover and light tunnel for the display tray ---------------------------
TRAY_OW, TRAY_OL, TRAY_TOP = 71.0, 62.0, 23.4     # display_tray() walls, outside
COVER_GAP = 0.25          # cover wall to tray wall
COVER_WALL = 1.8          # cover wall thickness
COVER_R = 4.5             # outside corner radius of the cover and the tray's base band
BASE_H = 3.0              # tray base band: the cover stands on it, flush with it
SEAM_C = 0.5              # chamfer on both sides of the seam: a fine shadow line
COVER_TOP_T = 1.0         # see-through top: printed face down on the bed
COVER_CEIL = 32.0         # inside height: 11 mm above the HAT, over the 4-digit display
                          # and the 14-pin breakout header (31 left the display's
                          # digits touching the top on a real HAT)
WINDOW_T = 0.6            # the top over the display and LEDs: 3 layers, much clearer than 1 mm
WINDOW = (3.5, 67.5, 34.5, 55.0, 3.0)  # x0, x1, z0, z1, corner radius: over the LED arc
                          # (to z 53); the top stays 1 mm thick round the display opening
WINDOW_CEIL = COVER_CEIL + COVER_TOP_T - WINDOW_T
DISPLAY_CUT = (9.5, 60.5, 33.0, 2.0)   # x0, x1, back edge (z), corner radius: the top is
                          # open over the 4-digit display (two 25.2 mm modules), joining the
                          # front opening, so the digits are seen directly. x0 is the right
                          # side seen from above with the front towards you, x1 the left.
DISPLAY_FLARE = 1.0       # the opening's edges flare out 45 degrees through the top
CATCH_Y = BASE_H + 2.2    # catch / groove height: just above the seam
CATCH_IN = 0.8            # catch reaches 0.55 mm into its groove
# Rainbow HAT LEDs 6..0 (tray x, z), measured from a photo against the HAT's
# mounting holes and made symmetric about the HAT's centre line
_LED = ((21.3, 43.0), (14.6, 46.3), (7.4, 48.2), (0.0, 48.7))
LEDS = tuple((35.5 + dx, z) for dx, z in _LED[:3]) + ((35.5, 48.7),) + \
    tuple((35.5 - dx, z) for dx, z in reversed(_LED[:3]))
LED_TOP = 21.0 + 1.6      # HAT top + APA102 height
TUNNEL_Y0 = LED_TOP - 0.6  # tunnel bottom: comes down round the LEDs (a printed cover showed
                          # a gap above them at LED_TOP + 0.4)
LED_CLEAR = 3.7           # bore radius at the bottom, round the 5 mm square LED bodies
                          # (corners 3.54 from the centre)
TUNNEL_R, TUNNEL_BORE, TUNNEL_DOT = 4.2, 3.2, 2.6


def cover_catches():
    """The cover's three catches, on the inside of its walls just above the seam, and
    the matching V grooves in the tray. The cover's thin walls bend out over the tray
    as it goes on, so the catches need no slots."""
    g, out = COVER_GAP, []
    for axis, wall, sgn, a0, a1 in (("x", TRAY_OW, 1, 8.0, 22.0),    # left, in front of the SD card
                                    ("x", 0.0, -1, 14.0, 28.0),      # right
                                    ("z", TRAY_OL, 1, 29.5, 41.5)):  # back, in the middle
        face = wall + sgn * g                                       # cover wall, inside
        lo, hi = sorted((face, face - sgn * CATCH_IN))
        if axis == "x":
            catch = I(diamond_z(face, CATCH_Y, a0, a1, CATCH_IN),
                      bx(lo, hi, CATCH_Y - 2, CATCH_Y + 2, a0, a1))
            groove = diamond_z(wall + sgn * 0.45, CATCH_Y, a0 - 0.75, a1 + 0.75, 1.1)
        else:
            catch = I(diamond_x(CATCH_Y, face, a0, a1, CATCH_IN),
                      bx(a0, a1, CATCH_Y - 2, CATCH_Y + 2, lo, hi))
            groove = diamond_x(CATCH_Y, wall + sgn * 0.45, a0 - 0.75, a1 + 0.75, 1.1)
        out.append(dict(catch=catch, groove=groove))
    return out


def _round_union(r, y0, y1):
    b = None
    for x, z in LEDS:
        c = yc(x, z, y0, y1, r)
        b = c if b is None else U(b, c)
    return b


def display_cover():
    """Clear cover over the Rainbow HAT and the tray. It stands on the tray's base
    band, its rounded outside flush with it, and three catches just above the seam snap
    into grooves in the tray's walls. Open at the front over the A/B/C touch pads and
    the USB plugs, and on the left over the SD card. A rim under the top holds the light
    tunnel. The top is open over the 4-digit display and covers the LEDs. Built in place
    over the tray, then turned over so the top prints on the bed."""
    E, g = COVER_GAP + COVER_WALL, COVER_GAP
    top = COVER_CEIL + COVER_TOP_T
    b = rbox(-E, TRAY_OW + E, BASE_H, top, -E, TRAY_OL + E, COVER_R, top=1.2, bottom=SEAM_C)
    b = D(b, rbox(-g, TRAY_OW + g, BASE_H - 1, COVER_CEIL, -g, TRAY_OL + g, COVER_R - COVER_WALL))
    # front open over the touch pads (front 3-7 mm, across 8.5-62.5 mm) and the USB
    # plugs; the top stops 8 mm in, its edge softened
    b = D(b, bx(7.0, 64.0, BASE_H - 1, top + 1, -E - 1, 8.0))
    b = D(b, diamond_x(top, 8.0, 6.0, 65.0, 1.0))
    # SD card (the tray's left wall opening)
    b = D(b, bx(TRAY_OW - 1, TRAY_OW + E + 1, BASE_H - 1, 16.0, 31.9, 53.9))
    # relief over the HAT's two snap tabs: a tab only just out of line (or not quite
    # closed over the HAT) would otherwise jam the cover 0.25 mm away
    R, y_lo = 0.7, 8.0
    b = D(b, bx(-g - R, 0.0, y_lo, 25.5, 35.0, 51.0))               # side tab (z 37-49)
    b = D(b, bx(57.5, 70.0, y_lo, 25.5, -g - R, 0.0))               # front tab (x 60-67)
    # thinner top over the LEDs: easier to see through
    x0, x1, z0, z1, r = WINDOW
    b = D(b, rbox(x0, x1, COVER_CEIL - 1, WINDOW_CEIL, z0, z1, r))
    # open over the display, its left, right and back edges flared out to the top: the
    # body cut away is the opening's size at the top's underside and grows 45 degrees
    # (a bottom chamfer) to DISPLAY_FLARE bigger at the outside
    cx0, cx1, cz1, cr = DISPLAY_CUT
    F = DISPLAY_FLARE
    b = D(b, rbox(cx0, cx1, COVER_CEIL - 1, COVER_CEIL + 0.01, -5.0, cz1, cr))
    b = D(b, rbox(cx0 - F, cx1 + F, COVER_CEIL, top + 1, -5.0 - F, cz1 + F, cr + F, bottom=F))
    for c in cover_catches():
        b = U(b, c["catch"])
    # light tunnel over the LEDs, part of the cover
    b = U(b, _light_tunnel())
    return _cover_print(b)


def _cover_print(b):
    """Turn a part built over the tray into the cover's print position: upside down,
    the see-through top on the bed."""
    return xform(b, ((1, 0, 0), (0, -1, 0), (0, 0, -1)), (0, COVER_CEIL + COVER_TOP_T, TRAY_OL))


def _light_tunnel():
    """Tubes over the HAT's 7 LEDs, grown from the underside of the cover's top and
    stopping just above the LEDs, so each LED lights its own spot on the top instead
    of spreading. Built over the tray, like the cover."""
    y0, y1 = TUNNEL_Y0, WINDOW_CEIL + 0.01         # up to the thin window's underside
    b = _round_union(TUNNEL_R, y0, y1)
    for x, z in LEDS:
        b = D(b, yc(x, z, y0 - 1, y1 - 1.5, TUNNEL_BORE))
        b = D(b, yc(x, z, y1 - 1.5 - 0.001, WINDOW_CEIL, TUNNEL_BORE, TUNNEL_DOT))
        b = D(b, yc(x, z, y0 - 1, LED_TOP + 0.3, LED_CLEAR))    # room round the LED body
    return b


PARTS = [
    # name, function, how many to print
    ('shield-louver', louver, 6),
    ('shield-cap', cap, 1),
    ('shield-base', shield_base, 1),
    ('box-bracket', box_bracket, 1),
    ('mast-wedge', wedge, 3),
    ('anemometer-adapter', anemometer_adapter, 1),
    ('display-tray', display_tray, 1),
    ('display-cover', display_cover, 1),
]


def _add_comp(name, body):
    occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    c = occ.component
    c.name = name
    bf = c.features.baseFeatures.add()
    bf.startEdit()
    nb = c.bRepBodies.add(body, bf)
    nb.name = name
    bf.finishEdit()


def build(clear=True):
    des.activateRootComponent()
    if clear:
        for i in range(root.occurrences.count - 1, -1, -1):
            root.occurrences.item(i).deleteMe()
    x = 0.0
    for name, fn, n in PARTS:
        try:
            body = fn()
            bb = body.boundingBox
            m = adsk.core.Matrix3D.create()
            m.translation = adsk.core.Vector3D.create(x - bb.minPoint.x, 0, -(bb.minPoint.z + bb.maxPoint.z) / 2)
            T.transform(body, m)
            _add_comp(name + (' x%d' % n if n > 1 else ''), body)
            x += (bb.maxPoint.x - bb.minPoint.x) + 2.0
            print('OK ' + name)
        except Exception:
            print('FAIL ' + name + ' ' + traceback.format_exc())
    app.activeViewport.fit()


build()
