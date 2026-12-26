# Development status

Last change: 26 December 2026, version 0.4.

## What works

| Module of the master plan | Today |
|---|---|
| A. Overview | Servers online, containers, problems, health of each server. Running jobs are under Activity |
| B. Infrastructure | Linux servers with system details, grouped by customer |
| C. Docker | All containers of all servers on one page. State, use, logs, details, start, stop, restart. Apps of the PatFixIt catalog: install, update, remove |
| D. Terminal | **Partly:** a command line with a fixed list. A full shell waits for a [decision](IMPLEMENTATION_ROADMAP.md#decisions-that-are-needed) |
| E. Network | Traffic of each server only |
| F. Storage | Disk use with alerts, "Back up now" for apps. No NAS, disk health or restore |
| G. Automation | One action on many servers, history, results. No schedules or own scripts |
| H. Monitoring | CPU, memory, disk, temperature, services, containers, 24 hours, alerts |
| I. AI | No |
| J. Users and security | One-time codes, three roles, sessions, API tokens, audit log. No rights for single servers or customers |

## How it was tested

| Test | Covers |
|---|---|
| Backend tests on a real PostgreSQL, 252 of them | Login, roles, joining, hostile and strange input, a dead server, a changed host key, lost connections, tokens, alerts, upgrade and downgrade of the database |
| Linting, types, shell check, known flaws in packages | Each push |
| Installation on fresh Ubuntu 22.04, 24.04 and 26.04 machines | Install, update, backup, restore, uninstall |
| Chrome on those machines, desktop and phone size | Join a server, install an app with the real `patfixit.sh`, logs, restart, stop, start, check-up, remove, command center, command line, an app outside Docker, services, SSH lost and back |

## Not tested

- Restarting or switching off a real server.
- Updating an app from Fleet when there really is a new version.
- The real Telegram and ntfy.sh.
- A Raspberry Pi or another ARM64 server, and servers with another system than Ubuntu.
- More than a handful of servers.
- A review by someone who didn't write it.

## Known limits

See [Security and operations](SECURITY-AND-OPERATIONS.md#known-limits).
