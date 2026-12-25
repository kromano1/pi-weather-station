"""Indoor screens other than the Rainbow HAT.

DISPLAY_TYPE in weather.conf picks one:
  rainbowhat  Pimoroni Rainbow HAT (display.py)
  kiosk       Touchscreen or HDMI monitor: a full-screen page in Chromium, served by
              this Pi's web service at /kiosk (no hardware driver here)
  inky        Pimoroni Inky e-paper (wHAT, pHAT, Impression; found by its EEPROM)
  oled        128x64 I2C OLED, SSD1306 or SH1106 (OLED_DRIVER, OLED_ADDRESS)
  lcd         Pimoroni Display HAT Mini (320x240 colour LCD, 4 buttons, RGB LED)
  waveshare213  Waveshare 2.13inch Touch e-Paper HAT, V3/V4 (250x122, partial refresh,
              touch: tap = full refresh now, hold = °F/°C)

All of them use the same Feed (readings, backup source, alarms) and the same
settings page; view() turns a moment's readings into the text every screen shows.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from .vane import compass
from . import sdnotify
from .display import (LED_LEVELS, Feed, c_to_f, forecast_word, is_lite, ms_to_mph,
                      temp_colour, whole)

log = logging.getLogger("weather-display")

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
EPAPER_MIN_REFRESH = 180      # seconds between e-paper refreshes (they're slow and flash)
EPAPER_MAX_AGE = 1800         # full refresh at least this often, to keep the panel clean
PARTIAL_MIN_REFRESH = 60      # panels with partial refresh: no flash, so they can update sooner
PARTIALS_PER_FULL = 20        # then a full refresh, to clear the ghosting partials leave
LONG_PRESS = 1.2              # seconds: a touch held this long is a long press
BACKLIGHT = (0.0, 0.08, 0.25, 0.55, 1.0)     # LCD, by brightness level
OLED_CONTRAST = (0, 1, 40, 120, 255)


# ---- what every screen shows -------------------------------------------------------
def view(f: dict, provider: str = "") -> dict:
    """Text for one moment, in the display's units. `f` is Feed.tick()."""
    d, fc, imperial = f["reading"], f["forecast"], f["fahrenheit"]
    v = {"ready": d is not None, "stale": bool(f["stale"]), "not_usual": bool(f["not_usual"]),
         "source": f["source"], "warning": None, "alerts": [], "forecast": None, "pop": None,
         "temp": None, "unit": "F" if imperial else "C", "temp_f": None, "humidity": None,
         "wind": None, "gust": None, "wind_unit": "mph" if imperial else "m/s", "dir": None,
         "pressure": None, "pressure_unit": "inHg" if imperial else "hPa", "battery": None,
         "updated": None, "place": f["settings"].place or "", "provider": provider}
    if f.get("updated"):
        v["updated"] = datetime.fromtimestamp(f["updated"]).strftime("%H:%M")
    if fc:
        v["alerts"] = [a["event"] for a in fc["alerts"]][:3]
        warn = [a["event"] for a in fc["alerts"] if a["warning"]]
        v["warning"] = warn[0] if warn else None
        word = forecast_word(fc)
        v["forecast"] = word.title() if word else None
        nx = fc.get("next12") or {}
        v["pop"] = nx.get("pop")
    if d is None:
        return v
    tf = c_to_f(d["temp_c"])
    v["temp_f"] = tf
    v["temp"] = whole(tf if imperial else d["temp_c"])
    if d["humidity"] is not None:
        v["humidity"] = f"{d['humidity']:.0f}"
    def speed(ms):    # mph whole; m/s (as the Rainbow HAT and settings use) to 0.1 below 10
        x = ms_to_mph(ms) if imperial else ms
        return f"{x:.0f}" if imperial or x >= 10 else f"{x:.1f}"
    if not is_lite(d):
        if d["wind_ms"] is not None:
            v["wind"] = speed(d["wind_ms"])
        if d["gust_ms"] is not None:
            v["gust"] = speed(d["gust_ms"])
        if f.get("direction") is not None:
            v["dir"] = compass(f["direction"])
    if d["pressure_sl_hpa"] is not None:
        p = d["pressure_sl_hpa"]
        v["pressure"] = f"{p * 0.02953:.2f}" if imperial else f"{p:.0f}"
    if is_lite(d) and d.get("battery_pct") is not None:
        v["battery"] = f"{d['battery_pct']:.0f}%"
    elif is_lite(d) and d.get("battery_v") is not None:
        v["battery"] = f"{d['battery_v']:.2f} V"
    return v


