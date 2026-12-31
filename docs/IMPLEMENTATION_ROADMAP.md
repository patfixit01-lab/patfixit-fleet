# Implementation roadmap

## Next, since 31 December 2026

Finish and secure before adding more. This order comes before the open points of the plans below.

| Step | Result | Waits for |
|---|---|---|
| 1 | The new state right after an action | - |
| 2 | Backup overview for all servers, alert for a late backup | The owner's signing key, to update servers with one approval |
| 3 | Restore tests with a history, alert for an untested backup | Step 2 |
| 4 | Backup report for each customer | Step 3 |
| 5 | Decide about an agent on each server, from measurements | Step 4. Today: no, [decisions 25 and 26](DECISIONS.md) |

Design: [tested backups](superpowers/specs/2026-12-31-tested-backups-design.md). **On hold until then:** Home Assistant, new integrations, voice commands that change something.

## The master plan of 26 December 2026

This order counts now. The older phases F0 to F9 are below, because other documents name them.

| Phase | State | Still missing |
|---|---|---|
| 0 Audit | **Done** | - |
| 1 Foundation | **Done** in 0.1 | - |
| 2 Fleet inventory | **Done** in 0.2 and 0.3 | Discovery (see below), hardware details, tags |
| 3 Infrastructure | **Partly:** Linux over SSH, Docker, monitoring | Proxmox, Komodo, Compose stacks as a unit |
| 4 Operations | **Partly:** actions, container logs, jobs, audit | **Terminal and free commands: need a decision** |
| 5 Automation | **Partly:** one-time codes for risky actions, one action on many servers | Schedules, own scripts, Ansible with Semaphore |
| 6 Monitoring | **Mostly:** metrics, disks, containers, alerts by Telegram and ntfy | Checks of websites, own limits, history over 24 hours |
| 7 Mobile | Web app at phone size | Expo app. Needs developer accounts at Apple and Google |
| 8 AI and voice | API tokens | MCP server, assistant, dictation |
| 9 Windows and network | - | Windows servers, UniFi, NetBox |
| 10 Production | **Partly:** installer, backup, restore, update, CI | Review by someone else, tagged release, signed images |

### Decisions that are needed

**1. A terminal in Fleet.** Today Fleet can only run what is on its list, so someone who breaks into Fleet gets no shell. A terminal removes that limit on every server where it is switched on.

| Option | Good | Bad |
|---|---|---|
| **A. Terminal as your own user, switched on for each server** (recommended) | One place to work. Needs a new code each time, ends by itself, and is recorded | Someone who takes over Fleet and an account reaches a shell on those servers |
| B. Termix beside it | Exists today, is in the catalog, and is separate from Fleet | A second login, and Fleet's audit log doesn't see it |
| C. Terminal as root | Least typing | Anyone who gets in owns every server. Not recommended |

**2. Where `patfixit.sh` lives.** Homelab or public, but not both.

### Where this differs from the master plan, and why

- **No Redis and no worker service.** One process follows a few dozen servers easily, and PostgreSQL keeps the jobs through a restart.
- **No scan of the network.** A server joins with one command and one approval, so nothing gets a login by accident.
- **No Komodo or MeshCentral yet.** Fleet does the Docker part itself. They are worth it only for something Fleet can't do.
- **Firewall, networks, disks and deleting backups** are not on the list of actions on purpose. Mistakes there can't be undone from a distance.

## The first roadmap

Plans, not promises. Each phase is one or more small pull requests and **ends with a stop for approval**. Fleet phases are called F0 to F9, so they don't get mixed up with the Console's phases.

## First, in patfixit-public

| Step | Size | Why first |
|---|---|---|
| Check and fix the Termix image address | S | Possible security problem on running hosts |
| Protect `main`, turn on private vulnerability reports | S | Everything else trusts this repository |
| Test the Console on a real machine, then merge #23, #24, #25 | S | The SAFE rules move from there |
| Console phase 2: SSH host keys and logins | M | Same rules as Fleet's host access |
| First tagged release | S | Fleet has to depend on a version |
| Console phase 3: `--json`, root-owned install path, read-only mode | M | F3 no longer waits for it, see decision 18 |

