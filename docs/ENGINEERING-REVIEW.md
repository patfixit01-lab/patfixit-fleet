# Engineering review, 26 December 2026

**Done since then:** F1, F2, F3, F6, F7, F10, F13 to F16 and F20. F4 has its first layer, the second one (row-level security) is open. The rest is open.

A review of the code, not of the documents. Nothing in the application was changed. Reviewed: `feat/discovery` (`ff38799`, version 0.5, pull request 19), `feat/windows-servers` (`662a11d`, pull request 18) and `main` (`64bd5c5`).

**Labels:** CONFIRMED = seen in the code or reproduced. LIKELY = follows from the code, not reproduced. IDEA = opinion. **Test results:** PASS, FAIL, BLOCKED (could not run here), NOT TESTED.

## A. Summary

**The core is good.** Input is checked on both sides, nothing runs twice, output is treated as untrusted, and the tests are real. All existing checks pass.

**It is not ready for a customer's server.** Three things come first:

| # | Fix first | Why |
|---|---|---|
| 1 | Restore and update (F1, F3) | After an update with a database migration, the backup made just before it can't be restored. The older version can't start on the new database either. So today there is no way back |
| 2 | Fresh one-time code for every admin change (F2) | The code protects the dangerous actions, but not the page that hands out admin rights |
| 3 | Customer isolation (F4) | Every account sees every customer, and an operator can act on all of them |

**About the Rust agent:** build it, but later and smaller than proposed. Load is not the reason: today's SSH design handled 500 simulated servers on a third of one CPU core. The real reasons are customers behind NAT, customers with the same private addresses (F5), and Windows without an administrator account (F12).

## B. What exists today

- **Fleet:** one FastAPI process, PostgreSQL 17 and React, in two containers. HTTPS on one private address, port 7777, with its own certificate authority.
- **Loops inside that process:** poller, operations, alerts, discovery, health checks. They share module globals (`poller.live`, `look_again`, `try_now`), so a second worker would break them.
- **To a server:** SSH from Fleet, one Ed25519 key for each server, pinned host key, forced command. The gate knows `host`, `containers` and `act`. On Linux, `sudo` allows exactly two programs. On Windows the account is a local administrator.
- **Actions:** 16 on Linux, 8 on Windows, the same list on both sides, a random number for each, one at a time per server.
- **Discovery:** compares stored reports. No scan, no login.
- **Engine:** `patfixit.sh` comes from `patfixit-homelab` at a fixed commit, checked by SHA-256. I checked the hash: it matches. The copy in `patfixit-public` differs by one line, the address of the Termix image. `patfixit-public` also holds the Windows console and its tests.

| Module | State |
|---|---|
| Server Management, Command Center | Exist |
| Integrations Center | Health checks without credentials only |
| NOC, SOC, BDR | Filters on the inventory. No pages, no workflows |
| Mobile | The web app on a phone. No offline mode, no push |
| Automation Engine | One action on several servers. No schedules |
| Two-person approval | Doesn't exist. Decision 21 says it is not needed |
| AI / MCP | Doesn't exist |

## C. Proposed architecture

```mermaid
flowchart LR
  B[Browser or phone] -->|HTTPS 7777| F[Fleet: FastAPI]
  F --- P[(PostgreSQL)]
  F -->|SSH pull, kept| S1[Server on the LAN or VPN]
  A[fleet-agent, no root] -->|outbound, mutual TLS| L[Agent listener, Python]
  L --- F
  A -->|local socket, signed request| H[fleet-host, root, fixed list]
```

| Proposal | Verdict |
|---|---|
| Keep Python, React, PostgreSQL | Yes |
| Rust for the agent | Yes. No reason found against it |
| Keep SSH as fallback | Yes. It is also the way to install and repair the agent |
| WireGuard or Tailscale | Yes, and first. It already solves NAT for SSH pull, without new code |
| Mutual TLS in FastAPI | Not possible as is. The installed uvicorn (0.58.0) doesn't pass the client certificate to the app. It needs a second listener, a small asyncio server in Python. The spike used one, and it works |
| WebSocket | Not for the browser. Server-sent events are enough, because data goes one way. The agent can use plain TLS with length-prefixed messages |
| Axum in the agent | No. It has no local web server to offer |
| Agent with the Docker socket | No, as you decided. `fleet-host` reads Docker and passes on named fields only |

