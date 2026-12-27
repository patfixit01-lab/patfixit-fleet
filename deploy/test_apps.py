"""Installs one app of the catalog on this throwaway machine, the way Fleet does it, and looks whether it really works.
Usage: sudo python3 deploy/test_apps.py list | APP
"""
import hashlib
import importlib.util
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parents[1]
FLEET = ROOT / "backend" / "fleet"
ENGINE, HOME = Path("/usr/local/lib/patfixit-fleet/patfixit.sh"), Path("/home/runner/patfixit")
WAIT = 240  # the first start of some apps takes minutes
ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin", "LC_ALL": "C.UTF-8",
       "HOME": "/root", "TERM": "dumb", "SUDO_USER": "runner", "USER": "runner", "PATFIXIT_HOME": str(HOME),
       "NON_INTERACTIVE": "true", "NO_COLOR": "1"}  # as in agent/act.py


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    return module


def get_engine():
    """The same file, from the same address and with the same hash as in join.sh."""
    text = (FLEET / "servers.py").read_text()
    commit, sha = (re.search(rf'^{n} = "(\w+)"', text, re.M).group(1) for n in ("ENGINE_COMMIT", "ENGINE_SHA"))
    url = f"https://raw.githubusercontent.com/patfixit01-lab/patfixit-homelab/{commit}/patfixit.sh"
    data = urllib.request.urlopen(url, timeout=60).read()
    assert hashlib.sha256(data).hexdigest() == sha, "patfixit.sh is not the version that Fleet uses"
    ENGINE.parent.mkdir(parents=True, exist_ok=True)
    ENGINE.write_bytes(data)
    ENGINE.chmod(0o755)


def engine(*args):
    return subprocess.run([str(ENGINE), *args], env=ENV, stdin=subprocess.DEVNULL, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, cwd="/")


def http(address, port):
    """The answer of a web page, or why there is none."""
    try:
        with urllib.request.urlopen(f"http://{address}:{port}/", timeout=10) as r:
            return r.status, r.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (OSError, ValueError) as e:
        return 0, f"{type(e).__name__}: {e}"


def port_open(address, port):
    try:
        socket.create_connection((address, port), 5).close()
        return True
    except OSError:
        return False


def own_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def main(name):
    get_engine()
    if name == "list":
        lines = engine("list").stdout.splitlines()
        names = [f[0] for f in (x.split(None, 3) for x in lines[1:]) if len(f) == 4
                 and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", f[0])]
        print(json.dumps(names))
        return 0
    began = time.time()
    r = engine("deploy", name)
    print(r.stdout)
    result = {"app": name, "exit": r.returncode, "minutes": round((time.time() - began) / 60, 1), "trouble": []}
    if r.returncode:
        result["trouble"].append("the installation failed")
    saved = dict(x.partition(" ")[::2] for x in (HOME / "config/apps.map").read_text().splitlines())
    port = int(saved[name]) if saved.get(name, "").isdigit() else 0
    collect, catalog = load(FLEET / "agent/collect.py"), load(FLEET / "catalog.py")
    lan, main_box = own_address(), f"patfixit_{name}"
    status, until = None, time.time() + WAIT
    while time.time() < until:
        boxes = {c["name"]: c for c in collect.docker()["containers"]}
        me = boxes.get(main_box, {})
        for where in (lan, "127.0.0.1") if port else ():
            code, body = http(where, port)
            if code or port_open(where, port):
                status = (where, code, body)
                break
        settled = all(c["state"] == "running" and c["health"] in ("", "healthy") for c in boxes.values())
        if settled and (not port or (status and status[1] < 500)):
            time.sleep(20)  # does it stay like that?
            boxes = {c["name"]: c for c in collect.docker()["containers"]}
            if all(c["state"] == "running" and not c["restarts"] for c in boxes.values()):
                break
        time.sleep(5)
    me = boxes.get(main_box, {})
    product = catalog.product_of("container", main_box, me.get("image", ""))
    result |= {"containers": {n: f"{c['state']} {c['health']} restarts={c['restarts']}" for n, c in boxes.items()},
               "ports": me.get("ports", ""), "product": product.name if product else "",
               "from_the_network": bool(port and port_open(lan, port))}
    if status:
        title = re.search(r"<title[^>]*>([^<]*)", status[2])
        result |= {"asked": status[0], "http": status[1], "title": title.group(1).strip() if title else ""}
    for n, c in boxes.items():
        if c["state"] != "running" or c["restarts"] or c["health"] not in ("", "healthy"):
            result["trouble"].append(f"{n} is {c['state']} {c['health']}, {c['restarts']} restarts")
    if port and (not status or status[1] >= 500):
        result["trouble"].append(f"port {port} doesn't answer well: {status[1] if status else 'nothing'}")
    if not product:
        result["trouble"].append("Fleet doesn't recognize it")
    print("RESULT " + json.dumps(result))
    if result["trouble"]:
        for n in boxes:
            print(f"--- log of {n}")
            print(subprocess.run(["docker", "logs", "--tail", "60", n], text=True, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT).stdout[-8000:])
        print("--- patfixit.sh\n" + "".join(
            subprocess.run(["tail", "-n", "40", str(p)], text=True, stdout=subprocess.PIPE).stdout
            for p in (HOME / "logs").glob("*.log")))
    return 1 if result["trouble"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
