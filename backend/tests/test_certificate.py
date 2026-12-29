"""Fleet's certificate renews only during an update, so Fleet says 60 days ahead that one is needed."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from fleet import alerts, certificate
from fleet.auth import now


@pytest.fixture
def lasts(tmp_path, monkeypatch):
    """Gives Fleet a certificate that ends this long from now."""
    path = tmp_path / "tls.crt"
    monkeypatch.setattr(certificate, "get_settings", lambda: SimpleNamespace(tls_cert=path))

    def make(left: timedelta) -> None:
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(1).not_valid_before(now() - timedelta(days=900)).not_valid_after(now() + left)
                .sign(key, hashes.SHA256()))
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    make.path = path
    return make


@pytest.fixture
def sent(admin, monkeypatch):
    got = []
    monkeypatch.setattr(alerts, "send", lambda c, title, text, urgent: got.append((title, text, urgent)) or [])
    assert admin.call("PATCH", "/alert-channels", {"ntfy_url": "https://ntfy.sh/x"}).status_code < 300
    return got


def seen(admin):
    return admin.call("GET", "/overview").json()["certificate"]


@pytest.mark.parametrize(("left", "said"), [
    (timedelta(days=61), None), (timedelta(days=59, hours=12), "in 59 days"),
    (timedelta(days=1, hours=1), "in 1 day."), (timedelta(hours=5), "in less than a day"),
    (timedelta(hours=-1), "has ended"), (timedelta(days=-40), "has ended"),
])
def test_it_is_said_60_days_ahead(admin, lasts, left, said):
    lasts(left)
    problem = seen(admin)["problem"]
    if said is None:
        assert problem is None
    else:
        assert said in problem and "sudo ./install.sh install" in problem


def test_only_admins_see_it(admin, add_user, lasts):
    lasts(timedelta(days=10))
    assert seen(admin)["ends_at"]
    assert add_user("anna").call("GET", "/overview").json()["certificate"] is None


@pytest.mark.parametrize("content", [None, b"", b"not a certificate"])
def test_a_certificate_that_cannot_be_read(admin, lasts, content):
    if content is not None:
        lasts.path.write_bytes(content)
    assert "can't read its certificate" in seen(admin)["problem"]


def test_it_is_told_once_and_again_when_it_is_over(sent, lasts):
    lasts(timedelta(days=10))
    alerts.once()
    alerts.once()
    assert [(t, u) for t, _, u in sent] == [("Problem: Fleet's certificate", True)]
    lasts(timedelta(days=800))
    alerts.once()
    alerts.once()
    assert [t for t, _, _ in sent] == ["Problem: Fleet's certificate", "OK again: Fleet's certificate"]


def test_a_message_that_did_not_arrive_is_tried_again(sent, lasts, monkeypatch):
    lasts(timedelta(days=10))
    record = alerts.send
    monkeypatch.setattr(alerts, "send", lambda *a: ["ntfy can't be reached"])
    alerts.once()
    monkeypatch.setattr(alerts, "send", record)
    alerts.once()
    assert len(sent) == 1