**Signed operations help only if the signing key is somewhere else.** With the key inside Fleet, whoever takes over Fleet can sign too. They become worth it when a person's passkey signs risky operations.

### How should customers behind NAT connect?

| Option | For | Against |
|---|---|---|
| **1. WireGuard for each customer** | Works today with SSH pull. Little code | Fails when two customers use the same addresses |
| **2. Outbound agent** | Solves NAT and equal addresses. No SSH open to Fleet | A new service on each server, certificates, signed updates |
| 3. A relay at each customer | One connection for each site | One more machine to run, and a valuable target |

**Pick:** 1 now, 2 when the first two customers clash or one refuses a VPN. SSH pull is fine at 10, 50 and 200 servers on a LAN or VPN.

### How should server programs be updated?

| Option | For | Against |
|---|---|---|
| **1. A new action `self.update`** | Uses what exists: SSH, `act`, one approval for each version, stops at the first failure | Fleet could send a bad program, unless the server checks a signature |
| 2. Signed packages, fetched by the server | Fleet alone can't change servers | Needs a signing key outside Fleet and a release process |
| 3. OS packages (apt) | Known tools | A repository to run, nothing for Windows |

**Pick:** 1 with the signature check of 2 from the first day. The public key is placed at joining, and the private key is never on Fleet.

## D. Rust plan

| Crate | Verdict |
|---|---|
| `fleet-protocol` | Yes. Types and checks, used by both programs |
| `fleet-agent` | Yes. No root. Connection and reports |
| `fleet-host` | Yes. Root, started on demand by systemd. Checks everything again. No network |
| `fleet-updater` | As a library inside `fleet-host`, not a third program |
| `fleet-common` | No. Shared code belongs in `fleet-protocol`. "Common" crates collect leftovers |

| Dependency | Why |
|---|---|
| `tokio` (one thread) | Connection, timers |
| `tokio-rustls` with `ring` | TLS without OpenSSL, simpler to build for ARM64 |
| `serde`, `serde_json` | Messages |
| `ed25519-dalek`, `sha2` | Signatures and hashes |
| `tracing` | Logs |
| `windows-service` | Only on Windows |
| `clap`, `axum` | Not needed |

**Rules for the protocol**

- The action is a closed list. No field can hold a command.
- What is signed: number, server, action, target, end time. The signed bytes travel along unchanged.
- A number is stored on disk before the action starts, so a restart can't make it run twice.
- Messages are limited to 64 KB. An unanswered report means that the line is dead.
- Fleet compares the certificate with its list at each connection. Revoking also cuts the open one.

**Order:** first reports only, next to SSH, on one server. Then actions through `fleet-host`. Windows last.

## E. Findings

### High

