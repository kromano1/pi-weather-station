"""Other indoor screens: the shared view, the Pillow pictures, panel timing and the kiosk page."""
import json
import time

import pytest
from conftest import PASSWORD, https_client, login

pytest.importorskip("PIL")

from weatherstation import panels  # noqa: E402
from weatherstation.auth import AuthStore  # noqa: E402
from weatherstation.config import ConfigError, DisplayConfig  # noqa: E402
from weatherstation.display_settings import DisplaySettings  # noqa: E402
from weatherstation.web import create_app  # noqa: E402
from weatherstation.config import WebConfig  # noqa: E402

READING = {"temp_c": 3.3, "humidity": 71.0, "pressure_sl_hpa": 1012.5, "wind_ms": 5.0, "gust_ms": 9.0,
           "cpu_temp_c": 40.0, "battery_v": None, "battery_pct": 84}


def frame(**kw):
    f = {"settings": DisplaySettings(place="Springfield, IL"), "level": "normal", "idx": 3,
         "fahrenheit": True, "pinned": False, "reading": dict(READING),
         "forecast": {"next12": {"pop": 70, "type": "snow"}, "alerts": []},
         "stale": False, "source": "station", "first": False, "not_usual": False,
         "updated": 1_765_000_000.0, "warning": None}
    f.update(kw)
    return f


def test_view_converts_units_and_formats():
    v = panels.view(frame())
    assert v["ready"] and v["temp"] == "38" and v["unit"] == "F" and v["humidity"] == "71"
    assert v["wind_unit"] == "mph" and v["pressure_unit"] == "inHg" and v["pressure"] == "29.90"
    assert v["forecast"] and "70" in str(v["pop"]) and v["place"] == "Springfield, IL" 
    assert v["battery"] is None                          # battery is only shown for the Lite node
    m = panels.view(frame(fahrenheit=False))
    assert m["temp"] == "3" and m["unit"] == "C" and m["pressure_unit"] == "hPa" and m["wind_unit"] == "m/s"
    assert m["wind"] == "5.0" and m["gust"] == "9.0"
    empty = panels.view(frame(reading=None, first=True))
    assert not empty["ready"]
    json.dumps(v)          # goes into display_status.json


def test_pictures_render_at_every_panel_size():
    v = panels.view(frame(warning={"event": "Winter Storm Warning", "severity": "Severe"}))
    for w, h, kind in ((400, 300, "bwr"), (250, 122, "bw"), (320, 240, "rgb")):
        img = panels.render_large(v, w, h, panels.Palette(kind))
        assert img.size == (w, h)
    pages = panels.small_pages(v, ("temp", "humidity", "wind", "pressure"))
    assert len(pages) >= 4
    for p in pages:
        img = panels.render_small(v, p, 128, 64, panels.Palette("mono"), 1)
        assert img.size == (128, 64) and img.getbbox() is not None   # something was drawn


class FakePanel(panels.Panel):
    def __init__(self, epaper=False, small=False, partial=False):
        self.epaper, self.small, self.partial = epaper, small, partial
        self.fulls = []
        self.width, self.height = (128, 64) if small else (400, 300)
        self.palette = panels.Palette("mono" if small else "bwr")
        self.shown, self.levels = 0, []

    def show(self, img, full=True):
        self.shown += 1
        self.fulls.append(full)

    def set_level(self, idx):
        self.levels.append(idx)


class Store:
    def __init__(self, s):
        self.s = s

    def load(self):
        return self.s


def panel_display(panel):
    cfg = DisplayConfig("imperial", 40, 32, 22, 22, 300)       # no quiet hours
    s = DisplaySettings(quiet_start=0, quiet_end=0)            # no quiet hours: full brightness
    d = panels.PanelDisplay(cfg, Store(s), lambda feed: panel)
    d.settings = s
    d.data, d.rx = dict(READING), time.time()
    return d


