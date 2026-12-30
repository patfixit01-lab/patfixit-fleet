# Security and operations

What is built today.

## Boundaries

| Part | Can | Can't |
|---|---|---|
| Browser | Use the API with a session | See secrets, or run commands |
| App container | Read and write its data, read 4 secret files. It can only add to the audit log | Write to its own files, use Docker, become root |
| Fleet's SSH key, look only | Start one program with two fixed words, from Fleet's address | Open a shell, forward ports, send parameters, change anything |
| Fleet's SSH key, with control | Also run [the actions](#the-actions) as root | Send a command, an option or a path. Open a shell |
| User `patfixit-fleet` on a server | Start those programs with `sudo` | Use `sudo` for anything else, or change its key file or the programs |
| Database container | Be reached by the app | Be reached from outside, or reach the network |
| Installer (root) | Manage Fleet's own Docker project and folder | Touch firewall, SSH or other containers. It has no code for that |

## Protection

- **Network:** one private address, HTTPS only. Requests for another host name are refused.
- **Passwords:** Argon2id. Unknown names take as long as wrong passwords and get the same answer.
- **One-time codes:** required for everyone, each works once. The setup is encrypted with the master key (AES-256-GCM).
- **Guessing:** after 5 failures for one name from one address, or 20 from one address, 15 minutes of waiting.
- **A stolen session is not enough:** changing accounts, sign-up, alerts and discovery, making tokens and join codes, and approving or removing servers need a one-time code from the last 5 minutes, like risky actions.
- **Sessions:** 30 minutes idle, 12 hours in total. Only a hash is stored. A new role, a new password or switching off an account ends them.
- **Other websites:** strict cookie, CSRF token, origin check, and a content policy that allows scripts from Fleet only.
- **Servers:** each has a key of its own, encrypted with the master key. The host key comes with the join code over a pinned connection, is approved by an admin, and is checked at each connection. A changed one blocks the server.
- **Data from servers** is untrusted: limited in size and time, checked field by field, control characters removed, shown as plain text.
- **Audit log:** the app logs in to PostgreSQL as `fleet_app`, which may only read and add entries and can't change tables. A database trigger refuses changes as well, and each entry holds the hash of the one before it. `install.sh status` checks the chain.

## The actions

The server has this list itself (`/usr/local/lib/patfixit-fleet/act`) and checks every request again. Names must be those of a container, an installed or catalog app, or a loaded service on that server.

| Action | Role | New code |
|---|---|---|
| Start or restart a container, start a service, use the command line to look, check for updates of apps and system, back up, test a backup, check-up, read logs | operator | No |
| Stop a container, stop or restart a service, update apps | operator | Yes |
| Install or remove an app, open an app to the network or close it again, install system updates, clean up images, restart or switch off the server | admin | Yes |

