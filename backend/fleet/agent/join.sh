#!/bin/bash
# Connects this server to PatFixIt Fleet at https://@ADDRESS@:7777. Fleet can then read its state, and nothing else.
# Undo with: sudo /usr/local/lib/patfixit-fleet/remove
set -euo pipefail
umask 022

FLEET=@ADDRESS@
PIN='@PIN@'
ACCOUNT=patfixit-fleet
LIB=/usr/local/lib/patfixit-fleet
HOME_DIR=/var/lib/patfixit-fleet
SUDOERS=/etc/sudoers.d/patfixit-fleet
work=""

die() { echo "ERROR: $*" >&2; exit 1; }

main() {
    [[ $EUID -eq 0 ]] || die "Run this with sudo."
    local c; for c in python3 curl sshd useradd; do
        PATH=$PATH:/usr/sbin:/sbin command -v "$c" >/dev/null || die "$c is missing. On Ubuntu and Debian: apt install python3 curl openssh-server"
    done
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9 or later is needed"
    local config port key="" kind self code
    config=$(/usr/sbin/sshd -T 2>/dev/null) || die "sshd -T fails. Check the SSH server's settings."
    port=$(awk '$1=="port"{print $2; exit}' <<< "$config")
    [[ $(awk '$1=="pubkeyauthentication"{print $2}' <<< "$config") == yes ]] || die "This SSH server refuses keys (PubkeyAuthentication)."
    if grep -qE '^(allowusers|allowgroups) ' <<< "$config"; then
        echo "Note: this SSH server allows only some users. Add $ACCOUNT to AllowUsers or AllowGroups, otherwise Fleet can't log in."
    fi
    for kind in ed25519 ecdsa; do
        [[ -r /etc/ssh/ssh_host_${kind}_key.pub ]] && { key=$(cut -d' ' -f1,2 "/etc/ssh/ssh_host_${kind}_key.pub"); break; }
    done
    [[ -n $key ]] || die "No ed25519 or ecdsa SSH host key found. Make one with: ssh-keygen -A"
    self=$(ip -4 route get "$FLEET" | sed -n 's/.* src \([0-9.]*\).*/\1/p')
    [[ -n $self ]] || die "Can't find this server's own address"

    cat <<TXT
This connects $(hostname) ($self) to PatFixIt Fleet at https://$FLEET:7777

It adds:
  - the user $ACCOUNT, without a password. Its SSH key works from Fleet only and can't open a shell
  - $LIB: a program that prints load, memory, disk, services and containers
  - $SUDOERS: lets that user list containers through this program, because Docker answers only root
It changes no SSH settings, firewall or containers.

TXT
    read -rp "Join code from Fleet (Enter to stop): " code < /dev/tty || true
    [[ -n $code ]] || { echo "Stopped. Nothing was changed."; exit 3; }

    local answer pub; work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
    # Through a file, so the code never shows in the process list.
    CODE=$code KEY=$key SELF=$self PORT=$port python3 -c '
import json, os
e = os.environ
print(json.dumps({"code": e["CODE"], "hostname": os.uname().nodename, "address": e["SELF"], "port": int(e["PORT"]), "host_key": e["KEY"]}))' > "$work/request"
    answer=$(curl -sS --max-time 20 -k --pinnedpubkey "$PIN" -H 'X-Fleet: 1' -H 'Content-Type: application/json' \
        --data-binary @"$work/request" "https://$FLEET:7777/api/v1/join") || die "Fleet doesn't answer on https://$FLEET:7777"
    pub=$(python3 -c '
import json, re, sys
a = json.loads(sys.argv[1])
if "key" not in a: sys.exit(a.get("message", "Fleet refused this."))
if not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/=]{60,80}", a["key"]): sys.exit("Fleet sent a strange key.")
print(a["key"])' "$answer") || die "Not connected."

    install -d -o root -g root -m 755 "$LIB"
    cat > "$LIB/collect.new" <<'COLLECT'
@COLLECT@
COLLECT
    cat > "$LIB/gate.new" <<GATE
#!/bin/sh
# The only thing Fleet's SSH key can start. Two fixed words; anything else gives the same as "host".
# Only the container list needs root, because Docker answers nobody else.
[ "\$SSH_ORIGINAL_COMMAND" = containers ] || exec $LIB/collect host
command -v sudo >/dev/null && exec sudo -n $LIB/collect containers
exec $LIB/collect containers
GATE
    cat > "$LIB/remove.new" <<REMOVE
#!/bin/bash
# Disconnects this server from PatFixIt Fleet and removes everything that join.sh added.
[[ \$EUID -eq 0 ]] || { echo "Run this with sudo." >&2; exit 1; }
rm -f $SUDOERS
pkill -KILL -u $ACCOUNT 2>/dev/null
userdel $ACCOUNT 2>/dev/null
rm -rf $HOME_DIR $LIB
echo "Removed. Also remove this server on the Fleet page."
REMOVE
    local f; for f in collect gate remove; do chmod 755 "$LIB/$f.new"; mv "$LIB/$f.new" "$LIB/$f"; done

    # '*' means: no password can ever match. The account isn't locked, so its key works.
    id "$ACCOUNT" >/dev/null 2>&1 || /usr/sbin/useradd --system --no-create-home --home-dir "$HOME_DIR" --shell /bin/sh --password '*' "$ACCOUNT"
    # Root owns the key file, so the account can't change what its key may do.
    install -d -o root -g root -m 755 "$HOME_DIR" "$HOME_DIR/.ssh"
    local from="from=\"$FLEET\","
    [[ $self == "$FLEET" ]] && from=""   # Fleet's own server sees Docker's inner address instead
    printf '%srestrict,command="%s/gate" %s patfixit-fleet\n' "$from" "$LIB" "$pub" > "$HOME_DIR/.ssh/authorized_keys"
    chmod 644 "$HOME_DIR/.ssh/authorized_keys"
    if command -v visudo >/dev/null; then
        printf '%s ALL=(root) NOPASSWD: %s/collect containers\n' "$ACCOUNT" "$LIB" > "$work/rule"
        # This runs twice a minute. Where sudo can, keep it out of the system log.
        { printf 'Defaults:%s !log_allowed, !pam_session\n' "$ACCOUNT"; cat "$work/rule"; } > "$work/sudoers"
        visudo -cqf "$work/sudoers" >/dev/null 2>&1 || cp "$work/rule" "$work/sudoers"
        visudo -cqf "$work/sudoers" >/dev/null || die "The sudo rule is not valid here"
        install -o root -g root -m 440 "$work/sudoers" "$SUDOERS"
    else
        echo "Note: sudo is missing, so Fleet can't see containers on this server."
    fi
    [[ $("$LIB/collect" host) == '{'* ]] || die "The program for reading the state doesn't work here"
    echo
    echo "Done. Now approve $(hostname) on the Fleet page, under Servers."
    echo "SSH fingerprint: $(ssh-keygen -lf - <<< "$key" | cut -d' ' -f2)"
}
main "$@"
