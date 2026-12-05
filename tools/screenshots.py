"""Make the dashboard screenshots in docs/images from synthetic data.

    pip install -r requirements/dev.txt playwright && python -m playwright install chromium
    python tools/screenshots.py              # or: CHROME=/usr/bin/google-chrome python ...

Everything shown is made up: a generic station name, a fictional town and NWS
office, and generated readings. Nothing comes from a real station or location.
"""
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "docs" / "images"
STATION = "Backyard Weather"
PLACE = "Anytown"
OFFICE = "NWS Anytown"
USER, PASSWORD = "admin", "correct horse battery"


def seed(state: Path, cold: bool = False) -> None:
    from weatherstation import db
    conn = db.connect(state / "weather.db")
    now = int(time.time())
    random.seed(1)
    rows = []
    for i in range(30 * 24 * 12):                     # 30 days of 5-minute readings
        ts = now - i * 300 - 30
        day = (ts % 86400) / 86400
        base = -4.5 if cold else 4.0
        temp = base + 6 * math.sin(2 * math.pi * (day - 0.375)) + random.gauss(0, .3) - 3 * math.sin(i / 2000)
        hum = min(100, 70 - 15 * math.sin(2 * math.pi * (day - .375)))
        wind = max(0, 3 + 2 * math.sin(i / 90) + random.gauss(0, 1))
        db.insert(conn, ts, {
            "temp_c": round(temp, 2), "humidity": round(hum, 1), "pressure_hpa": 1010.0,
            "pressure_sl_hpa": round(1015 + 8 * math.sin(i / 700), 1),
            "gas_ohms": 60000 + 15000 * math.sin(i / 300), "wind_ms": round(wind, 2),
            "gust_ms": round(wind * 1.8 + random.random() * 2, 2),
            "cpu_temp_c": round(42 + 4 * math.sin(2 * math.pi * day), 1), "throttled": 0})
    conn.close()


def forecast(state: Path) -> None:
    now = int(time.time())
    hour = now - now % 3600
    names = ["Tonight", "Saturday", "Saturday Night", "Sunday", "Sunday Night", "Monday", "Monday Night"]
    temps = [24, 31, 19, 33, 22, 38, 30]
    pops = [75, 40, 10, None, None, 50, 60]
    shorts = ["Snow Likely", "Chance Snow Showers", "Partly Cloudy", "Sunny", "Mostly Clear",
              "Rain And Snow Likely", "Chance Rain"]
    periods = [{"name": n, "start": hour + 6 * 3600 + 12 * 3600 * k, "end": hour + 18 * 3600 + 12 * 3600 * k,
                "day": k % 2 == 1, "temp": t, "unit": "F", "pop": p, "wind": "5 to 10 mph",
                "wind_dir": "NE", "short": s,
                "detail": ("Snow likely, mainly after 9pm. Cloudy, with a low around 24. Northeast wind "
                           "around 10 mph. Chance of precipitation is 70%. New snow accumulation of "
                           "2 to 4 inches possible.") if k == 0 else s + "."}
               for k, (n, t, p, s) in enumerate(zip(names, temps, pops, shorts))]
    hourly = []
    for h in range(48):
        pop = 70 + 10 * math.sin(h / 3) if 3 <= h < 14 else (65 if h >= 40 else 5)
        hourly.append({"t": hour + h * 3600, "temp": round(27 + 4 * math.sin(h / 7)), "unit": "F",
                       "pop": int(pop), "short": "Snow" if pop > 50 else "Cloudy", "day": 7 <= (h % 24) < 19})
    alert = {
        "id": "example-winter-storm", "event": "Winter Storm Warning",
        "headline": f"Winter Storm Warning issued at 3:12PM until tomorrow 1:00PM by {OFFICE}",
        "severity": "Moderate", "urgency": "Expected", "certainty": "Likely",
        "onset": now - 1800, "expires": now + 22 * 3600,
        "area": "Anytown County",
        "description": ("* WHAT...Heavy snow expected. Total snow accumulations of 4 to 7 inches.\n\n"
                        "* WHERE...Anytown County.\n\n"
                        "* WHEN...From 7 PM this evening to 1 PM tomorrow."),
        "instruction": ("If you must travel, keep an extra flashlight, food, and water in your "
                        "vehicle in case of an emergency."),
        "sender": OFFICE}
    (state / "forecast.json").write_text(json.dumps({
        "enabled": True, "updated": now - 300, "location": PLACE, "periods": periods, "hourly": hourly,
        "alerts": [alert], "alerts_updated": now - 60, "error": None}))