def source_tag(v: dict) -> str:
    if v["not_usual"] and v["source"] == "backup":
        return "ONLINE"
    if v["not_usual"]:
        return "STATION"
    return ""


# ---- drawing ------------------------------------------------------------------------
def _font(size: int, bold: bool = False):
    from PIL import ImageFont
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(f"{FONT_DIR}/{name}", size)
    except OSError:
        try:
            return ImageFont.load_default(size)
        except TypeError:          # Pillow < 10.1
            return ImageFont.load_default()


def _fit(draw, text: str, max_w: float, max_h: float, bold: bool = False, start: int = 200):
    """The largest font (down to 8 px) that fits `text` in the box."""
    size = int(min(start, max_h * 1.25))
    while size > 8:
        f = _font(size, bold)
        l, t, r, b = draw.textbbox((0, 0), text, font=f)
        if r - l <= max_w and b - t <= max_h:
            return f
        size -= max(1, size // 12)
    return _font(8, bold)


class Palette:
    """Colours for one kind of screen. ink/accent/bg are what PIL draws with."""

    def __init__(self, kind: str, accent_name: str = "red"):
        self.kind = kind
        if kind == "mono":                       # OLED: white on black
            self.mode, self.bg, self.ink, self.dim, self.accent = "1", 0, 1, 1, 1
        elif kind in ("bwr", "bw"):               # e-paper: indices into its palette
            self.mode, self.bg, self.ink, self.dim = "P", 0, 1, 1
            self.accent = 2 if kind == "bwr" else 1
            self.accent_name = accent_name
        else:                                     # LCD / colour e-paper
            self.mode, self.bg, self.ink = "RGB", (12, 18, 28), (235, 240, 245)
            self.dim, self.accent = (140, 155, 170), (230, 60, 50)

    def new(self, w: int, h: int):
        from PIL import Image
        img = Image.new(self.mode, (w, h), self.bg)
        if self.mode == "P":
            accent = (200, 160, 0) if getattr(self, "accent_name", "red") == "yellow" else (200, 0, 0)
            img.putpalette([255, 255, 255, 0, 0, 0, *accent] + [0, 0, 0] * 253)
        return img

    def temp(self, temp_f):
        """Colour for the big temperature on colour screens: the same scale as the kiosk
        page (static/kiosk.js), brighter than the LED colours."""
        if self.mode != "RGB" or temp_f is None:
            return self.ink
        return screen_colour(temp_f)


# blue, cyan, green, yellow, red: the Rainbow HAT LED scale, at full screen brightness
SCREEN_STOPS = ((20, (80, 130, 255)), (37.5, (60, 220, 230)), (55, (70, 220, 110)),
                (72.5, (255, 215, 60)), (90, (255, 80, 60)))


def screen_colour(temp_f: float) -> tuple[int, int, int]:
    if temp_f <= SCREEN_STOPS[0][0]:
        return SCREEN_STOPS[0][1]
    for (a, ca), (b, cb) in zip(SCREEN_STOPS, SCREEN_STOPS[1:], strict=False):
        if temp_f <= b:
            t = (temp_f - a) / (b - a)
            return tuple(round(x + (y - x) * t) for x, y in zip(ca, cb, strict=True))
    return SCREEN_STOPS[-1][1]


def render_large(v: dict, w: int, h: int, pal: Palette):
    """One page with everything: e-paper, the LCD."""
    from PIL import ImageDraw
    img = pal.new(w, h)
    dr = ImageDraw.Draw(img)
    m = max(4, round(w * 0.03))
    head_h = round(h * 0.11)
    foot_h = round(h * 0.17)
    small = _font(max(9, round(head_h * 0.7)))
    # header: place / source, and when the reading came in
    left = v["place"] or "Weather"
    tag = source_tag(v)
    if tag:
        left = f"{left}  [{tag}]"
    dr.text((m, m // 2), left, font=small, fill=pal.dim)
    right = ("OLD " if v["stale"] else "") + (v["updated"] or "")
    if right:
        rw = dr.textlength(right, font=small)
        dr.text((w - m - rw, m // 2), right, font=small, fill=pal.accent if v["stale"] else pal.dim)
    body_top, body_bot = head_h + m // 2, h - foot_h - m // 2
    if not v["ready"]:
        f = _fit(dr, "Waiting for readings", w - 2 * m, (body_bot - body_top) * 0.4)
        dr.text((w / 2, (body_top + body_bot) / 2), "Waiting for readings", font=f, fill=pal.ink, anchor="mm")
        return img
    # big temperature on the left, unit included so it can't run into the readings
    col = w * 0.52
    big_txt = f"{v['temp']}°{v['unit']}"
    big = _fit(dr, big_txt, col - m * 2, (body_bot - body_top) * 0.9, bold=True)
    dr.text((m, (body_top + body_bot) / 2), big_txt, font=big, fill=pal.temp(v["temp_f"]), anchor="lm")
    # readings on the right
    rows = []
    if v["humidity"] is not None:
        rows.append(("Humidity", f"{v['humidity']}%"))
    if v["wind"] is not None:
        g = f" / {v['gust']}" if v["gust"] is not None else ""
        dr_ = f" {v['dir']}" if v.get("dir") else ""
        rows.append(("Wind / gust" if g else "Wind", f"{v['wind']}{g} {v['wind_unit']}{dr_}"))
    if v["pressure"] is not None:
        rows.append(("Pressure", f"{v['pressure']} {v['pressure_unit']}"))
    if v["battery"] is not None:
        rows.append(("Lite battery", v["battery"]))
    if rows:
        slot = (body_bot - body_top) / len(rows)
        lab = _font(max(8, round(min(slot * 0.28, h * 0.06))))
        for i, (label, value) in enumerate(rows):
            y = body_top + i * slot
            dr.text((col, y + slot * 0.05), label, font=lab, fill=pal.dim)
            vf = _fit(dr, value, w - col - m, slot * 0.5, bold=True, start=round(h * 0.12))
            dr.text((col, y + slot * 0.38), value, font=vf, fill=pal.ink)
    # footer: an NWS warning, or the forecast
    fy = h - foot_h
    if v["warning"]:
        dr.rectangle((0, fy, w, h), fill=pal.accent)
        txt = v["warning"].upper()
        on = pal.bg if pal.mode != "1" else 0
        f = _fit(dr, txt, w - 2 * m, foot_h * 0.6, bold=True)
        dr.text((w / 2, fy + foot_h / 2), txt, font=f, fill=on, anchor="mm")
    elif v["forecast"] or v["pop"] is not None:
        parts = [p for p in (v["forecast"], f"{v['pop']}% chance" if v["pop"] is not None else None) if p]
        txt = "Next 12 h: " + ", ".join(parts)
        dr.line((m, fy, w - m, fy), fill=pal.dim, width=1)
        f = _fit(dr, txt, w - 2 * m, foot_h * 0.5)
        dr.text((w / 2, fy + foot_h / 2), txt, font=f, fill=pal.ink, anchor="mm")
    return img


def small_pages(v: dict, show) -> list[tuple[str, str]]:
    """(label, value) pages for a small screen, limited to the readings in `show`."""
    if not v["ready"]:
        return [("", "WAIT")]
    out = []
    if v["warning"]:
        out.append(("WARNING", v["warning"]))
    cand = [("temp", "TEMP", f"{v['temp']}°{v['unit']}"),
            ("humidity", "HUMIDITY", f"{v['humidity']}%" if v["humidity"] else None),
            ("wind", f"WIND {v['wind_unit']}", v["wind"]),
            ("gust", f"GUST {v['wind_unit']}", v["gust"]),
            ("pressure", v["pressure_unit"].upper(), v["pressure"]),
            ("battery", "LITE BATTERY", v["battery"]),
            ("forecast", "NEXT 12 H", v["forecast"]),
            ("precip", "RAIN/SNOW", f"{v['pop']}%" if v["pop"] is not None else None)]
    out += [(label, val) for key, label, val in cand if val and key in show]
    return out or [("TEMP", f"{v['temp']}°{v['unit']}")]


def render_small(v: dict, page: tuple[str, str], w: int, h: int, pal: Palette, shift: int = 0):
    """One reading big, with a label line: the 128x64 OLED."""
    from PIL import ImageDraw
    img = pal.new(w, h)
    dr = ImageDraw.Draw(img)
    label, value = page
    tag = source_tag(v)
    top = " ".join(t for t in (label, "OLD" if v["stale"] else "", tag) if t)
    lab = _font(max(8, h // 7))
    dr.text((2 + shift, 1), top, font=lab, fill=pal.ink)
    lh = h // 7 + 4
    f = _fit(dr, value, w - 4 - abs(shift), h - lh - 2, bold=True)
    dr.text((w / 2 + shift, lh + (h - lh) / 2), value, font=f, fill=pal.ink, anchor="mm")
    return img


# ---- hardware -----------------------------------------------------------------------
class Panel:
    epaper = False
    partial = False      # e-paper that can refresh without the full flash
    touch = False
    small = False
    full_wanted = False  # touch asked for a full refresh now
    wakeup = None        # threading.Event, set by touch (PanelDisplay gives every panel one)

    def show(self, img, full: bool = True):
        raise NotImplementedError

    def set_level(self, idx: int):
        pass

    def set_led(self, rgb):
        pass

    def close(self):
        pass


class InkyPanel(Panel):
    epaper = True

    def __init__(self):
        from inky.auto import auto
        self.dev = auto()
        self.width, self.height = self.dev.width, self.dev.height
        colour = getattr(self.dev, "colour", None)
        if colour in ("red", "yellow"):
            self.palette = Palette("bwr", colour)
        elif colour == "black":
            self.palette = Palette("bw")
        else:                                   # Impression: full colour, dithered
            self.palette = Palette("rgb")
        log.info("Inky %dx%d (%s) found", self.width, self.height, colour or "colour")

    def show(self, img, full: bool = True):
        self.dev.set_image(img)
        self.dev.show()


class OledPanel(Panel):
    small = True

    def __init__(self, driver: str = "ssd1306", address: int = 0x3C):
        from luma.core.interface.serial import i2c
        from luma.oled import device as devices
        self.dev = getattr(devices, driver)(i2c(port=1, address=address))
        self.width, self.height = self.dev.width, self.dev.height
        self.palette = Palette("mono")
        self.level = None

    def show(self, img, full: bool = True):
        self.dev.display(img.convert(self.dev.mode))

    def set_level(self, idx: int):
        if idx == self.level:
            return
        if idx == 0:
            self.dev.hide()
        else:
            self.dev.show()
            self.dev.contrast(OLED_CONTRAST[idx])
        self.level = idx

    def close(self):
        try:
            self.dev.clear()
        except Exception as e:   # noqa: BLE001
            log.debug("couldn't clear the OLED: %s", e)


class LcdPanel(Panel):
    """Pimoroni Display HAT Mini: A = keep the current reading, B = °F/°C, X = wake or dim
    (Y does nothing). The RGB LED shows the temperature colour, red for a warning."""

    def __init__(self, feed: Feed):
        from PIL import Image
        from displayhatmini import DisplayHATMini
        self.buf = Image.new("RGB", (DisplayHATMini.WIDTH, DisplayHATMini.HEIGHT))
        self.dev = DisplayHATMini(self.buf, backlight_pwm=True)
        self.width, self.height = DisplayHATMini.WIDTH, DisplayHATMini.HEIGHT
        self.palette = Palette("rgb")
        self.level = None
        self.feed = feed
        try:
            self.dev.on_button_pressed(self._button)
        except (RuntimeError, OSError) as e:
            log.error("LCD buttons disabled: %s", e)

    def _button(self, pin):
        d = self.dev
        if pin == d.BUTTON_A:
            self.feed.toggle_pin()
        elif pin == d.BUTTON_B:
            self.feed.toggle_units()
        elif pin == d.BUTTON_X:
            self.feed.wake_or_dim()

    def show(self, img, full: bool = True):
        self.buf.paste(img)
        self.dev.display()

    def set_level(self, idx: int):
        if idx != self.level:
            self.dev.set_backlight(BACKLIGHT[idx])
            self.level = idx

    def set_led(self, rgb):
        r, g, b = rgb
        k = 0.15 if self.level else 0.0
        self.dev.set_led(r / 255 * k, g / 255 * k, b / 255 * k)

    def close(self):
        try:
            self.dev.set_backlight(0)
            self.dev.set_led(0, 0, 0)
        except Exception as e:   # noqa: BLE001
            log.debug("couldn't switch the LCD off: %s", e)


class WaveshareTouchPanel(Panel):
    """Waveshare 2.13inch Touch e-Paper HAT (V3/V4). Tap: full refresh now (clears
    ghosting and shows the latest). Hold: switch °F/°C."""
    epaper = True
    partial = True
    touch = True

    def __init__(self, feed: Feed):
        import threading

        from .waveshare_epd import EPD213, GT1151, HEIGHT, WIDTH
        self.dev = EPD213()
        self.dev.init()
        self.width, self.height = HEIGHT, WIDTH          # drawn landscape
        self.palette = Palette("bw")
        self.feed = feed
        self.touch_dev = None
        self.stop = threading.Event()
        try:
            self.touch_dev = GT1151()
        except (OSError, RuntimeError) as e:
            log.error("touch panel not answering (%s): the screen works without touch", e)
        else:
            threading.Thread(target=self._touch_loop, name="touch", daemon=True).start()

    def show(self, img, full: bool = True):
        from .waveshare_epd import to_buffer
        buf = to_buffer(img)
        if full:
            self.dev.show_full(buf)
        else:
            self.dev.show_partial(buf)

    def gesture(self, seconds: float):
        if seconds >= LONG_PRESS:
            self.feed.toggle_units()
        self.full_wanted = True           # either way: redraw now, with a full refresh
        if self.wakeup is not None:
            self.wakeup.set()

    def _touch_loop(self):
        down = last = None
        while not self.stop.wait(0.05):
            try:
                pts = self.touch_dev.poll()
            except OSError as e:
                log.debug("touch read failed: %s", e)
                continue
            now = time.monotonic()
            if pts:
                if down is None:
                    down = now
                last = now
            elif down is not None and (pts == [] or now - last > 0.4):   # lifted
                self.gesture(last - down)
                down = last = None

    def close(self):
        self.stop.set()
        if self.touch_dev:
            self.touch_dev.close()
        try:
            self.dev.close()
        except Exception as e:   # noqa: BLE001
            log.debug("couldn't put the e-paper to sleep: %s", e)


# ---- screens --------------------------------------------------------------------------
class PanelDisplay(Feed):
    """Runs an e-paper, OLED or LCD panel from the Feed."""

    def __init__(self, cfg, store, panel_factory):
        super().__init__(cfg, store)
        import threading
        self.panel = panel_factory(self)
        self.panel.wakeup = threading.Event()
        self.last_key, self.last_draw, self.last_full, self.partials = None, 0.0, 0.0, 0

    def provider(self) -> str:
        from .fallback import NAMES
        return NAMES.get(self.settings.fallback, "")

    def render(self, v: dict, f: dict, now: float):
        p = self.panel
        if p.small:
            ps = small_pages(v, f["settings"].pages)
            with self.lock:
                page = ps[self.page % len(ps)]
            shift = int(now // 300) % 3 - 1        # move a pixel now and then: OLED burn-in
            img = render_small(v, page, p.width, p.height, p.palette, shift)
        else:
            img = render_large(v, p.width, p.height, p.palette)
        if self.cfg.display_flip:
            img = img.rotate(180)
        return img

    def frame_image(self, f: dict, now: float):
        v = view(f, self.provider())
        return v, self.render(v, f, now)

    def step(self, now: float | None = None) -> float:
        """Draw if needed; returns how long to wait before the next step."""
        now = time.time() if now is None else now
        f = self.tick(now)
        p = self.panel
        p.set_level(f["idx"])
        if f["idx"] == 0 and not p.epaper:
            return 1.0
        v = view(f, self.provider())
        if v["ready"]:
            p.set_led((230, 0, 0) if v["warning"] and int(now) % 2 else temp_colour(v["temp_f"]))
        if p.epaper:
            self.epaper_step(p, v, f, now)
            return 15.0
        p.show(self.render(v, f, now))
        if p.small:
            if not f["pinned"]:
                with self.lock:
                    self.page += 1
            return float(f["settings"].page_seconds)
        return 2.0

    def epaper_step(self, p, v, f, now: float):
        """E-paper redraws only when what it shows changes, and not too often: each
        full refresh flashes. Partial refreshes (where the panel has them) don't, but
        leave ghosting, so every so often, and on a tap, it does a full one."""
        key = tuple(sorted((k, str(x)) for k, x in v.items() if k != "updated"))
        wanted, p.full_wanted = p.full_wanted, False
        gap = PARTIAL_MIN_REFRESH if p.partial else EPAPER_MIN_REFRESH
        if self.last_key is None or wanted or now - self.last_full >= EPAPER_MAX_AGE:
            full = True
        elif key != self.last_key and now - self.last_draw >= gap:
            full = not p.partial or self.partials >= PARTIALS_PER_FULL
        else:
            return
        p.show(self.render(v, f, now), full=full)
        self.last_key, self.last_draw = key, now
        if full:
            self.last_full, self.partials = now, 0
        else:
            self.partials += 1

    def run(self):
        while True:
            sdnotify.alive()
            try:
                wait = self.step()
            except OSError as e:          # a bus hiccup: try again shortly
                log.warning("screen error: %s", e)
                wait = 5.0
            if self.panel.wakeup.wait(wait):   # a touch: go round again now
                self.panel.wakeup.clear()

    def close(self):
        self.panel.close()


class HeadlessFeed(Feed):
    """No screen to drive: keeps the readings and status going. If that's because the
    screen didn't start, stop after RETRY_SCREEN so systemd starts the program again and
    it gets another chance (a loose cable, or the bus not ready at power-up)."""
    screen_error = ""
    RETRY_SCREEN = 900

    def run(self):
        end = time.monotonic() + self.RETRY_SCREEN
        while not self.screen_error or time.monotonic() < end:
            sdnotify.alive()
            self.tick()
            time.sleep(2)
        log.info("restarting to try the screen again")
        raise SystemExit(1)


class KioskFeed(HeadlessFeed):
    """Touchscreen / HDMI: no driver. The readings go into display_status.json (see the
    Supervisor), and Chromium shows them full screen from this Pi's /kiosk page."""


def make_display(cfg, store):
    """The screen DISPLAY_TYPE names. If it can't be started (not fitted, I2C or SPI off,
    driver missing), log why and carry on without it, so the readings, backup source
    and settings page keep working and the page's Status card shows the error."""
    try:
        return _make_display(cfg, store)
    except Exception as e:   # noqa: BLE001 - any driver failure
        msg = f"{type(e).__name__}: {e}"[:200]
        log.error("couldn't start the %s screen (%s); running without it. "
                  "Check the wiring, or run: sudo weatherctl detect-screen", cfg.display_type, msg)
        feed = HeadlessFeed(cfg, store)
        feed.screen_error = msg
        return feed


def _make_display(cfg, store):
    t = cfg.display_type
    if t == "kiosk":
        return KioskFeed(cfg, store)
    if t == "inky":
        return PanelDisplay(cfg, store, lambda feed: InkyPanel())
    if t == "oled":
        return PanelDisplay(cfg, store, lambda feed: OledPanel(cfg.oled_driver, cfg.oled_address))
    if t == "lcd":
        return PanelDisplay(cfg, store, LcdPanel)
    if t == "waveshare213":
        return PanelDisplay(cfg, store, WaveshareTouchPanel)
    from .display import Display
    return Display(cfg, store)


__all__ = ["LED_LEVELS", "HeadlessFeed", "KioskFeed", "PanelDisplay", "make_display", "render_large",
           "render_small", "small_pages", "view"]
