# Changelog

## Unreleased: the new state right after an action

### Fixed
- **After an action, the command center could go on showing the old state for up to 10 seconds.** It loaded the list again after a fixed 3 seconds, also when the server had not answered yet. Now it waits for a look at the containers that began after the action ended, for at most 30 seconds. "Look again" on a server's page does the same.
- **The time of the last look at the containers is now when it began, not when it ended.** An action that ended during a look could seem to be included in it.

## Unreleased: a hostname that is not lost

### Fixed
- **`upgrade --hostname NAME` did nothing when Fleet was up to date.** It said so and left the name out. Now it asks, sets the name and starts Fleet again.
- **"This address is not set up for Fleet" now says what to do,** and the [troubleshooting list](docs/UBUNTU-INSTALLATION.md#troubleshooting) covers a name that was lost, an old installer and local changes.

## Unreleased: command tools, and no false alarm for a local app

### Added
- **`tools/fleet.py`:** status, problems, apps, logs, start, restart and backup from the command line, with an API token.
- **`tools/healthcheck.py`:** a report of the server it runs on. It reads only.

### Fixed
- **An app that only listens on its own server is no longer reported as not answering.** Its check pauses, and goes on when the app can be reached again.

## Unreleased: starting several actions at the same moment

### Fixed
- **An action could fail with "Something went wrong on the server"** when another one was started on several servers at the same moment. Nothing had run in that case. Now the second request waits for the first.

## Unreleased: no alarm for a finished job

### Fixed
- **A container that is not running is no longer called unhealthy.** Docker keeps the last health result after a container ends, so Fleet's own database update showed as a critical problem although it had succeeded. A container that stopped with an error is still reported, now as a warning with its error number.

## Unreleased: a Phone tab in the command center

### Added
- **Phone:** each server's problems and apps on one narrow page, with broken and offline apps first. Open an app with a tap, start or restart a container, read its logs, back up, and open Termix. Actions ask first and follow your role, as everywhere. Apps outside Docker can be opened here; control them on the Apps tab.

## Unreleased: ask Fleet by Telegram

### Added
- **Ask your bot how things are:** `/status`, `/problems` and `/containers NAME`. It is off until you tick "Answer my questions" under Settings, Alerts. Only your own chat number gets an answer, and nothing can be changed from there. [How](README.md#ask-fleet-by-telegram)

## Unreleased: see when alerts don't arrive

### Added
- **The overview and Settings, Alerts say when Telegram or ntfy refuses a message or can't be reached,** and since when. Until now this was only in Fleet's log. The notice goes away when a message arrives, or when you change that channel.

## Unreleased: the same address at two customers

### Changed
- **The address of a server is unique for each customer,** no longer for all of them. Choose the customer on the Add server page, also when you connect a customer's server again after installing it anew. Fleet still needs a way to tell the two machines apart: [what that takes](README.md#two-customers-with-the-same-addresses).

### Upgrade
- The database changes, after a backup. Nothing changes for servers you have. `sudo ./install.sh rollback` goes back with the data from before the update.

## Unreleased: update the programs on your servers with one approval

### Added
- **Update Fleet's program** on Linux servers with control, from the Servers page: one server first, then the others, and a failure stops the rest. Each server takes only a program that you signed, and never an older one. [How](docs/SERVER-UPDATES.md)

### Upgrade
- [Make your signing key](docs/SERVER-UPDATES.md) first, then run "Add server" once more on each server. Without the key, everything works as before.

## Unreleased: a warning before the certificate ends

### Added
- **The overview warns 60 days before Fleet's certificate ends,** and Telegram or ntfy say it once. Renew it with `sudo ./install.sh install` on Fleet's server.

## Unreleased: hear when Fleet is down

### Added
- **A ping to Uptime Kuma** or a similar monitor, every minute, so that you are told when Fleet itself is down. Set it up under Settings, Alerts. [How](README.md#hear-when-fleet-is-down). Nothing is sent until you do.

## 0.6.0

**After updating from 0.5, run "Add server" again on each server** to get the new actions, details and commands. Everything from before works until then. [How](README.md#already-connected-with-an-older-version)

### Added
- **`sudo ./install.sh upgrade --main`** takes the newest version of `main`, also after a release.
- **`sudo ./install.sh upgrade`** gets the newest release, shows what is new, asks and installs it. `upgrade --check` only looks. [How to update](README.md#update), also the first time from a version without this command.
- **`sudo ./install.sh rollback`** undoes the last update, with the data from before it. It knows the version and the backup by itself.
- `status` shows the commit that runs, and says when the folder has another version.
- **Fleet behind your own reverse proxy,** such as Nginx Proxy Manager: `sudo ./install.sh install --hostname fleet.example.com`. Until now Fleet answered every name with "This address is not set up for Fleet" (421). Updates keep the name, and `--hostname none` removes it. [How to set it up](docs/UBUNTU-INSTALLATION.md#behind-a-reverse-proxy)
- **Several apps with one click.** Choose apps in the list of all apps, also on several servers, then restart, start, stop or update them. Each one shows how it went.
- **Install on several servers at once.** An app that a server has already is left out there.
- **Actions wait in line.** When a server is busy, the next action waits and starts by itself, also when someone works with `patfixit.sh` in a terminal there. It can be cancelled, and is given up after 6 hours. Restarting a server and switching it off never wait.
- **Try again** on an action that failed, with the same question and the same checks.
- **What's new:** a link to the release notes of each of the 36 apps, next to Update and Install.
- **A long download says how far it is**, every 10 seconds, instead of nothing for minutes.
- API: `POST /operations/list`.
- **Click a container** to see everything about it: how it is in one sentence, logs, health checks, what `systemctl` and `journalctl` say, what happened in the last 24 hours, and processes. Install, open, update and remove are there as well.
- **Fix** next to each problem that Fleet can solve. It restarts what broke, or cleans up a full disk, then asks the server again and says whether it is fixed, with the log.
- **Common commands** as buttons under Command line, for disk, services, logs, Docker, network and maintenance.
- The command center has tabs: **Apps, Install apps, Manage servers, Command line, Many servers, Discovery**. All buttons from before are still there.
- **Install several apps in one go.** They go one after the other, and one that fails doesn't stop the rest.
- **Open to the network** and **Only on the server** for each app. Portainer, Termix, Dockhand, Yacht, Dozzle, Glances, cAdvisor, Guacamole and Nginx Proxy Manager's admin page listen on their server only. Until now Fleet installed them without saying so, and without a way to open them.
- **How to log in the first time**, for each app that needs it. For Portainer also that its setup ends after 5 minutes.
- **Install system updates, Check for system updates, Test the last backup**, on one or many servers.
- 40 more apps are recognized, among them the 13 of the PatFixIt catalog that were not.
- The SSH button finds Termix and Guacamole on your servers by itself.
- A test on GitHub installs each of the 36 apps for real, on x86 and ARM, each week.
- An admin chooses which customers each user sees. Servers, containers, actions, logs, changes and integrations of other customers don't exist for that user.
- Customers can be renamed, and removed when they have no servers, under Users.
- An SSH button on each server. It opens your [Termix](https://github.com/Termix-SSH/Termix), and gives you the `ssh` command to copy. Set the address of Termix under Settings.
- `install.sh schedule on`: a backup of Fleet each night. Each one is read back into a separate database before it counts. The last 14 stay.
- `install.sh backup-target USER@MACHINE`: a copy goes to another machine over SSH, with a key that can only add files there.
- An alert by Telegram or ntfy when a backup fails or is older than 50 hours. Admins see the last one on the overview.
- **An update that fails goes back by itself:** version, database, certificates and settings. One that was cut off is cleaned up at the next run.
- `install --restore FILE` goes to another version and its data in one step.
- A clear warning before Fleet moves to another address.

### Changed
- The app logs in to PostgreSQL as **`fleet_app`**, no longer as the owner of the database. It can read and write the data, but only add to the audit log, and can't change tables. The owner's password is not in the app's container any more.
- A short container, `migrate`, brings the database up to date before the app starts.
- The installer makes one new secret, `app_db_password`. Existing passwords and keys stay.
- The images that Fleet is built from and runs on (Node, Python, PostgreSQL) are **pinned by digest**, so every installation gets the same ones. Newer ones come with an update of Fleet. The first update after this restarts the database once; data stays.
- **`sudo ./install.sh upgrade` installs the newest release,** not the newest commit of `main`. While there is no release, it takes `main` as before. It never goes back to something older by itself. [How releases work](docs/RELEASES.md)
- `status` names the release that runs.
- A backup name that doesn't exist is refused before the first question, with a list of the newest backups.
- The installation guide no longer mixes updating and going back, and no longer says that there is no schedule for backups.
- `POST /hosts/ID/operations` and `/install` answer `queued` where they said `busy` before.
- **Run "Add server" again on each server with control** for the progress of downloads and for waiting on a terminal. Everything else works without it.
- **Faster:** logs, details and the list of apps use the SSH connection that is open already, instead of a new one each time. The page of a server loads the 24-hour chart once a minute, not every 5 seconds, and large lists are compressed.
- Each service that failed is a problem of its own now, so an alert about "Failed: a, b" comes once more in the new form.
- API: the 24-hour history moved from `/hosts/ID` to `/hosts/ID/history`.
- Fleet's program on servers is version 5. **Run "Add server" again on each server** for the details and the new commands.
- New installations of Fleet check the health of known apps without asking first. If you changed the discovery settings before, yours stay. No password is used.
- **New accounts see nothing until an admin chooses.** Accounts from before still see everything, so check them after the update.
- Giving a server to another customer needs a new code from the authenticator app.
- Database version 0006. An older Fleet doesn't start with it. To go back, restore the backup that the update made.
- Old plans moved to `docs/archive`, because parts of them don't match the code any more.

### Fixed
- **An "OK again" message was lost** when Telegram and ntfy could not be reached just then. It is now tried again until it arrives, like a "Problem" message.
- **A running action was shown as failed** when the server could not read its progress once. Fleet now asks again. When it can never read it, the result is "not known" instead of "failed". Servers don't need to be connected again.
- **Fleet and `patfixit.sh` could take over each other's apps** when they work in different folders on one server, such as `/root/patfixit` and `/home/USER/patfixit`. The new `patfixit.sh` leaves an app of another folder alone and says where it belongs. [How to get back to one folder](https://github.com/patfixit01-lab/patfixit-homelab/blob/main/docs/TROUBLESHOOTING.md#two-patfixit-folders-on-one-machine). **Run "Add server" again on each server with control** to get it.
- "Add server" on a server that is connected already keeps the PatFixIt folder that Fleet uses there. Before, it could change to the folder of whoever ran it. To choose another one, run `sudo /usr/local/lib/patfixit-fleet/remove` first.
- **Fleet and a person who runs `patfixit.sh` no longer change apps at the same time.** Both take one lock on the server. The second one stops at once, changes nothing, and says who is working. In Fleet the action then shows as failed, with that message in its output.
- "Open to the network" and "Only on the server" leave an app of another PatFixIt folder alone.
- **Backups from before a change of the database can be restored.** Until now `restore` refused them, also those that an update had just made.
- An update stops before the first change when the server lost Fleet's address. Before, it replaced the running Fleet with one that couldn't start.
- An update stops when the database doesn't answer, instead of going on without a backup.

### Upgrade
- This update changes the database (version 0006). It makes a backup first, and `sudo ./install.sh rollback` goes back with it.
- The database restarts once.
- Nightly backups are not switched on by themselves: `sudo ./install.sh schedule on`.
- After an update that failed, its database stays as `fleet_failed` until the next one works. The last version stays as image `patfixit-fleet:previous`.

### Limits
- See [Security and operations](docs/SECURITY-AND-OPERATIONS.md#known-limits).

### Not tested
- This update on a real server, and Fleet on an ARM64 server such as a Raspberry Pi.
- Two real servers at once. This was tested with fake ones.
- System updates on a real server with updates of Docker.
- A real Termix. Fleet only opens its address.
- A NAS as the other machine, and a large database.
- A real power failure or a full disk during an update.
- A large database. The copy needs as much free space as the database.

## Unreleased: 0.5.0

### Added
- **Windows servers** in "Add server": Windows Server 2019 or later, Windows 10 and 11. One PowerShell command, with Windows' own SSH server. CPU, memory, disks, services, containers and apps, plus a fixed list of actions: services, containers, restart, switch off. The command line knows `Get-Service`, `Restart-Service` and others.
- **Infrastructure discovery** for Linux and Windows. It compares what the servers send with what was there before, and lists what is new, changed, gone or back: containers, images, ports, Compose projects, apps, services, network cards, virtual machines of Proxmox and Hyper-V, and other devices in the network.
- **Integrations Center:** recognizes about 60 products, sorts them into nine modules, says what access a check needs, and what is recommended. An admin approves each health check.
- **Any other system,** such as storage, printers or switches: approve a check of one port, with nothing installed there.
- A server that moved to another address is noticed, when another server sees it there.
- `GET /inventory`, `/integrations` and `/discovery` for other programs.

### Security
- Changing accounts, alerts, sign-up and discovery, making join codes, and approving or removing servers now need a one-time code from the last 5 minutes. Before, an open admin session was enough to give out admin rights.
- A server can't take the place of another one that is connected.
- Services that a server needs can't be stopped by their second name. Wi-Fi, `cloudflared` and NetBird are on that list now.

### Fixed
- A container that ended while Fleet was looking emptied the whole list. Discovery then reported all containers as gone.
- ZFS pools count as disks, so a full one gives an alert. Network drives are no longer asked, because a dead one could stop every look.
- A container that stopped because the memory was full is a problem now.
- One key that can't be read no longer stops the look at all other servers.

### Upgrade
- The database gets three new tables. Going back to 0.4 needs the backup that the update makes.
- Connect each server again to find everything. Until then discovery sees containers and apps, but no services, network cards, devices or virtual machines.

### Not tested
- Windows Server 2019, Windows 10 and 11, Hyper-V, and a server in a domain.
- Restarting and switching off a real Windows server.
- A real Proxmox host.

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
