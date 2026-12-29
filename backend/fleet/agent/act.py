#!/usr/bin/env python3
# PatFixIt Fleet, on a managed server: runs one action from the fixed list below, as root.
# It takes one JSON request on standard input. There is no way to pass a command, an option or a path.
# Works with Python 3.9 and later, without extra packages.
import base64
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import syslog
import threading
import time

VERSION = 1
LIB = "/usr/local/lib/patfixit-fleet"
OPS = "/var/lib/patfixit-fleet-ops"
ENGINE = LIB + "/patfixit.sh"
CHANGES = "/run/patfixit.lock"  # patfixit.sh holds it while it changes apps, also when a person started it
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"
ENV = {"PATH": PATH, "LC_ALL": "C.UTF-8", "HOME": "/root", "TERM": "dumb"}
MAX_REQUEST, CHUNK, KEEP = 8192, 64 * 1024, 50
MAX_UPDATE = 512 * 1024  # only "stage" may be that large
PROGRAMS = ("collect", "act")  # what an update replaces, besides patfixit.sh
SIGNED_FOR = "patfixit-fleet"
NAMES = {
    "container": re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"),
    "app": re.compile(r"[a-z0-9][a-z0-9-]{0,39}"),
    "service": re.compile(r"[A-Za-z0-9][A-Za-z0-9@:_.-]{0,99}\.service"),
}
# System updates with the package manager of this server. Settings that someone changed stay as they are.
UPGRADE = """if [ -d /etc/pve ]; then echo "This is a Proxmox host. Update it on its own page."; exit 1
elif command -v apt-get >/dev/null; then
    apt-get update && apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold upgrade
elif command -v dnf >/dev/null; then dnf -y upgrade
elif command -v zypper >/dev/null; then zypper --non-interactive update
else echo "Fleet doesn't know the package manager of this server."; exit 1; fi"""
UPGRADABLE = """if command -v apt-get >/dev/null; then
    apt-get update -qq || exit 1
    list=$(apt list --upgradable 2>/dev/null | grep /)
elif command -v dnf >/dev/null; then list=$(dnf -q check-update); [ $? -eq 1 ] && exit 1
elif command -v zypper >/dev/null; then list=$(zypper --non-interactive -q list-updates | grep "^v")
else echo "Fleet doesn't know the package manager of this server."; exit 1; fi
[ -n "$list" ] || { echo "Everything is up to date."; exit 0; }
echo "$list"; exit 10"""
# name: (kind of target, command, seconds). {} is the checked target, ENGINE is patfixit.sh.
ACTIONS = {
    "container.start": ("container", ["docker", "start", "{}"], 120),
    "container.stop": ("container", ["docker", "stop", "{}"], 120),
    "container.restart": ("container", ["docker", "restart", "{}"], 180),
    "service.start": ("service", ["systemctl", "start", "{}"], 180),
    "service.stop": ("service", ["systemctl", "stop", "{}"], 180),
    "service.restart": ("service", ["systemctl", "restart", "{}"], 180),
    "app.deploy": ("app", [ENGINE, "deploy", "{}"], 3600),
    "app.update": ("app", [ENGINE, "update", "{}"], 3600),
    "app.remove": ("app", [ENGINE, "remove", "{}"], 600),
    "app.share": ("app", [LIB + "/act", "share", "{}"], 300),
    "app.unshare": ("app", [LIB + "/act", "unshare", "{}"], 300),
    "apps.check": ("", [ENGINE, "update", "--check"], 1800),
    "apps.update": ("", [ENGINE, "update"], 3 * 3600),
    "apps.backup": ("", [ENGINE, "backup"], 3 * 3600),
    "apps.verify": ("", [ENGINE, "verify-backup"], 3600),
    "system.check": ("", ["/bin/sh", "-c", UPGRADABLE], 600),
    "system.update": ("", ["/bin/sh", "-c", UPGRADE], 2 * 3600),
    "agent.update": ("", [LIB + "/act", "install-update"], 1200),
    "host.diagnose": ("", [ENGINE, "diagnose"], 600),
    "host.cleanup": ("", [ENGINE, "cleanup"], 1800),
    "host.reboot": ("", ["systemctl", "reboot"], 60),
    "host.poweroff": ("", ["systemctl", "poweroff"], 60),
}
# These need the lock of patfixit.sh. When someone works with it in a terminal, Fleet waits and asks again.
CHANGING = ("app.deploy", "app.update", "app.remove", "app.share", "app.unshare", "apps.update", "host.cleanup",
            "agent.update")
