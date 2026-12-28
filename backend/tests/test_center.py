"""Remote management: apps opened to the network, several installations in a row, and help after the installation."""

import sys
from pathlib import Path

import pytest

from fleet import catalog, operations
from fleet.models import Host

from .test_control import act, end_all, pi, stale  # noqa: F401  (fixtures)
from .test_discovery import box, put
from .test_servers import join  # noqa: F401

COMPOSE = """services:
  jellyfin:
    image: x
    container_name: patfixit_jellyfin
    ports:
      - "127.0.0.1:8096:8096"
      - "0.0.0.0:80:80"
    environment:
      TZ: "UTC"
  helper:
    ports:
      - "127.0.0.1:1:1"
"""
DOCKER = r"""#!/bin/bash
echo "$* in $PWD" >> LOG
case "$*" in *config*) exit CONFIG ;; "ps -a --filter label=com.docker.compose.project=jellyfin "*) echo "OWNER" ;; esac
"""


@pytest.fixture
def app(act):  # noqa: F811
    """Runs 'act share jellyfin', the way the program starts itself."""
    import subprocess
    home = act.path / "patfixit"
    folder = home / "data" / "jellyfin"
    folder.mkdir(parents=True)
    (folder / "docker-compose.yml").write_text(COMPOSE)

    program = act.path / "act"
    program.write_text(program.read_text().replace("/run/patfixit.lock", str(act.path / "change.lock")))

    def go(word, name="jellyfin", config=0, owner=None):
        fake = act.path / "bin" / "docker"
        fake.write_text(DOCKER.replace("LOG", str(act.path / "log")).replace("CONFIG", str(config))
                        .replace("OWNER", f"patfixit_jellyfin\t{owner or folder}"))
        r = subprocess.run([sys.executable, str(act.path / "act"), word, name], capture_output=True, text=True)
        assert not r.stderr, r.stderr
        return r.returncode, r.stdout
    go.own, go.log, go.home = folder / "docker-compose.override.yml", act.path / "log", home
    return go


def test_an_app_is_opened_and_closed_again(app):
    assert app("share") == (0, "")
    text = app.own.read_text()
    assert 'ports: !override\n      - "0.0.0.0:8096:8096"\n      - "0.0.0.0:80:80"\n' in text and "helper" not in text
    assert "compose up -d in " + str(app.own.parent) in app.log.read_text()
    assert app("share")[0] == 0  # twice does no harm
    assert app("unshare")[0] == 0 and not app.own.exists()
    assert app("unshare") == (1, "Fleet didn't open this app to the network.\n")


def test_what_someone_wrote_there_stays(app):
    app.own.write_text("services: {}\n")
    for word in ("share", "unshare"):
        code, said = app(word)
        assert code == 1 and "settings of your own" in said and app.own.read_text() == "services: {}\n"


def test_old_compose_changes_nothing(app):
    code, said = app("share", config=1)
    assert code == 1 and "too old" in said and not app.own.exists()


def test_an_app_of_another_patfixit_folder_is_left_alone(app):
    for word in ("share", "unshare"):
        code, said = app(word, owner="/home/pat/patfixit/data/jellyfin")
        assert code == 1 and "/home/pat/patfixit/data/jellyfin" in said and not app.own.exists()
    assert "compose up" not in app.log.read_text()


def test_only_one_run_at_a_time_changes_apps(app):
    import fcntl
    with open(app.home.parent / "change.lock", "w") as f:  # patfixit.sh in a terminal holds the same lock
        fcntl.flock(f, fcntl.LOCK_EX)
        code, said = app("share")
        assert code == 1 and "Another PatFixIt run" in said and not app.own.exists()
    assert app("share") == (0, "")


def test_fleet_and_patfixit_use_the_same_lock():
    text = (Path(operations.__file__).parent / "agent" / "act.py").read_text()
    assert 'CHANGES = "/run/patfixit.lock"' in text


