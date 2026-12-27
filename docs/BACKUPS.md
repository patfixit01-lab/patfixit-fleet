# Nightly backups of Fleet

This backs up **Fleet itself**: accounts, servers, settings and the audit log. The data of your apps is backed up by the action "Back up" on each server.

## Switch it on

On Fleet's server, in `~/patfixit-fleet`:

```bash
sudo ./install.sh schedule on
```

It makes the first backup at once, and then one each night shortly after 3:00. If the server is off at that time, it follows at the next start.

Each backup is **read back into a separate database** before it counts. The last 14 stay in `/opt/patfixit-fleet/backups`. Backups that you or an update made are never deleted.

## A copy on another machine

Without it, a broken disk takes Fleet and all its backups. You need a Linux machine or NAS with SSH, and a user there. Best is one that has no other rights.

1. On Fleet's server: `sudo ./install.sh backup-target USER@MACHINE`. Compare the fingerprint that it shows.
2. On the other machine: add the line that it prints to `~/.ssh/authorized_keys` of that user.
3. On Fleet's server: `sudo ./install.sh schedule on`

The copies are in `~/fleet-backups` there. With that line, Fleet can **only add files**. Whoever takes over Fleet can't read or delete old copies, but could fill the disk. Nothing is deleted there by itself, so remove old copies now and then.

**The copy is not encrypted as a whole.** It contains user names, password hashes and the names of your servers. SSH keys and one-time codes in it are encrypted with the master key.

**Keep `/opt/patfixit-fleet/secrets/master_key` in a third place,** such as a password manager. It is not in the backup, and a restored Fleet can't use its keys without it.

## Is it working?

- `sudo ./install.sh status` shows the next and the last one.
- Admins see it on the overview.
- With alerts set up, a message comes when one fails, or when the last good one is older than 50 hours.
- When Fleet itself is off, no alert can come.

## Get a copy back

```bash
tar -xf fleet-DATE.tar
sudo ./install.sh restore fleet-DATE-auto-KEY.dump
```

On a new machine: install Fleet, put the old `master_key` into `/opt/patfixit-fleet/secrets/`, run `sudo ./install.sh install` again, then restore.

## Switch it off

```bash
sudo ./install.sh schedule off
```
