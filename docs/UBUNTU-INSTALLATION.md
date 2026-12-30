# Installing on Ubuntu Server 22.04, 24.04 or 26.04

The [README](../README.md) has the short way. This page has the details.

## What the installer does

`sudo ./install.sh install`, in this order:

1. Checks Ubuntu version, processor, memory (1 GB or more) and disk (5 GB or more).
2. Finds the server's address and refuses public ones.
3. Shows its plan and asks.
4. If Docker is missing: asks again, then installs `docker.io`, `docker-compose-v2` and `docker-buildx` from Ubuntu's packages. It runs no downloaded script.
5. Checks that port 7777 is free.
6. Makes random secrets and a certificate. Existing ones are kept.
7. Builds the image, starts Fleet and waits until it answers over HTTPS.
8. Shows the address and the setup code.

Running it again is safe. It then works as an update and makes a backup first.

The images of Node, Python and PostgreSQL are pinned by digest in `deploy/Dockerfile` and `deploy/docker-compose.yml`. Security fixes for them arrive with an update of Fleet, not by themselves.

**It never changes** the firewall, SSH, DNS, your router, or other containers and networks.

## Where things are

| Place | Content |
|---|---|
| `/opt/patfixit-fleet/fleet.env` | Address, hostname, version and commit |
| `/opt/patfixit-fleet/last-update` | Commit and backup from before the last update, for `rollback` |
| `/opt/patfixit-fleet/secrets/` | Passwords of the two database users, master key, certificate keys. Only for root |
| `/opt/patfixit-fleet/ca.crt` | Certificate authority for your devices. Not secret |
| `/opt/patfixit-fleet/backups/` | Backups and their checksums |
| Docker volume `patfixit-fleet_db` | The database |
| `/var/log/patfixit-fleet.log` | Log of the installer. Holds no passwords or setup codes |

For another folder, set `FLEET_DIR` for every command: `sudo FLEET_DIR=/srv/fleet ./install.sh install`

## Trust the certificate on a phone