- **Nothing runs twice.** Each action has a random number, and the server refuses to start a number again.
- **One at a time** for each server. The next one waits, at most 6 hours, and can be cancelled. Restarting a server and switching it off never wait. It goes on when the connection or Fleet is lost, and Fleet finds the result afterwards. Without an answer the result is "not known", never "done".
- **Several apps** can be installed in one go, one after the other. One that fails doesn't stop the rest, and those that wait can be cancelled.
- **Open to the network:** some apps (Portainer, Termix, Dozzle, Nginx Proxy Manager's admin page and others) listen on their server only, because they can control it or have no password. An admin can open each one. Fleet then writes `docker-compose.override.yml` next to the app, which survives updates, and never touches such a file that you wrote yourself. Databases can't be opened.
- **The details of a container** never include environment variables or the arguments of processes, because both can hold passwords. Logs can hold private things, so viewers don't see this page, and opening it is in the audit log.
- **Fix** starts one action of this list, with the same rights and codes. "Fixed" means: a report that the server made after the action doesn't have the problem any more.
- **System updates** use the package manager (`apt`, `dnf` or `zypper`) and keep settings that you changed. They are refused on a Proxmox host.
- **On many servers:** only check, check-up, back up, test the backup, update and clean up. Updates and clean-up go one server after the other and stop when one fails.
- **Removing an app keeps its data.** Deleting data and restoring a backup are not on the list. Neither are the firewall, SSH and user accounts.
- **Services that the server or Fleet needs can't be stopped:** SSH, Docker, systemd, the network, Wi-Fi, VPNs, tunnels (`cloudflared`), the firewall and Proxmox. They can be restarted. Another name for one of them is recognized.
- **Fleet can't stop itself:** its own containers are refused.
- **`patfixit.sh`** is downloaded when a server joins, from one fixed commit of patfixit-homelab, and used only when its SHA-256 is the one in Fleet's code. Only root can change it there.
- **Output** can hold private things, so viewers don't see it. Fleet keeps it for 30 days. Who read container logs is in the audit log.
- **API tokens** are stored as a hash, end after at most a year, and can never do what needs a code.
- **Telegram and ntfy** get names of servers, customers and containers. Their tokens are encrypted with the master key.
- **Questions by Telegram** are off until an admin switches them on with a new code. Fleet answers one person only, whose number an admin saved, and only in the private chat. That person sees all customers. The answers hold names and states of servers and containers, processor and memory use, and problems. They never hold logs or ports. The code that answers has no way to start an action. Telegram can read all of it, because messages of bots are not encrypted end to end.
- **The ping** to your monitor carries no data of Fleet, only the address as you gave it. That address is encrypted with the master key, never shown again and never logged. It goes out only when the database answers. It doesn't prove that servers are still being read.

## The command line

It looks like a shell, but it isn't one. Fleet compares the line with a short list and turns it into the name of a view or an action. **What you type is never sent to a server.** Characters such as `;`, `|`, `$` and quotes are refused, and so is every option that is not on the list.

| Command | Does |
|---|---|
| `hostname`, `uptime`, `df -h`, `free -h` | Look at the server |
| `docker ps`, `docker stats`, `docker logs [--tail N] NAME`, `docker inspect NAME` | Look at containers. `inspect` shows named fields only, never environment variables |
| `systemctl list-units`, `systemctl --failed`, `systemctl status NAME`, `journalctl -u NAME [-n N]` | Look at services |
| `docker start`, `stop`, `restart NAME` and `systemctl start`, `stop`, `restart NAME` | The action with that name |
| `patfixit deploy`, `update`, `remove NAME`, `patfixit backup`, `diagnose`, `cleanup`, `update --check` | The action with that name |
| `reboot`, `poweroff` | The action with that name |

- Looking needs the role operator and a server with control. It ends after 25 seconds, and gives at most 2000 lines and 200 KB.
- A command that changes something only opens the question that the button opens. Rights, one-time codes and the activity list are the same.
- **The audit log** has who looked at what on which server. A refused line is noted without its text, because it can be a password typed in the wrong window.
- Deleting containers and volumes, and changing the firewall, are not on the list.

## Apps outside Docker

Fleet lists services that listen on the network, by their open TCP ports (`ss`). It leaves out parts of the system such as SSH, and what listens on the server itself only.

## Destructive operations

| Command | Protection |
|---|---|
| `restore` | Checksum, key check, question, a try in a separate database, backup of the current state, going back when it fails |
| `install` (update) | Address and port check, question, backup, a copy of the database, going back when it fails |
| `uninstall` | Question. Keeps the data |
| `uninstall --delete-data` | You type `delete my data`. `--yes` is not enough |
| `reset-user` | Question. Needs root on the server |

On servers, "Clean up images" deletes images that no container uses, and keeps the ones for going back after an update. It never deletes volumes, containers or data.

## When something happens

| Event | Do this |
|---|---|
| Someone left, or a phone was lost | Users, Switch off. Ends all sessions at once |
| Admin locked out | `sudo ./install.sh reset-user NAME` |
| A server was taken over | Servers, Remove. It can only lie to Fleet, not reach it: Fleet connects to servers, never the other way after joining |
| You suspect a break-in | `sudo ./install.sh uninstall` stops it and keeps the evidence |
| The server is gone | [Restore on a new machine](UBUNTU-INSTALLATION.md#backup-and-restore). You need a backup **and** the master key |

## Known limits

- Someone with root on the server can read everything and rewrite the audit log.
- A one-time code can be phished. Passkeys can't, but they need a host name and are not built yet.
- Images are pinned by digest. Their security fixes arrive only with an update of Fleet, after the bot's proposal is merged.
- Whoever takes over Fleet can read the state of all servers, and run the actions on every server with control. That includes installing apps, which run as root. Connect servers that only need watching as "Look only".
- **Customers are kept apart by the program, not yet by the database.** Every query for a user goes through one function (`own` in `auth.py`), and a test fails for each new route that nobody checked. A mistake there would still show something, because a second lock in the database (row-level security) is not built yet.
- Admins and API tokens see all customers. A user has the same role for all customers they see.
- The history of a server moves with it when you give it to another customer.
- Two customers can each have a server with the same address, for example 192.168.1.10, but Fleet reaches only one of them. The other needs an address of its own, for example [over a VPN](../README.md#two-customers-with-the-same-addresses).
- Devices without a server, and servers without a customer, are shown only to people who see everything.
- "Switch off server" can't tell when it is safe to unplug.
- Fleet's copy of `patfixit.sh` on a server never updates by itself. It changes when you connect the server again, or with [an update that you signed and approved](SERVER-UPDATES.md).
- Fleet itself and all servers have to be reachable over IPv4.
- There is no alert for failed logins yet. Look in the audit log.
- Nobody but the author has reviewed this code. Do that before Fleet gets access to real servers.
