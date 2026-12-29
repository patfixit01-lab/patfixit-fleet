"""What a server says about itself. All of it is untrusted: a server can be broken or taken over."""
import re
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

AGENT_VERSION = 6  # of the program that join.sh puts on a server. Older ones keep working, but know less.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+")


def clean(text: str) -> str:
    """No control characters, and none that turn the reading direction around."""
    return CONTROL.sub(" ", text).strip()[:200]


Text = Annotated[str, Field(max_length=5000), AfterValidator(clean)]
Size = Annotated[int, Field(ge=0, le=2**62)]
Percent = Annotated[float, Field(ge=0, le=100_000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class Disk(Strict):
    mount: Text
    total: Size
    used: Size
    free: Size


class HostReport(Strict):
    platform: Annotated[str, Field(pattern="^(linux|windows)$")] = "linux"
    v: Annotated[int, Field(ge=1, le=1000)] = 1
    hostname: Text
    os: Text
    kernel: Text
    arch: Text
    model: Text = ""
    uptime: Size
    cores: Annotated[int, Field(ge=1, le=4096)]
    cpu_total: Size
    cpu_idle: Size
    load: Percent
    memory_total: Size
    memory_used: Size
    swap_total: Size = 0
    swap_used: Size = 0
    disks: Annotated[list[Disk], Field(max_length=20)]
    temperature: Annotated[float, Field(ge=-100, le=300)] | None = None
    net_rx: Size = 0
    net_tx: Size = 0
    failed_services: Annotated[list[Text], Field(max_length=20)] | None = None
    reboot_required: bool = False
    low_voltage: bool | None = None


class Container(Strict):
    name: Text
    image: Text
    state: Text
    health: Text = ""
    restarts: Size = 0
    started_at: Text = ""
    exit_code: Annotated[int, Field(ge=-(2**31), le=2**31)] = 0
    oom: bool = False  # the system ended it, because there was no memory left
    project: Text = ""
    ports: Text = ""
    source: Text = ""  # where its code lives, when the image says so
    depends: Annotated[list[Text], Field(max_length=50)] = []
    cpu: Percent | None = None
    memory: Size | None = None


class Service(Strict):
    """An app outside Docker that others can connect to."""
    name: Text
    description: Text = ""
    ports: Annotated[list[Annotated[int, Field(ge=0, le=65535)]], Field(max_length=20)] = []


class Interface(Strict):
    name: Text
    mac: Text = ""
    addresses: Annotated[list[Text], Field(max_length=20)] = []


class Neighbor(Strict):
    """Another device that this server has talked to. Nobody scans for it."""
    ip: Annotated[str, Field(pattern=r"^\d{1,3}(\.\d{1,3}){3}$")]
    mac: Annotated[str, Field(pattern="^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")]


class Guest(Strict):
    """A virtual machine or container of Proxmox or Hyper-V on this server."""
    id: Text
    name: Text = ""
    type: Text = ""


class ContainerReport(Strict):
    docker: Annotated[str, Field(pattern="^(ok|missing|no answer)$")]
    containers: Annotated[list[Container], Field(max_length=300)]
    services: Annotated[list[Service], Field(max_length=100)] = []
    # None: the program on that server is older, or this can't be read there.
    units: Annotated[list[Text], Field(max_length=500)] | None = None
    interfaces: Annotated[list[Interface], Field(max_length=100)] | None = None
    neighbors: Annotated[list[Neighbor], Field(max_length=500)] | None = None
    guests: Annotated[list[Guest], Field(max_length=500)] | None = None


def share(used: float, total: float) -> float | None:
    return round(min(100.0, max(0.0, 100 * used / total)), 1) if total > 0 else None


def summary(new: HostReport, old: HostReport | None, seconds: float) -> dict[str, Any]:
    """The report as the dashboard needs it. CPU and traffic come from the difference to the last report."""
    data = new.model_dump(exclude={"cpu_total", "cpu_idle", "net_rx", "net_tx", "disks"})
    data["agent"] = data.pop("v")
    data["memory"] = share(new.memory_used, new.memory_total)
    # Like df: without the blocks reserved for root, so 100% really means full.
    data["disks"] = [d.model_dump() | {"percent": share(d.used, d.used + d.free)} for d in new.disks]
    data["disk"] = max((d["percent"] or 0 for d in data["disks"]), default=None)
    data["cpu"] = data["rx"] = data["tx"] = None
    if old and seconds > 0 and new.uptime >= old.uptime:
        total = new.cpu_total - old.cpu_total
        data["cpu"] = share(total - (new.cpu_idle - old.cpu_idle), total)
        if new.net_rx >= old.net_rx and new.net_tx >= old.net_tx:
            data["rx"] = int((new.net_rx - old.net_rx) / seconds)
            data["tx"] = int((new.net_tx - old.net_tx) / seconds)
    return data
