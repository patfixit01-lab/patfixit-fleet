#!/usr/bin/env bash
# Tests which version 'install.sh upgrade' chooses: releases, main, and what runs already. Needs root and git, no Docker.
# The versions it "installs" only write down which commit they are. The real installation is tested by test-install.sh.
# Used by CI, on a throwaway machine: it writes to Fleet's installer log.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ ${CI:-} == true ]] || { echo "This writes to /var/log/patfixit-fleet.log. To run it on a test machine: sudo CI=true $0" >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo "Run this with sudo." >&2; exit 1; }

T=$(mktemp -d); trap 'rm -rf -- "$T"' EXIT
export FLEET_DIR=$T/fleet-data
mkdir -p "$FLEET_DIR" "$T/bin"
# Stand-ins, for 'status' only
printf '#!/bin/sh\nexit 0\n' > "$T/bin/docker"; cp "$T/bin/docker" "$T/bin/curl"; chmod 755 "$T/bin/docker" "$T/bin/curl"
export PATH=$T/bin:$PATH

fail() { echo "FAILED: $*" >&2; cat "$T/out" >&2 2>/dev/null || true; exit 1; }
step() { printf '=== %s\n' "$*"; }
git_() { git -c push.negotiate=false -c user.name=test -c user.email=test@example.com -c init.defaultBranch=main -c safe.directory='*' "$@"; }
up() { git_ -C "$T/dev" "$@"; }  # where new versions are made
here() { git_ -C "$T/server" "$@"; }  # the folder on Fleet's server
# commit NAME: a new version on main. Its installer only records which commit it installs.
commit() {
    cat > "$T/dev/install.sh" <<'STUB'
# stand-in for the installer of this version
cd "$(dirname "$0")" && sed -i "s/^FLEET_COMMIT=.*/FLEET_COMMIT=$(git -c safe.directory='*' rev-parse HEAD)/" "$FLEET_DIR/fleet.env" && echo "INSTALLED $*"
STUB
    echo "$1" > "$T/dev/version"; up add -A; up commit -qm "$1"; up push -q origin main; up rev-parse HEAD
}
# server COMMIT: the folder and Fleet as they are on a server that runs COMMIT, with today's installer
server() {
    rm -rf -- "$T/server"; git_ clone -q "$T/origin.git" "$T/server"; here reset -q --hard "$1"
    cp install.sh "$T/server/under-test.sh"  # not tracked, so changing the version leaves it alone
    printf 'FLEET_ADDRESS=192.0.2.10\nFLEET_VERSION=0.5.0\nFLEET_COMMIT=%s\n' "${2-$1}" > "$FLEET_DIR/fleet.env"
}
runs() { sed -n 's/^FLEET_COMMIT=//p' "$FLEET_DIR/fleet.env"; }
upgrade() { code=0; bash "$T/server/under-test.sh" upgrade "$@" > "$T/out" 2>&1 < /dev/null || code=$?; }
status() { bash "$T/server/under-test.sh" status > "$T/out" 2>&1 || true; }
says() { grep -qF -- "$1" "$T/out" || fail "it does not say: $1"; }

git_ init -q --bare "$T/origin.git"; git_ clone -q "$T/origin.git" "$T/dev" 2> /dev/null; up switch -qc main 2> /dev/null || true
a=$(commit first); b=$(commit second)

step "No release yet: the newest version of main"
server "$a"; upgrade --check
[[ $code == 0 && $(runs) == "$a" && $(here rev-parse HEAD) == "$a" ]] || fail "--check changed something"
says "no release yet"; says second
upgrade --yes
[[ $code == 0 && $(runs) == "$b" && $(here symbolic-ref --short HEAD) == main ]] || fail "main was not installed"

step "The newest release, not the newest commit"
up tag v0.9.0 "$a"; up tag v0.10.0 "$b"; up tag v1.0.0-rc1 HEAD; up tag test HEAD
c=$(commit third); up tag v0.10.0-test "$c"
up switch -qc side; echo x > "$T/dev/side"; up add -A; up commit -qm side; up tag v9.0.0; up switch -q main
up push -q origin --tags
server "$a"; upgrade --check
[[ $code == 0 && $(runs) == "$a" && $(here rev-parse HEAD) == "$a" ]] || fail "--check changed something"
says v0.10.0; says second
upgrade < <(true)
[[ $code == 3 && $(runs) == "$a" && $(here rev-parse HEAD) == "$a" ]] || fail "a no changed something"
upgrade --yes
[[ $code == 0 && $(runs) == "$b" && $(here rev-parse HEAD) == "$b" ]] || fail "release v0.10.0 was not installed"
status; says "release v0.10.0"
upgrade --yes; says "up to date"; [[ $(runs) == "$b" ]] || fail "something was installed again"

