"""Software updates from GitHub, started on the Account page."""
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
    assert u.log_tail().splitlines() == [f"line {i}" for i in range(25, 40)]
    (sd / "status.json").write_text(json.dumps({"state": "<script>"}))
    assert u.status() is None


@pytest.fixture
def web(app, client, tmp_path, monkeypatch):
    login(client)
    return client


def test_account_page_checks_and_requests_an_update(web, tmp_path, monkeypatch):
    page = web.get("/account").get_data(as_text=True)
    assert "Software updates" in page and __version__ in page and "<span>Install " not in page
    monkeypatch.setattr(updates, "latest_release",
                        lambda: {"version": "99.0.0", "notes": "<b>new</b>", "url": "https://github.com/x"})
    token = csrf_from(page)
    # Installing needs a check first, and only the version that was checked.
    r = web.post("/account/updates/install", data={"csrf": token, "version": "99.0.0"}, follow_redirects=True)
    assert "Check for updates first" in r.get_data(as_text=True)
    r = web.post("/account/updates/check", data={"csrf": token}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "99.0.0 is available" in page and "Install 99.0.0" in page and "&lt;b&gt;new" in page
    r = web.post("/account/updates/install", data={"csrf": token, "version": "98.0.0"}, follow_redirects=True)
    assert "Check for updates first" in r.get_data(as_text=True)
    assert not (tmp_path / "update-request").exists()
    r = web.post("/account/updates/install", data={"csrf": token, "version": "99.0.0"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert (tmp_path / "update-request").read_text() == "99.0.0"
    assert "Updating to 99.0.0" in page and 'http-equiv="refresh"' in page and "Install 99.0.0" not in page


def test_up_to_date_and_errors_are_reported(web, monkeypatch):
    token = csrf_from(web.get("/account").get_data(as_text=True))
    monkeypatch.setattr(updates, "latest_release",
                        lambda: {"version": __version__, "notes": "", "url": "https://github.com/x"})
    r = web.post("/account/updates/check", data={"csrf": token}, follow_redirects=True)
    assert "up to date" in r.get_data(as_text=True)

    def offline():
        raise OSError("connection failed: no route")
    monkeypatch.setattr(updates, "latest_release", offline)
    r = web.post("/account/updates/check", data={"csrf": token}, follow_redirects=True)
    assert "check for updates: connection failed" in r.get_data(as_text=True)


def test_update_routes_need_login_and_csrf(app, client):
    assert client.post("/account/updates/check").status_code in (302, 401)
    login(client)
    assert client.post("/account/updates/check", data={"csrf": "wrong"}).status_code == 400
    assert client.post("/account/updates/install", data={"version": "99.0.0"}).status_code == 400