def test_epaper_only_refreshes_when_something_changes_and_not_too_often():
    p = FakePanel(epaper=True)
    d = panel_display(p)
    t = time.time()
    d.step(t)
    assert p.shown == 1
    d.step(t + 30)                                  # same readings: no flicker
    assert p.shown == 1
    d.data = dict(READING, temp_c=10.0); d.rx = t + 40
    d.step(t + 40)                                  # changed, but too soon after the last refresh
    assert p.shown == 1
    d.rx = t + panels.EPAPER_MIN_REFRESH + 1
    d.step(t + panels.EPAPER_MIN_REFRESH + 1)
    assert p.shown == 2


def test_oled_cycles_pages_and_goes_dark_at_off():
    p = FakePanel(small=True)
    d = panel_display(p)
    wait = d.step()
    assert p.shown == 1 and d.page == 1 and wait == d.settings.page_seconds
    d.toggle_pin()
    d.step()
    assert d.page == 1                              # pinned page stays
    d.store = Store(DisplaySettings(brightness=0, dim_brightness=0, quiet_start=0, quiet_end=0))
    assert d.step() == 1.0 and p.shown == 2 and p.levels[-1] == 0


def test_make_display_picks_the_screen(monkeypatch):
    cfg = DisplayConfig("imperial", 40, 32, 22, 7, 300, display_type="kiosk")
    assert isinstance(panels.make_display(cfg, Store(DisplaySettings())), panels.KioskFeed)


def test_config_display_type_and_oled_settings(monkeypatch):
    for k, v in {"DISPLAY_TYPE": "oled", "OLED_DRIVER": "sh1106", "OLED_ADDRESS": "0x3D"}.items():
        monkeypatch.setenv(k, v)
    cfg = DisplayConfig.from_env()
    assert (cfg.display_type, cfg.oled_driver, cfg.oled_address) == ("oled", "sh1106", 0x3D)
    for k, v in (("DISPLAY_TYPE", "crt"), ("OLED_ADDRESS", "0x50"), ("OLED_DRIVER", "ssd9999")):
        monkeypatch.setenv(k, v)
        with pytest.raises(ConfigError):
            DisplayConfig.from_env()
        monkeypatch.delenv(k)


# ---- kiosk page ---------------------------------------------------------------------
def kiosk_app(tmp_path):
    AuthStore(tmp_path).set("admin", PASSWORD)
    cfg = WebConfig(db_path=tmp_path / "missing.db", state_dir=tmp_path, units="imperial",
                    session_hours=12, station_name="Test", display_mode="only")
    return https_client(create_app(cfg, testing=True))


def test_kiosk_opens_on_this_pi_without_login_but_not_from_elsewhere(tmp_path):
    (tmp_path / "display_status.json").write_text(json.dumps(
        {"ts": time.time(), "view": panels.view(frame()), "display_type": "kiosk"}))
    c = kiosk_app(tmp_path)
    local = {"REMOTE_ADDR": "127.0.0.1"}
    page = c.get("/kiosk", environ_base=local)
    assert page.status_code == 200 and b"kiosk.js" in page.data
    js = c.get("/kiosk.json", environ_base=local).get_json()
    assert js["running"] and js["view"]["temp"] == "38"
    lan = {"REMOTE_ADDR": "10.1.50.20"}
    assert c.get("/kiosk", environ_base=lan).status_code == 302
    assert c.get("/kiosk.json", environ_base=lan).status_code == 401
    login(c)
    assert c.get("/kiosk.json", environ_base=lan).status_code == 200


def test_settings_page_names_the_screen(tmp_path, monkeypatch):
    c = kiosk_app(tmp_path)
    login(c)
    monkeypatch.setenv("DISPLAY_TYPE", "oled")
    page = c.get("/display").get_data(as_text=True)
    assert "Settings for the OLED" in page and "Buzzer" not in page
    monkeypatch.setenv("DISPLAY_TYPE", "rainbowhat")
    page = c.get("/display").get_data(as_text=True)
    assert "Rainbow HAT" in page and "Buzzer" in page


