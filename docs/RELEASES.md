# Releases

A release is a tag on `main` such as `v0.6.0`, with notes. `sudo ./install.sh upgrade` installs the newest one, by the highest number. Tags of another form, such as `v1.0.0-rc1`, and tags outside `main` are ignored.

## Before a release

In a pull request of its own:

1. Set the new number in `backend/fleet/__init__.py`, `backend/pyproject.toml`, `web/package.json` and `web/package-lock.json`.
2. In `CHANGELOG.md`, merge the sections that are new since the last release into one, with the heading `## 0.6.0` (with your number) and `###` for Added, Changed, Fixed and so on. The heading has nothing but the number. A test checks that the numbers agree and the section is there.

3. If `backend/fleet/agent/programs.txt` changed since the last release, the owner [signs it](SERVER-UPDATES.md#sign-before-a-release). Without a signature, the release offers no update of the server programs.

The first release has to contain `upgrade` with release support. An older commit would bring back an installer that follows `main`.

## Make the release

Only the owner does this, after that pull request is merged and CI on `main` is green. In a clone that may push:

```bash
git fetch origin && git switch main && git pull --ff-only
```

```bash
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' backend/fleet/__init__.py)
awk -v v="$version" '/^## / {on = ($0 == "## " v); next} on' CHANGELOG.md > /tmp/notes.md
test -s /tmp/notes.md && git tag -a "v$version" -F /tmp/notes.md --cleanup=verbatim && git push origin "v$version"
```

It does nothing when the changelog has no section for this number, or the tag exists already.

## Take a release back

Only when a release does harm. Installations that don't run it yet will not get it:

```bash
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' backend/fleet/__init__.py)
git push origin ":refs/tags/v$version" && git tag -d "v$version"
```

Installations that run it keep it. On those, go back with `sudo ./install.sh rollback`.
