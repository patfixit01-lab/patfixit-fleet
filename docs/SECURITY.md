# Fleet security design

Status: approved on 25 December 2026, not built yet. This is about **Fleet**. For the engine, see the `SECURITY.md` in `patfixit-homelab`.

Fleet can see everything and later change some things, so it is the most attractive target at home. The aim: **one stolen thing must not be enough to destroy data.**

## Rules

| Requirement | Design |
|---|---|
| MFA | Passkeys through Pocket ID. No passwords in Fleet |
| Roles | `viewer` reads, `operator` requests actions, `admin` manages sources, users and hosts. Checked on the server for every request; refused unless allowed |
| Short-lived tokens | Browser session in a secure, HTTP-only cookie: 30 minutes idle, 12 hours at most, can be revoked. No tokens in browser storage |
| Encrypted credentials | AES-256-GCM, key from a Docker secret file, not from the database. API answers never contain a stored secret |
| Outbound-only agents | Hosts open no port for Fleet |
| No raw Docker socket | Not in Core, worker, agent or web app. Beszel's agent gets a filtered, read-only socket |
| Approval | Destructive jobs need a new passkey check for that exact job |
| Audit | Every login, change, request, approval, refusal and result |
| Dictation | Inserts text, never sends Enter. See [VOICE-COMMANDS.md](VOICE-COMMANDS.md) |

## Risk levels

| Level | Examples | Needs |
|---|---|---|
| Read | Status, logs | `viewer` |
| Low | Back up now, verify a backup | `operator` |
| Medium | Restart or update one app | `operator`, a summary, a second click |
| High | Shut down a VM, remove an app (data kept) | `operator`, new passkey check |
| **Not offered** | Purge, restore, delete a VM, volume or snapshot, storage, firewall or DNS changes | Done by hand on the host |

An approval is tied to the action, target and arguments by a hash. It works once and expires after 5 minutes. If anything changes, it is void. With one admin, that person approves with their passkey; with more, "someone else must approve" can be turned on.

## Agent

- A random 256-bit key per host, stored on the host in a root-owned file that only the agent can read.
- TLS is always checked. Each request carries an HMAC over method, path, time, a one-time number and the body. Old or repeated requests are refused.
- To check an HMAC, Core needs the key itself, so it is stored **encrypted** like other credentials, not only as a hash.
- Jobs name one host, expire after 5 minutes, and have an ID that the host remembers.
- The list of allowed actions is a **root-owned file on the host**. A hacked Core can only ask for what that file allows.
- `sudo` allows one root-owned helper with fixed arguments, not `patfixit.sh` directly, no shell, no wildcards.
- Revoking an agent works at its next request.

**Must be fixed first:** `purge` and `restore` skip their question when there is no terminal ([S1](REPOSITORY-INTEGRATION.md#security-and-safety-issues)). No agent may run before that.

## Terminal

A terminal cannot be made safe with a list of forbidden commands. Limits come from the account behind it:

- Termix logs in with its own SSH user per host: **no `sudo`, not in the `docker` group.** Membership of that group equals root.
- For root work you type your `sudo` password. Termix does not store it.
- Consequence: Termix's Docker screens do not work with that user. Use Portainer, or Fleet's actions from Phase 5.
- Host keys are confirmed at setup. An advisory in November was about unconfirmed keys.
- Plugins: only the ones needed, from the official registry, updated soon after security releases.
- Session recording is off by default, since recordings can contain secrets.

## Credentials for each tool

| Tool | Least access |
|---|---|
| Proxmox | Token with privilege separation, `PVEAuditor` |
| Beszel | Normal user with read-only access to the systems |
| Uptime Kuma | API key, only good for `/metrics` |
| Nginx Proxy Manager | Separate user that may only view. The API needs a login, so its password is stored encrypted |
| Cloudflare | API token limited to reading the chosen zone and tunnel |
| Immich | API key with `server.about`, `server.statistics`, `server.storage` |
| Home Assistant | Separate non-admin user. A long-lived token lasts 10 years, so rotate it yearly |
| Nextcloud | Monitoring token only |
| Portainer | None. Fleet only links to it |

Addresses of sources are set by an admin and limited to approved networks. Redirects are not followed and certificates are checked, so Fleet cannot be used to reach other systems.

## Threats

| Threat | Answer | What remains |
|---|---|---|
| Stolen browser session | Short life, new passkey check for high risk | Can read, and do low and medium actions until it ends |
| Core is hacked | Host-side list, read-only tokens, purge and restore not offered | All status data and stored tokens leak; allowed actions can be abused |
| Agent key stolen | Works for one host only; can be revoked | False status for that host |
| Termix is hacked | Users without `sudo` | Whatever those users can read |
| Database backup stolen | Backup encrypted, master key kept apart | None if both are kept apart |
| Fake text in logs | Shown as plain text, never as HTML or as a command | Can mislead a reader |
| Text in logs that instructs the AI | AI has no tools that change anything | A bad suggestion; you decide |
| Admin deletes traces | Database user cannot change audit rows; linked hashes; daily copy elsewhere | Root on the Fleet host can still stop logging |
| Bad package or image | Lock files, pinned digests, scans in CI | New, unknown problems |
| Lost passkey | Two passkeys per admin; recovery on the host | Needs access to the host |

## AI help

Off until you turn it on. It sees only what you pick, after known secret patterns are removed. Removal is never perfect, so a local model is the safer choice for logs. It may explain and suggest a command as text. It cannot run, approve or insert anything.

## Network

- LAN or VPN only by default. No port forwarding.
- Behind Nginx Proxy Manager, Core trusts forwarded addresses from that proxy alone.
- If you choose Cloudflare Tunnel: put Access in front, keep Fleet's own login, and remember that Cloudflare can read the traffic.
- Strict Content Security Policy, no embedding in other pages, protection against cross-site requests, rate limits on login and approval.

## Before each release

Tests for every role on every route, including attempts to reach another host's data; replayed and changed agent messages; changed jobs after approval; secrets missing from logs and API answers. A separate security review before Phase 4 and before Phase 5.
