# Fleet roadmap

Status: approved on 25 December 2026. Each phase starts only after you approve it, and is made of small pull requests. Size: S, M or L compares the work; it is not a time estimate.

| Phase | Result | Size | Changes servers? |
|---|---|---|---|
| 0 | This proposal | S | No |
| **1** | **One read-only page: all containers and VMs** | M | No |
| 2 | Engine is safe to call from a program | M | Only `patfixit-homelab` code |
| 3 | Backup status, agent, more integrations | L | Installs an agent |
| 4 | Terminal and dictation | M | You type commands |
| 5 | A few actions with approval | L | Yes |
| 6 | AI help, suggestions only | M | No |
| 7 | Own native app, only if needed | L | No |

## Phase 1: read-only overview

**Before the start:** the answers in [DECISIONS.md](DECISIONS.md#open-needs-an-answer) and a fixed HTTPS name for Fleet.

| Part | Size |
|---|---|
| Repository, dev container, CI, Compose, migrations | S |
| Login with Pocket ID, roles, sessions, audit | M |
| Beszel adapter | S |
| Proxmox adapter | S |
| Uptime Kuma adapter | S |
| Overview page and PWA | M |
| Fleet backup and restore, tested | S |

**Done when**
- Every container that Beszel sees and every VM and LXC is on one page with its state.
- Turning off a source shows "stale" within two minutes, never "healthy".
- The tokens cannot change anything, proven by trying.
- Fleet was restored from a backup on a clean machine.
- It has run for two weeks without a wrong status.

If Beszel does not run on every Docker host yet, installing its agent there with a filtered socket is your part.

## Phase 2: engine contract

In `patfixit-homelab`: confirmation fix (S1), read-only mode, fixed path, JSON, one lock. Details in [REPOSITORY-INTEGRATION.md](REPOSITORY-INTEGRATION.md#how-the-repositories-work-together). It does not depend on Phase 1. **S1 is worth doing at once.**

**Done when** old output and exit codes are unchanged, JSON is checked against a schema, and no destructive command runs without explicit confirmation.

## Phase 3: backups, agent, integrations

Agent with reports only, backup page, then Nginx Proxy Manager, Cloudflare, Immich, Nextcloud and Home Assistant, one pull request each.

**Done when** every PatFixIt host shows the age and check result of its last backup, and a port scan shows nothing new on the host.

## Phase 4: terminal and dictation

1. Try Termix: phone, passkey login, SSH user without `sudo`, host keys, backup of its data.
2. Security review, including its recent advisories. **Stop here if it fails.**
3. Dictation as in [VOICE-COMMANDS.md](VOICE-COMMANDS.md).

## Phase 5: actions

Back up, verify, restart and update one app. Then, if wanted, start and shut down a VM. Purge and restore stay on the host.

**Done when** the tests in [SECURITY.md](SECURITY.md#before-each-release) pass, and a cut connection during an update gives "unknown" and no second try.

## Phase 6: AI help

Explain an alert or a log and suggest what to check. Read-only, redacted, off by default.

## Phase 7: own native app, only if needed

Build it only if, after two months of use, **both** are true:
- a needed feature cannot be done in the PWA, a Termix plugin or a Termix contribution;
- you accept the Apple fee and regular Expo upgrades.

## Top risks

| # | Risk | Chance | Damage | Answer |
|---|---|---|---|---|
| 1 | Fleet becomes the key to everything | Medium | High | Read-only first, VPN only, least access, list of actions on the host |
| 2 | Too much for one maintainer | High | High | Reuse, one phase at a time, stopping after any phase leaves something useful |
| 3 | Engine deletes data when called without a terminal | High if ignored | High | S1 before any agent |
| 4 | Dependence on Termix: young, fast, many advisories | Medium | High | Users without `sudo`, few plugins, replaceable by design |
| 5 | Tools change their APIs, above all Beszel | High | Medium | Version checks, recorded tests, "stale" instead of wrong |
| 6 | Wrong status trusted | Medium | Medium | Time and source on every record |
| 7 | Dictation runs something | Low | High | No Enter, line breaks removed twice, tests |
| 8 | Fleet runs on the host that fails | Medium | Medium | Watch it from another machine |
| 9 | Locked out: lost passkey or key | Medium | Medium | Two passkeys, recovery on the host, key in a password manager |

## Technical limits

- Beszel sees only hosts where its agent runs.
- Uptime Kuma's supported interface shows monitors but cannot manage them.
- Activepieces' API needs a paid plan; only webhooks are used.
- Portainer CE cannot limit a token enough for Fleet to store one.
- A PWA cannot do reliable background work on a phone.
