from conftest import PASSWORD, csrf_from, https_client, login


def test_requires_login(client):
    assert client.get("/").status_code == 302
    assert client.get("/api/latest").status_code == 401
    assert client.get("/api/export.csv").status_code == 401


def test_login_flow_and_api(client):
    r = login(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    r = client.get("/api/latest")
    assert r.status_code == 200
    body = r.get_json()
    assert body["latest"]["temp_c"] is not None
    assert body["pressure_trend_3h"] is not None
    h = client.get("/api/history?range=24h").get_json()
    assert len(h["t"]) > 200 and h["bucket_seconds"] == 300
    assert client.get("/api/history?range=bogus").status_code == 400
    csv = client.get("/api/export.csv?range=6h")
    assert csv.status_code == 200 and csv.data.startswith(b"ts,iso_time,temp_c")


def test_wrong_password(client):
    assert login(client, pw="wrong password here").status_code == 401
    assert login(client, user="nobody").status_code == 401


def test_csrf_required(client):
    client.get("/login")
    r = client.post("/login", data={"username": "admin", "password": PASSWORD})
    assert r.status_code == 400
    r = client.post("/login", data={"csrf": "forged", "username": "admin", "password": PASSWORD})
    assert r.status_code == 400


def test_lockout_after_failures(client):
    for _ in range(5):
        login(client, pw="wrong password here")
    assert login(client).status_code == 429  # even the right password is refused


def test_cookie_and_security_headers(client):
    r = login(client)
    cookie = r.headers.get("Set-Cookie")
    assert cookie.startswith("__Host-weather=")
    for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert flag in cookie
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"


def test_output_is_escaped(client):
    login(client)
    html = client.get("/").get_data(as_text=True)
    assert "Test &lt;station&gt;" in html and "Test <station>" not in html


def test_password_change_signs_out_other_sessions(app):
    a = https_client(app)
    b = https_client(app)
    login(a)
    login(b)
    token = csrf_from(a.get("/account").get_data(as_text=True))
    r = a.post("/account/password", data={"csrf": token, "current": PASSWORD,
                                          "new": "another long passphrase", "confirm": "another long passphrase"})
    assert r.status_code == 302
    assert a.get("/api/latest").status_code == 200   # this session continues
    assert b.get("/api/latest").status_code == 401   # the other one is signed out


def test_logout_requires_post_with_csrf(client):
    login(client)
    assert client.get("/logout").status_code == 405
    assert client.post("/logout", data={}).status_code == 400
    token = csrf_from(client.get("/").get_data(as_text=True))
    client.post("/logout", data={"csrf": token})
    assert client.get("/api/latest").status_code == 401


def test_oversized_request_rejected(client):
    client.get("/login")
    r = client.post("/login", data={"csrf": "x", "username": "a" * 20000, "password": "b"})
    assert r.status_code == 413
