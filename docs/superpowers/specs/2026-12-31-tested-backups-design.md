# Tested backups for every server

## Intent
Show for each server when its apps were last backed up and whether a restore test passed, and send an alert when either is missing. The backup engine in `patfixit.sh` does most of the work already. Fleet only can't see the results.

It is for the owner's own servers and for customers, who get proof that their backups work.

## What exists

| Part | Today | Missing |
|---|---|---|
| Backup of Fleet itself | Each night, with a restore test, a copy elsewhere and alerts | Encryption of the copy |
| Backup of apps | "Back up now" in Fleet, a nightly job in PatFixIt's menu | Fleet doesn't know when one last worked |
| Restore test | `verify-backup --full` in `patfixit.sh` | "Test the last backup" runs without `--full`, so it doesn't unpack everything |
| Encrypted second copy | In `patfixit.sh`, with age or gpg | Fleet doesn't show whether it is set up |
| Alerts | Fleet's own backup | Each server |
| Customers | Servers grouped, access by customer | A backup report for each customer |

## Goals
- One page with a row for each server, worst first: last backup, restore test, second copy, state.
- **Late:** no good backup for 50 hours, the limit that Fleet uses for itself.
- **Not tested:** no passed full test for 10 days.
- **Look at it:** the manifest names a failed dump, or an app that was copied while it ran.
- **Not covered:** apps that PatFixIt didn't install, Windows servers and virtual machines are named, not left out in silence.

## Non-goals
- Restoring or deleting backups from Fleet.
- Schedules. A backup takes some apps offline for a moment, and all sites while Nginx Proxy Manager is copied. That needs maintenance windows first.
- A change in patfixit-public.

## Approaches
1. **Fleet reads the `.manifest` next to each backup (picked).** Fixed `key=value` lines that `patfixit.sh` itself relies on. It can't tell whether last night's second copy arrived.
2. `patfixit.sh` writes a status file for Fleet: complete, but changes patfixit-public for Fleet.
3. restic or Proxmox Backup Server: replaces an engine that works. Later, as an integration.

## Design
1. The program on the server reads the newest manifest and sends a short summary. Never contents of files, never secrets, and it doesn't read the archive.
2. A new action "Test restore" runs `verify-backup --full`. It unpacks into a scratch folder and touches nothing live. It needs about three times the size of the archive.
3. Fleet keeps each result with the name of the backup that was tested.
4. The alerts by Telegram and ntfy get late, failed and untested backups, and "OK again".
5. The report of a customer has only that customer's servers.

What a server says is untrusted, like all its reports: checked, limited in size, and shown as text only.

## Order
Each step is a pull request of its own, with a failing test first.

1. The new state right after an action. The page waits for a newer report instead of 3 seconds.
2. The overview and the alert for a late backup.
3. "Test restore", its history, and the alert for an untested backup.
4. The report for each customer.
5. An agent on each server: decided after step 4, from measurements. It would change decisions 25 and 26, so it gets its own design.

## Constraint: the signing key
Steps 2 and 3 change the program on the servers. One approval is enough for that only with the owner's [signing key](../../SERVER-UPDATES.md#make-your-key-once), which is not in the repository yet. Servers that joined before need "Add server" once more to get it. Windows and "Look only" servers always do.

## Limits
- A passed test proves that the backup unpacks and that compressed database dumps are readable. It doesn't prove that each app starts from it.
- A server that was taken over can lie about its backups. A copy elsewhere protects against that.

## Done when
- A server without a backup shows "No backup" and sends one alert, not one each minute.
- A damaged archive fails the test and shows why.
- A user limited to one customer sees no other customer's backups.
- A server with an older program goes on working and shows "Update needed".