step "A version of main that is newer than the newest release is not taken back"
server "$c"; upgrade --yes
[[ $code == 0 && $(runs) == "$c" && $(here rev-parse HEAD) == "$c" ]] || fail "it went back to an older version"
says "newer than"; says "--main"
status; says "${c:0:7}"; grep -q "release v" "$T/out" && fail "status names a release for a commit that has none"

step "--main: the newest version of main, also from a release"
d=$(commit fourth)
server "$b"; here checkout -q --detach "$b"; upgrade --main --yes
[[ $code == 0 && $(runs) == "$d" && $(here symbolic-ref --short HEAD) == main ]] || fail "main was not installed"

step "A newer release, given as an annotated tag"
up tag -a v0.11.0 -m "Fleet 0.11.0" "$c"; up push -q origin v0.11.0
server "$b"; upgrade --yes
[[ $code == 0 && $(runs) == "$c" && $(here rev-parse HEAD) == "$c" ]] || fail "release v0.11.0 was not installed"
status; says "release v0.11.0"

step "A release that was withdrawn is not installed, also when this folder has seen it"
server "$b"; upgrade --check; says v0.11.0
up push -q origin :refs/tags/v0.11.0; up tag -d v0.11.0 > /dev/null
upgrade --yes; says "up to date"; [[ $(runs) == "$b" ]] || fail "a withdrawn release was installed"

step "The running commit is not known"
server "$a" ""; upgrade --yes
[[ $code == 0 && $(runs) == "$b" ]] || fail "the release was not installed"
server "$d" ""; upgrade --yes
[[ $code == 0 && $(here rev-parse HEAD) == "$d" && -z $(runs) ]] || fail "it went back to an older version"

step "No answer from GitHub changes nothing"
server "$a"; mv "$T/origin.git" "$T/gone.git"; upgrade --yes
[[ $code == 1 && $(runs) == "$a" && $(here rev-parse HEAD) == "$a" ]] || fail "something changed"
mv "$T/gone.git" "$T/origin.git"

step "A hostname is set as well when Fleet is up to date"
named() { sed -n 's/^FLEET_HOSTNAME=//p' "$FLEET_DIR/fleet.env"; }
server "$d"; upgrade --main --check --hostname fleet.example.com
[[ $code == 0 && -z $(named) ]] || fail "--check changed something"
says "up to date"; says "upgrade --main --hostname fleet.example.com"; grep -q INSTALLED "$T/out" && fail "--check installed something"
upgrade --main --hostname fleet.example.com
[[ $code == 3 ]] || fail "exit code $code after a no"; grep -q INSTALLED "$T/out" && fail "a no installed something"
upgrade --main --yes --hostname fleet.example.com
[[ $code == 0 && $(runs) == "$d" ]] || fail "exit code $code"; says "INSTALLED install --yes --hostname fleet.example.com"
echo FLEET_HOSTNAME=fleet.example.com >> "$FLEET_DIR/fleet.env"
for same in "" "--hostname fleet.example.com"; do
    # shellcheck disable=SC2086  # two words, or none
    upgrade --main --yes $same; says "up to date"; grep -q INSTALLED "$T/out" && fail "the same name was installed again"
done
upgrade --main --yes --hostname none; says "INSTALLED install --yes --hostname none"
server "$d"; upgrade --main --yes --hostname none; says "up to date"; grep -q INSTALLED "$T/out" && fail "removed a name that wasn't there"
server "$a"; upgrade --main --yes --hostname fleet.example.com; says "INSTALLED install --yes --hostname fleet.example.com"
server "$d"; upgrade --yes --hostname fleet.example.com  # newer than the newest release
says "upgrade --main --hostname fleet.example.com"; grep -q INSTALLED "$T/out" && fail "it went back to an older version"

step "--main goes with upgrade only"
code=0; bash "$T/server/under-test.sh" status --main > "$T/out" 2>&1 || code=$?
[[ $code == 2 ]] || fail "exit code $code"

echo; echo "Upgrade test passed"