def test_databases_and_strange_names_stay_closed(app):
    (app.home / "config" / "apps.map").write_text("jellyfin 8096\npostgres 5432\n")
    assert "Databases stay" in app("share", "postgres")[1]
    for word, name in (("share", "ntfy"), ("share", "../x"), ("shell", "jellyfin")):
        assert app(word, name) == (1, "PatFixIt did not deploy this app here.\n")


def test_new_actions_need_the_newer_program(admin, pi, db):  # noqa: F811
    h = db.get(Host, 1)
    h.system = {"disks": [], "agent": 3}
    db.commit()
    for action, target in (("app.share", "jellyfin"), ("system.update", ""), ("apps.verify", "")):
        r = admin.call("POST", "/hosts/1/operations", {"action": action, "target": target})
        assert r.json()["code"] == "old_program"


def test_opening_an_app_is_for_admins_with_a_new_code(admin, pi, add_user, db):  # noqa: F811
    put_agent(db)
    body = {"action": "app.share", "target": "portainer"}
    assert add_user("otto", "operator").call("POST", "/hosts/1/operations", body).status_code == 403
    stale("boss")
    assert admin.call("POST", "/hosts/1/operations", body).json()["code"] == "code_needed"


def put_agent(db):
    db.get(Host, 1).system = {"disks": [], "agent": 4}
    db.commit()


# ---------------------------------------------------------------- Several apps
def test_several_apps_one_after_the_other(admin, pi):  # noqa: F811
    ops = admin.call("POST", "/hosts/1/install", {"apps": ["ntfy", "jellyfin", "ntfy", "homarr"]}).json()
    assert [o["target"] for o in ops] == ["ntfy", "jellyfin", "homarr"]
    assert operations.open_operations() == [ops[0]["id"]]
    assert admin.call("POST", "/hosts/1/install", {"apps": ["grafana"]}).json()["code"] == "busy"
    operations.change(ops[0]["id"], status="failed")
    assert operations.open_operations() == [ops[1]["id"]]  # one that fails doesn't stop the others
    assert admin.call("DELETE", f"/operations/{ops[2]['id']}").status_code == 204
    operations.change(ops[1]["id"], status="running")
    assert admin.call("DELETE", f"/operations/{ops[1]['id']}").json()["code"] == "too_late"
    operations.change(ops[1]["id"], status="succeeded")
    assert operations.open_operations() == []
    last = admin.call("GET", f"/operations/{ops[2]['id']}").json()
    assert (last["status"], last["note"]) == ("failed", "Cancelled by boss")


def test_who_may_install_and_cancel(admin, pi, add_user):  # noqa: F811
    otto = add_user("otto", "operator")
    assert otto.call("POST", "/hosts/1/install", {"apps": ["ntfy"]}).status_code == 403
    ops = admin.call("POST", "/hosts/1/install", {"apps": ["ntfy", "homarr"]}).json()
    assert otto.call("DELETE", f"/operations/{ops[1]['id']}").status_code == 403
    end_all()
    stale("boss")
    assert admin.call("POST", "/hosts/1/install", {"apps": ["ntfy"]}).json()["code"] == "code_needed"
    for bad in ([], ["../x"], ["a"] * 51):
        assert admin.call("POST", "/hosts/1/install", {"apps": bad}).status_code == 422