First get `/tmp/fleet-ca.crt` from [step 3 of the README](../README.md#step-3-trust-the-certificate) to your phone, for example with AirDrop, Files or an email to yourself. It isn't secret.

**iPhone and iPad**

1. Open the file. iOS says that a profile was downloaded.
2. Settings, General, VPN & Device Management: tap the profile and install it.
3. Settings, General, About, Certificate Trust Settings: switch on "PatFixIt Fleet CA".

Without step 3 the warning stays.

**Android**

Settings, search for "CA certificate", install it and choose the file. The place differs by brand. Android warns about every certificate of your own; this one can sign for Fleet's address only.

## Update

```bash
cd ~/patfixit-fleet
sudo ./install.sh upgrade
```

`upgrade` gets the newest [release](RELEASES.md), shows what is new, asks, and then does the same as `install`. `upgrade --check` only looks. `upgrade --yes` doesn't ask.

- **No release yet:** it takes the newest version of `main`.
- **Fleet runs a version of `main` that is newer than the newest release:** `upgrade` changes nothing, so you never go back by accident. The next release brings you onto releases again.
- **`upgrade --main`** takes the newest version of `main`, also after a release. It has not been released yet.
- `status` names the release that runs. Without a name there, the commit that runs is not a release.

It works as the owner of the folder, not as root, so your files stay yours. It stops and changes nothing when you changed files there, when the folder is on another branch, or when it has commits of its own. If you looked at an old version with `git checkout`, it brings the folder to the version that it installs. With a release, the folder is at that release and not on a branch.

**A version without `upgrade`** says "Unknown command". Update once by hand:

```bash
cd ~/patfixit-fleet
git switch main && git pull --ff-only && sudo ./install.sh install
```

The update builds the new version while Fleet goes on, stops Fleet, keeps a copy of its database, and starts the new version. **If anything fails, the version from before runs again with its data,** certificates and settings. Then it stops with an error, and `/var/log/patfixit-fleet.log` says why.

It refuses to start when the server lost the address that Fleet uses. Nothing is changed then.

## Go back to an older version

You don't need this after an update that failed: that one goes back by itself. This is for a new version that runs, but gives you trouble.

```bash
sudo ./install.sh rollback
```

It takes the version and the backup from right before the last update, shows both and asks. **Everything that changed in Fleet since then is lost there**, so the state of now is backed up first. It goes back one update, not several. The first update from a version without `upgrade` can't be undone this way.

**To another version,** use it together with a backup from its time, because an old version doesn't understand a newer database. First look what there is:

```bash
cd ~/patfixit-fleet
git log --format='%h %ci %s' -20
sudo find /opt/patfixit-fleet/backups -name '*.dump' | sort
```

Then put your own choice in the first two lines. The names here are only examples:

```bash
version=1a2b3c4
backup=/opt/patfixit-fleet/backups/fleet-20260102-030405-0123456789abcdef.dump
git checkout "$version" && git checkout origin/main -- install.sh &&
  sudo ./install.sh install --restore "$backup"
```

The second `checkout` takes the installer of today, because older ones don't know `--restore`. To update again later: `git checkout -f main`, then `sudo ./install.sh upgrade`. The `-f` drops changes you made to files there.

## Backup and restore

```bash
sudo ./install.sh backup
sudo find /opt/patfixit-fleet/backups -name '*.dump' | sort      # what there is, the newest last
sudo ./install.sh restore /opt/patfixit-fleet/backups/NAME.dump   # NAME: one from that list
```

- A backup holds accounts, settings and the audit log. It is checked after it is made.
- Before a restore, the checksum and the key are checked, the backup is read into a database of its own and brought up to this version, and the current state is backed up. Fleet stops only after that. If the restore fails, the state from before runs again.
- A backup from an older version works. One from a newer version is refused.
- For a backup each night, with a restore test: `sudo ./install.sh schedule on`. [Backups](BACKUPS.md) has the details, also for a copy on another machine.
- Of the nightly ones the last 14 stay. Backups made by hand or by an update are never deleted for you.

**On a new machine:** install Fleet, copy your saved `master_key` over `/opt/patfixit-fleet/secrets/master_key`, run `install` again, copy the `.dump` and `.dump.sha256` files, then restore.

## Server gets a new address

```bash
sudo ./install.sh install --address NEW-ADDRESS
```

This makes a new certificate authority, so every device has to trust it again.

## Behind a reverse proxy

This is optional. Fleet refuses names it doesn't know, so tell it the name first:

```bash
sudo ./install.sh install --hostname fleet.example.com
```

Fleet still answers on its address as well. Updates keep the name. `--hostname none` removes it. `upgrade --hostname` does the same, also when there is no newer version.

In Nginx Proxy Manager, make the access list first, then the proxy host:

| Setting | Value |
|---|---|
| Access list | Allow only your own network and VPN, for example `192.168.1.0/24` |
| Scheme | `https`. With `http`, the page shows 502 |
| Forward to | Fleet's address, port `7777` |
| SSL | A certificate for the name, and Force SSL |

- **Never leave out the access list.** When your router forwards port 443 to the proxy, the name is open to the internet. Test it with a phone on mobile data: it has to show 403.
- Another proxy has to pass on the `Host` header unchanged. Nginx Proxy Manager does.
- Fleet sees the proxy's address, not yours. It is in the audit log, and everyone who comes this way shares one limit: 20 failed logins mean 15 minutes of waiting.

## Uninstall

```bash
sudo ./install.sh uninstall                 # keeps all data
sudo ./install.sh uninstall --delete-data   # asks you to type: delete my data
```

Docker stays installed in both cases.

## Troubleshooting

| Problem | Do this |
|---|---|
| "Reading the package list failed" | `sudo apt update` shows why. Often DNS, or an old repository |
| "Could not get lock" while installing Docker | Ubuntu is updating itself. Wait a few minutes and run it again |
| "Docker is installed but doesn't answer" | `systemctl status docker`, `journalctl -u docker -n 50` |
| "Building Fleet failed" | Needs internet access to Docker Hub, npm and PyPI. See the log |
| "Starting Fleet failed" | `sudo ./install.sh logs` |
| Opens on the server, but not from your computer | A firewall in between. Docker opens its ports past `ufw`, so `ufw` is rarely the reason |
| "This address is not set up for Fleet" (421) | You opened a name that Fleet doesn't know. See [Behind a reverse proxy](#behind-a-reverse-proxy) |
| A name that worked gives 421 again | `sudo ./install.sh status` shows the name under `Hostname`. If it is missing, set it again with `--hostname`. A name that you wrote into `deploy/docker-compose.yml` by hand isn't kept |
| "Unknown option: --hostname" | The folder has an old installer. Update it [by hand](#update) once, with `--hostname NAME` after `install` |
| `git pull` stops because of local changes | See them with `git diff`. Keep them with `git diff > ~/fleet-edits.patch`, then drop them with `git checkout -- FILE` and pull again |
| 502 behind a reverse proxy | Set the scheme to `https` in the proxy |
| Locked out | `sudo ./install.sh reset-user NAME` |
