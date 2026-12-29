"""The images that Fleet is built from and runs on are pinned by digest, and a bot proposes newer ones."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
PINNED = re.compile(r"[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}")


def images(path, pattern):
    return re.findall(pattern, (ROOT / path).read_text(), re.M)


def test_every_image_from_outside_is_pinned_by_digest():
    found = images("deploy/Dockerfile", r"^FROM (\S+)") + [
        i for i in images("deploy/docker-compose.yml", r"^\s+image: (\S+)") if not i.startswith("patfixit-fleet:")
    ]
    assert len(found) == 3, found
    assert [i for i in found if not PINNED.fullmatch(i)] == []


def test_the_bot_watches_the_images_and_never_proposes_another_major_postgres():
    # A new major version of PostgreSQL can't read the database of the old one.
    config = (ROOT / ".github/dependabot.yml").read_text()
    updates = {re.match(r"\s*(\S+)", block)[1]: block for block in config.split("- package-ecosystem:")[1:]}
    assert {"docker", "docker-compose"} <= set(updates)
    assert "directory: /deploy" in updates["docker"] and "directory: /deploy" in updates["docker-compose"]
    major = r"dependency-name: postgres\s+update-types: \[\"version-update:semver-major\"\]"
    assert re.search(major, updates["docker-compose"])


def test_an_update_fetches_the_database_image_while_fleet_still_runs():
    # Fetched later, a failure would hit after Fleet was stopped, and going back would need the same image.
    install = (ROOT / "install.sh").read_text()
    body = install[install.index("cmd_install() {"):install.index("cmd_upgrade() {")]
    assert 0 < body.find("compose pull db") < body.find("stop_app")
