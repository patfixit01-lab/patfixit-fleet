# Changelog

## Unreleased: safe updates

### Fixed
- **Backups from before a change of the database can be restored.** Until now `restore` refused them, also those that an update had just made.
- An update stops before the first change when the server lost Fleet's address. Before, it replaced the running Fleet with one that couldn't start.
- An update stops when the database doesn't answer, instead of going on without a backup.

### Added
- **An update that fails goes back by itself:** version, database, certificates and settings. One that was cut off is cleaned up at the next run.
- `install --restore FILE` goes to another version and its data in one step.
- A clear warning before Fleet moves to another address.

### Upgrade
- The database doesn't change.
- After an update that failed, its database stays as `fleet_failed` until the next one works. The last version stays as image `patfixit-fleet:previous`.

### Not tested
- A real power failure or a full disk during an update.
- A large database. The copy needs as much free space as the database.

## Unreleased: 0.4.0

### Added
- **All apps on one page:** the command center shows every container of every server, and apps outside Docker that listen on the network. New ones show up by themselves.
- **A command line** for one or many servers. It knows a fixed list of commands, and asks before it changes something.
- **Services:** list, status, logs, start and stop. SSH, Docker, the network and others that the server or Fleet needs can't be stopped.
- Details of a container, without its environment variables. Logs with 50 to 2000 lines.
- "Look now" on each server, its last answer, and the version of Fleet's program on it.
- Join codes can be cancelled.
- The command center says why a server can't be controlled, instead of leaving it out.

### Upgrade
- The database doesn't change.
- Connect each server again to get what is new. Until then everything from before keeps working.

### Not tested
- Apps outside Docker on systems other than Ubuntu 22.04, 24.04 and 26.04.
- Apps that only use UDP, or only listen on the server itself, are not found.

## Unreleased: 0.3.1

### Added
- Control buttons on the overview, a "Fix" button beside each problem, and a clear note for servers that Fleet can only look at.
- Ubuntu 22.04 is supported and tested. An existing installation is never refused an update because of its system.

### Changed
- Actions start at once and use the open connection. Restarting a container took 1.0 s on a test server and now takes 0.13 s.
- The page loads 79 KB instead of 258 KB, and the browser keeps it.
- Output of actions: errors and warnings stand out and are counted, with the time it took and a button to copy it.

## Unreleased: 0.3.0

### Added
- **Control:** start, stop and restart containers, read logs, restart failed services, back up, check for updates, check-up, clean up images, restart and switch off servers. Chosen for each server when it joins.
- **Apps:** install, update and remove the apps of the PatFixIt catalog, with live output.
- **Command center:** one action on many servers. Updates go one server at a time and stop when one fails.
- **Customers:** group and search servers by customer. Servers can be renamed.
- **Alerts** by Telegram and ntfy, once when a problem stays and once when it is over.
- **API tokens,** read-only or with everyday actions.
- An activity list, and a new one-time code for risky actions.

### Changed
- "Account" is now called "Settings".

### Upgrade
- Servers from 0.2 stay look-only. Connect them again to control them.

### Not tested
- Restarting and switching off a real server.
- Updating an app from the dashboard with a really new version.
- Sending to the real Telegram and ntfy.sh.
- A real Raspberry Pi, and servers other than Ubuntu 24.04 and 26.04.

## 0.2.0, not released

### Added
- Connect servers with one command and one approval. Fleet reads them over SSH with a key that can't open a shell.
- Live CPU, memory, disk, temperature, network, failed services and containers, a 24-hour chart, and a list of what needs a look.
- A changed SSH host key blocks the server until an admin approves it again.

### Not tested
- A real Raspberry Pi. Temperature and low voltage were not seen on real hardware.
- Servers with other systems than Ubuntu 24.04 and 26.04.
- More than a handful of servers at once.

## 0.1.0, not released

### Added
- Web app with login by password and one-time code, recovery codes, sign-up with approval, three roles, device list and audit log. Made for computer and phone.
- `install.sh` for Ubuntu 24.04 and 26.04: install, update, status, backup, restore, user reset and uninstall. HTTPS on port 7777 with its own certificate authority.
- `tools/fleet-probe.sh`: a read-only SSH test for your servers.

### Not tested
- A real iPhone or Android phone. The phone layout was tested in Chrome at phone size.
- The installer on ARM64, and on anything other than Ubuntu 24.04 and 26.04.
- A review by someone who didn't write it.
