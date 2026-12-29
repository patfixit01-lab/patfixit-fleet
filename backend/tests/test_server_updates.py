"""One approval updates Fleet's program on the servers: only one the owner signed, never an older one."""
import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from fleet import operations, programs
from fleet.auth import now
from fleet.db import get_engine
from fleet.models import Host, Operation
from fleet.reports import AGENT_VERSION

from .test_control import end_all, stale
from .test_servers import join  # noqa: F401  (a fixture)

AGENT = Path(programs.__file__).parent / "agent"


def load_act():
    spec = importlib.util.spec_from_file_location("fleet_act_under_test", AGENT / "act.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Stand-ins for the programs: they answer like the real ones, and nothing else.
def collect_program(number: int) -> bytes:
    return f"#!{sys.executable}\nimport json\nprint(json.dumps({{'v': {number}}}))\n".encode()


def act_program(word: str = "new") -> bytes:
    return f"#!{sys.executable}\n# {word}\nimport json\nprint(json.dumps({{'v': 1, 'services': []}}))\n".encode()


ENGINE = b"#!/bin/sh\n# the script, as it is on the server\n"


def listed(number: int, files: dict[str, bytes], engine: bytes = ENGINE) -> str:
    lines = ["patfixit-fleet server programs", f"number {number}"]
    lines += [f"{name} {hashlib.sha256(data).hexdigest()}" for name, data in files.items()]
    lines.append(f"patfixit.sh {hashlib.sha256(engine).hexdigest()} https://example.invalid/patfixit.sh")
    return "\n".join(lines) + "\n"


def make_key(folder: Path, name: str) -> Path:
    key = folder / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)], check=True)
    return key


def sign(folder: Path, key: Path, text: str) -> str:
    (folder / "to-sign").write_text(text)
    (folder / "to-sign.sig").unlink(missing_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", "patfixit-fleet", str(folder / "to-sign")],
                   check=True, capture_output=True)
    return (folder / "to-sign.sig").read_text()


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A server with number 6 installed and the owner's public key."""
    act = load_act()
    lib = tmp_path / "lib"
    lib.mkdir()
    monkeypatch.setattr(act, "LIB", str(lib))
    monkeypatch.setattr(act, "OPS", str(tmp_path / "ops"))
    key = make_key(tmp_path, "owner")
    shutil.copy(f"{key}.pub", lib / "release.pub")
    old = {"collect": collect_program(6), "act": act_program("old")}
    (lib / "programs.txt").write_text(listed(6, old))
    (lib / "patfixit.sh").write_bytes(ENGINE)
    for name, data in old.items():
        (lib / name).write_bytes(data)
        (lib / name).chmod(0o755)

    class S:
        pass

    s = S()
    s.act, s.lib, s.key, s.tmp, s.old = act, lib, key, tmp_path, old

    def offer(number=7, files=None, key=key, signature=None, text=None):
        files = files or {"collect": collect_program(number), "act": act_program()}
        text = text or listed(number, files)
        signature = sign(tmp_path, key, text) if signature is None else signature
        return act.stage(text, signature, {n: base64.b64encode(d).decode() for n, d in files.items()})

    s.offer = offer
    s.unchanged = lambda: all((lib / n).read_bytes() == d for n, d in old.items())
    return s


def test_a_signed_newer_program_is_installed(server, capsys):
    assert server.offer() == {"state": "staged"}
    assert server.act.install_update() == 0
    assert (server.lib / "collect").read_bytes() == collect_program(7)
    assert (server.lib / "act").read_bytes() == act_program()
    assert "number 7" in (server.lib / "programs.txt").read_text()
    assert (server.lib / "act").stat().st_mode & 0o777 == 0o755
    assert "number 7" in capsys.readouterr().out


def refused(server, capsys, words):
    assert server.act.install_update() == 1
    assert words in capsys.readouterr().out
    assert server.unchanged() and "number 6" in (server.lib / "programs.txt").read_text()


def test_another_key(server, capsys):
    server.offer(key=make_key(server.tmp, "stranger"))
    refused(server, capsys, "signature")


@pytest.mark.parametrize("signature", ["", "nonsense"])
def test_no_signature(server, capsys, signature):
    server.offer(signature=signature)
    refused(server, capsys, "signature")


