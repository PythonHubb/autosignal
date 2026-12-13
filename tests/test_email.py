import logging
import smtplib

import pytest

from autosignal import db, emailer, queries

from conftest import sql

PASSWORD = "s3cret-app-password"
OK = {"kind": "report", "email": "me@example.com"}


@pytest.fixture
def car(path):
    make, family, year = sql(path, "SELECT make, family, model_year FROM complaints WHERE model_year IS NOT NULL GROUP BY 1, 2, 3 ORDER BY COUNT(*) DESC LIMIT 1")[0]
    return {"make": make, "family": family, "year": year}


@pytest.fixture
def smtp_env(monkeypatch):
    for k, v in dict(HOST="smtp.test", PORT="587", USER="u@test", PASSWORD=PASSWORD, FROM="u@test").items():
        monkeypatch.setenv("SMTP_" + k, v)


@pytest.fixture
def fake_smtp(monkeypatch):
    calls = {"sent": [], "fail": None}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            calls["init"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            calls["tls"] = context is not None

        def login(self, user, password):
            if isinstance(calls["fail"], Exception):
                raise calls["fail"]
            if calls["fail"] == "auth":
                raise smtplib.SMTPAuthenticationError(535, f"bad {PASSWORD}".encode())

        def send_message(self, msg):
            if calls["fail"] == "refused":
                raise smtplib.SMTPRecipientsRefused({"x": (550, b"no")})
            if calls["fail"] == "down":
                raise smtplib.SMTPServerDisconnected("gone")
            calls["sent"].append(msg)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    return calls


def post(client, car, **over):
    return client.post("/api/email", json={**OK, **car, **over})


def test_email_not_configured_503(client, car, monkeypatch):
    for k in ("HOST", "PORT", "USER", "PASSWORD", "FROM"):
        monkeypatch.delenv("SMTP_" + k, raising=False)
    r = post(client, car)
    assert r.status_code == 503 and r.json()["code"] == "not_configured"
    assert r.json()["error"] == "Email is not set up on this computer. Add the SMTP settings to .env (see README), then try again."


def test_email_bad_port_counts_as_not_configured(client, car, smtp_env, monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "abc")
    assert post(client, car).status_code == 503


def test_email_bad_address_422(client, car, monkeypatch):
    for k in ("HOST", "PORT", "USER", "PASSWORD", "FROM"):
        monkeypatch.delenv("SMTP_" + k, raising=False)
    for bad in ("", "nope", "a@b", "a b@c.de", "a@b.c" + "x" * 260):
        r = post(client, car, email=bad)  # wrong address wins over missing setup
        assert r.status_code == 422 and r.json() == {"error": "That does not look like an email address.", "code": "bad_input"}


def test_email_crlf_rejected(client, car, smtp_env, fake_smtp):
    assert post(client, car, email="a@b.co\r\nBcc: x@y.zz").status_code == 422
    assert post(client, car, email="a@b.co\n").status_code == 422
    assert post(client, car, email="a@b.co,c@d.ee").status_code == 422
    assert fake_smtp["sent"] == []


def test_email_report_sent(client, car, smtp_env, fake_smtp):
    r = post(client, car)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert fake_smtp["init"] == ("smtp.test", 587, 15) and fake_smtp["tls"]
    msg = fake_smtp["sent"][0]
    assert msg["To"] == "me@example.com" and msg["Subject"].startswith("Your ") and msg["Subject"].endswith(" report")
    assert "Reported by owners, not confirmed defects" in msg.get_body(("plain",)).get_content()
    assert "Reported by owners, not confirmed defects" in msg.get_body(("html",)).get_content()


def test_email_unknown_car_and_year(client, car, smtp_env, fake_smtp):
    assert post(client, {**car, "family": "NoSuchCar"}).status_code == 404
    assert post(client, car, year=1800).status_code == 422
    assert post(client, {"make": car["make"], "family": car["family"]}).status_code == 422
    assert post(client, car, kind="other").status_code == 422


def test_email_send_failed_502(client, car, smtp_env, fake_smtp):
    fake_smtp["fail"] = "down"
    r = post(client, car)
    assert r.status_code == 502 and r.json() == {"error": "The mail server did not answer. Nothing was sent; try again in a moment.", "code": "send_failed"}


def test_email_auth_failed_502_message(client, car, smtp_env, fake_smtp):
    fake_smtp["fail"] = "auth"
    r = post(client, car)
    assert r.status_code == 502 and r.json() == {"error": "The mail server refused the login. Check SMTP_USER and SMTP_PASSWORD in .env.", "code": "auth_failed"}
    assert PASSWORD not in r.text


def test_email_recipient_refused_422(client, car, smtp_env, fake_smtp):
    fake_smtp["fail"] = "refused"
    r = post(client, car)
    assert r.status_code == 422 and r.json() == {"error": "The mail server refused that address.", "code": "bad_input"}


def test_email_password_never_logged(client, car, smtp_env, fake_smtp, caplog):
    caplog.set_level(logging.DEBUG)
    fake_smtp["fail"] = "auth"
    post(client, car)
    fake_smtp["fail"] = "down"
    post(client, car)
    assert PASSWORD not in caplog.text


def test_email_html_escapes_text():
    report = {"make": "HONDA", "make_name": "Honda", "family": "Accord", "year": 2018, "complaints": 1, "crash": 0, "injured": 0,
              "median_miles": 100, "received_from": "2020-01-01", "received_to": "2023-12-31", "parts": [],
              "signs": [{"sign": "<b>x</b>", "n": 1}],
              "reports": [{"text": "<script>alert(1)</script> " + "long " * 200}]}
    msg = emailer.build_report_email(report)
    html = msg.get_body(("html",)).get_content()
    assert "&lt;script&gt;" in html and "<script>" not in html and "&lt;b&gt;x" in html
    assert len(html) < 6000  # long owner text is shortened
    assert msg["Subject"] == "Your 2018 Honda Accord report"


def test_email_watch_empty_422(client, smtp_env, fake_smtp):
    r = client.post("/api/email", json={**OK, "kind": "watch"})
    assert r.status_code == 422 and r.json()["code"] == "bad_input" and "follow" in r.json()["error"]


def mark_new(path, make, family, year, n=3):
    """Pretend an import added n complaints for this car."""
    con = db.connect(path)
    with con:
        con.execute("INSERT INTO imports (run_id, received_to, created_at) VALUES ('imp1', '2024-12-31', '2025-01-02T10:00:00')")
        con.execute("UPDATE complaints SET source_run = 'imp1' WHERE odino IN (SELECT odino FROM complaints WHERE make = ? AND family = ? AND model_year = ? LIMIT ?)",
                    (make, family, year, n))
    con.close()


def test_email_watch_without_new_reports_422(client, car, smtp_env, fake_smtp):
    client.put("/api/follows", json={**car, "following": True})
    r = client.post("/api/email", json={**OK, "kind": "watch"})
    assert r.status_code == 422 and r.json()["code"] == "bad_input" and "2024 archive" in r.json()["error"]
    assert fake_smtp["sent"] == []


def test_email_watch_has_one_section_per_car_with_new_reports(client, path, car, smtp_env, fake_smtp):
    other = sql(path, "SELECT make, family, model_year FROM complaints WHERE model_year IS NOT NULL AND NOT (make = ? AND family = ? AND model_year = ?) GROUP BY 1, 2, 3 ORDER BY COUNT(*) DESC LIMIT 1",
                car["make"], car["family"], car["year"])[0]
    other = {"make": other[0], "family": other[1], "year": other[2]}
    mark_new(path, car["make"], car["family"], car["year"], 3)
    for c in (car, other):
        client.put("/api/follows", json={**c, "following": True})
    r = client.post("/api/email", json={**OK, "kind": "watch"})
    assert r.status_code == 200
    msg = fake_smtp["sent"][0]
    text, html = msg.get_body(("plain",)).get_content(), msg.get_body(("html",)).get_content()
    assert msg["Subject"] == "Added from the 2024 archive: the cars you follow"
    assert f"{car['year']}" in text and "3 reports added from the 2024 archive" in text and "Nothing added" not in text
    assert html.count("reports added from the 2024 archive") == 1  # one section: the car without new reports is left out
    assert f"{other['year']} {queries.make_name(other['make'])} {other['family']}" not in text  # the car without new reports is left out


@pytest.mark.parametrize("exc", [UnicodeEncodeError("ascii", PASSWORD, 0, 1, "ordinal not in range"), ValueError(f"bad header {PASSWORD}")])
def test_email_send_unicode_or_value_error_is_send_failed(client, car, smtp_env, fake_smtp, caplog, exc):
    fake_smtp["fail"] = exc
    r = post(client, car)
    assert r.status_code == 502 and r.json()["code"] == "send_failed" and PASSWORD not in r.text
    assert PASSWORD not in caplog.text


def test_singular_counts_read_right(path, car):
    con = db.connect(path)
    try:
        r = queries.report(con, car["make"], car["family"], car["year"]) | {"complaints": 1, "crash": 1, "injured": 1}
    finally:
        con.close()
    msg = emailer.build_report_email(r)
    text, html = msg.get_body(("plain",)).get_content(), msg.get_body(("html",)).get_content()
    assert "1 complaint from owners" in text and "1 complaints" not in text and "1 complaints" not in html
    assert "person injured" in html and "crash<" in html
    w = emailer.build_watch_email([{"make_name": "Honda", "family": "Accord", "year": 2018, "new": 1, "complaints": 5, "top_new": None, "latest": None}])
    assert "1 report added from the 2024 archive (5 in total)" in w.get_body(("plain",)).get_content() and "1</b> reports" not in w.get_body(("html",)).get_content()
