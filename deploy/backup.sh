#!/usr/bin/env bash
# Fleet's nightly backup. './install.sh schedule on' copies it to /opt/patfixit-fleet/backup/run and starts it by a timer.
# It backs up, reads the backup back into a database of its own, sends a copy away, and tells Fleet how it went.
set -euo pipefail
umask 077

DIR=${FLEET_DIR:-/opt/patfixit-fleet}
BACKUPS=$DIR/backups
CONF=$DIR/backup
LOG=/var/log/patfixit-fleet.log
KEEP=14  # automatic ones. Backups made by hand or by an update are never deleted
DB=""; COPIED=false

say() { printf '%s\n' "$*"; printf '%s backup: %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }
psql() { docker exec -i "$DB" psql -U fleet -v ON_ERROR_STOP=1 -qAt "$@" 2>> "$LOG"; }
sql() { psql -d postgres -c "$1" < /dev/null; }

note() {  # note OK TEXT -> Fleet shows it. After a failure the time of the last good backup stays
    [[ -n $DB ]] || return 0
    psql -d fleet -v ok="$1" -v text="$2" -v copied="$COPIED" > /dev/null <<'SQL'
INSERT INTO settings (key, value) VALUES ('backup', jsonb_build_object('ok', :'ok'::boolean, 'text', :'text',
    'copied', :'copied'::boolean, 'at', now(), 'good_at', CASE WHEN :'ok'::boolean THEN now() END))
ON CONFLICT (key) DO UPDATE SET value = excluded.value || CASE WHEN :'ok'::boolean THEN '{}'::jsonb
    ELSE jsonb_build_object('good_at', settings.value->'good_at') END;
SQL
}
stop() { say "ERROR: $1"; note false "$1" || say "ERROR: Fleet could not be told"; exit 1; }

send() {  # one file with the backup and its checksum. The other side answers with the checksum of what it wrote
    local target port=22 f=$1 mine theirs
    target=$(< "$CONF/target"); if [[ $target == *:* ]]; then port=${target##*:}; target=${target%:*}; fi
    mine=$(tar -C "$BACKUPS" -c "$f" "$f.sha256" | sha256sum) || return 1
    theirs=$(tar -C "$BACKUPS" -c "$f" "$f.sha256" | ssh -F /dev/null -i "$CONF/key" -p "$port" -o IdentitiesOnly=yes \
        -o BatchMode=yes -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$CONF/known_hosts" -o ConnectTimeout=20 \
        -o ServerAliveInterval=15 -- "$target" fleet-backup 2>> "$LOG") || return 1
    [[ $mine == "$theirs" ]]
}

exec 9> /run/lock/patfixit-fleet.lock
flock -w 1800 9 || { say "ERROR: an update or restore is running for half an hour"; exit 1; }
DB=$(docker ps -q --filter label=com.docker.compose.project=patfixit-fleet --filter label=com.docker.compose.service=db | head -1)
[[ -n $DB ]] || stop "Fleet's database is not running"

key=$(sha256sum "$DIR/secrets/master_key" | cut -c1-16)
file=fleet-$(date +%Y%m%d-%H%M%S)-auto-$key.dump
part=$BACKUPS/$file.part
trap 'rm -f -- "${part:?}"' EXIT
docker exec "$DB" pg_dump -U fleet -d fleet -Fc > "$part" 2>> "$LOG" || stop "The backup failed"

# A backup that nobody ever read back is only a hope.
drill() {
    sql "DROP DATABASE IF EXISTS fleet_drill" && sql "CREATE DATABASE fleet_drill TEMPLATE template0" &&
        docker exec -i "$DB" pg_restore -U fleet -d fleet_drill --no-owner --no-privileges --single-transaction --exit-on-error < "$part" >> "$LOG" 2>&1 &&
        [[ $(psql -d fleet_drill -c "SELECT count(*) FROM alembic_version WHERE (SELECT count(*) FROM users) >= 0" < /dev/null) == 1 ]]
}
good=true; drill || good=false
sql "DROP DATABASE IF EXISTS fleet_drill" || true
[[ $good == true ]] || stop "The restore test failed. The backup can't be used"

mv -- "$part" "$BACKUPS/$file"
(cd "$BACKUPS" && sha256sum "$file" > "$file.sha256")
find "$BACKUPS" -maxdepth 1 -name 'fleet-*-auto-*.dump' -printf '%f\n' | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
    rm -f -- "${BACKUPS:?}/${old:?}" "${BACKUPS:?}/${old:?}.sha256"
done

if [[ -s $CONF/target ]]; then
    send "$file" || stop "The copy to $(< "$CONF/target") failed. The backup is on this server only"
    COPIED=true
fi
note true "" || { say "ERROR: Fleet could not be told"; exit 1; }
if [[ $COPIED == true ]]; then say "$file, restore test passed, copied to $(< "$CONF/target")"
else say "$file, restore test passed"; fi