# ------------------------------------------------------------- Found by itself
# The images of patfixit.sh, as in its catalog.
ENGINE_APPS = {
    "homarr": "ghcr.io/homarr-labs/homarr:latest", "portainer": "portainer/portainer-ce:latest",
    "yacht": "selfhostedpro/yacht:latest", "dockhand": "fnsys/dockhand:latest",
    "homepage": "ghcr.io/gethomepage/homepage:latest", "dozzle": "amir20/dozzle:latest",
    "uptime-kuma": "louislam/uptime-kuma:1", "glances": "nicolargo/glances:latest", "beszel": "henrygd/beszel:latest",
    "scrutiny": "ghcr.io/analogj/scrutiny:master-omnibus", "vaultwarden": "vaultwarden/server:latest",
    "wazuh": "wazuh/wazuh-manager:4.14.12", "filebrowser": "filebrowser/filebrowser:latest",
    "filerise": "error311/filerise-docker:latest", "nextcloud": "nextcloud:latest",
    "paperless": "ghcr.io/paperless-ngx/paperless-ngx:latest", "jellyfin": "jellyfin/jellyfin:latest",
    "navidrome": "deluan/navidrome:latest", "immich": "ghcr.io/immich-app/immich-server:release",
    "it-tools": "corentinth/it-tools:latest", "stirling-pdf": "stirlingtools/stirling-pdf:latest",
    "termix": "ghcr.io/lukegus/termix:latest", "homeassistant": "ghcr.io/home-assistant/home-assistant:stable",
    "activepieces": "activepieces/activepieces:latest", "ntfy": "binwiederhier/ntfy:latest",
    "kuku-relay": "ghcr.io/kukuvm/kuku-relay:v0.1.9.042", "watchtower": "nickfedor/watchtower:latest",
    "grafana": "grafana/grafana:latest", "cadvisor": "ghcr.io/google/cadvisor:latest",
    "postgres": "postgres:16-alpine", "mariadb": "mariadb:lts", "redis": "redis:alpine", "mongodb": "mongo:latest",
    "duplicati": "lscr.io/linuxserver/duplicati:latest", "nginx-proxy-manager": "jc21/nginx-proxy-manager:2",
    "guacamole": "guacamole/guacamole:1.6.0"}


def test_every_app_of_the_catalog_is_recognized():
    assert not [n for n, image in ENGINE_APPS.items() if not catalog.product_of("container", n, image)]
    assert set(catalog.HINTS) <= set(ENGINE_APPS)


def test_no_product_hides_another():
    for what in ("images", "services"):
        names = [x for p in catalog.PRODUCTS for x in getattr(p, what)]
        assert len(names) == len(set(names)), sorted(x for x in set(names) if names.count(x) > 1)
    assert len({p.key for p in catalog.PRODUCTS}) == len(catalog.PRODUCTS)


def test_running_apps_say_what_they_are_and_the_ssh_button_finds_termix(admin, pi, add_user, db):  # noqa: F811
    put(db, containers=[box("patfixit_termix", "ghcr.io/lukegus/termix:latest", "127.0.0.1:9292->8080/tcp"),
                        box("patfixit_grafana", "grafana/grafana:latest", "0.0.0.0:3000->3000/tcp"),
                        box("mine", "me/own", "")])
    rows = {r["name"]: r for r in admin.call("GET", "/running").json()}
    assert rows["patfixit_grafana"]["product"] == "Grafana" and "GRAFANA_ADMIN" in rows["patfixit_grafana"]["hint"]
    assert rows["mine"]["product"] == rows["mine"]["hint"] == ""
    assert admin.call("GET", "/hosts/1").json()["ssh"]["termix"] == ""  # the network can't open it
    put(db, containers=[box("patfixit_termix", "ghcr.io/lukegus/termix:latest", "0.0.0.0:9292->8080/tcp"),
                        box("patfixit_guacamole", "guacamole/guacamole:1.6.0", "0.0.0.0:8089->8080/tcp")])
    address = admin.call("GET", "/hosts/1").json()["address"]
    ssh = admin.call("GET", "/hosts/1").json()["ssh"]
    assert (ssh["termix"], ssh["desktop"]) == (f"http://{address}:9292", f"http://{address}:8089")
    admin.call("PATCH", "/settings", {"termix": "https://termix.lan"})
    assert admin.call("GET", "/hosts/1").json()["ssh"]["termix"] == "https://termix.lan"
    limited = add_user("nora", all_customers=False)
    assert limited.call("GET", "/running").json() == []


