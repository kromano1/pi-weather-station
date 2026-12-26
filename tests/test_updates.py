"""Software updates from GitHub, on the Updates tab of Settings."""
import json
import time

import pytest

from weatherstation import __version__, updates
from weatherstation.updates import Updater, is_newer, latest_release

from conftest import csrf_from, login


def fake_fetch(status=200, payload=None):
    def fetch(method, url, **kw):
        assert method == "GET" and url == updates.API_LATEST
        return status, json.dumps(payload or {}).encode()
    return fetch


def test_version_comparison():
    assert is_newer("2.0.10", "2.0.9") and is_newer("3.0.0", "2.9.9")
    assert not is_newer("2.0.2", "2.0.2") and not is_newer("2.0.1", "2.0.2")
    assert not is_newer("2.0", "1.0.0") and not is_newer("2.0.3; rm -rf /", "1.0.0")
    assert is_newer("1.0.0", "unknown")


def test_latest_release_reads_github():
    r = latest_release(fake_fetch(payload={"tag_name": "v2.1.0", "body": "Fixes\n" + "x" * 9000}))
    assert r["version"] == "2.1.0" and r["url"].endswith("/releases/tag/v2.1.0")
    assert r["notes"].startswith("Fixes") and len(r["notes"]) == updates.NOTES_MAX
    with pytest.raises(OSError, match="no releases"):
        latest_release(fake_fetch(404))
    with pytest.raises(OSError, match="403"):
        latest_release(fake_fetch(403))
    with pytest.raises(OSError, match="no version"):
        latest_release(fake_fetch(payload={"tag_name": "nightly"}))


def test_request_writes_only_a_newer_version(tmp_path):
    u = Updater(tmp_path, tmp_path / "status", installed="2.0.2")
    for bad in ("2.0.2", "2.0.1", "2.0.3\n", "../x", ""):
        with pytest.raises(ValueError):
            u.request(bad)
    u.request("2.0.3")
    assert (tmp_path / "update-request").read_text() == "2.0.3" and u.pending() and u.busy()
    with pytest.raises(ValueError, match="in progress"):
        u.request("2.0.4")


def test_status_and_log_from_the_root_service(tmp_path):
    sd = tmp_path / "status"
    sd.mkdir()
    u = Updater(tmp_path, sd, installed="2.0.2")
    assert u.status() is None and u.log_tail() == "" and not u.busy()
    (sd / "status.json").write_text(json.dumps({"state": "running", "version": "2.0.3",
                                                "message": "Downloading", "time": int(time.time())}))
    (sd / "update.log").write_text("\n".join(f"line {i}" for i in range(40)))
    assert u.status()["state"] == "running" and u.busy()
    assert u.log_tail().splitlines() == [f"line {i}" for i in range(40)]
    (sd / "status.json").write_text(json.dumps({"state": "<script>"}))
    assert u.status() is None


@pytest.fixture
def web(app, client, tmp_path, monkeypatch):
    login(client)
    return client