| ID | Label | Where | What goes wrong | Smallest fix |
|---|---|---|---|---|
| F1 | CONFIRMED, reproduced | `install.sh` `cmd_restore`, migration `0005` | A backup from 0.4 can't be restored on 0.5. `pg_restore --clean` can't drop `hosts`, because the new tables point to it. A new machine with 0.5 has the same tables, so it should fail there too. Into an empty database the same file restores and migrates | Restore into a new database, migrate it, then swap the names |
| F2 | CONFIRMED, reproduced | `api.py` `change_user`; also `servers.py` `approve`, `remove`, `make_join_code`, `alerts.py` `change`, `discovery.py` `set_policy` | None of these asks for a fresh code. An open or stolen admin session is enough to give out admin rights, switch off discovery or send alerts elsewhere. That defeats the fresh code for actions | One dependency `FreshAdmin` for every admin route that changes something |
| F3 | CONFIRMED, reproduced | `install.sh` `choose_address`, `cmd_install` | An update takes the saved address without looking whether the machine still has it. Then it builds, and replaces the running container. If the start fails, the old one is gone. The older version doesn't start either: Alembic doesn't know revision `0005` | Check address and port before the first change. Keep the old image, start the new one on a copy of the database first |
| F4 | CONFIRMED, reproduced | All read routes, `operations.py` `controlled` | `customer` is a text on the server, not a right. See section [F4 in detail](#customer-isolation) | Membership table and one place that limits every query |
| F5 | CONFIRMED | `models.py` `Host.address` (unique), `Integration` (address and port unique) | Two customers with the same private address can't both be connected | Unique for each customer. Reaching both needs separate tunnels or the agent |
| F6 | CONFIRMED, collector reproduced | `collect.py` `docker` | One container that ends between `docker ps` and `docker inspect` empties the whole list, and the report still says "ok". By the code, discovery then reports every container as gone, and container alerts are "over". Hosts with short-lived containers are hit most | Use the output that did arrive, or say "no answer" |
| F7 | CONFIRMED, reproduced | `collect.py` `host` | Only disks whose name starts with `/dev/` count. ZFS pools are left out, so a Proxmox host on ZFS can be 98% full without an alert | Read by file system type, and add `zpool list` |
| F8 | CONFIRMED | `install.sh`, no releases | Every installation builds from an unprotected `main`. Base images follow tags. Taking over the GitHub account means root on every controlled server at the next update | Protect `main`, tag releases, sign them, fix images by digest |

### Medium

| ID | Label | Where | What goes wrong | Smallest fix |
|---|---|---|---|---|
| F9 | CONFIRMED, reproduced | `docker-compose.yml` `POSTGRES_USER`, `audit.py` `verify` | The app logs in as the owner and superuser of the database. It can switch off the trigger, cut the end of the log or write it anew, and `verify` finds nothing. `SECURITY_PLAN.md` promises the opposite. Row-level security would have no effect for this role either | A second role without ownership for the app. Send the newest hash elsewhere each day |
| F10 | CONFIRMED | `act.py` `NEEDED`, `check` | Protected services can be stopped through their second name: `dbus-org.freedesktop.login1.service` is `systemd-logind`. Missing on the list: `wpa_supplicant` (servers on Wi-Fi) and `cloudflared` | Ask systemd for the real name (`Id`) before comparing |
| F11 | CONFIRMED | Whole design, stated in the documents | Whoever takes over Fleet can run the whole list on every controlled server | Per server: which actions it allows at all. Later: approval signed by a passkey |
| F12 | CONFIRMED | `join.ps1` | On Windows, Fleet's account is an administrator, also for "Look only" | A normal account and a SYSTEM service on a named pipe. That is `fleet-host` |
| F13 | CONFIRMED | `install.sh` `cmd_backup` | No schedule, no copy elsewhere, no clean-up of old backups, master key on the same disk | A timer, a target, and a restore test |
| F14 | CONFIRMED, reproduced | `servers.py` `problems` | Exit code 137 counts as "stopped by someone". It is also what a container has after running out of memory | Send `OOMKilled` along |
| F15 | CONFIRMED, reproduced | `servers.py` `join` | A server says its own address, and nobody compares it with where the request came from. With a valid join code, one server can push another one out until an admin sorts it out | Compare both. Warn at approval when an active server would be replaced |
| F16 | CONFIRMED, reproduced | `poller.py` `load_targets` | One key that can't be decrypted stops the polling of all servers. The page only shows them as offline | Skip that server and say so |
| F17 | CONFIRMED | `alerts.py` | When Fleet itself is down, nobody is told | A regular ping to Uptime Kuma or a similar service |

### Low

| ID | Label | Where | What goes wrong | Smallest fix |
|---|---|---|---|---|
| F18 | CONFIRMED | `join.sh` | The key for Fleet's own server has no `from=` | Allow Docker's address range only |
| F19 | CONFIRMED | `alerts.py` `check`, `once` | "OK again" is deleted before it is sent. If sending fails, it never comes | Delete after sending |
| F20 | LIKELY | `collect.py` `host` | `df` also asks network drives. A dead NFS server can hang each look | `df -l` |
| F21 | CONFIRMED | `join.sh` sudo rule, `act.py` `view` | Actions are in the server's own log, reading logs is not. After a takeover of Fleet, the server can't show what was read | Write views to syslog as well |
| F22 | LIKELY | `act.py` `main`, `operations.py` `run` | A short read error while following an action is taken for a refusal, and the action is marked failed while it still runs | A separate answer for "try again" |
| F23 | CONFIRMED | `poller.py` `load_targets` | Every 2 seconds it loads all servers with their full reports and decrypts all keys | Load the five columns it needs, and only after a change |
| F24 | CONFIRMED | `install.sh` `make_cert` | The certificate is renewed only by an update. No warning before it ends (800 days) | A problem in the dashboard from 60 days before |

### The list of known weaknesses

| ID | Result |
|---|---|
| A1, A2 | Confirmed. F3. Moving to another address needs a new authority and every server again |
| A3 | Confirmed |
| A4 | Confirmed. F13 |
| A5 | Confirmed, and fine for now. A tested move to a new machine is worth more than failover |
| A6 | Confirmed. F8 |
| B1 | Writes confirmed. **Bloat refuted:** 97 to 100% of the updates are HOT, the table was 5.5 MB with 500 servers |
| B2 | Confirmed (`web/src/ui.tsx`). `/running` is the expensive one: 6.4 MB for each call with 500 servers |
| B3 | Confirmed. About 30 ms CPU for each look on Linux. Windows not measured |
| B4 | Now simulated up to 500. See section G |
| C1, C2 | Confirmed. F12, F11 |
| C3 | Confirmed. F4 |
| C4 | Confirmed, **and worse than written:** not only root, the app itself can do it. F9 |
| C5, C6 | Confirmed |
| D1 to D8 | Confirmed. D6: one line of difference today |

### Where the threat model is incomplete

| Attacker | Missing today |
|---|---|
| A hostile managed server | It can report another server's hardware address. Fleet then says "connect it again" with an address of the attacker's choice. The page should ask to check, not tell to connect |
| A stolen session | F2 |
| A stolen token | A control token works on every server and customer. It needs a list of servers and allowed source addresses |
| A malicious image | 25 of the 36 apps in the catalog use `:latest`, and installs run as root. Show the digest, and what changed, before an update |
| A taken-over GitHub account | F8 |

## F. Pull requests 18 and 19

Read from GitHub on 26 December 2026.

| | 18 Windows servers | 19 Discovery and Integrations Center |
|---|---|---|
| State | Open, **draft**, can be merged | Open, can be merged |
| Base | `main` | `feat/windows-servers`, so 18 goes first |
| Size | 20 files, +1052 −36 | 33 files, +2722 −33 |
| CI on the newest commit | 6 of 6 jobs passed | 6 of 6 jobs passed |
| Tests run here | 281 passed | 320 passed |
| Migration | None | `0005`, up and down tested by its own suite |
| Reviews | None | None |
| Fits a Rust agent | Yes. Its reports can be the first message format | Yes. Discovery reads stored reports and doesn't care how they came |
| Before merging | Nothing blocking. Say "Look only is still an administrator" on the join page | **F6** (false "gone" messages) and **F1** (this is the migration that breaks restore) |

After 18 is merged, change the base of 19 to `main` before the branch is deleted.

## Customer isolation

Tested with two customers and an operator meant for customer A only:

| Customer B's | Result |
|---|---|
| Servers, containers | FAIL: visible |
| Operations and their output | FAIL: readable |
| Starting an action | FAIL: accepted |
| Inventory, integrations, changes | FAIL: no limit in the query |
| Logs | FAIL by the code: the same check as for actions |
| Audit log | Admins only, for all customers together |
| Credentials | PASS: SSH keys are never sent to the browser |
| Backups | Not recorded in Fleet at all |

**Proposal**

- Tables `organizations`, `customers` and `memberships` (user, customer, role). A user without a membership sees nothing.
- `customer_id` on `hosts`, `operations`, `inventory`, `discovery_events`, `integrations`, `alerts`, `api_tokens`, `join_codes` and `audit_log`. Devices have no server today, so they need it most.
- **First layer:** one function that every query goes through. A test walks over all routes and fails for a new one without it.
- **Second layer:** row-level security. It needs the separate database role first (F9), because superusers and owners bypass it.
- Another customer's server answers 404, not 403.

## Two-person approval

Today the same admin asks and starts, also for a restart. That is decision 21, not a bug.

- Table `approvals`: operation number, a hash of action, target and servers, who asked, who approved, end time.
- The database refuses the same person twice (`CHECK approved_by <> requested_by`). The approver types a fresh code.
- Any change of the parameters gives another hash, so the approval no longer fits.
- **Optional for each customer.** With one admin it would only lock you out.
- **Limit:** it protects against a person, not against a takeover of Fleet.
- Restoring a backup and changing credentials are on your list, but Fleet can't do either on a server today.

## G. Performance

### SSH design of today

One Fleet process with PostgreSQL 16 on a shared machine with 2 cores, which also ran the simulated servers. Each had 30 containers and answered at once. No real network, no real `sudo` or Docker. 60 seconds each, 90 for 500.

| Servers | Fleet CPU (of one core) | PostgreSQL CPU | Fleet memory | WAL per hour | Oldest report | `/hosts` median / worst | Offline |
|---|---|---|---|---|---|---|---|
| 10 | 2% | 1% | 107 MB | 9 MB | 9 s | 9 / 33 ms | 0 |
| 50 | 5% | 2% | 136 MB | 39 MB | 10 s | 19 / 152 ms | 0 |
| 200 | 15% | 6% | 214 MB | 141 MB | 10 s | 52 / 270 ms | 0 |
| 500 | 33% | 12% | 438 MB | 306 MB | 10 s | 128 / 1426 ms | 0 |

- **500 servers use 438 MB, and the container may use 512 MB.** That limit comes first.
- A first run showed servers dropping out. The cause was the simulation (one listener with a connection limit), so those numbers were thrown away.

### Rust spike

A throwaway program outside this repository, against a listener in Python. It read CPU, memory and load only, so it does less than `collect.py`.

| Measured on Linux x86_64 | Result |
|---|---|
| Program size | 1.4 MB agent, 0.4 MB helper |
| Memory, one report every 10 s | 3.1 MB |
| CPU in 60 s | Below 10 ms, the smallest step the kernel counts |
| Start to first report | 11 ms |
| Report size, before TLS | 107 bytes |
| Throughput | 50,000 reports in 0.6 s |
| 500 agents: all connected / all back after a restart | 0.5 s / 5.9 s |
| 500 agents: listener CPU / memory | 0.2% / 188 MB, together with the test program |

NOT TESTED: real networks, packet loss, days of running, database load with agents, update package size, Raspberry Pi, Windows.

## H. Compatibility

| System | Fleet's programs today | Rust spike |
|---|---|---|
| Ubuntu 24.04 | PASS in CI, real machine | PASS here |
| Ubuntu 22.04, 26.04 | PASS in CI, real machines | NOT TESTED. A build on 24.04 may need a newer glibc than 22.04 has. Build with musl or on the oldest system |
| Debian, Proxmox | Reviewed only. F7 | NOT TESTED |
| ARM64, Raspberry Pi 5 | Reviewed only | Builds. Its 9 unit tests pass in an emulator, not on a real Pi |
| Windows Server 2022, 2025 | PASS in CI, real machines | BLOCKED: the Windows library for Rust could not be downloaded here |
| Windows Server 2019, 10, 11 | NOT TESTED | NOT TESTED |

## I. Tests

### Existing checks

Workspace: Ubuntu 24.04, Python 3.13, Node 22, PostgreSQL 16 (production uses 17). Run in a copy. No file of the repository changed.

| Command | Result |
|---|---|
| `python -m pytest -q` (19) | PASS, 320 |
| `python -m pytest -q` (18) | PASS, 281 |
| `ruff check .` and `mypy`, both branches | PASS |
| `shellcheck install.sh deploy/*.sh tools/*.sh backend/fleet/agent/join.sh` (19) | PASS |
| `npm ci && npm run build && npm audit --audit-level=high` (19) | PASS |
| `pip-audit --require-hashes --disable-pip -r requirements.lock` (19) | PASS, nothing known |
| `deploy/test-install.sh` | BLOCKED here: no access to Docker Hub. PASS in CI |
| `deploy/test_windows.py` | BLOCKED here: no Windows. PASS in CI |

### Added for this review

| Test | Result |
|---|---|
| Restore a 0.4 backup after the update to 0.5, with the flags of `install.sh` | **FAIL** (F1) |
| The same into an empty database, then migrate | PASS |
| `main` on a database of 0.5 | **FAIL**: `Can't locate revision identified by '0005'` |
| Real Docker: address goes away, then `up --force-recreate` | **FAIL**: running container replaced by one that can't start (F3) |
| `install.sh install` with an old address, Docker replaced by a recorder | **FAIL**: gets as far as replacing the container (F3) |
| Admin changes without a fresh code | **FAIL** (F2) |
| Customer A and B | **FAIL** (F4) |
| Rewriting the audit log with the app's database role | **FAIL**: not noticed (F9) |

### The 20 tests for the agent

Results are for the spike. A real agent has to pass all of them again.

| # | Test | Result |
|---|---|---|
| 1, 2 | Workspace and x86_64 build | PASS |
| 3 | ARM64 build | PASS |
| 4 | Windows build | BLOCKED |
| 5 | Start and stop | PASS |
| 6 | Reconnect after a break | **FAIL, then explained.** A line that goes silent is noticed after 10 s. The new connection took 11 s with a fresh agent, but more than 30 s right after an earlier outage, because the waiting time was not reset. The real agent must reset it after the first answered report |
| 7 | Fleet away for 20 s | PASS, back after 13 s |
| 8 | Wrong authority, wrong name | PASS, both refused |
| 9 | Revoked certificate | PASS, cut off at once and kept out. By Fleet's list, not by a CRL |
| 10, 11 | Unsigned package, changed manifest | PASS, also refuses older versions |
| 12, 13 | Same number twice, too old | PASS, also after a restart |
| 14, 15 | Shell command, wrong signature, other server | PASS |
| 16 | Agent without root | Needs none by design. NOT TESTED as a system service |
| 17 | Helper takes approved operations only | PASS. It only said what it would run |
| 18, 19 | Interrupted update, going back | PASS as unit tests. NOT TESTED with a real power cut |
| 20 | SSH fallback | NOT TESTED: needs both ways in Fleet |

### Recovery tests to add

1. Update across a migration, then restore the backup from before.
2. The same on a second, empty machine.
3. Update when the saved address is gone: refused, and the running Fleet keeps running.
4. Update whose new version doesn't start: the old one is back within two minutes.
5. Full disk while backing up, building and migrating.
6. Damaged backup, wrong master key: refused before anything stops.
7. Power cut during the update.
8. Move to another address: servers and phones stay connected.

## J. Integrations

From general knowledge of these products, NOT TESTED. Check the current version before building one.

| Product | Access | Read | Write | Risk | Effort | Own adapter? |
|---|---|---|---|---|---|---|
| Proxmox | API token, role PVEAuditor | Guests, storage, backups | Later, own token | High with write | M | **Yes, first.** It also answers "is there a backup?" |
| Uptime Kuma | API key for metrics. No full official API | State of monitors | No | Low | S | Yes, read only. Also as a watcher of Fleet (F17) |
| UniFi | API key on the gateway | Devices, clients, PoE | PoE port, for safe shutdown | High with write | M | Yes, second |
| Beszel | API of PocketBase, login | Long history | No | Low | S | Yes, instead of an own long history |
| GitHub | None for public releases | New versions | No | Low | S | Yes |
| Backup systems | Different for each | Age and result | No | Medium | M | Start with `patfixit.sh` and Proxmox Backup Server |
| Nginx Proxy Manager | User and password, API not documented | Hosts, certificates | No | High: the login can do everything | M | Only certificate dates, from outside |
| Portainer | API token | Same as Fleet sees | No | High: controls Docker | S | No. Link |
| Docker | Through Fleet's own programs | Done | Done | – | – | Exists |
| Tailscale | OAuth client with scopes | Devices, key expiry | No | Medium | S | Later |
| WireGuard | None | Last handshake, on the server | No | Low | S | As part of the server report |
| NetBox | Token, can be read only | Planned addresses | No | Low | M | Only if you really use it |
| Termix | Link | – | – | High: holds SSH keys | S | No. Link |

## K. What runs alone, and what needs approval

| Alone | One person with a fresh code | Two people, if switched on |
|---|---|---|
| Reports, discovery, health checks | Stop, install, update, remove | Restart or switch off a server |
| Alerts, daily summary | Clean up images | Update several servers |
| Backup on a schedule, test of its checksum | Agent update for one version | Anything for a whole customer |
| Check for updates | New schedule or new server | Credentials, restore |

Nothing repairs itself without a limit: at most one automatic restart of a service, then an alert. AI reads and proposes only.

## L. Features

| Feature | Value | Effort | Risk | Needs first | Verdict |
|---|---|---|---|---|---|
| 1 Preflight and move to another address | High | M | Medium | – | **Do** |
| 2 Host name, own domain, passkeys | High | M | Low | 1 | **Do**, with 1 |
| 3 Signed updates of server programs | High | M | High | Releases | **Do** |
| 4 Rights for each customer | High | L | Medium | Database role | **Do** |
| 4b Customer login, PDF report | Medium | M | Medium | 4 | Later |
| 5 Adapters, read only | High | M | Medium | 4 | **Do**: Proxmox first |
| 6 Schedules, "no backup for 7 days" | High | M | Low | – | **Do** |
| 7 Update center | Medium | L | High | 3, 6 | Later |
| 8 BDR page | High | S | Low | 6 | **Do**, after 6 |
| 9 SOC page | Medium | M | Low | 4 | Later. No own CVE scanner |
| 10 NOC page | Medium | M | Low | 5 (UniFi) | Later |
| 11 Live updates by server-sent events | Medium | S | Low | – | Later |
| 11b Own history of 30 days | Low | M | Low | – | **Drop.** Decision 10: Beszel has it |
| 12 Runbooks | Medium | M | Medium | 6 | Later |
| 13 MCP, read only | Low | S | Medium | 4 | Later |
| 14 Safe to unplug | Medium | M | High | UniFi with write | Later |
| 15 Incidents | Medium | M | Low | 4 | Later. Acknowledging an alert alone is small |
| 16 Setup as code | Low | L | Low | – | **Drop.** The tested move (1) covers the need |

**Remove or simplify:** the module names SOC, NOC and BDR in the page until there are pages behind them. The old plans (`BUILD-PROMPT.md`, `MASTER-FLEET-DASHBOARD-PROMPT.md`, `SYSTEM_ARCHITECTURE.md`, `SECURITY_PLAN.md`) into `docs/archive`, because parts of them no longer match the code.

**Decisions to reopen:** 8, a certificate tied to an IP address: it causes A2 and prevents passkeys. 25 and 26, no agent: only for customers behind NAT and for Windows. 21, one person: optional for each customer.

## M. Order of work

Your order is right, with two changes: the small fixes and the release process come first, and signed updates come before the agent, because the agent needs them.

| PR | Goal | Files | Migration | Tests that must fail first | Security risk | Going back | Accepted when |
|---|---|---|---|---|---|---|---|
| 1 | Small fixes: F2, F6, F7, F10, F14 to F16 | `api`, `servers`, `alerts`, `discovery`, `poller`, `act`, `collect`, `web/src` | No | One for each finding | Low. More questions for a code | Revert | Giving someone a role asks for a code. A container that vanishes doesn't empty the list. Servers need joining again for new programs |
| 2 | Restore and update that can go back: F1, F3 | `install.sh`, `deploy/` | No | Recovery tests 1, 3, 4, 6 | Touches all data. New database next to the old one | Old image and database stay until the new one answers | An update with a wrong address changes nothing |
| 3 | Releases: protected `main`, tags, signed images by digest | `.github/`, `install.sh` | No | An image with a wrong signature is refused | The signing key | Install the older tag | `install.sh status` shows a version with its digest |
| 4 | Backups on a schedule, copy elsewhere, restore drill, ping out: F13, F17 | `install.sh`, `deploy/`, `alerts` | No | Recovery tests 2, 5 | The copy holds everything: encrypt it, key apart | Switch the timer off | A restore on a second machine works and is written down |
| 5 | Identity by host name, `install.sh move --address` | `install.sh`, `config`, `servers`, `join.*` | Yes, small | Recovery test 8 | Changes `from=` on all servers: the new address is added first, the old one removed after contact | Old address stays valid until the end | Address changed, no server joined again |
| 6 | Separate database role: F9 | `deploy/`, `db`, migrations | Yes, rights | The app can't change the audit log | A wrong right stops Fleet | Older role stays until the next version | The rewriting test fails to rewrite |
| 7 | Customers and rights: F4, F5 | `models`, `auth`, all routes, `web/src` | Yes, large | Two customers over all routes | A forgotten route. The route test finds it | Down migration keeps the names as text | Customer A gets 404 for everything of B |
| 8 | Row-level security | `db`, migrations | Yes | A query without the first layer returns nothing | Loops need their own role | Switch the policies off | The same test passes with the first layer removed |
| 9 | Two-person approval, optional | `operations`, `models`, `web/src` | Yes | Own approval, changed parameters, too late | Locking out a single admin: off by default | Switch it off | You can't approve your own restart |
| 10 | Signed updates of server programs | `act`, `operations`, `join.*`, release | Yes, small | Unsigned, changed, older, interrupted | Highest of all: runs as root everywhere | The last version stays on the server | One approval, one server first, then the others |
| 11 | Rust agent, reports only | `agent/` (Cargo), listener, `models` | Yes | Agent tests 1 to 9 and 16, 20 | A second open port on the LAN or VPN | Switch it off, SSH goes on | One server reports by agent, and by SSH when it is stopped |
| 12 | `fleet-host` and actions through the agent, then Windows | `agent/`, `operations` | No | Agent tests 10 to 19 | A new program with root | Actions over SSH again | Windows server without an administrator account |

After that: schedules and the BDR page, Proxmox, Uptime Kuma, UniFi, then NOC, SOC, phone and MCP.

PR 1 can be split if it gets too large. PRs 6 to 8 belong together before the first customer.

**Does the older version run on the new database?** Not today, because Alembic refuses to start. PR 2 has to solve that for all later ones.

## N. Questions for the owner

| # | Question | Recommended answer |
|---|---|---|
| 1 | Merge 18, fix F6 in 19, then merge it? | Yes. Nothing is connected yet, so F1 can follow in PR 2 |
| 2 | Host name instead of an IP address as identity? | Yes, a name in your own domain with a DNS challenge. The IP address stays as a fallback |
| 3 | WireGuard first, agent later for customers behind NAT? | Yes |
| 4 | Where do the backup copies and the signing key live? | Copies on another machine, the key on neither Fleet nor GitHub |
| 5 | Is two-person approval needed while you are the only admin? | No. Build it, leave it off |

## Not verified

- No real server, network, Proxmox, Raspberry Pi or Windows machine was touched.
- The real controller's address was not checked.
- No outside person has reviewed this. It doesn't replace an independent security review.
