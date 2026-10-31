from app import gstin

GOOD = "27AAPFU0939F1ZV"


def signup(client, email="a@shop.in", password="password1", g=GOOD):
    return client.post("/api/auth/signup", json={"email": email, "password": password, "gstin": g})


def test_signup_ok_sets_httponly_cookie(client):
    r = signup(client)
    assert r.status_code == 201
    assert r.json()["gstin"] == GOOD
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=lax" in r.headers["set-cookie"].lower()


def test_signup_rejects_extra_fields(client):
    r = client.post("/api/auth/signup", json={"email": "a@b.in", "password": "password1", "gstin": GOOD, "name": "x"})
    assert r.status_code == 422


def test_bad_gstin_refused_with_message(client):
    r = signup(client, g="27AAPFU0939F1ZX")
    assert r.status_code == 422
    assert "check character" in r.json()["detail"]


def test_short_password_refused(client):
    assert signup(client, password="short").status_code == 422


def test_duplicate_email(client):
    signup(client)
    assert signup(client).status_code == 409


def test_login_logout_flow(client):
    signup(client)
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401
    r = client.post("/api/auth/login", json={"email": "a@shop.in", "password": "password1"})
    assert r.status_code == 200
    csrf = r.json()["csrf_token"]
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 403  # no CSRF token
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_lockout_after_five_failures(client):
    signup(client)
    client.cookies.clear()
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "a@shop.in", "password": "wrong-pass"}).status_code == 401
    # Even the correct password is refused while locked.
    assert client.post("/api/auth/login", json={"email": "a@shop.in", "password": "password1"}).status_code == 429


def test_change_gstin_validates(client):
    csrf = signup(client).json()["csrf_token"]
    h = {"X-CSRF-Token": csrf}
    assert client.patch("/api/auth/gstin", json={"gstin": "bad"}, headers=h).status_code == 422
    new = "29" + GOOD[2:14]
    new += gstin.check_char(new)
    r = client.patch("/api/auth/gstin", json={"gstin": new}, headers=h)
    assert r.status_code == 200 and r.json()["gstin"] == new


def test_idle_session_expires(client):
    from datetime import timedelta

    from app import db as dbm
    from app.models import LoginSession

    signup(client)
    override = client.app.dependency_overrides[dbm.get_db]
    s = next(override())
    row = s.query(LoginSession).first()
    row.expires_at = dbm.utcnow() - timedelta(minutes=1)
    s.commit()
    assert client.get("/api/auth/me").status_code == 401