def test_updates_page_checks_and_requests_an_update(web, tmp_path, monkeypatch):
    page = web.get("/settings/updates").get_data(as_text=True)
    assert "This Pi's software" in page
    assert __version__ in page and "<span>Install " not in page
    monkeypatch.setattr(updates, "latest_release",
                        lambda: {"version": "99.0.0", "notes": "<b>new</b>", "url": "https://github.com/x"})
    token = csrf_from(page)
    # Installing needs a check first, and only the version that was checked.
    r = web.post("/settings/updates/install", data={"csrf": token, "version": "99.0.0"}, follow_redirects=True)
    assert "Check for updates first" in r.get_data(as_text=True)
    r = web.post("/settings/updates/check", data={"csrf": token}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "99.0.0 is available" in page and "Install 99.0.0" in page and "&lt;b&gt;new" in page
    r = web.post("/settings/updates/install", data={"csrf": token, "version": "98.0.0"}, follow_redirects=True)
    assert "Check for updates first" in r.get_data(as_text=True)
    assert not (tmp_path / "update-request").exists()
    r = web.post("/settings/updates/install", data={"csrf": token, "version": "99.0.0"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert (tmp_path / "update-request").read_text() == "99.0.0"
    assert "Updating to 99.0.0" in page and 'data-busy="1"' in page and "Install 99.0.0" not in page


def test_up_to_date_and_errors_are_reported(web, monkeypatch):
    token = csrf_from(web.get("/settings/updates").get_data(as_text=True))
    monkeypatch.setattr(updates, "latest_release",
                        lambda: {"version": __version__, "notes": "", "url": "https://github.com/x"})
    r = web.post("/settings/updates/check", data={"csrf": token}, follow_redirects=True)
    assert "up to date" in r.get_data(as_text=True)

    def offline():
        raise OSError("connection failed: no route")
    monkeypatch.setattr(updates, "latest_release", offline)
    r = web.post("/settings/updates/check", data={"csrf": token}, follow_redirects=True)
    assert "check for updates: connection failed" in r.get_data(as_text=True)


def test_update_routes_need_login_and_csrf(app, client):
    assert client.post("/settings/updates/check").status_code in (302, 401)
    login(client)
    assert client.post("/settings/updates/check", data={"csrf": "wrong"}).status_code == 400
    assert client.post("/settings/updates/install", data={"version": "99.0.0"}).status_code == 400


# ---- the result and the log ------------------------------------------------------------------
def result(tmp_path, monkeypatch, state, log="", **kw):
    sd = tmp_path / "upd"
    sd.mkdir(exist_ok=True)
    monkeypatch.setenv("UPDATE_STATUS_DIR", str(sd))
    (sd / "status.json").write_text(json.dumps({"state": state, "version": "9.9.9", "message": "The message.",
                                                "time": int(time.time()), **kw}))
    (sd / "update.log").write_text(log)


@pytest.mark.parametrize("state, words", [
    ("done", "The update to 9.9.9 was successful"), ("failed", "The update to 9.9.9 failed"),
    ("problem", "Updated to 9.9.9, with a problem"), ("running", "Updating to 9.9.9."), ("current", "The message.")])
def test_the_page_says_how_the_update_went_and_shows_its_log(tmp_path, monkeypatch, state, words):
    result(tmp_path, monkeypatch, state, "\x1b[1mStep 1\x1b[0m\r\n<b>pip</b>\rdone\n")
    from weatherstation.auth import AuthStore
    from weatherstation.config import WebConfig
    from weatherstation.web import create_app
    from conftest import PASSWORD, https_client
    AuthStore(tmp_path).set("admin", PASSWORD)
    c = https_client(create_app(WebConfig(tmp_path / "x.db", tmp_path, "metric", 12, "T"), testing=True))
    assert c.get("/settings/updates/status/software").status_code == 302      # needs the login
    assert c.get("/settings/updates/log").status_code == 302
    login(c)
    page = c.get("/settings/updates").get_data(as_text=True)
    part = c.get("/settings/updates/status/software").get_data(as_text=True)
    for html in (page, part):
        assert words in html and "Step 1\n&lt;b&gt;pip&lt;/b&gt;\ndone" in html and "\x1b" not in html
    assert ('data-busy="1"' in part) == (state == "running")
    log = c.get("/settings/updates/log")
    assert log.mimetype == "text/plain" and log.get_data(as_text=True) == "Step 1\n<b>pip</b>\ndone\n"
    assert c.get("/settings/updates/status/other").status_code == 404


# ---- one Settings item in the menu ---------------------------------------------------------------
def test_settings_holds_everything(web):
    page = web.get("/").get_data(as_text=True)
    menu = page[page.index('<nav aria-label="Main">'):page.index("</header>")]
    assert "Settings" in menu and not any(w in menu for w in ("Customize", "Exports", "Account"))
    r = web.get("/settings")
    assert r.status_code == 302 and r.headers["Location"].endswith("/customize")
    for path, label in (("/customize", "Customize"), ("/exports", "Exports"),
                        ("/settings/updates", "Updates"), ("/account", "Account")):
        page = web.get(path).get_data(as_text=True)
        tabs = page[page.index('<nav class="tabs"'):]
        tabs = tabs[:tabs.index("</nav>")]
        assert [tabs.count(f">{w}<") for w in ("Customize", "Exports", "Updates", "Account")] == [1] * 4
        current = tabs[tabs.index('aria-current="page"'):]
        assert current[:current.index("</a>")].endswith(f"<span>{label}</span>")


# ---- the daily check ---------------------------------------------------------------------------
def newest(version):
    return {"version": version, "notes": "n", "url": "https://github.com/x"}


def test_checks_once_a_day_and_remembers_it(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "latest_release", lambda: calls.append(1) or newest("99.0.0"))

    def settle(c):
        c.daily()
        with c._busy:
            pass
    c = updates.Checker(tmp_path)
    for _ in range(3):
        settle(c)
    assert len(calls) == 1 and c.latest["version"] == "99.0.0"
    c = updates.Checker(tmp_path)                        # after a restart
    settle(c)
    assert len(calls) == 1 and c.latest["version"] == "99.0.0"
    raw = json.loads((tmp_path / "update-check.json").read_text())
    (tmp_path / "update-check.json").write_text(json.dumps({**raw, "checked": int(time.time()) - 90000}))
    c = updates.Checker(tmp_path)
    settle(c)
    assert len(calls) == 2
    off = updates.Checker(tmp_path / "off", auto=False)
    settle(off)
    assert len(calls) == 2


def test_daily_check_offline_waits_before_trying_again(tmp_path, monkeypatch):
    calls = []

    def offline():
        calls.append(1)
        raise OSError("no route")
    monkeypatch.setattr(updates, "latest_release", offline)
    c = updates.Checker(tmp_path)
    for _ in range(5):
        c.daily()
        with c._busy:
            pass
    assert len(calls) == 1 and c.latest is None


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"version": "1.0", "checked": 1}', '{"version": "1.0.0", "checked": "x"}'])
def test_a_damaged_check_file_is_ignored(tmp_path, text):
    (tmp_path / "update-check.json").write_text(text)
    assert updates.Checker(tmp_path).latest is None


def test_a_dot_marks_an_available_update(web, monkeypatch):
    assert 'class="dot"' not in web.get("/").get_data(as_text=True)
    monkeypatch.setattr(updates, "latest_release", lambda: newest("99.0.0"))
    token = csrf_from(web.get("/settings/updates").get_data(as_text=True))
    web.post("/settings/updates/check", data={"csrf": token})
    assert web.get("/").get_data(as_text=True).count('class="dot"') == 1
    assert web.get("/settings/updates").get_data(as_text=True).count('class="dot"') == 2      # menu and tab
