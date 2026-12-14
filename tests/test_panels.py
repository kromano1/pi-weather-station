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
    f = {"settings": DisplaySettings(place="Wakefield, MA"), "level": "normal", "idx": 3,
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
    assert v["forecast"] and "70" in str(v["pop"]) and v["place"] == "Wakefield, MA" 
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
    def __init__(self, epaper=False, small=False):
        self.epaper, self.small = epaper, small
        self.width, self.height = (128, 64) if small else (400, 300)
        self.palette = panels.Palette("mono" if small else "bwr")
        self.shown, self.levels = 0, []

    def show(self, img):
        self.shown += 1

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