def exports(state: Path) -> None:
    now = int(time.time())

    def ok(label, sent, failed, ago, **kw):
        return {"label": label, "sent": sent, "failed": failed, "last_ok": now - ago, "last_try": now - ago,
                "last_error": None, "message": "ok", **kw}
    up = {"targets": {
        "wu": ok("Weather Underground", 412, 2, 420),
        "windy": ok("Windy", 88, 0, 540),
        "kuma": ok("Uptime Kuma", 1200, 0, 360),
        "cwop": {"label": "CWOP", "sent": 40, "failed": 5, "last_ok": now - 4380, "last_try": now - 300,
                 "last_error": "login not accepted: # logresp FW1234 unverified", "message": ""}}}
    nas = {"targets": {"nas": ok("NAS export", 31, 3, 1860, path="/mnt/weathernas/weatherpi",
                                 message="wrote 1 day file(s) and a database backup in 2.3s")}}
    (state / "exports-status.json").write_text(json.dumps(up))
    (state / "nas-status.json").write_text(json.dumps(nas))


def serve(state: Path, units: str, port: int, cert: Path, key: Path) -> None:
    from weatherstation.auth import AuthStore
    from weatherstation.config import WebConfig
    from weatherstation.web import create_app
    AuthStore(state).set(USER, PASSWORD)
    cfg = WebConfig(db_path=state / "weather.db", state_dir=state, units=units, session_hours=12,
                    station_name=STATION)
    app = create_app(cfg, testing=True)
    threading.Thread(target=lambda: app.run(host="127.0.0.1", port=port, ssl_context=(str(cert), str(key))),
                     daemon=True).start()


def main() -> None:
    from playwright.sync_api import sync_playwright
    from weatherstation.ui_prefs import PrefsStore
    tmp = Path(tempfile.mkdtemp())
    cert, key = tmp / "c.pem", tmp / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-days", "1", "-subj", "/CN=localhost", "-keyout", key, "-out", cert],
                   check=True, capture_output=True)
    light, dark = tmp / "light", tmp / "dark"
    for d in (light, dark):
        d.mkdir()
    seed(light)
    forecast(light)
    exports(light)
    seed(dark, cold=True)
    PrefsStore(dark, "metric").save({"theme": "dark", "accent": "sunset", "background": "gradient",
                                     "units": "metric", "pressure_unit": "hPa",
                                     "card_hidden": ["forecast"], "chart_hidden": ["outlook"]})
    serve(light, "imperial", 8761, cert, key)
    serve(dark, "metric", 8762, cert, key)
    time.sleep(2)

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)

        def page(port, **kw):
            ctx = b.new_context(ignore_https_errors=True, **kw)
            pg = ctx.new_page()
            pg.goto(f"https://localhost:{port}/login")
            return pg

        def login(pg):
            pg.fill("input[name=username]", USER)
            pg.fill("input[name=password]", PASSWORD)
            pg.click("button[type=submit]")
            pg.wait_for_selector("#c-temp")
            pg.wait_for_timeout(2500)

        pg = page(8761, viewport={"width": 1100, "height": 550})
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(OUT / "login.png"))
        login(pg)
        pg.set_viewport_size({"width": 1100, "height": 896})
        pg.wait_for_timeout(1000)
        pg.screenshot(path=str(OUT / "dashboard.png"))
        pg.goto(f"https://localhost:8761/exports")
        pg.set_viewport_size({"width": 1100, "height": 880})
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / "exports.png"))
        pg.goto(f"https://localhost:8761/customize")
        pg.set_viewport_size({"width": 1100, "height": 974})
        pg.wait_for_timeout(800)
        pg.evaluate("document.querySelector('#layout, [data-section=layout], h2:nth-of-type(3)')?.scrollIntoView()")
        pg.mouse.wheel(0, 380)
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(OUT / "customize.png"))

        pg = page(8761, viewport={"width": 390, "height": 1100}, device_scale_factor=1, is_mobile=True)
        login(pg)
        pg.click("#nws-alerts summary")
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(OUT / "mobile.png"))

        pg = page(8762, viewport={"width": 1100, "height": 1021}, color_scheme="dark")
        login(pg)
        pg.screenshot(path=str(OUT / "dashboard-dark.png"), full_page=True)
        b.close()
    shutil.rmtree(tmp, ignore_errors=True)
    print("wrote", ", ".join(f.name for f in sorted(OUT.glob("*.png"))))


if __name__ == "__main__":
    main()
