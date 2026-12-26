"""Runs Fleet on a THROWAWAY Windows machine, and connects that same machine to it with the real command.

Used by CI. It adds an administrator account and removes it again. Needs PostgreSQL in FLEET_DATABASE_URL.
"""
import contextlib
import io
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
if os.environ.get("CI") != "true" or sys.platform != "win32":
    sys.exit("This changes the machine. It runs in CI only.")
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.connect(("192.0.2.1", 1))
IP = s.getsockname()[0]
work = Path(os.environ["RUNNER_TEMP"])
os.chdir(ROOT / "backend")
sys.path.insert(0, str(ROOT / "backend"))
subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2",
                "-subj", "/CN=test", "-addext", f"subjectAltName=IP:{IP}", "-keyout", str(work / "tls.key"), "-out",
                str(work / "tls.crt")], check=True, capture_output=True)
import base64  # noqa: E402

(work / "master").write_text(base64.b64encode(os.urandom(32)).decode())
os.environ |= {"FLEET_MASTER_KEY_FILE": str(work / "master"), "FLEET_ALLOWED_HOSTS": IP,
               "FLEET_TLS_CERT_FILE": str(work / "tls.crt"), "FLEET_WEB_DIR": str(work / "none")}
subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)

import httpx  # noqa: E402
import pyotp  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from fleet import cli  # noqa: E402
from fleet.db import get_engine  # noqa: E402

out = io.StringIO()
with Session(get_engine()) as db, contextlib.redirect_stdout(out):
    assert cli.setup_code(db) == 0
log = open(work / "fleet.log", "w")  # noqa: SIM115
fleet = subprocess.Popen([sys.executable, "-m", "uvicorn", "fleet.main:app", "--host", IP, "--port", "7777",
                          "--ssl-certfile", str(work / "tls.crt"), "--ssl-keyfile", str(work / "tls.key"),
                          "--no-access-log"],
                         stdout=log, stderr=log)
BASE = f"https://{IP}:7777"
http = httpx.Client(base_url=BASE + "/api/v1", verify=False, headers={"x-fleet": "1", "origin": BASE}, timeout=90)  # noqa: S501


def call(method, path, body=None, ok=True):
    r = http.request(method, path, json=body)
    if ok:
        assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text}"
    data = r.json() if r.content else {}
    if isinstance(data, dict) and data.get("csrf"):
        http.headers["x-csrf-token"] = data["csrf"]
    return data


def wait(what, seconds, check):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            print(f"ok: {what}", flush=True)
            return found
        time.sleep(1)
    raise AssertionError(f"not in {seconds} s: {what}. Last: {call('GET', '/hosts')}")


def act(action, target=""):
    started = time.time()
    op = call("POST", "/hosts/1/operations", {"action": action, "target": target})
    done = wait(f"{action} {target}", 90, lambda: (o := call("GET", f"/operations/{op['id']}")) and
                o["status"] not in ("queued", "running") and o)
    print(f"    {done['status']} in {time.time() - started:.1f} s: {done['note']} {done['output'].strip()}", flush=True)
    return done


def type_line(line, ok=True):
    r = call("POST", "/hosts/1/console", {"line": line}, ok)
    print(f"> {line}\n{r.get('text', r)}", flush=True)
    return r


def powershell(command, **kw):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=1500, **kw)
    print(r.stdout, r.stderr, flush=True)
    return r


def ssh_gate(say, errors=False):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                        r"C:\ProgramData\patfixit-fleet\gate.ps1"], input=say, capture_output=True, text=True)
    return r.stdout + r.stderr if errors else r.stdout