def test_a_signature_for_another_list(server, capsys):
    files = {"collect": collect_program(7), "act": act_program()}
    server.offer(files=files, signature=sign(server.tmp, server.key, listed(8, files)))
    refused(server, capsys, "signature")


def test_a_changed_program(server, capsys):
    good = {"collect": collect_program(7), "act": act_program()}
    server.offer(files={"collect": good["collect"], "act": act_program("changed")}, text=listed(7, good))
    refused(server, capsys, "not the signed one")


@pytest.mark.parametrize("number", [5, 6])
def test_never_the_same_or_an_older_number(server, capsys, number):
    server.offer(number=number)
    refused(server, capsys, "not newer")


@pytest.mark.parametrize("broken", [b"#!/bin/sh\nexit 3\n", b"#!/bin/sh\necho no\n", b"#!/no/such/program\n"])
@pytest.mark.parametrize("name", ["collect", "act"])
def test_a_new_program_that_does_not_answer_is_taken_back(server, capsys, name, broken):
    server.offer(files={"collect": collect_program(7), "act": act_program()} | {name: broken})
    refused(server, capsys, "old one is back")


def test_a_server_without_the_key(server, capsys):
    server.offer()
    (server.lib / "release.pub").unlink()
    refused(server, capsys, "Add server")


@pytest.mark.parametrize("text", ["", "number 7\n", "patfixit-fleet server programs\nnumber x\n"])
def test_a_list_that_can_not_be_read(server, capsys, text):
    server.offer(text=text or " ")
    assert server.act.install_update() == 1
    assert server.unchanged()


def test_nothing_offered(server, capsys):
    refused(server, capsys, "no update")


def test_a_new_script_is_downloaded_and_checked(server, capsys, monkeypatch):
    new = b"#!/bin/sh\n# a newer script\n"
    files = {"collect": collect_program(7), "act": act_program()}
    monkeypatch.setattr(server.act, "fetch", lambda url, path: Path(path).write_bytes(b"something else"))
    server.offer(files=files, text=listed(7, files, new))
    refused(server, capsys, "not the signed one")
    assert (server.lib / "patfixit.sh").read_bytes() == ENGINE
    monkeypatch.setattr(server.act, "fetch", lambda url, path: Path(path).write_bytes(new))
    server.offer(files=files, text=listed(7, files, new))
    assert server.act.install_update() == 0 and (server.lib / "patfixit.sh").read_bytes() == new


def test_the_real_programs_pass_the_check_after_an_update(server, capsys):
    """No stand-ins here: a server without any service or Docker must still accept a good update."""
    server.offer(number=AGENT_VERSION, files={"collect": (AGENT / "collect.py").read_bytes(),
                                              "act": (AGENT / "act.py").read_bytes()})
    (server.lib / "programs.txt").write_text(listed(AGENT_VERSION - 1, server.old))
    assert server.act.install_update() == 0, capsys.readouterr().out


def test_only_the_update_may_be_large(server, monkeypatch, capsys):
    def ask(request):
        monkeypatch.setattr(server.act.sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(request).encode())))
        monkeypatch.setattr(server.act.sys, "argv", ["act"])
        server.act.main()
        return json.loads(capsys.readouterr().out)

    big = base64.b64encode(b"x" * 40_000).decode()
    assert ask({"do": "stage", "manifest": "m", "signature": "s",
                "files": {"collect": big, "act": big}})["state"] == "staged"
    assert "too large" in ask({"do": "logs", "target": "x" * 9000})["error"]
    for files in ({"collect": big}, {"collect": big, "act": big, "gate": big}, {"collect": "!!", "act": big}):
        assert "error" in ask({"do": "stage", "manifest": "m", "signature": "s", "files": files})


# ------------------------------------------------------------------------ Fleet
def test_the_list_in_the_repository_fits_its_programs():
    """After a change to act.py or collect.py: raise AGENT_VERSION and run deploy/server-programs.py."""
    assert (AGENT / "programs.txt").read_text() == programs.manifest()
    assert f"number {AGENT_VERSION}\n" in programs.manifest()
    assert f"\nVERSION = {AGENT_VERSION}\n" in (AGENT / "collect.py").read_text()