def test_a_screen_that_cant_start_leaves_the_readings_running(monkeypatch):
    def broken(cfg, store):
        raise RuntimeError("No Inky found")
    monkeypatch.setattr(panels, "_make_display", broken)
    cfg = DisplayConfig("imperial", 40, 32, 22, 7, 300, display_type="inky")
    d = panels.make_display(cfg, Store(DisplaySettings()))
    assert isinstance(d, panels.HeadlessFeed) and "No Inky found" in d.screen_error


def test_lite_battery_volts_when_no_percentage():
    lite = dict(READING, wind_ms=None, gust_ms=None, cpu_temp_c=None, battery_pct=None, battery_v=3.91)
    v = panels.view(frame(reading=lite))
    assert v["battery"] == "3.91 V" and v["wind"] is None


def test_status_card_shows_a_screen_error_and_settings_save_without_the_buzzer_card(tmp_path, monkeypatch):
    from conftest import csrf_from
    from weatherstation.display_settings import SettingsStore
    (tmp_path / "display_status.json").write_text(json.dumps(
        {"ts": time.time(), "source": "station", "display_type": "inky", "screen_error": "RuntimeError: No Inky found"}))
    c = kiosk_app(tmp_path)
    login(c)
    monkeypatch.setenv("DISPLAY_TYPE", "inky")
    page = c.get("/display").get_data(as_text=True)
    assert "Screen not working" in page and "No Inky found" in page
    r = c.post("/display", data={"csrf": csrf_from(page), "brightness": "2", "pages_shown": "1", "pages": ["temp"]})
    assert r.status_code == 302 and SettingsStore(tmp_path).load().brightness == 2


def test_partial_refresh_panels_update_sooner_and_clear_ghosting_with_a_full_refresh():
    p = FakePanel(epaper=True, partial=True)
    d = panel_display(p)
    t = time.time()
    d.step(t)
    assert p.fulls == [True]                       # the first picture is a full refresh
    for i in range(1, panels.PARTIALS_PER_FULL + 2):
        d.data = dict(READING, temp_c=float(i)); d.rx = t + i * 61
        d.step(t + i * 61)
    assert p.fulls[1:panels.PARTIALS_PER_FULL + 1] == [False] * panels.PARTIALS_PER_FULL
    assert p.fulls[-1] is True                     # then a full one
    n = len(p.fulls)
    p.full_wanted = True                           # a tap: full refresh now, same readings
    d.step(t + 9999)
    assert len(p.fulls) == n + 1 and p.fulls[-1] is True and not p.full_wanted


def test_flip_turns_the_picture_over():
    p = FakePanel(small=True)
    d = panel_display(p)
    f = d.tick(time.time())
    v, img = d.frame_image(f, 0)
    d.cfg = DisplayConfig("imperial", 40, 32, 22, 22, 300, display_flip=True)
    _, flipped = d.frame_image(f, 0)
    assert flipped.tobytes() == img.rotate(180).tobytes()


# ---- Waveshare 2.13inch Touch e-Paper HAT driver, on fake GPIO, SPI and I2C ------------
class FakeGPIO:
    BCM, OUT, IN = 11, 0, 1

    def __init__(self, busy_for=2):
        self.out, self.busy_for, self.reads = {}, busy_for, 0

    def setmode(self, m): pass
    def setwarnings(self, w): pass
    def setup(self, pin, mode): pass

    def output(self, pin, v):
        self.out[pin] = v

    def input(self, pin):
        self.reads += 1
        return 1 if self.reads <= self.busy_for else 0


class FakeSPI:
    max_speed_hz = mode = 0

    def __init__(self, gpio):
        self.gpio, self.log = gpio, []

    def writebytes(self, b):
        self.log.append(("cmd" if self.gpio.out.get(25) == 0 else "data", bytes(b)))

    def writebytes2(self, b):
        self.writebytes(b)

    def close(self): pass


