#!/usr/bin/env bash
# Tests install.sh on a THROWAWAY Ubuntu 22.04, 24.04 or 26.04 machine. It installs and deletes Fleet with all its data.
# Used by CI. Needs sudo, python3-venv and Google Chrome.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ ${CI:-} == true ]] || { echo "This deletes Fleet and its data. To run it on a test machine: CI=true $0" >&2; exit 2; }

DIR=/opt/patfixit-fleet
step() { printf '\n=== %s\n' "$*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
refuses() { if "$@" > /tmp/out 2>&1; then cat /tmp/out; fail "this should have been refused: $*"; fi; }
sums() { sudo sh -c "sha256sum $DIR/ca.crt $DIR/secrets/*"; }

step "Refused before anything is changed"
refuses sudo ./install.sh install --yes --address 8.8.8.8
refuses sudo ./install.sh install --yes --address 192.168.255.254

for name in "" fleet https://fleet.example.com fleet.example.com:7777 192.0.2.10 '*.example.com' 'a.example.com,evil.example'; do
    refuses sudo ./install.sh install --yes --hostname "$name"
done

step "A no stops it"
code=0; echo n | sudo ./install.sh install || code=$?
[[ $code == 3 ]] || fail "exit code $code instead of 3"
[[ ! -e $DIR ]] || fail "$DIR exists after a no"

step "Install"
ufw_before=$(sudo ufw status 2>&1 || true)
sudo ./install.sh install --yes | tee /tmp/install.txt
setup=$(sed -n 's/^ *Setup code: //p' /tmp/install.txt); [[ -n $setup ]] || fail "no setup code"
ip=$(sudo sed -n 's/^FLEET_ADDRESS=//p' $DIR/fleet.env); url=https://$ip:7777
sudo cp $DIR/ca.crt /tmp/ca.crt; sudo chmod 644 /tmp/ca.crt
curl -fsS --cacert /tmp/ca.crt "$url/healthz"; echo
sudo grep -qF "$setup" /var/log/patfixit-fleet.log && fail "the setup code is in the log"
[[ $(sudo ss -Hltn 'sport = :7777' | awk '{print $4}') == "$ip:7777" ]] || fail "listens on more than $ip"
[[ -z $(sudo ss -Hltn 'sport = :5432') ]] || fail "the database is reachable"
inspect=$(sudo docker inspect patfixit-fleet-app-1 patfixit-fleet-db-1)
for f in db_password app_db_password master_key; do if [[ $inspect == *"$(sudo cat $DIR/secrets/$f)"* ]]; then fail "$f shows in docker inspect"; fi; done
[[ $(sudo docker exec patfixit-fleet-app-1 id -u) == 10001 ]] || fail "the app runs as another user"
sudo docker exec patfixit-fleet-app-1 test ! -e /run/secrets/db_password || fail "the app has the password of the database's owner"
sudo -u nobody ls $DIR/secrets 2>/dev/null && fail "other users can read the secrets"

step "Use it in a browser"
python3 -m venv /tmp/e2e && /tmp/e2e/bin/pip install -q playwright pyotp pexpect
sudo systemctl start ssh
# An app outside Docker, which Fleet has to find by itself
printf '%s\n' '[Unit]' 'Description=An app outside Docker' '[Service]' 'ExecStart=/usr/bin/python3 -u -m http.server 8099 --directory /var/empty' \
    | sudo tee /etc/systemd/system/fleet-test-app.service > /dev/null
sudo mkdir -p /var/empty; sudo systemctl daemon-reload; sudo systemctl start fleet-test-app
mkdir -p /tmp/shots; /tmp/e2e/bin/python web/e2e.py "$url" "$setup" /tmp/shots --join --docker

step "What Fleet can do on a server"
gate() { sudo -u patfixit-fleet env SSH_ORIGINAL_COMMAND="$1" /usr/local/lib/patfixit-fleet/gate; }
[[ $(gate 'id; cat /etc/shadow') == '{"v"'*'"hostname"'* ]] || fail "the gate runs something else"
[[ $(gate containers) == *patfixit-fleet-app-1* ]] || fail "no containers"
[[ $(gate containers) != *POSTGRES* ]] || fail "environment variables are shown"
refuses sudo -u patfixit-fleet sudo -n /usr/local/lib/patfixit-fleet/collect host
refuses sudo -u patfixit-fleet sudo -n /bin/sh -c id
[[ $(sudo stat -c '%U %a' /usr/local/lib/patfixit-fleet/{act,patfixit.sh,engine.json} | sort -u) == $'root 644\nroot 755' ]] || fail "someone else can change the programs"
refuses sudo -u patfixit-fleet sudo -n /usr/local/lib/patfixit-fleet/act extra
refuses sudo -u patfixit-fleet sudo -n /usr/local/lib/patfixit-fleet/patfixit.sh version
ask() { sudo -u patfixit-fleet env SSH_ORIGINAL_COMMAND=act /usr/local/lib/patfixit-fleet/gate <<< "$1"; }
id32=$(openssl rand -hex 16)
[[ $(ask "{\"do\":\"start\",\"op\":\"$id32\",\"action\":\"shell\",\"target\":\"id\"}") == *error* ]] || fail "an unknown action was taken"
[[ $(ask "{\"do\":\"start\",\"op\":\"$id32\",\"action\":\"container.stop\",\"target\":\"patfixit-fleet-db-1\"}") == *"Fleet itself"* ]] || fail "Fleet can stop itself"
[[ $(ask '{"do":"view","name":"docker.inspect","target":"patfixit-fleet-db-1","lines":1}') != *POSTGRES* ]] || fail "a view shows environment variables"
[[ $(ask '{"do":"view","name":"shell","target":"id","lines":1}') == *error* ]] || fail "an unknown view was taken"
[[ $(ask "{\"do\":\"start\",\"op\":\"$id32\",\"action\":\"service.stop\",\"target\":\"ssh.service\"}") == *"needs this service"* ]] || fail "Fleet can cut itself off"
[[ $(ask '{"do":"apps"}') == *'"engine": "PatFixIt '*jellyfin* ]] || fail "no app catalog"
refuses sudo -u patfixit-fleet tee -a /var/lib/patfixit-fleet/.ssh/authorized_keys < /dev/null

step "Back up, change, restore"
# A backup must also work when one from the same second exists already.
key=$(sudo sha256sum $DIR/secrets/master_key | cut -c1-16)
taken=(); for s in 0 1 2 3 4; do taken+=("$DIR/backups/fleet-$(date -d "+$s sec" +%Y%m%d-%H%M%S)-$key.dump"); done
sudo touch "${taken[@]}"; sudo ./install.sh backup; sudo rm -f "${taken[@]}"
sudo ./install.sh backup
dump=$(sudo find $DIR/backups -name '*.dump' | sort | tail -1)
sql() { sudo docker exec patfixit-fleet-db-1 psql -U fleet -d fleet -Atc "$1"; }
before=$(sql "SELECT count(*) FROM users")
sql "INSERT INTO users (username, password_hash, role, status, totp_confirmed, totp_last_step) VALUES ('extra','x','viewer','pending',false,0)" > /dev/null
sudo cp "$dump" /tmp/bad.dump; sudo cp "$dump.sha256" /tmp/bad.dump.sha256
refuses sudo ./install.sh restore --yes /tmp/bad.dump
sudo ./install.sh restore --yes "$dump"
[[ $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "the restore did not bring back the old state"

step "Run the installer again: keeps keys and data, makes a backup first"
old=$(sums); backups=$(sudo find $DIR/backups -name '*.dump' | wc -l)
sudo ./install.sh install --yes | tee /tmp/again.txt
[[ $(sums) == "$old" ]] || fail "keys or certificates changed"
[[ $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "accounts are gone"
(( $(sudo find $DIR/backups -name '*.dump' | wc -l) == backups + 1 )) || fail "no backup before the update"
grep -q "Setup code" /tmp/again.txt && fail "a setup code although there is an admin"

step "An installation from before the images were pinned gets the pinned database image, and keeps its data"
dbimage() { sudo docker inspect -f '{{.Config.Image}}' patfixit-fleet-db-1; }
cp deploy/docker-compose.yml /tmp/compose.yml
sed -i 's/\(image: postgres:17-alpine\)@sha256:[0-9a-f]*/\1/' deploy/docker-compose.yml
sudo ./install.sh install --yes > /dev/null
[[ $(dbimage) == postgres:17-alpine ]] || fail "the test did not start from the old image"
cp /tmp/compose.yml deploy/docker-compose.yml
sudo ./install.sh install --yes > /dev/null
[[ $(dbimage) == *@sha256:* ]] || fail "the database does not run the pinned image"
[[ $(sql "SELECT count(*) FROM users") == "$before" && $(sums) == "$old" ]] || fail "accounts or keys changed"

step "A hostname for a reverse proxy: updates keep it, none removes it"
answer() { curl -sS -o /dev/null -w '%{http_code}' --max-time 10 --cacert /tmp/ca.crt -H "Host: $1" "$url/readyz"; }
[[ $(answer fleet.example.com) == 421 ]] || fail "answers to a name nobody chose"
sudo ./install.sh install --yes --hostname Fleet.Example.com
[[ $(answer fleet.example.com) == 200 && $(answer "$ip:7777") == 200 && $(answer evil.example) == 421 ]] || fail "wrong names are answered"
[[ $(sudo ./install.sh status) == *fleet.example.com* ]] || fail "status doesn't show the name"
sudo ./install.sh install --yes > /dev/null
[[ $(answer fleet.example.com) == 200 ]] || fail "an update lost the name"
sudo ./install.sh install --yes --hostname none > /dev/null
[[ $(answer fleet.example.com) == 421 && $(answer "$ip:7777") == 200 ]] || fail "the name was not removed"
[[ $(sums) == "$old" ]] || fail "keys or certificates changed"

step "Restore a backup from before a change of the database"
dc() { sudo docker compose --env-file $DIR/fleet.env -f deploy/docker-compose.yml "$@"; }
image() { sudo docker inspect -f '{{.Image}}' patfixit-fleet-app-1; }
databases() { sql "SELECT string_agg(datname, ' ' ORDER BY datname) FROM pg_database WHERE datname LIKE 'fleet%'"; }
version=$(sql "SELECT version_num FROM alembic_version")
dc stop app; dc run --rm -T --no-deps migrate alembic downgrade -1
older=$(sql "SELECT version_num FROM alembic_version"); [[ $older != "$version" ]] || fail "the database is not older"
sudo ./install.sh backup; old_dump=$(sudo find $DIR/backups -name '*.dump' | sort | tail -1)
dc up -d --wait app
[[ $(sql "SELECT version_num FROM alembic_version") == "$version" ]] || fail "the database was not updated"
sudo ./install.sh restore --yes "$old_dump"
[[ $(sql "SELECT version_num FROM alembic_version") == "$version" ]] || fail "the restored database is too old"
[[ $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "accounts are gone after restoring an older backup"
curl -fsS --cacert /tmp/ca.crt "$url/readyz"; echo

step "A backup from a newer version is refused, and Fleet goes on"
sql "UPDATE alembic_version SET version_num = '9999'" > /dev/null
sleep 1; sudo ./install.sh backup; newer=$(sudo find $DIR/backups -name '*.dump' | sort | tail -1)
sql "UPDATE alembic_version SET version_num = '$version'" > /dev/null
started=$(sudo docker inspect -f '{{.State.StartedAt}}' patfixit-fleet-app-1)
refuses sudo ./install.sh restore --yes "$newer"; grep -qi "newer version" /tmp/out || fail "no reason given"
[[ $(sudo docker inspect -f '{{.State.StartedAt}}' patfixit-fleet-app-1) == "$started" ]] || fail "Fleet was stopped for a backup that can't be used"
sudo rm -f "$newer" "$newer.sha256"

step "An update without the address changes nothing"
container=$(sudo docker inspect -f '{{.Id}}' patfixit-fleet-app-1); old=$(sums)
sudo sed -i 's/^FLEET_ADDRESS=.*/FLEET_ADDRESS=192.168.255.254/' $DIR/fleet.env
refuses sudo ./install.sh install --yes; grep -q "192.168.255.254" /tmp/out || fail "the address is not named"
sudo sed -i "s/^FLEET_ADDRESS=.*/FLEET_ADDRESS=$ip/" $DIR/fleet.env
[[ $(sudo docker inspect -f '{{.Id}} {{.State.Running}}' patfixit-fleet-app-1) == "$container true" ]] || fail "the running Fleet was touched"
[[ $(sums) == "$old" ]] || fail "keys or certificates changed"

goes_back() {  # goes_back WHAT -> the update fails, and the version from before runs with its data
    local was; was=$(image); users=$(sql "SELECT count(*) FROM users")
    refuses sudo ./install.sh install --yes; cat /tmp/out
    [[ $(image) == "$was" ]] || fail "$1: another version runs now"
    [[ $(sql "SELECT version_num FROM alembic_version") == "$version" ]] || fail "$1: the database is still the new one"
    [[ -z $(sql "SELECT to_regclass('half_done')") ]] || fail "$1: changes of the new version stayed"
    [[ $(sql "SELECT count(*) FROM users") == "$users" ]] || fail "$1: accounts are gone"
    [[ $(sums) == "$old" ]] || fail "$1: keys or certificates changed"
    curl -fsS --max-time 10 --cacert /tmp/ca.crt "$url/readyz" || fail "$1: Fleet doesn't answer"; echo
}
bad=backend/migrations/versions/9999_test.py
migration() { printf '%s\n' 'from alembic import op' '' 'revision = "9999"' "down_revision = \"$version\"" '' '' 'def upgrade() -> None:' "    $1" '' '' 'def downgrade() -> None:' '    pass' > $bad; }

step "An update whose database change fails goes back"
migration 'raise RuntimeError("test")'
goes_back "database change"

step "An update that changes the database and then doesn't start goes back"
migration 'op.execute("CREATE TABLE half_done (x int)")'
cp backend/fleet/main.py /tmp/main.py; echo 'raise RuntimeError("test")' >> backend/fleet/main.py
goes_back "start"
cp /tmp/main.py backend/fleet/main.py; rm $bad

step "An update that was cut off goes back at the next run"
sudo docker stop patfixit-fleet-app-1 > /dev/null
sudo docker exec patfixit-fleet-db-1 psql -U fleet -d postgres -qc "CREATE DATABASE fleet_before TEMPLATE fleet"
sql "CREATE TABLE half_done (x int)" > /dev/null
sudo ./install.sh install --yes
[[ -z $(sql "SELECT to_regclass('half_done')") ]] || fail "the half-changed database is still used"

step "The next good update works, and going to a backup with it"
sudo ./install.sh install --yes > /dev/null
[[ $(databases) == "fleet" ]] || fail "databases were left: $(databases)"
sql "INSERT INTO users (username, password_hash, role, status, totp_confirmed, totp_last_step) VALUES ('extra','x','viewer','pending',false,0)" > /dev/null
sudo ./install.sh install --yes --restore "$old_dump"
[[ $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "the backup was not used"
[[ $(sums) == "$old" ]] || fail "keys or certificates changed"

step "From before the app had a database user of its own: a failed update goes back, and a good one works"
previous=be4dd26cb01fe053608f3b1ce6eb205ae2554ebe  # main before that change
git fetch -q --depth=1 origin $previous; rm -rf /tmp/previous; mkdir /tmp/previous; git archive $previous | tar -x -C /tmp/previous
login() {  # the database user of the running app
    curl -fsS --max-time 10 --cacert /tmp/ca.crt "$url/readyz" > /dev/null || fail "Fleet doesn't answer"
    sql "SELECT string_agg(DISTINCT usename, ',') FROM pg_stat_activity WHERE datname = 'fleet' AND application_name <> 'psql'"
}
# The older version doesn't know a newer database: it gives up, and the running version stays, with its data.
new=$(sql "SELECT version_num FROM alembic_version")
older_head=$(find /tmp/previous/backend/migrations/versions -name '[0-9]*.py' -printf '%f\n' | sort | tail -1); older_head=${older_head%%_*}
if [[ $older_head != "$new" ]]; then
    refuses sudo /tmp/previous/install.sh install --yes
    curl -fsS --max-time 10 --cacert /tmp/ca.crt "$url/readyz" > /dev/null || fail "Fleet doesn't answer"
    [[ $(sql "SELECT version_num FROM alembic_version") == "$new" && $(sql "SELECT count(*) FROM users") == "$before" ]] ||
        fail "the older version changed the database"
    sudo ./install.sh install --yes > /dev/null
    dc stop app; dc run --rm -T --no-deps migrate alembic downgrade "$older_head"  # as it was in that time
fi
sudo /tmp/previous/install.sh install --yes > /dev/null
[[ $(login) == fleet ]] || fail "the test did not start from the old version"
cp backend/fleet/main.py /tmp/main.py; echo 'raise RuntimeError("test")' >> backend/fleet/main.py
refuses sudo ./install.sh install --yes; cp /tmp/main.py backend/fleet/main.py
[[ $(login) == fleet && $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "the old version does not run again"
sudo ./install.sh install --yes > /dev/null
[[ $(login) == fleet_app && $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "the app has no user of its own"
[[ $(sql "SELECT has_table_privilege('fleet_app', 'audit_log', 'UPDATE') OR has_table_privilege('fleet_app', 'audit_log', 'DELETE')") == f ]] ||
    fail "the app can change the audit log"

step "Upgrade to the newest version, and roll it back"
# A folder and a remote of their own, because CI has only one commit
git init -q --bare -b main /tmp/origin.git; mkdir /tmp/fleet; git archive HEAD | tar -x -C /tmp/fleet
up() { git -C /tmp/fleet -c user.name=test -c user.email=test@example.com "$@"; }
up init -q -b main; up remote add origin /tmp/origin.git; up add -A; up commit -qm first; up push -q origin main
first=$(up rev-parse HEAD); runs() { sudo sed -n 's/^FLEET_COMMIT=//p' $DIR/fleet.env; }
sudo /tmp/fleet/install.sh install --yes > /dev/null
[[ $(runs) == "$first" ]] || fail "the installed commit is not known"
refuses sudo /tmp/fleet/install.sh rollback --yes
[[ $(sudo /tmp/fleet/install.sh upgrade --yes) == *"up to date"* ]] || fail "sees an update that isn't there"
sudo /tmp/fleet/install.sh upgrade --yes --hostname fleet.example.com > /dev/null
[[ $(answer fleet.example.com) == 200 && $(runs) == "$first" ]] || fail "an upgrade without a new version lost the name"
sudo /tmp/fleet/install.sh upgrade --yes --hostname none > /dev/null
[[ $(answer fleet.example.com) == 421 ]] || fail "an upgrade without a new version did not remove the name"
echo "# newer" >> /tmp/fleet/backend/fleet/__init__.py; up commit -qam second; up push -q origin main; second=$(up rev-parse HEAD)
up checkout -q --detach "$first"  # as after looking at an old version
sudo /tmp/fleet/install.sh upgrade --check | tee /tmp/out
grep -q second /tmp/out || fail "the new version is not shown"
[[ $(up rev-parse HEAD) == "$first" && $(runs) == "$first" ]] || fail "--check changed something"
code=0; echo n | sudo /tmp/fleet/install.sh upgrade || code=$?
[[ $code == 3 && $(up rev-parse HEAD) == "$first" ]] || fail "a no to the upgrade changed something"
echo "# mine" >> /tmp/fleet/README.md
refuses sudo /tmp/fleet/install.sh upgrade --yes; grep -q README.md /tmp/out || fail "the changed file is not named"
up checkout -q -- README.md
sudo /tmp/fleet/install.sh upgrade --yes
[[ $(runs) == "$second" && $(up symbolic-ref --short HEAD) == main ]] || fail "the upgrade did not install the newest version"
[[ -z $(find /tmp/fleet ! -user "$(id -un)") ]] || fail "root left files in the folder"
[[ $(sums) == "$old" && $(databases) == "fleet" ]] || fail "keys or databases changed"
sql "INSERT INTO users (username, password_hash, role, status, totp_confirmed, totp_last_step) VALUES ('extra','x','viewer','pending',false,0)" > /dev/null
refuses sudo /tmp/fleet/install.sh restore --yes $DIR/backups/FILE.dump; grep -q "backups/fleet-" /tmp/out || fail "the backups are not listed"
last=$(sudo sed -n 's/^BACKUP=//p' $DIR/last-update); sudo cp "$last" /tmp/good.dump; echo x | sudo tee -a "$last" > /dev/null
refuses sudo /tmp/fleet/install.sh rollback --yes  # a damaged backup
[[ $(up symbolic-ref --short HEAD) == main && $(runs) == "$second" ]] || fail "a rollback that failed left another version in the folder"
sudo cp /tmp/good.dump "$last"
sudo /tmp/fleet/install.sh rollback --yes
[[ $(runs) == "$first" && $(up rev-parse HEAD) == "$first" ]] || fail "the version from before doesn't run"
[[ $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "the data from before is not back"
curl -fsS --max-time 10 --cacert /tmp/ca.crt "$url/readyz"; echo
sudo /tmp/fleet/install.sh upgrade --yes > /dev/null
[[ $(runs) == "$second" ]] || fail "no upgrade after a rollback"

step "A release: upgrade installs it and not what came after it, and rollback goes back"
echo "# released" >> /tmp/fleet/backend/fleet/__init__.py; up commit -qam third; third=$(up rev-parse HEAD)
echo "# not released" >> /tmp/fleet/backend/fleet/__init__.py; up commit -qam fourth
up tag v9.9.9 "$third"; up push -q origin main v9.9.9
sudo /tmp/fleet/install.sh upgrade --yes > /dev/null
[[ $(runs) == "$third" && $(up rev-parse HEAD) == "$third" ]] || fail "the release was not installed"
[[ $(sudo /tmp/fleet/install.sh status) == *"release v9.9.9"* ]] || fail "status doesn't show the release"
sudo /tmp/fleet/install.sh rollback --yes > /dev/null
[[ $(runs) == "$second" ]] || fail "no rollback from a release"
sudo /tmp/fleet/install.sh upgrade --yes > /dev/null
[[ $(runs) == "$third" ]] || fail "no upgrade to the release after a rollback"

step "A backup each night, tested, with a copy on another machine"
me=$(id -un); mkdir -p ~/.ssh; chmod 700 ~/.ssh
refuses sudo ./install.sh backup-target --yes 'x;id@host'
refuses sudo ./install.sh backup-target --yes "$me@192.168.255.254"
sudo ./install.sh backup-target --yes "$me@$ip" | tee /tmp/target.txt
refuses sudo ./install.sh schedule on --yes  # the other machine doesn't know the key yet
sed -n 's/^ *\(restrict,command=.*\)$/\1/p' /tmp/target.txt | grep . >> ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys
sudo ./install.sh schedule on --yes
state() { sql "SELECT value->>'$1' FROM settings WHERE key = 'backup'"; }
[[ $(state ok) == true && $(state copied) == true ]] || fail "the first backup did not work: $(state text)"
[[ $(systemctl is-enabled patfixit-fleet-backup.timer) == enabled ]] || fail "no timer"
[[ $(sudo stat -c '%U %a' $DIR/backup/run $DIR/backup/key | sort -u) == $'root 600\nroot 700' ]] || fail "someone else can change the job or read its key"
[[ $(databases) == "fleet" ]] || fail "the restore test left a database"
copy=$(find ~/fleet-backups -name '*.tar'); [[ -n $copy ]] || fail "no copy"
# The key can only add a file. It can't look, delete or run anything
sudo ssh -i $DIR/backup/key -o UserKnownHostsFile=$DIR/backup/known_hosts -o BatchMode=yes "$me@$ip" 'rm -rf fleet-backups' < /dev/null > /dev/null 2>&1 || true
[[ -s $copy ]] || fail "the key can delete copies"
mkdir /tmp/copy; tar -C /tmp/copy -xf "$copy"; sudo ./install.sh restore --yes /tmp/copy/*.dump
for i in $(seq 16); do sudo touch -d "2020-01-01" "$DIR/backups/fleet-202001$(printf %02d "$i")-000000-auto-$key.dump"; done
manual=$(sudo find $DIR/backups -name '*.dump' ! -name '*-auto-*' | wc -l)
sudo systemctl start patfixit-fleet-backup.service
[[ $(sudo find $DIR/backups -name '*-auto-*.dump' | wc -l) == 14 ]] || fail "old backups are not cleaned up"
[[ $(sudo find $DIR/backups -name '*.dump' ! -name '*-auto-*' | wc -l) == "$manual" ]] || fail "backups made by hand were deleted"
sed -i '/fleet-backups/d' ~/.ssh/authorized_keys
refuses sudo systemctl start patfixit-fleet-backup.service
[[ $(state ok) == false && $(state text) == *copy* ]] || fail "a failed copy is not noticed"
sudo ./install.sh status | tee /tmp/out; grep -q "copy" /tmp/out || fail "status hides the failed copy"
sudo ./install.sh schedule off --yes
[[ -z $(state ok) && ! -e /etc/systemd/system/patfixit-fleet-backup.timer ]] || fail "the schedule is still on"

step "Status, reset, setup code"
sudo ./install.sh status
[[ $(sudo ./install.sh reset-user boss --yes) == *"New password"* ]] || fail "no new password"
refuses sudo ./install.sh reset-user nobody-here --yes
refuses sudo ./install.sh setup-code

step "Disconnect the server"
sudo /usr/local/lib/patfixit-fleet/remove
if id patfixit-fleet 2> /dev/null; then fail "the account is still there"; fi
[[ ! -e /usr/local/lib/patfixit-fleet && ! -e /etc/sudoers.d/patfixit-fleet && ! -e /var/lib/patfixit-fleet && ! -e /var/lib/patfixit-fleet-ops ]] || fail "something was left"

step "Remove, keep data, come back"
sudo ./install.sh uninstall --yes
[[ -z $(sudo docker ps -aq --filter name=patfixit-fleet) ]] || fail "containers are still there"
python3 -m http.server 7777 > /dev/null 2>&1 & other=$!; sleep 2
refuses sudo ./install.sh install --yes; grep -q "in use already" /tmp/out || fail "no message about the port"
kill $other; wait $other 2> /dev/null || true
sudo ./install.sh install --yes > /dev/null
[[ $(sql "SELECT count(*) FROM users") == "$before" ]] || fail "accounts are gone after coming back"

step "Deleting data needs the exact words, --yes is not enough"
refuses sudo ./install.sh uninstall --delete-data --yes < /dev/null
sudo docker volume inspect patfixit-fleet_db > /dev/null || fail "the data was deleted without the words"
echo "delete my data" | sudo ./install.sh uninstall --delete-data
sudo docker volume inspect patfixit-fleet_db > /dev/null 2>&1 && fail "the volume is still there"
[[ ! -e $DIR ]] || fail "$DIR is still there"
[[ $(sudo ufw status 2>&1 || true) == "$ufw_before" ]] || fail "the firewall changed"
echo; echo "Installer test passed"
