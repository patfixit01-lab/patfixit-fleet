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
YES=false; ADDRESS=""; ANY_OS=false; DELETE_DATA=false

say()  { printf '%s\n' "$*"; printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }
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

compose() { docker compose --env-file "$ENV_FILE" -f "$SRC/deploy/docker-compose.yml" "$@"; }
fleet()   { compose exec -T app python -m fleet.cli "$@" </dev/null; }
running() { [[ $'\n'$(compose ps --status running --services 2>/dev/null)$'\n' == *$'\n'"$1"$'\n'* ]]; }
installed() { [[ -f $ENV_FILE ]]; }
need_install() { installed || die "Fleet is not installed here. Run: sudo ./install.sh install"; load; }
load() {  # reads the two values we wrote; the file is never run as code
    ADDRESS=$(sed -n 's/^FLEET_ADDRESS=//p' "$ENV_FILE")
    [[ -n $ADDRESS ]] || die "$ENV_FILE has no FLEET_ADDRESS"
    export FLEET_DIR=$DIR
}

valid_ip() {
    local o; [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
    for o in ${1//./ }; do [[ $o == 0 || $o != 0* ]] && (( o <= 255 )) || return 1; done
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
        installed && { load; return; }
        found=$(ip -4 route get 192.0.2.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
        [[ -n $found ]] || die "Can't find this server's address. Give it with --address"
        ADDRESS=$found
    fi
    valid_ip "$ADDRESS" || die "'$ADDRESS' is not a valid IPv4 address"
    private_ip "$ADDRESS" || die "$ADDRESS is not a private address. Fleet is for your own network or a VPN, not the internet."
    [[ $(ip -4 -o addr show) == *" $ADDRESS/"* ]] || die "This server doesn't have the address $ADDRESS"
}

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
    local f; for f in db_password master_key; do
        [[ -s $SECRETS/$f ]] && continue
        if [[ $f == db_password ]]; then openssl rand -hex 24 | tr -d '\n' > "$SECRETS/$f.new"; else random > "$SECRETS/$f.new"; fi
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
    local version; version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$SRC/backend/fleet/__init__.py")
    [[ -n $version ]] || die "Can't read the version"
    printf '# Written by install.sh\nFLEET_ADDRESS=%s\nFLEET_VERSION=%s\nFLEET_DIR=%s\n' "$ADDRESS" "$version" "$DIR" > "$ENV_FILE.new"
    mv "$ENV_FILE.new" "$ENV_FILE"; export FLEET_DIR=$DIR
}

show_setup_code() {
    local code; code=$(fleet setup-code 2>/dev/null) || return 1
    printf '\n  Setup code: %s\n  It makes the first admin and works for 24 hours. New one: sudo ./install.sh setup-code\n' "$code"
}

cmd_install() {
    local update=false; installed && update=true
    say "PatFixIt Fleet $([[ $update == true ]] && echo update || echo installation)"
    check_system
    choose_address
    say "Will use: https://$ADDRESS:$PORT, files in $DIR, one Docker project named patfixit-fleet"
    say "Will not change: firewall, SSH, router, or any other container"
    ask "Continue?"
    install_docker
    check_port
    if [[ $update == true ]]; then
        local new=$ADDRESS; load
        if running db; then cmd_backup; else say "Fleet is not running, so there is no backup before this update."; fi
        ADDRESS=$new
    fi
    make_secrets; make_cert; write_env
    run "Checking the configuration" compose config --quiet
    run "Building Fleet (a few minutes the first time)" compose build --pull
    # Recreated each time, so that new certificates are used as well.
    run "Starting Fleet" compose up -d --wait --wait-timeout 180 --force-recreate app
    curl -fsS --max-time 10 --cacert "$DIR/ca.crt" "https://$ADDRESS:$PORT/healthz" >> "$LOG" 2>&1 || die "Fleet runs but doesn't answer on https://$ADDRESS:$PORT. See: sudo ./install.sh logs"
    say "Fleet answers on https://$ADDRESS:$PORT"
    show_setup_code || true  # there is an admin already
    printf '\n  Open:        https://%s:%s\n  Certificate: %s (trust it on your devices, see the README)\n' "$ADDRESS" "$PORT" "$DIR/ca.crt"
}

cmd_status() {
    need_install
    compose ps --format 'table {{.Service}}\t{{.Status}}'
    say "Address:     https://$ADDRESS:$PORT"
    say "Certificate: until $(openssl x509 -in "$SECRETS/tls.crt" -noout -enddate | cut -d= -f2)"
    say "Last backup: $(find "$BACKUPS" -name '*.dump' -printf '%f\n' | sort | tail -1 | grep . || echo none)"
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
    mv "$f.part" "$f"; (cd "$BACKUPS" && sha256sum "$(basename "$f")" > "$(basename "$f").sha256")
    say "Backup: $f"
    say "Copy it to another machine. Keep $SECRETS/master_key somewhere else: without it, one-time codes can't be read."
}

cmd_restore() {
    local f=${1:-}; [[ -n $f ]] || { echo "Usage: sudo ./install.sh restore FILE" >&2; exit 2; }
    need_install
    [[ -r $f ]] || die "Can't read $f"
    [[ -r $f.sha256 ]] || die "$f.sha256 is missing, so the backup can't be checked"
    (cd "$(dirname "$f")" && sha256sum -c --quiet "$(basename "$f").sha256") >/dev/null 2>&1 || die "The checksum is wrong: this backup is damaged"
    [[ $f == *-"$(key_id)".dump ]] || die "This backup belongs to another master key. Put the right one in $SECRETS/master_key first."
    compose exec -T db pg_restore --list < "$f" >/dev/null 2>> "$LOG" || die "The backup is not readable"
    say "This replaces all accounts, settings and the audit log with the state in $(basename "$f")."
    ask "Make a backup of the current state and then restore?"
    cmd_backup
    run "Stopping Fleet" compose stop app
    if ! compose exec -T db pg_restore -U fleet -d fleet --clean --if-exists --no-owner --single-transaction --exit-on-error < "$f" >> "$LOG" 2>&1; then
        compose start app >> "$LOG" 2>&1 || true
        die "The restore failed and changed nothing. See $LOG"
    fi
    run "Starting Fleet" compose up -d --wait --wait-timeout 180
    say "Restored $(basename "$f")"
}

cmd_uninstall() {
    need_install
    if [[ $DELETE_DATA == true ]]; then
        say "This deletes the database, all backups in $BACKUPS, the keys and certificates. It can't be undone."
        local a=""; read -rp "Type 'delete my data' to go on: " a || true
        [[ $a == "delete my data" ]] || { say "Stopped. Nothing was deleted."; exit 3; }
        run "Removing Fleet and its data" compose down --volumes --remove-orphans
        rm -rf -- "${DIR:?}/secrets" "${DIR:?}/backups" "$DIR/ca.crt" "$ENV_FILE"; rmdir "$DIR" 2>/dev/null || true
        say "Fleet and its data are gone. Docker itself was not touched."
    else
        ask "Stop and remove Fleet? Its data stays."
        run "Removing Fleet" compose down --remove-orphans
        say "Fleet is removed. Its data stays in $DIR and in the Docker volume patfixit-fleet_db."
        say "To start it again: sudo ./install.sh install"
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
  sudo ./install.sh status               is it running, certificate, last backup, audit log check
  sudo ./install.sh logs                 last messages of the server
  sudo ./install.sh setup-code           new code for making the first admin
  sudo ./install.sh reset-user NAME      new password when someone is locked out
  sudo ./install.sh backup               back up the database now
  sudo ./install.sh restore FILE         put a backup back
  sudo ./install.sh uninstall            remove Fleet, keep its data

Options:
  --address IP       address to listen on (default: this server's own)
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
            --delete-data) DELETE_DATA=true ;;
            --address) ADDRESS=${2:-}; [[ -n $ADDRESS ]] || { echo "--address needs an address" >&2; exit 2; }; shift ;;
            -*) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
            *) if [[ -z $cmd ]]; then cmd=$1; else args+=("$1"); fi ;;
        esac
        shift
    done
    case $cmd in ""|help) usage; exit 0 ;; install|update|status|logs|setup-code|reset-user|backup|restore|uninstall) ;; *) echo "Unknown command: $cmd" >&2; usage >&2; exit 2 ;; esac
    [[ $EUID -eq 0 ]] || { echo "Run this with sudo." >&2; exit 1; }
    [[ $DIR == /* && $DIR != / && $DIR != *[[:space:]]* ]] || { echo "FLEET_DIR must be a full path without spaces" >&2; exit 2; }
    touch "$LOG"; chmod 600 "$LOG"
    exec 9> /run/lock/patfixit-fleet.lock; flock -n 9 || die "Another install.sh is running"
    case $cmd in
        install|update) cmd_install ;;
        status) cmd_status ;;
        logs) need_install; compose logs --tail 100 app ;;
        setup-code) need_install; show_setup_code || die "Fleet has an admin already. Locked out? sudo ./install.sh reset-user NAME" ;;
        reset-user) cmd_reset_user "${args[0]:-}" ;;
        backup) cmd_backup ;;
        restore) cmd_restore "${args[0]:-}" ;;
        uninstall) cmd_uninstall ;;
    esac
}
main "$@"
