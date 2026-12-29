"""The programs that "Add server" puts on a server, and the signed list that updates them.

The owner signs agent/programs.txt with a key that is not on Fleet (docs/SERVER-UPDATES.md). Each server checks that
signature itself. Fleet only hands the list and the programs over, so a taken-over Fleet can't send its own.
"""
import base64
import hashlib
import re
from pathlib import Path
from typing import Any

from .reports import AGENT_VERSION

AGENT = Path(__file__).parent / "agent"
# The version of patfixit.sh that Fleet is tested with. Servers download exactly this file, or nothing.
ENGINE_COMMIT = "015a5830e2aeaf047ef886dcbdc9840deeea09cf"
ENGINE_SHA = "f0abf6f03c8fb12c37afbfae321972e91aaca9226ba2d4a28d10681fd4bd853c"
ENGINE_URL = f"https://raw.githubusercontent.com/patfixit01-lab/patfixit-homelab/{ENGINE_COMMIT}/patfixit.sh"
SENT = {"collect": "collect.py", "act": "act.py"}  # name on the server: file here


def manifest() -> str:
    """What has to be in agent/programs.txt for the programs as they are now (deploy/server-programs.py writes it)."""
    lines = ["patfixit-fleet server programs", f"number {AGENT_VERSION}"]
    lines += [f"{name} {hashlib.sha256((AGENT / file).read_bytes()).hexdigest()}" for name, file in SENT.items()]
    return "\n".join([*lines, f"patfixit.sh {ENGINE_SHA} {ENGINE_URL}"]) + "\n"


def public_key() -> str:
    """The owner's public key, or nothing."""
    try:
        words = (AGENT / "release.pub").read_text().split()[:2]
    except OSError:
        return ""
    line = " ".join(words)
    return line if re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/=]{60,80}", line) else ""


def bundle() -> dict[str, Any] | None:
    """What an update sends. None without a key, a signature, or when the signed list is not about these programs."""
    try:
        signed, signature = (AGENT / "programs.txt").read_text(), (AGENT / "programs.txt.sig").read_text()
        if not public_key() or signed != manifest():
            return None
        files = {name: base64.b64encode((AGENT / file).read_bytes()).decode() for name, file in SENT.items()}
    except OSError:
        return None
    return {"manifest": signed, "signature": signature, "files": files}
