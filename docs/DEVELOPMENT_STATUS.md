# Development status

Last change: 30 December 2026, version 0.6 and what is on `main` since then.

## What works

| Module of the master plan | Today |
|---|---|
| A. Overview | Servers online, containers, problems, health of each server. Running jobs are under Activity |
| B. Infrastructure | Linux and Windows servers with system details, grouped by customer. Discovery with changes, devices and virtual machines |
| C. Docker | All containers of all servers on one page. State, use, logs, details, start, stop, restart. Apps of the PatFixIt catalog: install, update, remove |
| D. Terminal | A command line with a fixed list. For a full shell, the SSH button opens your Termix |
| E. Network | Traffic of each server only |
| F. Storage | Disk use with alerts, "Back up now" for apps. No NAS, disk health or restore |
| G. Automation | One action on many servers, history, results. No schedules or own scripts |
| H. Monitoring | CPU, memory, disk, temperature, services, containers, 24 hours, alerts |
| I. AI | No |
| J. Users and security | One-time codes, three roles, sessions, API tokens, audit log. Each user sees chosen customers only. No rights for single servers |

## How it was tested

| Test | Covers |
|---|---|
| Backend tests on a real PostgreSQL | Login, roles, joining, hostile and strange input, a dead server, a changed host key, lost connections, customers, tokens, alerts, upgrade and downgrade of the database |
| Tests of the command tools `fleet` and `healthcheck` | Against a Fleet that is only simulated, and made-up answers from Docker |
| Linting, types, shell check, known flaws in packages | Each push |
| Installation on fresh Ubuntu 22.04, 24.04 and 26.04 machines | Install, update, backup, restore, uninstall |
| Chrome on those machines, desktop and phone size | Join a server, install an app with the real `patfixit.sh`, logs, restart, stop, start, check-up, remove, command center, command line, an app outside Docker, services, SSH lost and back |
| Every app of the catalog on a machine of its own, x86 and ARM, each week | Installed as Fleet does it, stays up, answers, is recognized, can be opened to the network and closed again |
| Windows Server 2022 and 2025 machines | Join, state, command line, services, a container, discovery, SSH lost and back, removal |

## Not tested

- A real Termix behind the SSH button.
- An update of a database with many customers and servers.
- Restarting or switching off a real server.
- Windows Server 2019, Windows 10 and 11, Hyper-V, a real Proxmox host.
- Updating an app from Fleet when there really is a new version.
- The real Telegram and ntfy.sh.
- `healthcheck` on a server with real containers.
- A Raspberry Pi or another ARM64 server, and servers with another system than Ubuntu.
- More than a handful of servers.
- A review by someone who didn't write it.

## Known limits

See [Security and operations](SECURITY-AND-OPERATIONS.md#known-limits).
