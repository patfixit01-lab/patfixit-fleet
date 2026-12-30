"""Findings of the review of 26 December 2026: F2, F6, F7, F10, F14, F15 and F16."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from fleet import poller
from fleet.auth import now
from fleet.models import Host

from .test_control import act, end_all, go, pi, stale  # noqa: F401  (act and pi are fixtures)
from .test_servers import OTHER, join  # noqa: F401  (join is a fixture)

AGENT = Path(__file__).parents[1] / "fleet" / "agent"


# ------------------------------------------------------------ A fresh code (F2)
def test_every_admin_change_needs_a_new_code(admin, add_user, join):  # noqa: F811
    anna = add_user("anna")
    join()
    stale("boss")
    changes = [("PATCH", f"/users/{anna.id}", {"role": "admin"}),
               ("PATCH", f"/users/{anna.id}", {"status": "disabled"}),
               ("PATCH", "/settings", {"signup": True}), ("POST", "/hosts/1/approve", None),
               ("DELETE", "/hosts/1", None), ("POST", "/hosts/join-code", {"control": True}),
               ("PATCH", "/alert-channels", {"ntfy_url": "https://ntfy.sh/x"}),
               ("PATCH", "/discovery", {"enabled": False})]
    for method, path, body in changes:
        r = admin.call(method, path, body)
        assert (r.status_code, r.json()["code"]) == (403, "code_needed"), f"{method} {path}"
    assert admin.call("GET", "/hosts").json()[0]["status"] == "waiting"
    assert {u["username"]: u["role"] for u in admin.call("GET", "/users").json()} == {"boss": "admin", "anna": "viewer"}
    assert admin.call("POST", "/auth/fresh-code", {"code": admin.code(0)}).status_code == 204
    for method, path, body in changes:
        assert admin.call(method, path, body).status_code < 300 or path == "/hosts/1/approve", f"{method} {path}"


def test_others_are_not_asked_for_a_code(admin, add_user):
    """The role comes first, so nobody types a code for something they may never do."""
    b = add_user("otto", "operator")
    stale("otto")
    assert b.call("PATCH", "/settings", {"signup": False}).json()["code"] == "not_allowed"


# ----------------------------------------------------------- Containers (F6, F14)
def collector(tmp_path, name, script):
    """The real program, with one command replaced."""
    spec = importlib.util.spec_from_file_location("collect", AGENT / "collect.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / name).write_text("#!/bin/bash\n" + script)
    (tmp_path / name).chmod(0o755)
    m.PATH = f"{tmp_path}:{m.PATH}"
    return m


WEB = r'''"/web"\t"nginx:1"\t"exited"\t""\t0\t"x"\t137\t""\t""\t""\ttrue'''


def test_a_container_that_ends_meanwhile_does_not_hide_the_others(tmp_path):
    m = collector(tmp_path, "docker", f"""case "$1" in
      ps) [[ $2 == -aq ]] && printf 'aaa\\nbbb\\n' || printf 'web\\t80/tcp\\n' ;;
      inspect) printf '{WEB}\\n'; echo "error: no such object: bbb" >&2; exit 1 ;;
    esac""")
    found = m.docker()
    assert found["docker"] == "ok" and [c["name"] for c in found["containers"]] == ["web"]
    assert found["containers"][0]["ports"] == "80/tcp" and found["containers"][0]["oom"] is True


def test_docker_that_stops_answering_halfway_is_not_an_empty_docker(tmp_path):
    m = collector(tmp_path, "docker", """[[ $1 == ps ]] && { printf 'aaa\\nbbb\\n'; exit 0; }; exit 1""")
    assert m.docker()["docker"] == "no answer"


@pytest.mark.parametrize(("code", "oom", "said"), [(137, True, "out of memory"), (137, False, None), (143, False, None),
                                                   (0, False, None), (3, False, "error 3")])
def test_out_of_memory_is_a_problem(admin, join, db, code, oom, said):  # noqa: F811
    join()
    h = db.get(Host, 1)
    h.status, h.seen_at, h.system = "active", now(), {"disks": [], "agent": 6}
    h.containers = {"docker": "ok", "containers": [{"name": "db", "image": "x", "state": "exited", "health": "",
                                                    "exit_code": code, "oom": oom}]}
    db.commit()
    texts = [p["text"] for p in admin.call("GET", "/hosts/1").json()["problems"]]
    assert (said in texts[0]) if said else not texts


# -------------------------------------------------------------------- Disks (F7)
DF = """Filesystem Type 1-blocks Used Available Capacity Mounted on
rpool/ROOT/pve-1 zfs 30000 10000 20000 34% /
rpool/data zfs 20100 100 20000 1% /rpool/data
/dev/sda2 vfat 1000 10 990 1% /boot/efi
/dev/sdb1 ext4 1000 900 50 95% /mnt/my disk
"""


def test_zfs_pools_count_as_disks(tmp_path):
    m = collector(tmp_path, "df", f"cat <<'X'\n{DF}X\n")
    (tmp_path / "zpool").write_text("#!/bin/bash\nprintf 'rpool\\t1000000\\t980000\\t20000\\n'\n")
    (tmp_path / "zpool").chmod(0o755)
    disks = {d["mount"]: d for d in m.host()["disks"]}
    assert set(disks) == {"rpool", "/boot/efi", "/mnt/my disk"}
    # The pool, not one of its file systems: virtual machines use most of it, and df doesn't show them.
    assert (disks["rpool"]["used"], disks["rpool"]["free"]) == (980000, 20000)
    (tmp_path / "zpool").write_text("#!/bin/bash\nexit 1\n")
    disks = {d["mount"]: d for d in m.host()["disks"]}
    assert disks["/"]["used"] == 10000 and "/rpool/data" not in disks  # better than nothing


def test_network_drives_are_not_asked(tmp_path):
    m = collector(tmp_path, "df", 'echo "$*" > "$(dirname "$0")/asked"')
    m.host()
    assert "-l" in (tmp_path / "asked").read_text().split()


# ------------------------------------------------- Services that are needed (F10)
FAKE_SYSTEMCTL = """#!/bin/bash
[[ $1 == show ]] || { echo "$*" >> "$0.log"; exit 0; }
name=${@: -1}
case "$name" in dbus-org.freedesktop.login1.service) id=systemd-logind.service ;; *) id=$name ;; esac
printf 'Id=%s\\nLoadState=loaded\\n' "$id"
"""


@pytest.mark.parametrize("name", ["dbus-org.freedesktop.login1.service", "systemd-logind.service",
                                  "wpa_supplicant.service", "wpa_supplicant@wlan0.service", "cloudflared.service"])
def test_needed_services_cannot_be_stopped_by_another_name(act, name):  # noqa: F811
    fake = act.path / "bin" / "systemctl"
    fake.write_text(FAKE_SYSTEMCTL)
    fake.chmod(0o755)
    assert "needs this service" in act(do="start", op="a" * 32, action="service.stop", target=name).get("error", "")
    assert act(do="start", op="b" * 32, action="service.stop", target="nginx.service") == {"state": "started", "v": 1}


# ---------------------------------------------------------------- Joining (F15)
def test_a_server_cannot_push_another_one_out(admin, join, browser, db):  # noqa: F811
    join("198.51.100.30")
    admin.call("POST", "/hosts/1/approve")
    code = admin.call("POST", "/hosts/join-code").json()["code"]
    body = {"code": code, "hostname": "evil", "address": "198.51.100.30", "port": 22,
            "host_key": " ".join(OTHER.export_public_key().decode().split()[:2])}
    r = browser("198.51.100.99").call("POST", "/join", body)
    assert (r.status_code, r.json()["code"]) == (409, "address_taken")
    assert db.get(Host, 1).status == "active"
    assert browser("198.51.100.30").call("POST", "/join", body).status_code == 201  # the server itself may


# ------------------------------------------------------------- One bad key (F16)
def test_one_key_that_cannot_be_read_does_not_stop_the_others(admin, join, db):  # noqa: F811
    for i in (1, 2):
        join(f"198.51.100.{30 + i}", f"pi-{i}", control=True)
        admin.call("POST", f"/hosts/{i}/approve")
    db.execute(text("UPDATE hosts SET private_key = '\\x00112233445566778899aabbccddeeff00' WHERE id = 1"))
    db.commit()
    assert list(poller.load_targets()) == [2]
    assert "key" in admin.call("GET", "/hosts/1").json()["error"]
    assert go(admin, "container.restart", "web", host=1).status_code == 202
    from fleet import operations
    op, t = operations.load(admin.call("GET", "/operations").json()[0]["id"])
    assert t.address == ""  # it ends with an answer, instead of being tried for ever


def test_programs_still_run_here():
    for word in ("host", "containers"):
        r = subprocess.run([sys.executable, str(AGENT / "collect.py"), word], capture_output=True, check=True)
        assert json.loads(r.stdout)["v"] == 6


# ------------------------------------------------- The health of a container that is not running
@pytest.mark.parametrize(("code", "troubled"), [(0, False), (128, True)])
def test_an_old_health_result_does_not_make_a_finished_job_a_problem(admin, join, db, code, troubled):  # noqa: F811
    join()
    h = db.get(Host, 1)
    h.status, h.seen_at, h.system = "active", now(), {"disks": [], "agent": 6}
    h.containers = {"docker": "ok", "containers": [{"name": "migrate", "image": "x", "state": "exited",
                                                    "health": "unhealthy", "exit_code": code}]}
    db.commit()
    assert bool(admin.call("GET", "/hosts/1").json()["problems"]) is troubled