def test_waveshare_full_and_partial_refresh_send_the_right_commands():
    from PIL import Image

    from weatherstation import waveshare_epd as ws
    g = FakeGPIO()
    spi = FakeSPI(g)
    epd = ws.EPD213(gpio=g, spi=spi)
    img = Image.new("1", (250, 122), 1)
    img.putpixel((0, 0), 0)
    buf = ws.to_buffer(img)
    assert len(buf) == ws.BUFFER_BYTES == 4000 and buf.count(0xFF) == 3999   # one black pixel, white padding
    epd.show_full(buf)
    cmds = [b[0] for kind, b in spi.log if kind == "cmd"]
    assert cmds[:2] == [0x12, 0x01] and 0x24 in cmds and 0x26 in cmds and cmds[-2:] == [0x22, 0x20]
    data_after = {}
    for i, (kind, b) in enumerate(spi.log):
        if kind == "cmd" and b[0] in (0x24, 0x26):
            data_after[b[0]] = b"".join(x for k, x in spi.log[i + 1:i + 2] if k == "data")
    assert data_after[0x24] == buf and data_after[0x26] == buf       # base image for partials
    spi.log.clear()
    epd.show_partial(buf)
    cmds = [b[0] for kind, b in spi.log if kind == "cmd"]
    assert 0x26 not in cmds and 0x12 not in cmds and cmds[-2:] == [0x22, 0x20]
    assert (b"\xff" in [x for k, x in spi.log if k == "data"])          # 0x22 with 0xFF: partial
    with pytest.raises(ValueError):
        ws.to_buffer(Image.new("1", (128, 64)))


def test_waveshare_busy_panel_times_out():
    from weatherstation import waveshare_epd as ws
    g = FakeGPIO(busy_for=10 ** 9)
    epd = ws.EPD213(gpio=g, spi=FakeSPI(g))
    epd.BUSY_TIMEOUT = 0.05
    with pytest.raises(ws.EPaperError):
        epd.init()
    assert not epd.awake           # the next picture starts the panel from scratch


class FakeTouchBus:
    def __init__(self, reports):
        self.reports, self.reg, self.pos, self.mem = list(reports), 0, 0, {}

    def write_byte_data(self, addr, hi, lo):
        self.reg, self.pos = hi << 8 | lo, 0
        if self.reg == 0x814E and self.reports:
            self.mem = self.reports.pop(0)

    def write_word_data(self, addr, hi, word):
        pass

    def read_byte(self, addr):
        if self.reg == 0x8140:
            v = b"1151"[self.pos]
        else:
            v = self.mem.get(self.reg + self.pos, 0)
        self.pos += 1
        return v

    def close(self): pass


def touch_report(*points):
    mem = {0x814E: 0x80 | len(points)}
    for i, (x, y) in enumerate(points):
        base = 0x814F + 8 * i
        mem.update({base + 1: x & 0xFF, base + 2: x >> 8, base + 3: y & 0xFF, base + 4: y >> 8, base + 5: 30})
    return mem


def test_touch_panel_reports_points_and_lifting():
    from weatherstation import waveshare_epd as ws
    bus = FakeTouchBus([touch_report((60, 200)), {0x814E: 0x00}, {0x814E: 0x80}])
    t = ws.GT1151(gpio=FakeGPIO(), bus=bus)
    assert t.version == list(b"1151")
    assert t.poll() == [(60, 200, 30)]
    assert t.poll() is None          # no new report
    assert t.poll() == []            # lifted


def test_tap_asks_for_a_full_refresh_and_hold_switches_units():
    import threading
    p = panels.WaveshareTouchPanel.__new__(panels.WaveshareTouchPanel)
    p.feed = panel_display(FakePanel(epaper=True))
    p.wakeup = threading.Event()
    p.full_wanted = False
    before = p.feed.fahrenheit
    p.gesture(0.2)
    assert p.full_wanted and p.wakeup.is_set() and p.feed.fahrenheit == before
    p.gesture(2.0)
    assert p.feed.fahrenheit != before
