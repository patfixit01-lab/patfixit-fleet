"""The SSH button leads to Termix. Fleet itself opens no shell and sends nothing there."""
import pytest

from .test_servers import join  # noqa: F401  (a fixture)


def test_everyone_gets_the_button_and_only_admins_set_it(admin, add_user, join):  # noqa: F811
    join()
    admin.call("POST", "/hosts/1/approve")
    assert admin.call("GET", "/hosts/1").json()["ssh"] == {"termix": "", "port": 22, "desktop": ""}
    r = admin.call("PATCH", "/settings", {"termix": " https://termix.lan:8443/ "})
    assert r.json() == {"signup": True, "termix": "https://termix.lan:8443/"}
    anna = add_user("anna")
    assert anna.call("GET", "/hosts/1").json()["ssh"]["termix"] == "https://termix.lan:8443/"
    assert anna.call("PATCH", "/settings", {"termix": "https://evil.example"}).status_code == 403
    assert admin.call("PATCH", "/settings", {"signup": False}).json()["termix"] == "https://termix.lan:8443/"
    assert admin.call("PATCH", "/settings", {"termix": ""}).json() == {"signup": False, "termix": ""}


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "termix.lan", "https://", "https://user:pw@termix.lan",
                                 "https://a b", 'https://a"b', "ftp://termix.lan", "https://" + "a" * 300])
def test_only_a_plain_web_address_is_taken(admin, bad):
    assert admin.call("PATCH", "/settings", {"termix": bad}).status_code == 422
