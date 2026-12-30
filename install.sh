#!/usr/bin/env bash
# PatFixIt Fleet: install and look after the dashboard server. Run './install.sh help'.
# Exit codes: 0 = done, 1 = failed, 2 = wrong use, 3 = you said no.
set -euo pipefail
umask 077

PORT=7777
SRC=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
DIR=${FLEET_DIR:-/opt/patfixit-fleet}
ENV_FILE=$DIR/fleet.env
SECRETS=$DIR/secrets
BACKUPS=$DIR/backups
LOG=/var/log/patfixit-fleet.log
LAST=$DIR/last-update  # which commit and backup belong together, for rollback
KEEP=$DIR/previous  # settings and certificates from before an update, only while it runs
OWNER_LOGIN=false; YES=false; ADDRESS=""; NAME=""; ANY_OS=false; DELETE_DATA=false; RESTORE=""
STOPPED=false; WAS_RUNNING=false; OLD_VERSION=""; CHECK=false; MAIN=false; LAST_BACKUP=""; SOURCE_BACK=""


say()  { printf '%s\n' "$*" || true; printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; printf '%s ERROR: %s\n' "$(date '+%F %T')" "$*" >> "$LOG" 2>/dev/null || true; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

ask() {  # ask QUESTION -> continues on yes, stops on no
    [[ $YES == true ]] && return 0
    local a=""; read -rp "$1 [y/N] " a || true
    [[ $a == [yY] || $a == [yY][eE][sS] ]] || { say "Stopped. Nothing more was changed."; exit 3; }
}

run() {  # run WHAT COMMAND... -> output goes to the log; on failure its end is shown too
    local what=$1 start; shift
    start=$(( $(wc -c < "$LOG") + 1 ))
    say "$what..."
    if ! "$@" >> "$LOG" 2>&1 </dev/null; then
        printf '\n--- last lines ---\n' >&2; tail -c "+$start" "$LOG" | tail -n 25 >&2
        die "$what failed. Everything is in $LOG"
    fi
}

compose() {
    local more=(); [[ $OWNER_LOGIN == false ]] || more=(-f "$SRC/deploy/owner-login.yml")
    docker compose --env-file "$ENV_FILE" -f "$SRC/deploy/docker-compose.yml" "${more[@]}" "$@"
}
fleet()   { compose exec -T app python -m fleet.cli "$@" </dev/null; }
running() { [[ $'\n'$(compose ps --status running --services 2>/dev/null)$'\n' == *$'\n'"$1"$'\n'* ]]; }
installed() { [[ -f $ENV_FILE ]]; }
need_install() { installed || die "Fleet is not installed here. Run: sudo ./install.sh install"; load; }
load() {  # reads the values we wrote; the file is never run as code
    ADDRESS=$(sed -n 's/^FLEET_ADDRESS=//p' "$ENV_FILE")
    [[ -n $ADDRESS ]] || die "$ENV_FILE has no FLEET_ADDRESS"
    [[ -n $NAME ]] || NAME=$(sed -n 's/^FLEET_HOSTNAME=//p' "$ENV_FILE")  # --hostname goes first
    export FLEET_DIR=$DIR
}

# ------------------------------------------------------- The folder with Fleet's source
src_git() {  # as the owner of the folder: root would leave files there that its owner can't update any more
    local owner home; owner=$(stat -c %U "$SRC")
    home=$(getent passwd "$owner" | cut -d: -f6); [[ -n $home ]] || return 1
    # umask: the image takes these files, and its own user has to read them. 9: git must not keep the lock
    (umask 022; exec 9>&-
     if [[ $owner == root ]]; then GIT_TERMINAL_PROMPT=0 git -C "$SRC" "$@"
     else runuser -u "$owner" -- env HOME="$home" GIT_TERMINAL_PROMPT=0 git -C "$SRC" "$@"; fi)
}
from_git() { [[ -e $SRC/.git ]] && have git; }
changed_files() { src_git status --porcelain --untracked-files=no; }
source_commit() {  # empty when it is not known, or when files were changed by hand
    local changes; from_git && changes=$(changed_files 2>/dev/null) && [[ -z $changes ]] || return 0
    src_git rev-parse HEAD 2>/dev/null || true
}
release_tag() {  # the highest of the release tags on stdin, such as v0.6.0. Nothing when there is none
    grep -E '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$' | sort -V | tail -n 1 || true
}
release_of() {  # release_of COMMIT -> its release, when the folder knows one
    if from_git && [[ -n $1 ]]; then src_git tag --points-at "$1" 2>/dev/null | release_tag || true; fi
}
need_clean_source() {
    from_git || die "$SRC was not made with git clone, so this can't be done here. See docs/UBUNTU-INSTALLATION.md"
    local changes; changes=$(changed_files) || die "git can't read $SRC"
    [[ -z $changes ]] || die "Files in $SRC were changed, so nothing was done:
$(head -n 10 <<< "$changes")
Look at them: git diff HEAD. Put them aside: git stash"
}
source_back() {  # after a rollback that failed: the folder goes with the version that runs
    [[ -n $SOURCE_BACK ]] || return 0
    src_git checkout -q "$SOURCE_BACK" >> "$LOG" 2>&1 || say "Warning: $SRC could not be put back to $SOURCE_BACK"
    SOURCE_BACK=""
}
installed_commit() { sed -n 's/^FLEET_COMMIT=//p' "$ENV_FILE"; }

valid_ip() {
    local o; [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
    for o in ${1//./ }; do [[ $o == 0 || $o != 0* ]] && (( o <= 255 )) || return 1; done
}
valid_name() {  # a full name such as fleet.example.com: no address, port, https:// or *
    local label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    (( ${#1} <= 253 )) && [[ $1 =~ ^($label\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])$ ]]
}
private_ip() {  # private networks, and 100.64.0.0/10, which VPNs such as Tailscale use
    [[ $1 =~ ^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.) ]]
}

check_system() {
    local id version arch mem free
    id=$(sed -n 's/^ID=//p' /etc/os-release | tr -d '"'); version=$(sed -n 's/^VERSION_ID=//p' /etc/os-release | tr -d '"')
    if [[ $id != ubuntu || ( $version != 22.04 && $version != 24.04 && $version != 26.04 ) ]]; then
        # An update never stops for this: Fleet runs here already.
        [[ $ANY_OS == true ]] || installed || die "This is $id $version. Ubuntu 22.04, 24.04 and 26.04 are tested. To try anyway: sudo ./install.sh install --any-os"
        say "Warning: $id $version is not tested."
    fi
    arch=$(uname -m); [[ $arch == x86_64 || $arch == aarch64 ]] || die "$arch is not supported (needs x86_64 or aarch64)"
    mem=$(awk '/^MemTotal/{print int($2/1024)}' /proc/meminfo)
    (( mem >= 900 )) || die "Only $mem MB memory. Fleet needs 1 GB, better 2 GB."
    free=$(df -Pm "$(dirname "$DIR")" | awk 'NR==2{print $4}')
    (( free >= 5000 )) || die "Only $free MB free. Fleet needs 5 GB."
    say "System: $id $version, $arch, $mem MB memory, $free MB free"
}

install_docker() {
    if have docker; then
        docker info >/dev/null 2>&1 || die "Docker is installed but doesn't answer. Check: systemctl status docker"
        docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing. Install the package docker-compose-v2 (Ubuntu's Docker) or docker-compose-plugin (Docker's own)."
        say "Docker: $(docker version --format '{{.Server.Version}}'), Compose $(docker compose version --short)"; return
    fi
    say "Docker is missing. It can be installed from Ubuntu's own packages: docker.io, docker-compose-v2, docker-buildx."
    ask "Install Docker now?"
    run "Reading the package list" apt-get update
    run "Installing Docker" env DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2 docker-buildx
    docker info >/dev/null 2>&1 || die "Docker was installed but doesn't answer. Check: systemctl status docker"
}

choose_address() {
    local found=""
    if [[ -z $ADDRESS ]]; then
        if installed; then
            load
            here "$ADDRESS" || die "This server doesn't have Fleet's address $ADDRESS any more. It has: $(ip -4 -o addr show scope global | awk '{sub("/.*","",$4); print $4}' | paste -sd ' '). Nothing was changed. Give it the old address again in your router. Or move Fleet: sudo ./install.sh install --address NEW-ADDRESS. After that every device has to trust a new certificate, and every server has to be connected again."
            return
        fi
        found=$(ip -4 route get 192.0.2.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
        [[ -n $found ]] || die "Can't find this server's address. Give it with --address"
        ADDRESS=$found
    fi
    valid_ip "$ADDRESS" || die "'$ADDRESS' is not a valid IPv4 address"
    private_ip "$ADDRESS" || die "$ADDRESS is not a private address. Fleet is for your own network or a VPN, not the internet."
    here "$ADDRESS" || die "This server doesn't have the address $ADDRESS"
}
here() { [[ $(ip -4 -o addr show) == *" $1/"* ]]; }

check_port() {
    local user
    user=$(ss -Hltnp "sport = :$PORT" 2>/dev/null | head -1)
    [[ -z $user ]] && return 0
    installed && running app && return 0
    die "Port $PORT is in use already: $user"
}

random() { openssl rand -base64 32 | tr -d '\n'; }

make_secrets() {
    install -d -m 700 "$DIR" "$SECRETS" "$BACKUPS"
    # The folder is for root only. The files inside must be readable for the container's own user.
    local f; for f in db_password app_db_password master_key; do
        [[ -s $SECRETS/$f ]] && continue
        if [[ $f != master_key ]]; then openssl rand -hex 24 | tr -d '\n' > "$SECRETS/$f.new"; else random > "$SECRETS/$f.new"; fi
        [[ -s $SECRETS/$f.new ]] || die "Could not make a random secret"
        chmod 444 "$SECRETS/$f.new"; mv "$SECRETS/$f.new" "$SECRETS/$f"
    done
}

cert_fits() {  # the certificate is for this address, and valid for 60 more days
    [[ -s $SECRETS/tls.crt && -s $SECRETS/tls.key && -s $DIR/ca.crt ]] &&
    openssl x509 -in "$SECRETS/tls.crt" -noout -checkend $((60*86400)) >/dev/null 2>&1 &&
    [[ $(openssl x509 -in "$SECRETS/tls.crt" -noout -checkip "$ADDRESS" 2>/dev/null) == *"does match"* ]] &&
    openssl verify -CAfile "$DIR/ca.crt" "$SECRETS/tls.crt" >/dev/null 2>&1
}

make_cert() {
    cert_fits && return 0
    local t; t=$(mktemp -d)
    # A new certificate authority only when there is none for this address: your devices have to trust it again.
    # It can sign for this one address only, so trusting it on a phone is low risk.
    if ! [[ -s $SECRETS/ca.key && $(openssl x509 -in "$DIR/ca.crt" -noout -text 2>/dev/null) == *"IP:$ADDRESS/"* ]]; then
        cat > "$t/ca.cnf" <<CNF
[req]
distinguished_name=dn
x509_extensions=ext
prompt=no
[dn]
CN=PatFixIt Fleet CA $ADDRESS
[ext]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
nameConstraints=critical,permitted;IP:$ADDRESS/255.255.255.255,permitted;DNS:fleet.invalid
CNF
        openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 -config "$t/ca.cnf" \
            -keyout "$SECRETS/ca.key" -out "$DIR/ca.crt" 2>> "$LOG" || die "Could not make the certificate authority"
        say "Made a new certificate authority: $DIR/ca.crt"
    fi
    printf 'subjectAltName=IP:%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n' "$ADDRESS" > "$t/ext"
    { openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=PatFixIt Fleet" -keyout "$t/key" -out "$t/csr" 2>> "$LOG" &&
    openssl x509 -req -in "$t/csr" -CA "$DIR/ca.crt" -CAkey "$SECRETS/ca.key" -set_serial "0x$(openssl rand -hex 16)" -days 800 -extfile "$t/ext" -out "$t/crt" 2>> "$LOG"; } ||
        die "Could not make the certificate"
    install -m 444 "$t/key" "$SECRETS/tls.key"; install -m 444 "$t/crt" "$SECRETS/tls.crt"
    rm -rf "$t"
    say "Made a certificate for $ADDRESS, valid until $(openssl x509 -in "$SECRETS/tls.crt" -noout -enddate | cut -d= -f2)"
}

write_env() {
    local version commit; version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$SRC/backend/fleet/__init__.py")
    [[ -n $version ]] || die "Can't read the version"
    commit=$(source_commit)
    [[ $NAME != none ]] || NAME=""
    printf '# Written by install.sh\nFLEET_ADDRESS=%s\nFLEET_HOSTNAME=%s\nFLEET_VERSION=%s\nFLEET_COMMIT=%s\nFLEET_DIR=%s\n' "$ADDRESS" "$NAME" "$version" "$commit" "$DIR" > "$ENV_FILE.new"
    mv "$ENV_FILE.new" "$ENV_FILE"; export FLEET_DIR=$DIR
}

show_setup_code() {
    local code; code=$(fleet setup-code 2>/dev/null) || return 1
    printf '\n  Setup code: %s\n  It makes the first admin and works for 24 hours. New one: sudo ./install.sh setup-code\n' "$code"
}

# ------------------------------------------------------- Going back when an update or a restore fails
# While one runs, the database from before is kept as fleet_before. After going back, what the new version made of it is
# kept as fleet_failed until the next update that works.
sql() { compose exec -T db psql -U fleet -d postgres -v ON_ERROR_STOP=1 -qAtc "$1" </dev/null 2>> "$LOG"; }
has_db() { [[ $(sql "SELECT 1 FROM pg_database WHERE datname = '$1'") == 1 ]]; }
has_data() {  # no answer is not the same as no data: without a backup, an update stops
    local found
    found=$(compose exec -T db psql -U fleet -d fleet -v ON_ERROR_STOP=1 -qAtc "SELECT coalesce(to_regclass('public.users')::text, 'none')" </dev/null 2>> "$LOG") ||
        die "Fleet's database doesn't answer, so there is no backup. Nothing was changed. See $LOG"
    [[ $found == users ]]
}
free_db() { sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname LIKE 'fleet%'" > /dev/null; }
copy_db() { free_db && sql "CREATE DATABASE fleet_before TEMPLATE fleet"; }
use_db() {  # use_db NEW OLD -> NEW becomes Fleet's database, and the present one gets the name OLD. Both or none
    free_db && sql "DROP DATABASE IF EXISTS $2" && sql "ALTER DATABASE fleet RENAME TO $2; ALTER DATABASE $1 RENAME TO fleet"
}
migrate() {  # migrate DATABASE. After a rollback, the folder can hold a version that has no 'migrate' service yet
    local service=app
    [[ $'\n'$(compose config --services 2>/dev/null)$'\n' != *$'\nmigrate\n'* ]] || service=migrate
    compose run --rm -T --no-deps -e "FLEET_DB_NAME=$1" "$service" alembic upgrade head </dev/null
}

need_backup() {
    [[ -f $1 && -r $1 ]] || die "There is no backup $1. Nothing was changed. The newest ones here:
$(find "$BACKUPS" -name '*.dump' 2>/dev/null | sort -r | head -5 | grep . || echo none)"
}
check_backup() {
    need_backup "$1"
    [[ -r $1.sha256 ]] || die "$1.sha256 is missing, so the backup can't be checked"
    (cd "$(dirname "$1")" && sha256sum -c --quiet "$(basename "$1").sha256") >/dev/null 2>&1 || die "The checksum is wrong: this backup is damaged"
    [[ $1 == *-"$(key_id)".dump ]] || die "This backup belongs to another master key. Put the right one in $SECRETS/master_key first."
    compose exec -T db pg_restore --list < "$1" >/dev/null 2>> "$LOG" || die "The backup is not readable"
}

stage() {  # stage FILE -> the backup as database fleet_restore, brought up to this version. Fleet goes on meanwhile
    local out
    say "Reading the backup..."
    { sql "DROP DATABASE IF EXISTS fleet_restore" && sql "CREATE DATABASE fleet_restore TEMPLATE template0"; } || die "Can't make a database for the backup. See $LOG"
    if ! compose exec -T db pg_restore -U fleet -d fleet_restore --no-owner --no-privileges --single-transaction --exit-on-error < "$1" >> "$LOG" 2>&1; then
        sql "DROP DATABASE IF EXISTS fleet_restore" || true
        die "The backup can't be read. Fleet was not changed. See $LOG"
    fi
    if ! out=$(migrate fleet_restore 2>&1); then
        printf '%s\n' "$out" >> "$LOG"; sql "DROP DATABASE IF EXISTS fleet_restore" || true
        [[ $out != *"Can't locate revision"* ]] || die "This backup is from a newer version of Fleet. Get that version first. Nothing was changed."
        die "The backup can't be brought up to this version. Fleet was not changed. See $LOG"
    fi
}

tidy_up() {  # before a new try: the last one may have been cut off, for example by a power failure
    has_db fleet_before || return 0
    if [[ $(compose ps app --format '{{.Health}}' 2>/dev/null) == healthy ]]; then
        sql "DROP DATABASE fleet_before" || die "Can't remove the copy of the last update. See $LOG"
        return 0
    fi
    say "The last update was cut off. Backing up what it left, then going back to the data from before it."
    cmd_backup
    use_db fleet_before fleet_failed || die "Can't go back to the data from before the last update. See $LOG"
}

begin() {  # from here on, every way out except finish leads to go_back
    local f id
    OLD_VERSION=$(sed -n 's/^FLEET_VERSION=//p' "$ENV_FILE")
    running app && WAS_RUNNING=true
    id=$(compose ps -aq app 2>/dev/null | head -1)
    if [[ -n $id ]]; then id=$(docker inspect -f '{{.Image}}' "$id"); else id=patfixit-fleet:$OLD_VERSION; fi
    docker image rm patfixit-fleet:previous >> "$LOG" 2>&1 || true
    docker tag "$id" patfixit-fleet:previous >> "$LOG" 2>&1 || true
    rm -rf -- "$KEEP"; install -d -m 700 "$KEEP"
    for f in "$ENV_FILE" "$DIR/ca.crt" "$SECRETS/ca.key" "$SECRETS/tls.crt" "$SECRETS/tls.key"; do [[ ! -e $f ]] || cp -p "$f" "$KEEP/"; done
    trap 'code=$?; go_back; exit "$code"' EXIT
    trap '' HUP  # a lost SSH connection must not stop it halfway
    trap 'exit 130' INT; trap 'exit 143' TERM
}

go_back() {
    local good=true
    trap - EXIT; trap '' INT TERM; set +e
    source_back
    if [[ $STOPPED == true ]]; then say "Going back to how it was before..."; compose stop app >> "$LOG" 2>&1; fi
    [[ ! -e $KEEP/fleet.env ]] || cp -p "$KEEP/fleet.env" "$ENV_FILE"
    [[ ! -e $KEEP/ca.crt ]] || cp -p "$KEEP/ca.crt" "$DIR/ca.crt"
    local f; for f in ca.key tls.crt tls.key; do [[ ! -e $KEEP/$f ]] || cp -p "$KEEP/$f" "$SECRETS/$f"; done
    docker tag patfixit-fleet:previous "patfixit-fleet:$OLD_VERSION" >> "$LOG" 2>&1
    # An image from before the app had a user of its own needs the owner's login, also in the folder of today.
    if [[ -f $SRC/deploy/owner-login.yml && $(docker image inspect -f '{{index .Config.Labels "fleet.db-user"}}' patfixit-fleet:previous 2>/dev/null) != app ]]; then
        OWNER_LOGIN=true
    fi
    if [[ $STOPPED == true ]]; then
        if has_db fleet_before; then use_db fleet_before fleet_failed || good=false; fi
        # With wrong data the old version would only do harm.
        if [[ $good == true && $WAS_RUNNING == true ]]; then
            compose up -d --wait --wait-timeout 180 --no-build --force-recreate app >> "$LOG" 2>&1 </dev/null || good=false
        fi
        if [[ $good == false ]]; then
            printf 'ERROR: %s\n' "Going back did not work either. Your data is safe: the last backup is in $BACKUPS. Everything is in $LOG" >&2
        elif [[ $WAS_RUNNING == true ]]; then say "The version from before runs again, with its data."
        else say "The data from before is back. Fleet was not running, so it was not started."; fi
    else say "Fleet itself was not touched."; fi
    rm -rf -- "$KEEP"
}

finish() {
    trap - EXIT INT TERM HUP
    rm -rf -- "$KEEP"
    local d; for d in fleet_before fleet_failed fleet_restore; do
        sql "DROP DATABASE IF EXISTS $d" || say "Warning: the database $d could not be removed. The next update tries again."
    done
}

stop_app()  { STOPPED=true; run "Stopping Fleet" compose stop app; }
start_app() {
    # Recreated each time, so that new certificates are used as well.
    run "Starting Fleet" compose up -d --wait --wait-timeout 180 --force-recreate app
    curl -fsS --max-time 10 --cacert "$DIR/ca.crt" "https://$ADDRESS:$PORT/readyz" >> "$LOG" 2>&1 || die "Fleet runs but doesn't answer on https://$ADDRESS:$PORT. See $LOG"
}

cmd_install() {
    local update=false data=false new old_commit="" new_commit; installed && update=true
    say "PatFixIt Fleet $([[ $update == true ]] && echo update || echo installation)"
    [[ -z $RESTORE || $update == true ]] || die "Install Fleet first, then restore the backup."
    [[ -z $RESTORE ]] || need_backup "$RESTORE"
    [[ $update == false ]] || old_commit=$(installed_commit)
    check_system
    choose_address
    say "Will use: https://$ADDRESS:$PORT, files in $DIR, one Docker project named patfixit-fleet"
    [[ -z $NAME || $NAME == none ]] || say "Will also answer to $NAME, for a reverse proxy. Let only your own network or VPN use that name."
    say "Will not change: firewall, SSH, router, or any other container"
    if [[ $update == true && $ADDRESS != "$(sed -n 's/^FLEET_ADDRESS=//p' "$ENV_FILE")" ]]; then
        say "THE ADDRESS CHANGES. Every device has to trust a new certificate, and every server has to be connected again."
    fi
    [[ -z $RESTORE ]] || say "This replaces all accounts, settings and the audit log with the state in $(basename "$RESTORE")."
    ask "Continue?"
    install_docker
    check_port
    if [[ $update == true ]]; then
        new=$ADDRESS; load
        if ! running db && docker volume inspect patfixit-fleet_db >/dev/null 2>&1; then
            run "Starting the database, for a backup" compose up -d --wait --wait-timeout 120 db
        fi
        if docker volume inspect patfixit-fleet_db >/dev/null 2>&1 && has_data; then
            data=true; [[ -z $RESTORE ]] || check_backup "$RESTORE"
            tidy_up; cmd_backup; begin
        else say "There is no data yet, so there is no backup before this update."; fi
        ADDRESS=$new
    fi
    [[ -z $RESTORE || $data == true ]] || die "Fleet has no database yet. Install it first, then restore the backup."
    make_secrets; make_cert; write_env
    run "Checking the configuration" compose config --quiet
    run "Building Fleet (a few minutes the first time)" compose build --pull
    # Now, while Fleet goes on: a failure later would stop Fleet, and going back needs this image too.
    run "Getting the database image" compose pull db
    if [[ $data == true ]]; then
        if [[ -n $RESTORE ]]; then
            stage "$RESTORE"; stop_app; run "Using the backup" use_db fleet_restore fleet_before
        else stop_app; run "Keeping a copy of the database" copy_db; fi
        run "Updating the database" migrate fleet
    fi
    start_app
    [[ $data == false ]] || finish
    SOURCE_BACK=""
    new_commit=$(installed_commit)
    if [[ $data == true && ( -n $RESTORE || $old_commit != "$new_commit" || -z $new_commit ) ]]; then
        rm -f -- "$LAST"  # it told how to go back from another version
        if [[ -z $RESTORE && -n $old_commit && -n $LAST_BACKUP ]]; then
            printf 'COMMIT=%s\nBACKUP=%s\n' "$old_commit" "$LAST_BACKUP" > "$LAST"
            say "To go back to the version from before: sudo ./install.sh rollback"
        fi
    fi
    [[ -z $RESTORE ]] || note_restored
    ! scheduled || put_job
    say "Fleet answers on https://$ADDRESS:$PORT"
    show_setup_code || true  # there is an admin already
    printf '\n  Open:        https://%s:%s\n  Certificate: %s (trust it on your devices, see the README)\n' "$ADDRESS" "$PORT" "$DIR/ca.crt"
}

cmd_upgrade() {
    need_install; need_clean_source
    local branch now tip target from base new release="" name again saved
    again="sudo ./install.sh upgrade$([[ $MAIN == false ]] || echo " --main")${NAME:+ --hostname $NAME}"
    saved=$(sed -n 's/^FLEET_HOSTNAME=//p' "$ENV_FILE")
    branch=$(src_git symbolic-ref -q --short HEAD || true)
    [[ -z $branch || $branch == main ]] || die "$SRC is on the branch $branch. Updates come from main: git switch main"
    # --prune: a release that was withdrawn is gone here as well
    run "Looking for a new version" src_git fetch --prune --no-tags origin +refs/heads/main:refs/remotes/origin/main '+refs/tags/v*:refs/tags/v*'
    now=$(src_git rev-parse HEAD); tip=$(src_git rev-parse origin/main)
    src_git merge-base --is-ancestor "$now" "$tip" || die "$SRC has commits that are not in origin/main, so nothing was changed. See them: git log origin/main..HEAD"
    [[ $MAIN == true ]] || release=$(src_git tag --merged origin/main | release_tag)
    if [[ -n $release ]]; then target=$(src_git rev-parse "refs/tags/$release^{commit}"); name="$release (${target:0:7})"
    else
        target=$tip; name=${tip:0:7}
        [[ $MAIN == true ]] || say "There is no release yet, so this takes the newest version of main."
    fi
    from=$(installed_commit)
    if [[ $from == "$target" ]]; then
        # After looking at an old version, the folder can still be there.
        if [[ $CHECK == false && ( $now != "$target" || ( -z $release && -z $branch ) ) ]]; then get_version; fi
        say "Fleet is up to date ($name)."
        [[ ${NAME:-none} != "${saved:-none}" ]] || return 0
        if [[ $CHECK == true ]]; then say "The hostname would change from ${saved:-none} to ${NAME:-none}. To do that: $again"; return; fi
        # The same version again, because only an installation writes the settings and starts Fleet with them.
        ask "Change the hostname from ${saved:-none} to ${NAME:-none}? It makes a backup first, and Fleet is away for a moment."
        exec bash "$SRC/install.sh" install --yes --hostname "${NAME:-none}"
    fi
    [[ -z $from ]] || src_git cat-file -e "$from^{commit}" 2>/dev/null || from=""
    # Never back to something older by itself: its program may not understand the database of now.
    base=${from:-$now}
    if [[ $base != "$target" ]] && ! src_git merge-base --is-ancestor "$base" "$target"; then
        say "${from:+Runs now: ${from:0:7}. }That is newer than the newest release, $name, so nothing was changed."
        say "For the newest version of main: sudo ./install.sh upgrade --main${NAME:+ --hostname $NAME}"
        return
    fi
    if [[ -n $from ]]; then
        new=$(src_git log --no-merges --format='  %h %s' "$from..$target")
        say "Runs now: ${from:0:7}. New: $name"
        head -n 20 <<< "$new"
        [[ $(wc -l <<< "$new") -le 20 ]] || echo "  ... and more"
    else say "Fleet doesn't know yet which commit runs here. The newest is $name."; fi
    say "Details: https://github.com/patfixit01-lab/patfixit-fleet/blob/main/CHANGELOG.md"
    if [[ $CHECK == true ]]; then say "To install it: $again"; return; fi
    ask "Update now? It makes a backup first. Fleet is away for a moment, and goes back by itself if the update fails."
    get_version
    # The new version brings its own installer, so that one goes on from here.
    exec bash "$SRC/install.sh" install --yes ${NAME:+--hostname "$NAME"}
}
get_version() {  # the folder gets the release, or the newest version of main
    if [[ -n $release ]]; then run "Getting release $release" src_git checkout -q --detach "$target"; return; fi
    run "Getting the new version" src_git switch main
    run "Bringing the folder up to date" src_git merge --ff-only origin/main
}

cmd_rollback() {
    need_install; need_clean_source
    local commit backup
    [[ -s $LAST ]] || die "Nothing to go back to: no update since then was recorded here. To choose a version and backup yourself, see 'Go back to an older version' in docs/UBUNTU-INSTALLATION.md"
    commit=$(sed -n 's/^COMMIT=//p' "$LAST"); backup=$(sed -n 's/^BACKUP=//p' "$LAST")
    if ! [[ $commit =~ ^[0-9a-f]{40,64}$ ]] || ! src_git cat-file -e "$commit^{commit}" 2>/dev/null; then
        die "The version from before is not in $SRC any more"
    fi
    need_backup "$backup"
    say "Goes back to:  $(src_git log -1 --format='%h, %cs, %s' "$commit")"
    say "With the data: $(basename "$backup")"
    say "Everything that changed in Fleet since that update is lost there: accounts, servers, settings, audit log. The state of now is backed up first."
    ask "Go back?"
    YES=true; RESTORE=$backup
    SOURCE_BACK=$(src_git symbolic-ref -q --short HEAD || src_git rev-parse HEAD)
    trap 'code=$?; source_back; exit "$code"' EXIT
    run "Getting the version from before" src_git checkout -q --detach "$commit"
    cmd_install
    trap - EXIT
    say "To update again later: sudo ./install.sh upgrade"
}

cmd_status() {
    need_install
    local commit here release; commit=$(installed_commit); here=$(source_commit); release=$(release_of "$commit")
    compose ps --format 'table {{.Service}}\t{{.Status}}'
    say "Version:     $(sed -n 's/^FLEET_VERSION=//p' "$ENV_FILE") ($([[ -n $commit ]] && echo "${commit:0:7}" || echo "commit not known")${release:+, release $release})"
    [[ -z $commit || -z $here || $commit == "$here" ]] || say "             This folder has another version (${here:0:7}). To install it: sudo ./install.sh install"
    say "Address:     https://$ADDRESS:$PORT"
    [[ -z $NAME ]] || say "Hostname:    $NAME, through your reverse proxy"
    say "Certificate: until $(openssl x509 -in "$SECRETS/tls.crt" -noout -enddate | cut -d= -f2)"
    say "Last backup: $(find "$BACKUPS" -name '*.dump' -printf '%f\n' | sort | tail -1 | grep . || echo none)"
    if scheduled; then
        say "Schedule:    each night, next $(systemctl show -p NextElapseUSecRealtime --value patfixit-fleet-backup.timer)"
        say "Last result: $(compose exec -T db psql -U fleet -d fleet -qAtc "SELECT CASE WHEN value->>'ok' = 'true' THEN 'good, copy elsewhere: ' || (value->>'copied') ELSE 'FAILED: ' || (value->>'text') END FROM settings WHERE key = 'backup'" </dev/null 2>> "$LOG" | grep . || echo unknown)"
    else say "Schedule:    none. Switch it on: sudo ./install.sh schedule on"; fi
    fleet check-audit
    curl -fsS --max-time 10 --cacert "$DIR/ca.crt" "https://$ADDRESS:$PORT/healthz" >/dev/null || die "Fleet doesn't answer on its address"
}

key_id() { sha256sum "$SECRETS/master_key" | cut -c1-16; }

cmd_backup() {
    need_install
    local f="" key; key=$(key_id)
    until [[ -n $f && ! -e $f ]]; do  # one from this second exists already: wait for the next
        [[ -z $f ]] || sleep 1
        f=$BACKUPS/fleet-$(date +%Y%m%d-%H%M%S)-$key.dump
    done
    compose exec -T db pg_dump -U fleet -d fleet -Fc > "$f.part" 2>> "$LOG" || { rm -f "$f.part"; die "The backup failed. See $LOG"; }
    [[ $(compose exec -T db pg_restore --list < "$f.part" 2>> "$LOG") == *"TABLE DATA public users"* ]] || { rm -f "$f.part"; die "The backup is not readable"; }
    mv "$f.part" "$f"; LAST_BACKUP=$f; (cd "$BACKUPS" && sha256sum "$(basename "$f")" > "$(basename "$f").sha256")
    say "Backup: $f"
    say "Copy it to another machine. Keep $SECRETS/master_key somewhere else: without it, one-time codes can't be read."
}

TARGET_FORM='^[a-z_][a-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]{1,5})?$'
UNITS=/etc/systemd/system/patfixit-fleet-backup

put_job() {  # the job belongs to root, because the folder of this script can belong to someone else
    install -d -m 700 "$DIR/backup"; install -m 700 "$SRC/deploy/backup.sh" "$DIR/backup/run"
    printf '%s\n' '[Unit]' 'Description=Backup of PatFixIt Fleet' 'After=docker.service network-online.target' 'Wants=network-online.target' \
        '[Service]' 'Type=oneshot' "Environment=FLEET_DIR=$DIR" "ExecStart=$DIR/backup/run" 'Nice=10' > "$UNITS.service"
    printf '%s\n' '[Unit]' 'Description=Backup of PatFixIt Fleet, each night' '[Timer]' 'OnCalendar=*-*-* 03:10:00' \
        'RandomizedDelaySec=20min' 'Persistent=true' '[Install]' 'WantedBy=timers.target' > "$UNITS.timer"
    chmod 644 "$UNITS.service" "$UNITS.timer"; systemctl daemon-reload
}
scheduled() { [[ -e $UNITS.timer ]]; }
drop_job() {
    scheduled || return 0
    systemctl disable --now patfixit-fleet-backup.timer >> "$LOG" 2>&1 || true
    rm -f -- /etc/systemd/system/patfixit-fleet-backup.timer /etc/systemd/system/patfixit-fleet-backup.service
    systemctl daemon-reload 2>> "$LOG" || true
}
forget() {  # without a schedule, nothing can be late
    compose exec -T db psql -U fleet -d fleet -qc "DELETE FROM settings WHERE key = 'backup'" >> "$LOG" 2>&1 </dev/null || true
}
# A restored database brings the state of its own time along. The current state was backed up just before.
note_restored() {
    local do="DELETE FROM settings WHERE key = 'backup'"
    ! scheduled || do="INSERT INTO settings (key, value) VALUES ('backup', jsonb_build_object('ok', true, 'text', '', 'copied', false, 'at', now(), 'good_at', now())) ON CONFLICT (key) DO UPDATE SET value = excluded.value"
    compose exec -T db psql -U fleet -d fleet -v ON_ERROR_STOP=1 -qc "$do" >> "$LOG" 2>&1 </dev/null || say "Warning: Fleet doesn't know the state of its backup until the next one."
}

cmd_schedule() {
    need_install
    have systemctl || die "The schedule needs systemd"
    case ${1:-} in
        on) local before=false; ! scheduled || before=true
            running db || die "Fleet's database is not running. Start it: sudo ./install.sh install"
            if [[ -s $DIR/backup/target ]]; then say "Each night: a backup, a restore test, and a copy to $(< "$DIR/backup/target")."
            else say "Each night: a backup and a restore test, on this server only. For a copy elsewhere, first: sudo ./install.sh backup-target USER@MACHINE"; fi
            ask "Switch it on and make the first one now?"
            put_job
            flock -u 9  # the job takes this lock itself
            if ! FLEET_DIR=$DIR "$DIR/backup/run"; then
                [[ $before == true ]] || { drop_job; forget; }
                die "The first backup did not work, so nothing was switched on. See $LOG"
            fi
            systemctl enable --now patfixit-fleet-backup.timer >> "$LOG" 2>&1 || die "The timer can't be started. See $LOG"
            say "On. The last 14 stay in $BACKUPS. Fleet sends an alert when one fails or is late."
            say "Keep $SECRETS/master_key somewhere else. It is not in the backup, and a restored Fleet needs it." ;;
        off) ask "Stop the nightly backups? The ones you have stay."
            drop_job; forget
            say "Off. Nothing makes backups now, except updates." ;;
        *) echo "Usage: sudo ./install.sh schedule on|off" >&2; exit 2 ;;
    esac
}

cmd_backup_target() {
    local t=${1:-} host port=22 new conf=$DIR/backup
    [[ $t =~ $TARGET_FORM ]] || { echo "Usage: sudo ./install.sh backup-target USER@MACHINE[:PORT]" >&2; exit 2; }
    need_install
    host=${t#*@}; if [[ $host == *:* ]]; then port=${host##*:}; host=${host%:*}; fi
    new=$(ssh-keyscan -T 10 -t ed25519 -p "$port" -- "$host" 2>> "$LOG" | grep -v '^#') || die "$host doesn't answer over SSH on port $port, or has no Ed25519 key"
    say "$host has this SSH key: $(ssh-keygen -lf - <<< "$new" | awk '{print $2}')"
    say "Compare it there: ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub"
    ask "Is it the same?"
    install -d -m 700 "$conf"
    [[ -s $conf/key ]] || ssh-keygen -q -t ed25519 -N '' -C patfixit-fleet-backup -f "$conf/key"
    printf '%s\n' "$new" > "$conf/known_hosts"; printf '%s\n' "$t" > "$conf/target"
    chmod 600 "$conf/key" "$conf/known_hosts" "$conf/target"  # umask is not enough where /opt has default rights of its own
    printf '\nOn %s, as %s, add this one line to ~/.ssh/authorized_keys:\n\n' "$host" "${t%%@*}"
    # shellcheck disable=SC2016  # it has to arrive as it is
    printf '  restrict,command="umask 077; mkdir -p fleet-backups && cd fleet-backups && f=fleet-$(date +%%Y%%m%%d-%%H%%M%%S)-$$.tar && cat > $f.part && mv $f.part $f && sha256sum < $f" %s\n\n' "$(< "$conf/key.pub")"
    say "With it, Fleet can only add a file there. It can't read, change or delete one."
    say "Then: sudo ./install.sh schedule on"
}

cmd_restore() {
    local f=${1:-}; [[ -n $f ]] || { echo "Usage: sudo ./install.sh restore FILE" >&2; exit 2; }
    need_install; need_backup "$f"
    running db || die "Fleet's database is not running. Start it: sudo ./install.sh install"
    check_backup "$f"
    say "This replaces all accounts, settings and the audit log with the state in $(basename "$f")."
    ask "Make a backup of the current state and then restore?"
    tidy_up
    stage "$f"  # Fleet goes on until the backup is known to work with this version
    cmd_backup
    begin; stop_app
    run "Using the backup" use_db fleet_restore fleet_before
    start_app; finish
    note_restored
    say "Restored $(basename "$f")"
}

cmd_uninstall() {
    need_install
    if [[ $DELETE_DATA == true ]]; then
        say "This deletes the database, all backups in $BACKUPS, the keys and certificates. It can't be undone."
        local a=""; read -rp "Type 'delete my data' to go on: " a || true
        [[ $a == "delete my data" ]] || { say "Stopped. Nothing was deleted."; exit 3; }
        run "Removing Fleet and its data" compose down --volumes --remove-orphans
        drop_job; rm -rf -- "${DIR:?}/backup" "${DIR:?}/secrets" "${DIR:?}/backups" "${DIR:?}/previous" "$DIR/ca.crt" "$ENV_FILE" "$LAST"; rmdir "$DIR" 2>/dev/null || true
        say "Fleet and its data are gone. Docker itself was not touched."
    else
        ask "Stop and remove Fleet? Its data stays."
        drop_job; run "Removing Fleet" compose down --remove-orphans
        say "Fleet is removed. Its data stays in $DIR and in the Docker volume patfixit-fleet_db."
        say "To start it again: sudo ./install.sh install. Nightly backups have to be switched on again."
    fi
}

cmd_reset_user() {
    [[ -n ${1:-} ]] || { echo "Usage: sudo ./install.sh reset-user NAME" >&2; exit 2; }
    need_install
    ask "Give $1 a new password and remove the authenticator?"
    local p; p=$(fleet reset-user "$1") || die "This did not work. Is '$1' an existing user?"
    printf 'New password for %s: %s\nLog in, set up the authenticator again and change this password.\n' "$1" "$p"
}

usage() { cat <<'TXT'
PatFixIt Fleet

  sudo ./install.sh install              install, or update to the version in this folder
  sudo ./install.sh upgrade              get the newest release and update to it
  sudo ./install.sh upgrade --check      only look whether there is a newer one
  sudo ./install.sh upgrade --main       the newest version of main instead, which is not released yet
  sudo ./install.sh rollback             undo the last update, with the data from before it
  sudo ./install.sh status               is it running, certificate, last backup, audit log check
  sudo ./install.sh logs                 last messages of the server
  sudo ./install.sh setup-code           new code for making the first admin
  sudo ./install.sh reset-user NAME      new password when someone is locked out
  sudo ./install.sh backup               back up the database now
  sudo ./install.sh restore FILE         put a backup back
  sudo ./install.sh schedule on|off      a tested backup each night
  sudo ./install.sh backup-target USER@MACHINE[:PORT]   where a copy of each nightly backup goes, over SSH
  sudo ./install.sh uninstall            remove Fleet, keep its data

Options:
  --address IP       address to listen on (default: this server's own)
  --hostname NAME    with install or upgrade: also answer to this name, for a reverse proxy. Updates keep it; "none" removes it
  --restore FILE     with install: use the data in this backup. For going to another version and its data at once
  --yes              don't ask (never enough to delete data)
  --any-os           try on something other than Ubuntu 22.04, 24.04 or 26.04
  --delete-data      with uninstall: delete the data as well
TXT
}

main() {
    local cmd="" args=()
    while (( $# )); do
        case $1 in
            --yes) YES=true ;;
            --any-os) ANY_OS=true ;;
            --check) CHECK=true ;;
            --main) MAIN=true ;;
            --delete-data) DELETE_DATA=true ;;
            --address) ADDRESS=${2:-}; [[ -n $ADDRESS ]] || { echo "--address needs an address" >&2; exit 2; }; shift ;;
            --hostname) NAME=${2:-}; NAME=${NAME,,}
                [[ $NAME == none ]] || valid_name "$NAME" || { echo "--hostname needs a full name such as fleet.example.com, without https:// or a port, or none" >&2; exit 2; }; shift ;;
            --restore) RESTORE=${2:-}; [[ -n $RESTORE ]] || { echo "--restore needs a file" >&2; exit 2; }; shift ;;
            -*) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
            *) if [[ -z $cmd ]]; then cmd=$1; else args+=("$1"); fi ;;
        esac
        shift
    done
    case $cmd in ""|help) usage; exit 0 ;; install|update|upgrade|rollback|status|logs|setup-code|reset-user|backup|restore|schedule|backup-target|uninstall) ;; *) echo "Unknown command: $cmd" >&2; usage >&2; exit 2 ;; esac
    [[ $CHECK$MAIN == falsefalse || $cmd == upgrade || $cmd == update ]] || { echo "--check and --main go with upgrade" >&2; exit 2; }
    [[ $EUID -eq 0 ]] || { echo "Run this with sudo." >&2; exit 1; }
    [[ $DIR == /* && $DIR != / && $DIR != *[[:space:]]* ]] || { echo "FLEET_DIR must be a full path without spaces" >&2; exit 2; }
    touch "$LOG"; chmod 600 "$LOG"
    exec 9> /run/lock/patfixit-fleet.lock; flock -n 9 || die "Another install.sh is running"
    case $cmd in
        install) cmd_install ;;
        upgrade|update) cmd_upgrade ;;
        rollback) cmd_rollback ;;
        status) cmd_status ;;
        logs) need_install; compose logs --tail 100 app ;;
        setup-code) need_install; show_setup_code || die "Fleet has an admin already. Locked out? sudo ./install.sh reset-user NAME" ;;
        reset-user) cmd_reset_user "${args[0]:-}" ;;
        backup) cmd_backup ;;
        restore) cmd_restore "${args[0]:-}" ;;
        schedule) cmd_schedule "${args[0]:-}" ;;
        backup-target) cmd_backup_target "${args[0]:-}" ;;
        uninstall) cmd_uninstall ;;
    esac
}
main "$@"
