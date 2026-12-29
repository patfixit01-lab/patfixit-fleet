#!/usr/bin/env python3
"""Writes backend/fleet/agent/programs.txt. Run it after a change to act.py, collect.py or the version of patfixit.sh,
and raise AGENT_VERSION (reports.py) and VERSION (collect.py) first. The list then has to be signed again."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fleet import programs  # noqa: E402

(programs.AGENT / "programs.txt").write_text(programs.manifest())
print(programs.manifest(), end="")