## Fleet

| Phase | Result you can use | Size | Main risk |
|---|---|---|---|
| **F0** | These documents | - | - |
| **F1 Base** (built, version 0.1) | Repository, CI, dev container, `install.sh`, HTTPS on port 7777, sign-up with approval, one-time codes, audit log, empty dashboard | L | Login mistakes |
| **F2a Read** (built, version 0.2) | Host gate (read key), joining with one approval. Live hosts, containers and apps, on a phone too | L | Hostile input to the gate |
| **F2b Alerts** (built, version 0.3) | Default alerts, Telegram and ntfy | M | Too many alerts, so that nobody reads them |
| **F2c API** (tokens built, version 0.3. MCP is open) | API tokens and a read-only MCP server | M | A leaked token |
| **F3 Act** (built, version 0.3, without backup details) | Backup details. Plans, approvals and the operate key: backup, update, deploy, logs and `diagnose` after a failure | L | Lost connections |
| **F4 Power** | Reboot, power off, SAFE TO UNPLUG, maintenance mode | L | **A wrong SAFE.** Needs real hardware |
| **F5 Look around** | Proxmox, Uptime Kuma, Beszel, Nginx Proxy Manager, Cloudflare: read-only | M | Changes in their interfaces |
| **F6 Decide** | Terminal: is Termix enough? | S | - |
| **F7 Native app** | iOS and Android, on-device dictation | XL | Store rules, second app to maintain |
| **F8 Assistant** | Explains a failure, suggests a listed action | M | Private data in logs, bad advice |
| **F9 Later** | Outbound agent, Proxmox start and stop, OpenID Connect, Windows hosts | L | Scope |

S, M, L and XL compare the phases with each other. They are not a time estimate. F1 to F4 make a complete, useful product. Everything after can be dropped without wasting it.

### Gate for F6

Build our own terminal only if at least one is true: Termix gets another serious flaw that stays open; its login or roles don't fit; or voice input can't be made safe in it. Size if built: XL, mostly security.

## Risks and limits

| Risk | Likely | Effect | Answer |
|---|---|---|---|
| **Too much scope for a small team** | High | High | Stop after F4 and use it. Buy or reuse the rest |
| Fleet becomes the way into every host | Medium | High | Fixed actions, separate keys, destructive off by default |
| SAFE shown wrongly | Low | High | Same rules and shared tests. Never call it a guarantee: ping can't see the disk |
| A flaw in Termix | High, going by its history | High | VPN only, own keys, quick updates |
| Outside interfaces change | High | Low | Small adapters that fail alone |
| Docker network hides what SAFE needs | Medium | Medium | Test early in F4. Host networking if needed |
| Raspberry Pi as Fleet host: SD card wear, little memory | Medium | Medium | Recommend an SSD, or a small VM |
| Three repositories drift apart | Medium | Medium | One place for code, contract tests |

**Limits that stay:** Fleet can't show SAFE for its own host. It can't see what is typed in Termix. It can't manage a host it can't reach. Its audit log can't prove itself against someone who controls the database.

## Decisions needed

| # | Question | Recommendation |
|---|---|---|
| 1 | Thin control plane, or build everything? | **Thin control plane** |
| 2 | Terminal at first? | **Termix**, updated and on the VPN |
| 3 | What happens to patfixit-homelab? | **Reference setup**, without a copy of the script |
| 4 | Phone at first? | **Web app**, native app in F7 |
| 5 | Reachable from the internet? | **No.** LAN and VPN |
| 6 | Where does Fleet run? | An always-on x86 machine or VM, **not powered by the PoE switch** |

This plan replaces the "Web Console" phases 3b, 3c, 4 and 5 in patfixit-public's roadmap. If it is approved, that file should point here.
