"""The version that a release is made from: the same everywhere, and with its notes."""
import json
import re
import tomllib
from pathlib import Path

from fleet import __version__

ROOT = Path(__file__).parents[2]


def test_every_part_has_the_same_version():
    lock = json.loads((ROOT / "web/package-lock.json").read_text())
    assert {
        tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]["version"],
        json.loads((ROOT / "web/package.json").read_text())["version"],
        lock["version"],
        lock["packages"][""]["version"],
    } == {__version__}


def test_the_changelog_has_notes_for_this_version():
    # docs/RELEASES.md takes the notes of a release from the section with exactly this heading.
    found = re.search(rf"^## {re.escape(__version__)}\n(.*?)(?=^## )", (ROOT / "CHANGELOG.md").read_text(), re.M | re.S)
    assert found and "\n- " in found[1]