# Only for looking. name: (kind of target, command). {n} is a number of lines.
# Of a container only named fields are shown: the whole 'docker inspect' holds environment variables with passwords.
INSPECT = ("Name:     {{.Name}}\nImage:    {{.Config.Image}}\nCreated:  {{.Created}}\nState:    {{.State.Status}}"
           "{{if .State.Health}}, {{.State.Health.Status}}{{end}}\nStarted:  {{.State.StartedAt}}\n"
           "Exit code: {{.State.ExitCode}}\nRestarts: {{.RestartCount}}, policy {{.HostConfig.RestartPolicy.Name}}\n"
           "Networks:{{range $n, $x := .NetworkSettings.Networks}} {{$n}}{{end}}\n"
           "Ports:   {{range $p, $b := .NetworkSettings.Ports}} {{$p}}{{range $b}}->{{.HostPort}}{{end}}{{end}}\n"
           "Mounts:{{range .Mounts}}\n  {{.Source}} -> {{.Destination}}{{if not .RW}} (read only){{end}}{{end}}")
VIEWS = {
    "hostname": ("", ["hostname"]),
    "uptime": ("", ["uptime"]),
    "df": ("", ["df", "-hT", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay", "-x", "squashfs"]),
    "free": ("", ["free", "-h"]),
    "docker.ps": ("", ["docker", "ps", "-a", "--format", "table {{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}"]),
    "docker.stats": ("", ["docker", "stats", "--no-stream", "--format",
                          "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.NetIO}}\t{{.BlockIO}}"]),
    "docker.logs": ("container", ["docker", "logs", "--tail", "{n}", "{}"]),
    "docker.inspect": ("container", ["docker", "inspect", "--type", "container", "-f", INSPECT, "{}"]),
    "docker.df": ("", ["docker", "system", "df"]),
    "df.inodes": ("", ["df", "-hiT", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay", "-x", "squashfs"]),
    "disks": ("", ["lsblk", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT"]),
    "top": ("", ["/bin/sh", "-c", "ps -eo pid,user,pcpu,pmem,etime,comm --sort=-pcpu | head -n 26"]),
    "listening": ("", ["ss", "-Htulnp"]),
    "addresses": ("", ["ip", "-brief", "address"]),
    "kernel": ("", ["uname", "-a"]),
    "time": ("", ["timedatectl"]),
    "timers": ("", ["systemctl", "list-timers", "--no-pager"]),
    "log.errors": ("", ["journalctl", "--no-pager", "-o", "short-iso", "-b", "-p", "err", "-n", "{n}"]),
    "log.kernel": ("", ["journalctl", "--no-pager", "-o", "short-iso", "-k", "-n", "{n}"]),
    "log.size": ("", ["journalctl", "--disk-usage"]),
    "service.list": ("", ["systemctl", "list-units", "--type=service", "--no-pager", "--plain"]),
    "service.failed": ("", ["systemctl", "--failed", "--no-pager", "--plain"]),
    "service.status": ("service", ["systemctl", "status", "--no-pager", "--lines", "{n}", "{}"]),
    "service.logs": ("service", ["journalctl", "--no-pager", "-o", "short-iso", "-n", "{n}", "-u", "{}"]),
}
# Without these the server or Fleet's way to it would be gone. They can be restarted, but not stopped.
NEEDED = re.compile(r"(sshd?|docker|containerd|dbus|dbus-broker|networking|NetworkManager|netplan.*|systemd-.*|user@.*|"
                    r"user-runtime-dir@.*|getty@.*|polkit|tailscaled|zerotier-one|wg-quick@.*|openvpn.*|ufw|nftables|"
                    r"firewalld|pve.*|corosync|wpa_supplicant(@.*)?|iwd|cloudflared|netbird)\.service")


# Their passwords are the only lock, so they stay on this server.
DATABASES = ("postgres", "mariadb", "redis", "mongodb")
MARK = "# Written by PatFixIt Fleet: this app may be opened from the network."


class Refused(Exception):
    pass


class Busy(Refused):
    """Not now. Nothing was started, and it can be asked again."""


def output(command, env=ENV, timeout=30):
    try:
        r = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def engine_env():
    """patfixit.sh keeps its data with the person who installed it. join.sh wrote down who that is."""
    try:
        with open(LIB + "/engine.json", encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        raise Refused("PatFixIt is not set up here. Connect this server again with control.") from None
    return dict(ENV, SUDO_USER=saved["user"], USER=saved["user"], PATFIXIT_HOME=saved["home"], NON_INTERACTIVE="true",
                NO_COLOR="1")


def catalog():
    text = output([ENGINE, "list"], engine_env())
    if text is None:
        raise Refused("patfixit.sh does not answer here.")
    apps = []
    for line in text.splitlines()[1:]:
        f = line.split(None, 3)
        if len(f) == 4 and NAMES["app"].fullmatch(f[0]):
            apps.append({"name": f[0], "category": f[1], "description": f[3]})
    return apps


def deployed():
    ports = {}
    try:
        with open(engine_env()["PATFIXIT_HOME"] + "/config/apps.map", encoding="utf-8") as f:
            for line in f:
                name, _, port = line.strip().partition(" ")
                if name:
                    ports[name] = int(port) if port.strip().isdigit() else None
    except OSError:
        pass
    return ports


def same_folder(name, folder_):
    """Two PatFixIt folders use the same names for containers. Compose here would replace those of the other one."""
    found = output(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=" + name, "--format",
                    '{{.Names}}\t{{.Label "com.docker.compose.project.working_dir"}}'])
    if found is None:
        raise Refused("Docker does not answer here.")
    for line in found.splitlines():
        real, _, where = line.partition("\t")
        if real.startswith("patfixit_") and where.startswith("/") and \
                os.path.realpath(where) != os.path.realpath(folder_):
            raise Refused(f"This app belongs to another PatFixIt folder, {where}. It was left alone.")


def share(name, on):
    """Lets the network reach an app that listens on this server only, or takes that back. PatFixIt leaves this file
    alone, so the choice survives updates. The data of the app isn't touched."""
    env, port = engine_env(), deployed().get(name)
    folder_ = os.path.join(env["PATFIXIT_HOME"], "data", name)
    path = folder_ + "/docker-compose.override.yml"
    changes = locked(CHANGES, create=True)  # held until this program ends
    if changes is None:
        raise Refused("Another PatFixIt run is changing apps on this server. Try again when it has finished.")
    same_folder(name, folder_)
    compose = ["docker", "compose"] if output(["docker", "compose", "version"]) is not None else ["docker-compose"]
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if not f.read().startswith(MARK):
                raise Refused("This app has settings of your own in docker-compose.override.yml. Change it there.")
    if on:
        if name in DATABASES:
            raise Refused("Databases stay on this server only.")
        with open(folder_ + "/docker-compose.yml", encoding="utf-8") as f:
            found = re.search(r"^  " + re.escape(name) + r":\n(?:    .*\n)*?    ports:\n((?:      - .*\n)+)",
                              f.read(), re.M)
        here = f'"127.0.0.1:{port}:'
        if not found or here not in found.group(1):
            raise Refused("This app doesn't listen on this server only.")
        ports = found.group(1).replace(here, f'"0.0.0.0:{port}:')
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"{MARK}\nservices:\n  {name}:\n    ports: !override\n{ports}")
        if output(compose + ["--project-directory", folder_, "config", "-q"], dict(ENV)) is None:
            os.remove(path)
            raise Refused("Docker Compose on this server is too old for this. Nothing was changed.")
    elif os.path.exists(path):
        os.remove(path)
    else:
        raise Refused("Fleet didn't open this app to the network.")
    return subprocess.run(compose + ["up", "-d"], stdin=subprocess.DEVNULL, env=ENV, cwd=folder_).returncode


def container(name):
    """The name must be exactly the name of a container here. Docker alone would also take the start of an ID."""
    found = output(["docker", "inspect", "--type", "container", "-f",
                    "{{.Name}}\t{{index .Config.Labels \"com.docker.compose.project\"}}", name])
    real, _, project = (found or "").strip().partition("\t")
    if real != "/" + name:
        raise Refused("There is no container with this name on the server.")
    return project


def loaded_service(name):
    """Its real name. A service can have several, such as dbus-org.freedesktop.login1 for systemd-logind."""
    text = output(["systemctl", "show", "-p", "Id", "-p", "LoadState", name], timeout=10) or ""
    said = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    if said.get("LoadState") != "loaded" or not said.get("Id"):
        raise Refused("There is no such service on the server.")
    return said["Id"]


def check(action, target):
    if not isinstance(action, str) or action not in ACTIONS:
        raise Refused("This action is not on the list of this server.")
    kind = ACTIONS[action][0]
    if not kind:
        if target:
            raise Refused("This action takes no name.")
    elif not isinstance(target, str) or not NAMES[kind].fullmatch(target):
        raise Refused("This name is not valid.")
    elif kind == "container":
        if container(target) == "patfixit-fleet":
            raise Refused("This is Fleet itself. Use install.sh on its server.")
    elif kind == "app":
        if target not in deployed():
            if action != "app.deploy":
                raise Refused("PatFixIt did not deploy this app here.")
            if target not in [a["name"] for a in catalog()]:
                raise Refused("This app is not in the PatFixIt catalog.")
    else:
        if action == "service.stop" and (NEEDED.fullmatch(target) or NEEDED.fullmatch(loaded_service(target))):
            raise Refused("The server or Fleet needs this service. It can be restarted, but not stopped.")
        loaded_service(target)
    return [part.replace("{}", target or "") for part in ACTIONS[action][1]]


def folder(op):
    if not isinstance(op, str) or not re.fullmatch(r"[0-9a-f]{32}", op):
        raise Refused("Bad operation number.")
    return os.path.join(OPS, op)


def locked(path, create=False):
    """An open file with a lock on it, or None when another process holds the lock."""
    fd = os.open(path, os.O_RDWR | (os.O_CREAT if create else 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def start(op, action, target):
    d = folder(op)
    os.makedirs(OPS, 0o700, exist_ok=True)
    if os.path.exists(d):
        return {"state": "known"}  # asked twice, for example after a lost connection. It never runs twice.
    command = check(action, target)
    one = locked(OPS + "/lock", create=True)
    if one is None:
        raise Busy("Another action is still running on this server.")
    if action in CHANGING:
        free = locked(CHANGES, create=True)
        if free is None:
            raise Busy("Someone changes apps with patfixit.sh in a terminal on this server.")
        os.close(free)  # patfixit.sh takes it itself
    for old in sorted((os.path.join(OPS, x) for x in os.listdir(OPS) if len(x) == 32), key=os.path.getmtime)[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)
    os.mkdir(d, 0o700)
    own = locked(d + "/running", create=True)
    env = engine_env() if command[0] == ENGINE else ENV
    syslog.openlog("patfixit-fleet")
    syslog.syslog(f"{action} {target or ''} ({op})")
    sys.stdout.flush()
    # It goes on without the connection. Both locks stay with the new process until it ends.
    if os.fork() == 0:
        os.setsid()
        if os.fork():
            os._exit(0)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        try:
            work(d, command, env, ACTIONS[action][2])
        finally:
            os._exit(0)
    os.wait()
    os.close(one)
    os.close(own)
    return {"state": "started"}


def work(d, command, env, seconds):
    code = 125
    with open(d + "/output", "ab", buffering=0) as out:
        try:
            p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, cwd="/",
                                 start_new_session=True)
            try:
                code = p.wait(seconds)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGTERM)
                time.sleep(10)
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                out.write(b"\nStopped: this took too long.\n")
                code = 124
        except OSError as e:
            out.write(f"Could not start: {e.strerror}\n".encode())
    with open(d + "/exit.new", "w", encoding="ascii") as f:
        f.write(str(code))
        f.flush()
        os.fsync(f.fileno())
    os.rename(d + "/exit.new", d + "/exit")
    dir_fd = os.open(d, os.O_RDONLY)
    os.fsync(dir_fd)  # so that a restart right after this doesn't lose the result


def follow(op, offset):
    d = folder(op)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise Refused("Bad offset.")
    if not os.path.isdir(d):
        return {"state": "missing"}
    state, code = "running", None
    held = locked(d + "/running")
    if held is not None:
        os.close(held)
        state = "interrupted"  # nobody works on it any more. Unless it has a result, which comes next.
    if os.path.exists(d + "/exit"):
        with open(d + "/exit", encoding="ascii") as f:
            state, code = "done", int(f.read())
    data = b""
    if os.path.exists(d + "/output"):
        with open(d + "/output", "rb") as f:
            f.seek(offset)
            data = f.read(CHUNK)
            more = bool(f.read(1))
        if (more or state == "running") and b"\n" in data:
            data = data[:data.rindex(b"\n") + 1]  # whole lines only, so no letter is cut in half
        if more:
            state, code = "running", None  # the rest first
    return {"state": state, "exit": code, "text": data.decode("utf-8", "replace"), "offset": offset + len(data)}


def logs(target):
    if not isinstance(target, str) or not NAMES["container"].fullmatch(target):
        raise Refused("This name is not valid.")
    container(target)
    r = subprocess.run(["docker", "logs", "--tail", "300", target], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=20, env=ENV)
    return {"text": r.stdout[-200000:].decode("utf-8", "replace")}


def view(name, target, lines):
    """Runs one command that only looks, and waits for it."""
    if not isinstance(name, str) or name not in VIEWS:
        raise Refused("This command is not on the list of this server.")
    if not isinstance(lines, int) or isinstance(lines, bool) or not 1 <= lines <= 2000:
        raise Refused("Choose 1 to 2000 lines.")
    kind, command = VIEWS[name]
    if not kind:
        if target:
            raise Refused("This command takes no name.")
    elif not isinstance(target, str) or not NAMES[kind].fullmatch(target):
        raise Refused("This name is not valid.")
    elif kind == "container":
        container(target)
    else:
        loaded_service(target)
    command = [target if part == "{}" else str(lines) if part == "{n}" else part for part in command]
    r = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=25,
                       env=dict(ENV, COLUMNS="200"))
    return {"text": r.stdout[-200000:].decode("utf-8", "replace"), "exit": r.returncode}


STATE = ("{{json .State}}\t{{json .Id}}\t{{json .Config.Image}}\t{{json .Created}}\t{{json .RestartCount}}\t"
         "{{json .HostConfig.RestartPolicy.Name}}\t{{json .HostConfig.Memory}}\t{{json .NetworkSettings.Ports}}")
SCOPE = "ActiveState,SubState,ActiveEnterTimestamp,MemoryCurrent,MemoryPeak,CPUUsageNSec,TasksCurrent"


def container_report(target, lines):
    """All that helps to see why a container is not well. Asked at the same time, so it takes as long as the slowest.
    No environment variables, and of processes only the name: the rest can hold passwords."""
    if not isinstance(target, str) or not NAMES["container"].fullmatch(target):
        raise Refused("This name is not valid.")
    if not isinstance(lines, int) or isinstance(lines, bool) or not 1 <= lines <= 2000:
        raise Refused("Choose 1 to 2000 lines.")
    container(target)
    raw = output(["docker", "inspect", "--type", "container", "-f", STATE, target])
    if raw is None:
        raise Refused("There is no container with this name on the server.")
    state, id_, image, created, restarts, policy, memory, ports = (json.loads(x) for x in raw.split("\t"))
    scope = f"docker-{id_}.scope"  # systemd keeps one for each container
    events = [w for e in ("create", "start", "restart", "stop", "die", "kill", "oom", "health_status", "destroy")
              for w in ("--filter", f"event={e}")]
    ask = {
        "logs": ["docker", "logs", "--timestamps", "--tail", str(lines), target],
        "events": ["docker", "events", "--since", "24h", "--until", str(int(time.time())), "--filter",
                   f"container={id_}", *events, "--format",
                   "{{.Time}} {{.Action}} {{with .Actor.Attributes.exitCode}}exit code {{.}}{{end}}"],
        "processes": ["docker", "top", target, "-o", "pid,user,pcpu,pmem,etime,comm"],
        "scope": ["systemctl", "show", scope, "-p", SCOPE],
        "engine": ["systemctl", "show", "docker.service", "-p", "ActiveState,SubState,ActiveEnterTimestamp"],
        "journal": ["journalctl", "--no-pager", "-o", "short-iso", "--since", "-7d", "-n", "4000", "-u",
                    "docker.service", "-u", "containerd.service"],
    }
    started = {}
    for name, command in ask.items():
        try:
            both = subprocess.STDOUT if name == "logs" else subprocess.DEVNULL  # apps log to both
            started[name] = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=both,
                                             env=ENV)
        except OSError:
            pass
    said, end = dict.fromkeys(ask, ""), time.monotonic() + 20

    def take(name, process):
        try:
            said[name] = process.communicate(timeout=max(0.1, end - time.monotonic()))[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
    takers = [threading.Thread(target=take, args=x) for x in started.items()]
    for t in takers:
        t.start()
    for t in takers:
        t.join()

    def shown(text):
        found = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        return {k: v for k, v in found.items() if v and v not in ("[not set]", "18446744073709551615")}
    mine = [line for line in said["journal"].splitlines() if id_[:12] in line or target in line]
    health = state.get("Health") or {}
    return {
        "state": state.get("Status", ""), "fault": state.get("Error", ""), "exit_code": state.get("ExitCode", 0),
        "oom": bool(state.get("OOMKilled")), "started_at": state.get("StartedAt", ""),
        "finished_at": state.get("FinishedAt", ""), "created_at": created, "image": image, "restarts": restarts,
        "policy": policy, "memory_limit": memory, "health": health.get("Status", ""),
        "failing": health.get("FailingStreak", 0),
        "checks": [{"at": c.get("Start", ""), "exit": c.get("ExitCode", 0), "text": (c.get("Output") or "")[:2000]}
                   for c in (health.get("Log") or [])[-5:]],
        "ports": [f"{b['HostIp']}:{b['HostPort']} -> {inside}" for inside, open_ in (ports or {}).items()
                  for b in open_ or []],
        "unit": scope, "scope": shown(said["scope"]), "engine": shown(said["engine"]),
        "journal": "\n".join(mine[-60:])[-40000:], "events": said["events"][-20000:],
        "processes": said["processes"][-20000:], "logs": said["logs"][-200000:]}


def services():
    text = output(["systemctl", "list-units", "--type=service", "--all", "--no-legend", "--plain", "--no-pager"])
    if text is None:
        raise Refused("systemd does not answer here.")
    found = []
    for line in text.splitlines():
        f = line.split(None, 4)
        if len(f) >= 4 and f[1] == "loaded" and NAMES["service"].fullmatch(f[0]):
            found.append({"name": f[0], "active": f[2], "sub": f[3], "description": f[4] if len(f) > 4 else "",
                          "safe": not NEEDED.fullmatch(f[0])})
    # systemd forgets a stopped service that isn't enabled. Its file is still there, and it can be started.
    known = {u["name"] for u in found}
    files = output(["systemctl", "list-unit-files", "--type=service", "--no-legend", "--no-pager"]) or ""
    for line in files.splitlines():
        f = line.split()
        if len(f) >= 2 and f[1] in ("enabled", "disabled", "static", "generated") and f[0] not in known \
                and "@." not in f[0] and NAMES["service"].fullmatch(f[0]):
            found.append({"name": f[0], "active": "inactive", "sub": "dead", "description": "",
                          "safe": not NEEDED.fullmatch(f[0])})
    return {"services": sorted(found, key=lambda u: u["name"])[:500]}


def apps():
    ports = deployed()
    listed = catalog()
    known = {a["name"] for a in listed}
    listed += [{"name": n, "category": "other", "description": "No longer in the catalog"} for n in ports
               if n not in known and NAMES["app"].fullmatch(n)]
    with open(ENGINE, encoding="utf-8") as f:  # quicker than starting it a second time
        version = re.search(r'^(?:readonly )?VERSION="([^"\n]+)"', f.read(20000), re.M)
    return {"engine": f"PatFixIt {version.group(1)}" if version else "PatFixIt",
            "apps": [dict(a, deployed=a["name"] in ports, port=ports.get(a["name"])) for a in listed]}


def by_name(what, name):
    """'act share APP', started by this program itself. Over SSH, sudo allows it without any word only."""
    try:
        if what not in ("share", "unshare") or not NAMES["app"].fullmatch(name) or name not in deployed():
            raise Refused("PatFixIt did not deploy this app here.")
        return share(name, what == "share")
    except (Refused, OSError) as e:
        print(e)
        return 1


# ------------------------------------------------- A newer version of these programs, signed by the owner
def stage(manifest, signature, files):
    """Puts aside what Fleet sent. Nothing is used before install_update() has checked it."""
    if not (isinstance(manifest, str) and isinstance(signature, str) and isinstance(files, dict)
            and set(files) == set(PROGRAMS) and all(isinstance(x, str) for x in files.values())):
        raise Refused("This update is not valid.")
    try:
        data = {name: base64.b64decode(x, validate=True) for name, x in files.items()}
    except ValueError:
        raise Refused("This update can't be read.") from None
    data |= {"programs.txt": manifest.encode(), "programs.txt.sig": signature.encode()}
    d = OPS + "/update"
    os.makedirs(OPS, 0o700, exist_ok=True)
    shutil.rmtree(d, ignore_errors=True)
    os.mkdir(d, 0o700)
    for name, content in data.items():
        with open(os.path.join(d, name), "wb") as f:
            f.write(content)
    return {"state": "staged"}


def read(path):
    with open(path, "rb") as f:
        return f.read(MAX_UPDATE)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch(url, path):
    subprocess.run(["curl", "-fsSL", "--proto", "=https", "--max-time", "120", "--retry", "4", url, "-o", path],
                   check=True, env=ENV)


def signed_by_the_owner(manifest, signature):
    with open(LIB + "/release.pub", encoding="utf-8") as f:
        key = f.read().split()[:2]
    if len(key) != 2:
        raise Refused('This server has no key to check updates with. Use "Add server" again.')
    allowed = OPS + "/update/allowed"
    with open(allowed, "w", encoding="utf-8") as f:
        f.write(f'owner namespaces="{SIGNED_FOR}" {key[0]} {key[1]}\n')
    r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", allowed, "-I", "owner", "-n", SIGNED_FOR, "-s", signature],
                       input=manifest, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    if r.returncode != 0:
        raise Refused("The signature of this update is wrong. Nothing was changed.")


def parse_programs(text):
    """The signed list: its number, and the SHA-256 of each program."""
    lines = text.splitlines()
    found = re.fullmatch(r"patfixit-fleet server programs\nnumber (\d{1,9})\ncollect ([0-9a-f]{64})\n"
                         r"act ([0-9a-f]{64})\npatfixit\.sh ([0-9a-f]{64}) (https://\S+)", "\n".join(lines))
    if not found:
        raise Refused("The list of this update can't be read. Nothing was changed.")
    number, collect, act, engine, url = found.groups()
    return int(number), {"collect": collect, "act": act}, engine, url


def answers(program, say, expected):
    """Whether a program that was just put in place does its work."""
    try:
        r = subprocess.run([program] + say[0], input=say[1], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=90, env=ENV)
        said = json.loads(r.stdout)
        return r.returncode == 0 and said.get("v") == expected and "error" not in said
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return False


def replace_programs():
    d = OPS + "/update"
    if not os.path.exists(d + "/programs.txt"):
        raise Refused("There is no update to install.")
    if not os.path.exists(LIB + "/release.pub") or not os.path.exists(LIB + "/programs.txt"):
        raise Refused('This server has no key to check updates with. Use "Add server" again.')
    manifest = read(d + "/programs.txt")
    signed_by_the_owner(manifest, d + "/programs.txt.sig")
    number, wanted, engine, url = parse_programs(manifest.decode("utf-8", "replace"))
    installed = parse_programs(read(LIB + "/programs.txt").decode("utf-8", "replace"))[0]
    if number <= installed:
        raise Refused(f"The update has number {number}, which is not newer than {installed} here. Nothing was changed.")
    new = {name: read(f"{d}/{name}") for name in PROGRAMS}
    if any(sha256(new[name]) != wanted[name] for name in PROGRAMS):
        raise Refused("A program of this update is not the signed one. Nothing was changed.")
    if sha256(read(LIB + "/patfixit.sh")) != engine:
        print("Downloading patfixit.sh")
        fetch(url, d + "/patfixit.sh")
        new["patfixit.sh"] = read(d + "/patfixit.sh")
        if sha256(new["patfixit.sh"]) != engine:
            raise Refused("The downloaded patfixit.sh is not the signed one. Nothing was changed.")
    for name, content in new.items():
        shutil.copy2(f"{LIB}/{name}", f"{LIB}/{name}.old")
        with open(f"{LIB}/{name}.new", "wb") as f:
            f.write(content)
        os.chmod(f"{LIB}/{name}.new", 0o755)  # noqa: S103  (the gate, another user, starts collect)
    try:
        for name in new:
            os.replace(f"{LIB}/{name}.new", f"{LIB}/{name}")
        if not (answers(LIB + "/collect", (["host"], b""), number)
                and answers(LIB + "/act", ([], b'{"do": "hello"}'), VERSION)):
            raise Refused("The new program doesn't answer on this server, so the old one is back.")
    except BaseException:
        for name in new:
            os.replace(f"{LIB}/{name}.old", f"{LIB}/{name}")
        raise
    # Last: after an interruption the same update is still newer, and can simply be run again.
    with open(LIB + "/programs.txt.new", "wb") as f:
        f.write(manifest)
    os.replace(LIB + "/programs.txt.new", LIB + "/programs.txt")
    for name in new:
        os.remove(f"{LIB}/{name}.old")
    print(f"Fleet's program on this server is now number {number}.")


def install_update():
    """'act install-update', started by this program itself. Over SSH, sudo allows it without any word only."""
    try:
        replace_programs()
        return 0
    except (Refused, OSError, subprocess.SubprocessError) as e:
        print(e if isinstance(e, Refused) else f"This did not work on the server ({type(e).__name__}).")
        return 1


def main():
    if sys.argv[1:] == ["install-update"]:
        sys.exit(install_update())
    if len(sys.argv) == 3:
        sys.exit(by_name(*sys.argv[1:]))
    raw = sys.stdin.buffer.read(MAX_UPDATE + 1)
    try:
        if len(raw) > MAX_UPDATE:
            raise Refused("This request is too large.")
        try:
            r = json.loads(raw)
        except ValueError:
            raise Refused("This request can't be read.") from None
        if len(raw) > MAX_REQUEST and not (isinstance(r, dict) and r.get("do") == "stage"):
            raise Refused("This request is too large.")
        wanted = {"start": {"op", "action", "target"}, "follow": {"op", "offset"}, "logs": {"target"}, "apps": set(),
                  "view": {"name", "target", "lines"}, "services": set(),
                  "container": {"target", "lines"}, "stage": {"manifest", "signature", "files"}, "hello": set()}
        if not isinstance(r, dict) or not isinstance(r.get("do"), str) or set(r) - {"do"} != wanted.get(r["do"], {""}):
            raise Refused("This request is not valid.")
        do = r.pop("do")
        answer = {"start": start, "follow": follow, "logs": logs, "apps": apps, "view": view,
                  "services": services, "container": container_report, "stage": stage,
                  "hello": dict}[do](**r)
    except Busy as e:
        answer = {"error": str(e), "busy": True}
    except Refused as e:
        answer = {"error": str(e)}
    except (OSError, subprocess.SubprocessError) as e:
        answer = {"error": f"This did not work on the server ({type(e).__name__})."}
    print(json.dumps(dict(answer, v=VERSION)))


if __name__ == "__main__":
    main()