try:
    def up():
        with contextlib.suppress(httpx.HTTPError):
            return http.get(BASE + "/readyz").status_code == 200
    wait("Fleet answers", 60, up)
    password = "correct horse battery"
    call("POST", "/setup", {"username": "boss", "password": password, "setup_code": out.getvalue().strip()})
    call("POST", "/auth/login", {"username": "boss", "password": password})
    secret = call("POST", "/auth/totp/enroll")["secret"]
    call("POST", "/auth/totp/verify", {"code": pyotp.TOTP(secret).now()})

    # An app outside Docker, as a real service: PostgreSQL. And one that Fleet may stop.
    join = call("POST", "/hosts/join-code", {"control": True, "platform": "windows"})
    changed = join["command"].replace("-eq '", "-eq '00")
    assert "not the file from Fleet" in powershell(changed).stdout, "a changed file was run"
    r = powershell(join["command"], input="WRONG-CODE\n")
    assert "wrong, used or too old" in r.stdout, "a wrong code was taken"
    r = powershell(join["command"], input=join["code"] + "\n")
    assert "Done. Now approve" in r.stdout, "joining failed"
    printed = re.search(r"SSH fingerprint: (\S+)", r.stdout).group(1)
    h = call("GET", "/hosts")[0]
    assert h["fingerprint"] == printed, (h["fingerprint"], printed)
    call("POST", "/hosts/1/approve")
    h = wait("online, with CPU", 90, lambda: (x := call("GET", "/hosts/1")) and x["online"] and x["system"]["cpu"] is not None and x)
    sys_ = h["system"]
    print({k: sys_[k] for k in sys_ if k not in ("disks",)}, flush=True)
    assert h["platform"] == "windows" and "Windows" in sys_["os"] and 0 < sys_["memory"] < 100 and sys_["disks"]
    assert 0 <= sys_["cpu"] <= 100 and sys_["uptime"] > 0 and sys_["cores"] > 0
    print("containers and apps, as the server says it:\n" + ssh_gate("containers", errors=True)[:3000], flush=True)
    h = wait("apps are read", 90, lambda: (x := call("GET", "/hosts/1")) and x["docker"] and x)
    print(h["docker"], [c["name"] for c in h["containers"]], h["services"], flush=True)
    assert any("postgres" in x["name"].lower() and 5432 in x["ports"] for x in h["services"]), "PostgreSQL was not found"

    for line in ("hostname", "uptime", "df -h", "free -h", "Get-Service", "systemctl --failed", "Get-Service Spooler",
                 "journalctl -u Spooler -n 20"):
        r = type_line(line)
        assert r["kind"] == "output" and r["text"].strip(), line
    assert "Spooler" in type_line("Get-Service Spooler")["text"]
    assert type_line("Remove-Item C:\\x", ok=False)["code"] == "not_on_the_list"
    units = {u["name"]: u for u in call("GET", "/hosts/1/services")}
    assert len(units) > 50 and units["Spooler"]["safe"] and not units["sshd"]["safe"]

    state = lambda: powershell("(Get-Service Spooler).Status").stdout.strip()  # noqa: E731
    act("service.start", "Spooler")
    assert act("service.stop", "Spooler")["status"] == "succeeded" and state() == "Stopped"
    assert act("service.start", "Spooler")["status"] == "succeeded" and state() == "Running"
    assert act("service.restart", "Spooler")["status"] == "succeeded"
    assert "needs this service" in act("service.stop", "sshd")["note"]
    assert "no such service" in act("service.restart", "NothingHere")["note"]
    if h["docker"] == "ok" and h["containers"]:
        assert act("container.restart", h["containers"][0]["name"])["status"] == "succeeded"
        text = type_line(f"docker inspect {h['containers'][0]['name']}")["text"]
        assert "SECRET" not in text, "environment variables are shown"
        assert "SECRET" not in ssh_gate("containers"), "environment variables leave the server"

    # Discovery: the baseline comes alone, a check needs a yes, and a change is noticed
    items = wait("inventory", 120, lambda: call("GET", "/inventory"))
    kinds = {i["kind"] for i in items}
    print({k: sum(i["kind"] == k for i in items) for k in kinds}, flush=True)
    assert {"server", "service", "unit", "interface"} <= kinds
    assert any(i["data"]["addresses"] and i["data"]["mac"] for i in items if i["kind"] == "interface")
    pg = next(i for i in call("GET", "/integrations") if i["key"] == "postgres")
    assert pg["state"] == "available" and call("POST", "/integrations", {"item_id": pg["item_id"]})["health"] == "ok"
    if any(i["name"] == "W3SVC" for i in items):  # the web server of Windows goes, and comes back
        for step, word in (("Stop-Service W3SVC -Force", "gone"), ("Start-Service W3SVC", "back")):
            powershell(step)
            call("POST", "/discovery/scan")
            wait(f"W3SVC is {word}", 120, lambda word=word: any(c["name"] == "W3SVC" and c["change"] == word
                                                                for c in call("GET", "/discovery/changes")))

    # What Fleet's key can start, tried past Fleet
    assert ssh_gate("whoami; dir").startswith("{") and "platform" in ssh_gate("powershell")
    for say in ("{}", "{ nonsense", '{"do":"shell"}', '{"do":"view","name":"shell","target":"","lines":1}',
                '{"do":"start","op":"../x","action":"service.stop","target":"Spooler"}',
                '{"do":"start","op":"' + "a" * 32 + '","action":"service.stop","target":"Spooler; whoami"}',
                '{"do":"start","op":"' + "a" * 32 + '","action":"service.stop","target":"*"}',
                '{"do":"services","extra":1}', "{" + "x" * 9000):
        assert '"error"' in ssh_gate(say), say[:60]
    for say in ("", "[]", "act", "x" * 9000):
        assert '"hostname"' in ssh_gate(say), say[:60]
    rights = powershell(r"(Get-Acl C:\ProgramData\patfixit-fleet).Access.IdentityReference.Value -join ','").stdout.strip()
    assert sorted(rights.split(",")) == ["BUILTIN\\Administrators", "NT AUTHORITY\\SYSTEM"], rights

    # SSH is gone for a while
    powershell("Stop-Service sshd -Force; Get-Process sshd* -ErrorAction SilentlyContinue | Stop-Process -Force")
    wait("offline is noticed", 120, lambda: not call("GET", "/hosts/1")["online"])
    powershell("Start-Service sshd")
    wait("back alone", 150, lambda: call("GET", "/hosts/1")["online"])

    # Joining again as look only takes control away. The last one-time code is too old by now
    call("POST", "/auth/fresh-code", {"code": pyotp.TOTP(secret).now()})
    join = call("POST", "/hosts/join-code", {"platform": "windows"})
    assert "Done. Now approve" in powershell(join["command"], input=join["code"] + "\n").stdout
    assert '"error"' in ssh_gate('{"do":"services"}')
    call("POST", "/hosts/1/approve")
    wait("online again, look only", 90, lambda: (x := call("GET", "/hosts/1"))["online"] and not x["control"])

    powershell(r"powershell -ExecutionPolicy Bypass -File C:\ProgramData\patfixit-fleet\remove.ps1")
    left = powershell(r"Test-Path C:\ProgramData\patfixit-fleet; [bool](Get-LocalUser patfixit-fleet -EA 0); "
                      r"[bool](Get-ScheduledTask 'PatFixIt Fleet' -EA 0); "
                      r"[bool](Select-String patfixit-fleet C:\ProgramData\ssh\administrators_authorized_keys)").stdout.split()
    assert left == ["False"] * 4, left
    print("Windows test passed")
except BaseException:
    powershell("Get-WinEvent -LogName OpenSSH/Operational -MaxEvents 15 | Format-List TimeCreated, Message; "
               r"Get-Content C:\ProgramData\ssh\sshd_config | Where-Object { $_ -match '^\s*[^#\s]' }; "
               r"(Get-Acl C:\ProgramData\ssh\administrators_authorized_keys) | Format-List Owner, AccessToString; "
               "net user patfixit-fleet")
    raise
finally:
    fleet.terminate()
    print("--- Fleet's log\n" + (work / "fleet.log").read_text()[-3000:])
