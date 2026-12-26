#!/usr/bin/env python3
# PatFixIt Fleet, on a managed server: prints its state as JSON. Reads only, changes nothing.
# Takes one fixed word: host or containers. Works with Python 3.9 and later, without extra packages.
import glob
import json
import os
import re
import shutil
import subprocess
import sys

VERSION = 3
PATH = "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin:/snap/bin"


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def run(*command, timeout=12, partly=False):
    """Output of a command, or None when it is missing, fails or hangs. partly: also what it said before it failed."""
    try:
        r = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=timeout, env={"PATH": PATH, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 or partly else None


def disks():
    """Disks of this server. Network drives are left out: a dead one would hang everything."""
    found, zfs = [], {}
    for line in (run("df", "-l", "-PTB1", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay", "-x", "squashfs", "-x",
                     "efivarfs", timeout=5) or "").splitlines()[1:]:
        f = line.split(None, 6)
        if len(f) != 7:
            continue
        d = {"device": f[0], "mount": f[6], "total": int(f[2]), "used": int(f[3]), "free": int(f[4])}
        if f[1] == "zfs":
            pool = f[0].split("/")[0]
            if pool not in zfs or d["used"] > zfs[pool]["used"]:
                zfs[pool] = d
        elif f[0].startswith("/dev/") and f[0] not in [x["device"] for x in found]:
            found.append(d)
    # Virtual machines use a pool without showing up in df, so the pool itself is asked. df is only the second choice.
    for line in (run("zpool", "list", "-Hpo", "name,size,allocated,free", timeout=5) or "").splitlines():
        name, total, used, free = line.split("\t")
        zfs[name] = {"device": name, "mount": name, "total": int(total), "used": int(used), "free": int(free)}
    return list(zfs.values()) + found


def host():
    os_release = dict(line.split("=", 1) for line in read("/etc/os-release").splitlines() if "=" in line)
    memory = {k: int(v.split()[0]) * 1024 for k, v in
              (line.split(":", 1) for line in read("/proc/meminfo").splitlines() if ":" in line) if v.split()}
    cpu = [int(x) for x in read("/proc/stat").split("\n", 1)[0].split()[1:9]]
    rx = tx = 0
    for line in read("/proc/net/dev").splitlines()[2:]:
        name, _, values = line.partition(":")
        # Real network cards only: Docker's bridges would count the same traffic again.
        if os.path.exists(os.path.join("/sys/class/net", name.strip(), "device")):
            v = values.split()
            rx, tx = rx + int(v[0]), tx + int(v[8])
    drives = disks()
    if not drives:  # some systems, such as containers, have no /dev disk
        d = shutil.disk_usage("/")
        drives.append({"device": "/", "mount": "/", "total": d.total, "used": d.used, "free": d.free})
    temperature = read("/sys/class/thermal/thermal_zone0/temp").strip()
    failed = run("systemctl", "--failed", "--no-legend", "--plain", timeout=5)
    throttled = "".join(read(p) for p in glob.glob("/sys/devices/platform/soc*/*firmware/get_throttled")[:1]).strip()
    return {
        "v": VERSION, "hostname": os.uname().nodename, "os": os_release.get("PRETTY_NAME", "").strip('"'),
        "kernel": os.uname().release, "arch": os.uname().machine,
        "model": read("/proc/device-tree/model").strip("\0\n "),
        "uptime": int(float(read("/proc/uptime").split()[0])), "cores": os.cpu_count(),
        "cpu_total": sum(cpu), "cpu_idle": cpu[3] + cpu[4], "load": float(read("/proc/loadavg").split()[0]),
        "memory_total": memory.get("MemTotal", 0),
        "memory_used": memory.get("MemTotal", 0) - memory.get("MemAvailable", 0),
        "swap_total": memory.get("SwapTotal", 0), "swap_used": memory.get("SwapTotal", 0) - memory.get("SwapFree", 0),
        "disks": drives[:20], "temperature": int(temperature) / 1000 if temperature.lstrip("-").isdigit() else None,
        "net_rx": rx, "net_tx": tx,
        "failed_services": None if failed is None else [s.split()[0] for s in failed.splitlines() if s.split()][:20],
        "reboot_required": os.path.exists("/run/reboot-required"),
        "low_voltage": bool(int(throttled, 16) & 1) if throttled else None,
    }


# Named fields only. Never the whole 'docker inspect': it holds environment variables with passwords.
FORMAT = "{{json .Name}}\t{{json .Config.Image}}\t{{json .State.Status}}\t" \
         "{{if .State.Health}}{{json .State.Health.Status}}{{else}}\"\"{{end}}\t{{json .RestartCount}}\t" \
         "{{json .State.StartedAt}}\t{{json .State.ExitCode}}\t" \
         "{{json (index .Config.Labels \"com.docker.compose.project\")}}\t" \
         "{{json (index .Config.Labels \"org.opencontainers.image.source\")}}\t" \
         "{{json (index .Config.Labels \"com.docker.compose.depends_on\")}}\t{{json .State.OOMKilled}}"


# Part of the system, or shown elsewhere. Everything else that others can connect to counts as an app.
SYSTEM = re.compile(r"(sshd?(@.*)?|docker|containerd|systemd-.*|rpcbind|rpc-.*|cups.*|avahi-daemon|snapd|exim4|"
                    r"postfix.*)\.service")


def listening(text, group_of):
    """Services outside Docker that listen on the network, with their ports. Containers have groups of their own."""
    found = {}
    for line in text.splitlines():
        at = re.search(r"(\S+):(\d+)\s", line)
        if not at or at.group(1).startswith(("127.", "[::1]", "[::ffff:127.")):
            continue
        for pid in {int(x) for x in re.findall(r"pid=(\d+)", line)}:
            unit = re.search(r"^\d+:[^:]*:/system\.slice/(?:system-[^/]+\.slice/)?([^/\n]+\.service)(?:/|$)",
                             group_of(pid) or "", re.M)
            if unit and not SYSTEM.fullmatch(unit.group(1)):
                ports = found.setdefault(unit.group(1), [])
                if int(at.group(2)) not in ports:
                    ports.append(int(at.group(2)))
    return found


def services():
    found = listening(run("ss", "-Hltnp", timeout=5) or "", lambda pid: read(f"/proc/{pid}/cgroup"))
    names = sorted(found)[:100]
    texts = (run("systemctl", "show", "-p", "Description", "--value", *names, timeout=5) or "") if names else ""
    texts = texts.split("\n\n")
    return [{"name": n, "description": texts[i].strip() if len(texts) == len(names) else "",
             "ports": sorted(found[n])[:20]} for i, n in enumerate(names)]


def network():
    """This server's own network cards, and the devices it has talked to lately. Sends nothing into the network."""
    try:
        cards = json.loads(run("ip", "-j", "addr", "show", timeout=5) or "")
        seen = json.loads(run("ip", "-j", "-4", "neigh", "show", timeout=5) or "[]")
    except ValueError:
        return None, None
    virtual = re.compile(r"lo|veth.*|docker\d+|br-[0-9a-f]{12}|virbr.*|cni.*|flannel.*|cali.*|tap.*|fw(br|pr|ln).*")
    own = [{"name": c["ifname"], "mac": c.get("address", ""),
            "addresses": [a["local"] for a in c.get("addr_info", []) if a.get("scope") == "global" and "local" in a
                          and not a.get("temporary")][:20]}
           for c in cards if c.get("ifname") and not virtual.fullmatch(c["ifname"])]
    names = {c["name"] for c in own}
    near = [{"ip": n["dst"], "mac": n["lladdr"].lower()} for n in seen if n.get("lladdr") and n.get("dev") in names
            and not {"FAILED", "INCOMPLETE"} & set(n.get("state", []))]
    return own[:100], near[:500]


def guests():
    """Machines of Proxmox on this server. Only their names are taken: the files can hold passwords."""
    found = []
    for folder, kind, word in (("qemu-server", "vm", "name"), ("lxc", "container", "hostname")):
        for path in sorted(glob.glob(f"/etc/pve/{folder}/[0-9]*.conf"))[:500]:
            top = read(path).split("\n[", 1)[0]  # below that are snapshots
            name = re.search(rf"^{word}:\s*(\S+)", top, re.M)
            found.append({"id": os.path.basename(path)[:-5], "type": kind, "name": name.group(1) if name else ""})
    return found if os.path.isdir("/etc/pve") else None


def units():
    text = run("systemctl", "list-units", "--type=service", "--state=running", "--no-legend", "--plain", "--no-pager",
               timeout=5)
    return None if text is None else [n for n in (x.split()[0] for x in text.splitlines() if x.split())
                                      if not re.match(r"(user|getty|serial-getty|sshd|systemd-.*)@", n)][:500]


def containers():
    own, seen = network()
    return dict(docker(), services=services(), units=units(), interfaces=own, neighbors=seen, guests=guests())


def docker():
    if not shutil.which("docker", path=PATH):
        return {"v": VERSION, "docker": "missing", "containers": []}
    ids = run("docker", "ps", "-aq")
    if ids is None:
        return {"v": VERSION, "docker": "no answer", "containers": []}
    found = {}
    if ids.split():
        # A container can end between the two commands. Docker then fails, after it has told about all others.
        told = run("docker", "inspect", "-f", FORMAT, *ids.split()[:300], partly=True)
        if not told:  # nothing about any of them: that is not the same as having none
            return {"v": VERSION, "docker": "no answer", "containers": []}
        for line in told.splitlines():
            name, image, state, health, restarts, started, code, project, source, depends, oom = (
                json.loads(x) for x in line.split("\t"))
            found[name.lstrip("/")] = {"name": name.lstrip("/"), "image": image, "state": state, "health": health,
                                       "restarts": restarts, "started_at": started, "exit_code": code, "oom": oom,
                                       "source": source or "",
                                       "depends": [d.split(":")[0] for d in (depends or "").split(",") if d][:50],
                                       "project": project or "", "ports": "", "cpu": None, "memory": None}
        for line in (run("docker", "ps", "-a", "--format", "{{.Names}}\t{{.Ports}}") or "").splitlines():
            name, _, ports = line.partition("\t")
            if name in found:
                found[name]["ports"] = ports
        for line in (run("docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}",
                         partly=True) or "").splitlines():
            name, cpu, memory = line.split("\t")
            if name in found:
                found[name]["cpu"], found[name]["memory"] = number(cpu.rstrip("%")), size(memory.split("/")[0])
    return {"v": VERSION, "docker": "ok", "containers": list(found.values())}


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def size(text):
    text = text.strip()
    for unit, factor in (("TiB", 2**40), ("GiB", 2**30), ("MiB", 2**20), ("KiB", 2**10), ("B", 1)):
        if text.endswith(unit):
            value = number(text[:-len(unit)])
            return None if value is None else int(value * factor)
    return None


if __name__ == "__main__":
    print(json.dumps(containers() if sys.argv[1:] == ["containers"] else host()))
