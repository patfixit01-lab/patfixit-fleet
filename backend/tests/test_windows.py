"""Windows servers: joining, what they may do, and what they are never asked.

deploy/test_windows.py tests the programs on a real Windows Server.
"""
import hashlib
import re
from pathlib import Path

import pytest

from fleet import console, operations, poller, servers
from fleet.auth import now
from fleet.models import Host
from fleet.reports import HostReport, summary

from .test_control import end_all, go, pi  # noqa: F401  (pi is a fixture)
from .test_servers import join, report  # noqa: F401

AGENT = Path(__file__).parents[1] / "fleet" / "agent"


@pytest.fixture
def win(pi, db):  # noqa: F811
    h = db.get(Host, 1)
    h.system, h.seen_at = {"disks": [], "agent": servers.AGENT_VERSION, "platform": "windows"}, now()
    db.commit()
    return 1


def test_the_command_checks_the_file_before_it_runs(admin, browser):
    c = admin.call("POST", "/hosts/join-code", {"control": True, "platform": "windows"}).json()["command"]
    script = browser().http.get("/join.ps1")
    assert script.status_code == 200 and hashlib.sha256(script.content).hexdigest().upper() in c
    assert "-Control" in c and "https://192.0.2.10:7777/join.ps1" in c and "\n" not in c
    assert "-Control" not in admin.call("POST", "/hosts/join-code", {"platform": "windows"}).json()["command"]
    assert "join.sh" in admin.call("POST", "/hosts/join-code").json()["command"]
    assert admin.call("POST", "/hosts/join-code", {"platform": "amiga"}).status_code == 422


def test_the_script_is_complete_and_plain(browser):
    text = browser().http.get("/join.ps1").content
    assert text.isascii()  # Windows PowerShell reads a file without a mark in the local code page
    assert not re.search(rb"@[A-Z]+@", text) and b"192.0.2.10" in text
    for name in ("gate.ps1", "act.ps1"):
        assert not re.search(r"^'@", (AGENT / name).read_text(), re.M), "this would end the text that holds the program"


def test_the_lists_are_the_same():
    act = (AGENT / "act.ps1").read_text()
    listed = set(re.findall(r"'((?:container|service|host)\.[a-z]+)'\s*=", act.split("$Views")[0]))
    assert listed == set(operations.WINDOWS)
    views = set(re.findall(r"'([a-z.]+)'\s*=", act.split("$Views")[1].split("}")[0]))
    assert views == set(console.VIEWS) - set(console.NEW)


def test_only_what_windows_can_do(admin, win):
    assert go(admin, "apps.backup").json()["code"] == "not_on_windows"
    assert go(admin, "app.deploy", "ntfy").json()["code"] == "not_on_windows"
    assert admin.call("GET", "/hosts/1/apps").json()["code"] == "not_on_windows"
    r = admin.call("POST", "/operations", {"action": "apps.check", "host_ids": [1]}).json()
    assert "Windows" in r[0]["error"]
    assert go(admin, "service.restart", "MSSQL$SQLEXPRESS").status_code == 202
    end_all()
    assert go(admin, "host.reboot").status_code == 202
    listed = {a["action"]: a["windows"] for a in admin.call("GET", "/actions").json()}
    assert listed["host.reboot"] and not listed["app.deploy"]


@pytest.mark.parametrize(("line", "wanted"), [
    ("Get-Service", console.View("service.list")), ("get-service Spooler", console.View("service.status", "Spooler")),
    ("systemctl status MSSQL$SQLEXPRESS", console.View("service.status", "MSSQL$SQLEXPRESS")),
    ("journalctl -u Plex Update Service -n 50", console.View("service.logs", "Plex Update Service", 50)),
    ("Restart-Service Spooler", console.Change("service.restart", "Spooler")),
    ("Stop-Service Spooler", console.Change("service.stop", "Spooler")),
    ("Restart-Computer", console.Change("host.reboot")), ("Stop-Computer", console.Change("host.poweroff")),
    ("docker restart web", console.Change("container.restart", "web")), ("hostname", console.View("hostname")),
])
def test_commands_for_windows(line, wanted):
    assert console.read(line, windows=True) == wanted


@pytest.mark.parametrize("line", ["Get-Process", "powershell", "Stop-Service *", "Get-Service | Stop-Service",
                                  "cmd /c dir",
                                  "Stop-Service -Name x", "Remove-Item x", "Restart-Computer -Force",
                                  "Stop-Service $(x)",
                                  "Restart-Service Spooler; whoami", "Invoke-Expression x", "docker restart $x"])
def test_everything_else_is_refused_on_windows(line):
    with pytest.raises(console.NotOnTheList):
        console.read(line, windows=True)


def test_command_line_knows_the_system(admin, win):
    r = admin.call("POST", "/hosts/1/console", {"line": "systemctl restart Spooler"}).json()
    assert (r["action"], r["target"]) == ("service.restart", "Spooler")
    assert admin.call("POST", "/hosts/1/console", {"line": "patfixit backup"}).json()["code"] == "not_on_windows"


def test_the_report_says_which_system(admin, win):
    assert summary(HostReport(**report()), None, 0)["platform"] == "linux"
    assert summary(HostReport(**report(platform="windows")), None, 0)["platform"] == "windows"
    assert admin.call("GET", "/hosts/1").json()["platform"] == "windows"
    assert poller.pace("windows")[0] > poller.pace("linux")[0]  # PowerShell needs longer to start