@pytest.fixture
def signed(tmp_path, monkeypatch):
    """A Fleet whose programs are signed, with a key made for this test."""
    agent = tmp_path / "agent"
    shutil.copytree(AGENT, agent, ignore=shutil.ignore_patterns("__pycache__", "release.pub", "programs.txt.sig"))
    monkeypatch.setattr(programs, "AGENT", agent)
    key = make_key(tmp_path, "owner")
    shutil.copy(f"{key}.pub", agent / "release.pub")
    (agent / "programs.txt.sig").write_text(sign(tmp_path, key, (agent / "programs.txt").read_text()))
    return agent


def test_only_signed_and_matching_programs_are_offered(signed):
    b = programs.bundle()
    assert b and base64.b64decode(b["files"]["act"]) == (signed / "act.py").read_bytes()
    assert b["manifest"] == programs.manifest()
    (signed / "act.py").write_text("changed, and not signed again")
    assert programs.bundle() is None


@pytest.mark.parametrize("missing", ["release.pub", "programs.txt.sig"])
def test_without_key_or_signature_nothing_is_offered(signed, missing):
    (signed / missing).unlink()
    assert programs.bundle() is None


def test_a_server_gets_the_key_and_the_list_when_it_joins(browser, signed):
    script = browser().http.get("/join.sh").text
    assert (signed / "release.pub").read_text().split()[1] in script and programs.manifest() in script
    assert "@RELEASE_KEY@" not in script and "@PROGRAMS@" not in script
    subprocess.run(["bash", "-n"], input=script.encode(), check=True)


@pytest.fixture
def three(admin, join):  # noqa: F811
    for i in range(3):
        join(f"198.51.100.{80 + i}", f"pi-{i}", control=i < 2)
        admin.call("POST", f"/hosts/{i + 1}/approve")
    with Session(get_engine()) as db:
        for h in db.scalars(select(Host)):
            h.system, h.seen_at = {"disks": [], "agent": AGENT_VERSION, "platform": "linux"}, now()
        db.commit()


def update(b, ids=(1, 2, 3)):
    return b.call("POST", "/operations", {"action": "agent.update", "host_ids": list(ids)})


def test_one_approval_one_server_after_the_other(admin, three, signed):
    ops = update(admin).json()
    assert [x.get("status") for x in ops] == ["queued", "queued", None] and "only look" in ops[2]["error"]
    assert operations.open_operations() == [ops[0]["id"]]
    operations.change(ops[0]["id"], status="failed")
    assert operations.open_operations() == []
    assert "Not started" in admin.call("GET", f"/operations/{ops[1]['id']}").json()["note"]
    end_all()


def test_it_needs_an_admin_and_a_new_code(admin, three, signed, add_user):
    assert update(add_user("otto", "operator")).status_code == 403
    stale("boss")
    assert update(admin).json()["code"] == "code_needed"


def test_not_without_a_signature_and_not_for_old_programs(admin, three, signed):
    with Session(get_engine()) as db:
        db.get(Host, 2).system = {"agent": 5}
        db.commit()
    assert "Add server" in update(admin, [2]).json()[0]["error"]
    (signed / "programs.txt.sig").unlink()
    assert "signed" in update(admin, [1]).json()[0]["error"]


def test_the_programs_are_sent_before_the_start(admin, three, signed, monkeypatch):
    said = []

    async def request(connection, seconds=45, **body):
        said.append(body["do"])
        return {"state": "done", "exit": 0, "offset": 0, "text": ""} if body["do"] == "follow" else {}

    async def connect(t):
        class C:
            def abort(self):
                pass
        return C()

    monkeypatch.setattr(operations, "request", request)
    monkeypatch.setattr(operations.poller, "connect", connect)
    op = update(admin, [1]).json()[0]
    asyncio.run(operations.run(op["id"]))
    assert said == ["stage", "start", "follow"]
    with Session(get_engine()) as db:
        assert db.get(Operation, op["id"]).status == "succeeded"


def test_an_older_program_offers_the_update_as_its_fix(admin, three, signed, monkeypatch):
    monkeypatch.setattr("fleet.servers.AGENT_VERSION", AGENT_VERSION + 1)

    def fixes(host):
        found = admin.call("GET", f"/hosts/{host}").json()["problems"]
        found = [p for p in found if "program" in p["text"]]
        assert all(("Add server" in p["text"]) == (p.get("action") is None) for p in found), found
        return [p.get("action") for p in found]

    assert fixes(1) == ["agent.update"]
    assert fixes(3) == [None]  # look only
    (signed / "programs.txt.sig").unlink()
    assert fixes(1) == [None]
