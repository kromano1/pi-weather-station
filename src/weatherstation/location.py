"""The station's location: one place for the NWS forecast and the display's backup weather.

It's set on the web page (Settings > Location) and kept in STATE_DIR/location.json. Until
then, the coordinates from the installer (STATION_LAT / STATION_LON) are used; a location
from the web page always comes first.

A station and its display Pis share it over MQTT (MQTT_TOPIC/location, retained): whichever
web page it was changed on last wins, and every Pi ends up with the same one.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .auth import _write_private

log = logging.getLogger("weather-location")
SUFFIX = "location"
FILENAME = "location.json"
PLACE_MAX = 60


@dataclass(frozen=True)
class Location:
    lat: float | None = None
    lon: float | None = None
    place: str = ""          # the name picked on the web page
    set: int = 0             # when it was set on a web page (0: never)

    @property
    def known(self) -> bool:
        return self.lat is not None

    @property
    def short(self) -> str:
        """The name as the forecast card shows it."""
        return self.place.removesuffix(", US")


def _coordinate(value, limit: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return round(number, 5) if math.isfinite(number) and abs(number) <= limit else None


def clean(raw) -> Location | None:
    """A Location from JSON (the file, or another Pi over MQTT); None if it isn't one.
    Coordinates of null mean "go back to the installer's"."""
    if not isinstance(raw, dict):
        return None
    when = raw.get("set")
    if isinstance(when, bool) or not isinstance(when, int) or not 0 <= when < 2 ** 40:
        return None
    if raw.get("lat") is None and raw.get("lon") is None:
        return Location(set=when)
    lat, lon = _coordinate(raw.get("lat"), 90), _coordinate(raw.get("lon"), 180)
    if lat is None or lon is None:
        return None
    place = raw.get("place") if isinstance(raw.get("place"), str) else ""
    return Location(lat, lon, "".join(c for c in place if c.isprintable()).strip()[:PLACE_MAX], when)


def _installer(env) -> Location:
    lat, lon = _coordinate(env.get("STATION_LAT"), 90), _coordinate(env.get("STATION_LON"), 180)
    return Location(lat, lon) if lat is not None and lon is not None else Location()


class LocationStore:
    def __init__(self, state_dir: Path, env=os.environ):
        self.path = Path(state_dir) / FILENAME
        self.installer = _installer(env)
        self._lock = threading.RLock()
        self._version: object = ()
        self._saved = Location()

    def version(self):
        """Changes whenever the saved location does."""
        try:
            st = self.path.stat()
            return st.st_mtime_ns, st.st_ino
        except OSError:
            return None

    def saved(self) -> Location:
        """What a web page set (its `set` is 0 if none did)."""
        with self._lock:
            version = self.version()
            if version is None:
                self._adopt()
                version = self.version()
            if version != self._version:
                try:
                    found = clean(json.loads(self.path.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    found = None
                if found is None and version is not None:
                    log.warning("ignored %s: it isn't a location", self.path)
                self._saved, self._version = found or Location(), version
            return self._saved

    def load(self) -> Location:
        """The location to use: the web page's, or else the installer's."""
        saved = self.saved()
        return saved if saved.known else self.installer

    def _write(self, loc: Location) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _write_private(self.path, json.dumps(
            {"lat": loc.lat, "lon": loc.lon, "place": loc.place, "set": loc.set}).encode())

    def _adopt(self) -> None:
        """First start with this version: before it, the web page kept a location with the
        display's settings. One that isn't just a copy of the installer's was set there."""
        old = self.path.with_name("display_settings.json")
        loc = Location()
        try:
            raw = json.loads(old.read_text(encoding="utf-8"))
            found = clean({"lat": raw.get("latitude"), "lon": raw.get("longitude"), "place": raw.get("place"),
                           "set": int(old.stat().st_mtime)})
            mine = self.installer
            if found and found.known and not (mine.known and abs(found.lat - mine.lat) < 0.0002
                                              and abs(found.lon - mine.lon) < 0.0002):     # it kept 4 decimals
                loc = found
        except (OSError, ValueError, AttributeError):
            pass
        try:
            self._write(loc)
        except OSError as e:
            log.debug("couldn't write %s: %s", self.path, e)
            self._saved, self._version = loc, None

    def save(self, lat: float | None, lon: float | None, place: str = "") -> Location:
        """Set it from the web page. Always newer than what's known, whatever the clock says."""
        with self._lock:
            loc = clean({"lat": lat, "lon": lon, "place": place,
                         "set": max(int(time.time()), self.saved().set + 1)})
            if loc is None:
                raise ValueError("not a location")
            self._write(loc)
            return self.saved()

    def receive(self, payload: bytes) -> bool:
        """A location from another Pi: kept if it was set later than ours."""
        try:
            loc = clean(json.loads(payload)) if len(payload) <= 1000 else None
        except ValueError:
            loc = None
        if loc is None:
            log.warning("ignored an invalid location message")
            return False
        with self._lock:
            if loc.set <= self.saved().set:
                return False
            self._write(loc)
        log.info("location set on another Pi's web page: now using it here")
        return True


class LocationSync:
    """Shares the location with the other Pis. Give on_connect() and on_message() the MQTT
    events for `topic`, and call tick() every few seconds."""
    WAIT = 5.0               # after connecting: hear the broker's copy before sending ours

    def __init__(self, store: LocationStore, topic: str):
        self.store, self.topic = store, f"{topic}/{SUFFIX}"
        self.sent = 0
        self.ready = 0.0

    def on_connect(self, client) -> None:
        self.sent, self.ready = 0, time.monotonic() + self.WAIT
        client.subscribe(self.topic, qos=1)

    def on_message(self, payload: bytes) -> None:
        if self.store.receive(payload):
            self.sent = self.store.saved().set         # it came from there
            return
        try:
            theirs = clean(json.loads(payload))
        except ValueError:
            theirs = None
        if theirs is None or theirs.set < self.store.saved().set:
            self.sent = 0                              # out of date: send ours again
        else:
            self.sent = theirs.set                     # the same one

    def tick(self, client) -> None:
        loc = self.store.saved()
        if not loc.set or loc.set == self.sent or time.monotonic() < self.ready or not client.is_connected():
            return
        client.publish(self.topic, json.dumps(
            {"lat": loc.lat, "lon": loc.lon, "place": loc.place, "set": loc.set}), qos=1, retain=True)
        self.sent = loc.set

    def run(self, client, every: float = 3.0) -> threading.Thread:
        """tick() in the background, for a program whose own loop is busy."""
        def loop():
            while True:
                time.sleep(every)
                try:
                    self.tick(client)
                except Exception:   # sharing the location must never stop the readings
                    log.exception("couldn't share the location")
        thread = threading.Thread(target=loop, name="location", daemon=True)
        thread.start()
        return thread
