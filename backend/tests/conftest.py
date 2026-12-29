"""Tests run against a real PostgreSQL: set FLEET_TEST_DATABASE_URL to an empty database."""
import base64
import os
import subprocess
from pathlib import Path

import pytest

URL = os.environ.get("FLEET_TEST_DATABASE_URL", "")
if not URL:
    pytest.exit("Set FLEET_TEST_DATABASE_URL to an empty test database.", 2)
key = Path(os.environ.get("TMPDIR", "/tmp")) / "fleet-test.key"
key.write_text(base64.b64encode(os.urandom(32)).decode())
app_password = key.with_name("fleet-test-app.password")
app_password.write_text("test-only-" + key.read_text()[:16])
os.environ |= {"FLEET_APP_DB_PASSWORD_FILE": str(app_password),
               "FLEET_DATABASE_URL": URL, "FLEET_MASTER_KEY_FILE": str(key),
               "FLEET_ALLOWED_HOSTS": "192.0.2.10,fleet.example.com",
               "FLEET_WEB_DIR": "/nonexistent", "FLEET_POLL": "off",
               "FLEET_TLS_CERT_FILE": str(key.with_suffix(".crt"))}

subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj",
                "/CN=test", "-days", "800", "-keyout", "/dev/null", "-out", str(key.with_suffix(".crt"))],
               check=True, capture_output=True)

import pyotp  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from fleet import cli  # noqa: E402
from fleet.db import get_db, get_engine  # noqa: E402
from fleet.main import app  # noqa: E402

BASE = "https://192.0.2.10:7777"
PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def tables():
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    with get_engine().begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    command.upgrade(config, "head")
    yield config


@pytest.fixture(scope="session", autouse=True)
def app_engine(tables):
    """The whole app is tested with the rights that it has in real use, so that a missing one shows up here."""
    engine = create_engine(URL)

    @event.listens_for(engine, "connect")
    def limit(connection, _):
        connection.execute("SET ROLE fleet_app")
        connection.commit()

    def limited():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = limited
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def clean():
    with get_engine().begin() as c:
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
        c.execute(text("TRUNCATE users, recovery_codes, sessions, attempts, settings, audit_log, hosts, "
                       "host_metrics, join_codes, operations, api_tokens, alerts, inventory, "
                       "discovery_events, integrations, customers, memberships RESTART IDENTITY"))
        c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))


@pytest.fixture
def db(app_engine):
    with Session(app_engine) as s:
        yield s


class Browser:
    """One browser: keeps its cookie, sends the headers the web app sends."""

    def __init__(self, ip="198.51.100.7"):
        self.http = TestClient(app, base_url=BASE, client=(ip, 50000), headers={"x-fleet": "1", "origin": BASE})
        self.secret = None

    def call(self, method, path, body=None, **kw):
        r = self.http.request(method, f"/api/v1{path}", json=body, **kw)
        if '"csrf":' in r.text:
            self.http.headers["x-csrf-token"] = r.json()["csrf"]
        return r

    def password(self, name, password=PASSWORD):
        return self.call("POST", "/auth/login", {"username": name, "password": password})

    def code(self, offset=0):
        import time
        return pyotp.TOTP(self.secret).at(time.time() + 30 * offset)

    def login(self, name, password=PASSWORD):
        """Full first login, with authenticator setup."""
        assert self.password(name, password).status_code == 200
        self.secret = self.call("POST", "/auth/totp/enroll").json()["secret"]
        r = self.call("POST", "/auth/totp/verify", {"code": self.code(-1)})
        if r.status_code == 401:  # the clock went on to the next code in between
            r = self.call("POST", "/auth/totp/verify", {"code": self.code(-1)})
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def browser():
    return Browser


@pytest.fixture
def setup_code(db, capsys):
    assert cli.setup_code(db) == 0
    return capsys.readouterr().out.strip()


@pytest.fixture
def admin(setup_code):
    b = Browser()
    assert b.call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": setup_code}
                  ).status_code == 201
    b.first = b.login("boss")
    return b


@pytest.fixture
def add_user(admin):
    def add(name, role="viewer", ip="198.51.100.20", all_customers=True, customers=()):
        b = Browser(ip)
        assert b.call("POST", "/register", {"username": name, "password": PASSWORD}).status_code == 202
        uid = next(u["id"] for u in admin.call("GET", "/users").json() if u["username"] == name)
        assert admin.call("PATCH", f"/users/{uid}", {
            "role": role, "status": "active", "all_customers": all_customers, "customers": list(customers)}
                          ).status_code == 200
        b.login(name)
        b.id = uid
        return b
    return add
