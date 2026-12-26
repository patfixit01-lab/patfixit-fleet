# PatFixIt Fleet: architecture

Status: **proposal, waiting for approval** (25 December 2026). Nothing described here is built.

Related: [audit and repositories](REPOSITORY-INTEGRATION.md) · [framework evaluation](FRAMEWORK-EVALUATION.md) · [security](SECURITY.md) · [API](API-DESIGN.md) · [mobile](MOBILE-APPLICATION.md) · [voice](VOICE-COMMANDS.md) · [roadmap and risks](ROADMAP.md) · [decisions](DECISIONS.md)

## In short

Fleet is a **small service that shows what your existing tools already know, on one page**, and later runs a short list of approved PatFixIt actions. It does not replace Portainer, Beszel, Uptime Kuma or Termix.

- **Fleet builds:** the combined view, PatFixIt backup and update status, approvals and the audit log.
- **Fleet reuses:** Beszel (hosts and containers), Uptime Kuma (uptime), Proxmox's API (VMs and LXCs), Termix (terminal and phone app), Pocket ID (login), ntfy (push), `patfixit.sh` (every change to an app).

## Assumptions

The CONTEXT section of the brief arrived with its placeholders unfilled. These assumptions stand in for it. A different answer changes the part named.

| Topic | Assumed | If wrong, this changes |
|---|---|---|
| Users | One admin, maybe family with view access | Approval by a second person |
| Network | Private network plus a VPN (Tailscale or WireGuard) | Access layer |
| Languages | Python and TypeScript | Backend and agent choice |
| Hardware | One to three Proxmox nodes, under 200 containers | Polling and database sizing |
| Budget | No Apple developer fee yet | Phone app choice |
| Phase 1 is done when | One page shows every container and the status of every VM and LXC | Phase 1 scope |

## Diagram

```mermaid
flowchart TB
  subgraph clients[Your devices, on the LAN or VPN]
    PWA[Fleet web app / PWA]
    TXM[Termix app<br/>iOS and Android]
  end
  subgraph fleet[Fleet host, Docker Compose]
    PX[HTTPS: Nginx Proxy Manager]
    CORE[Fleet Core<br/>FastAPI]
    WRK[Worker<br/>polling, jobs]
    DB[(PostgreSQL)]
    ID[Pocket ID<br/>passkey login]
    TX[Termix<br/>terminal]
  end
  subgraph sources[Existing tools, read-only]
    BZ[Beszel]
    UK[Uptime Kuma]
    PVE[Proxmox API]
    OTH[NPM, Cloudflare, Immich,<br/>Nextcloud, Home Assistant]
  end
  subgraph host[Each PatFixIt host, Phase 3]
    AG[Fleet agent<br/>no open port]
    HLP[Root-owned helper<br/>fixed list of actions]
    ENG[patfixit.sh]
  end
  PWA --> PX --> CORE
  TXM --> PX --> TX
  CORE --- DB
  WRK --- DB
  CORE -. login .-> ID
  TX -. login .-> ID
  WRK --> BZ & UK & PVE & OTH
  WRK --> NT[ntfy push]
  AG == outbound HTTPS ==> PX
  AG --> HLP --> ENG
  TX -- SSH, user without sudo by default --> host
```

Phase 1 is only the PWA, Core, Worker, PostgreSQL, Pocket ID, and three sources: Beszel, Uptime Kuma and Proxmox.

## Components

| Part | Job | Size |
|---|---|---|
| **Core** (FastAPI) | API, login session, roles, approvals, audit; serves the web app | M |
| **Worker** (same image, second process) | Polls sources, runs jobs, sends alerts | M |
| **Web app** (React, Vite, TypeScript) | Installable PWA, works on a phone | M |
| **Adapters** (one Python module each) | Turn a tool's API into Fleet's common records | S each |
| **Agent** (Python, standard library only) | Runs engine commands on a host, calls out only | L |
| **PostgreSQL** | State, jobs, audit | S |

Every adapter has the same shape: `check()`, `capabilities()`, `collect()`. An action method exists only once its phase is approved. Every record carries its source, its time, and a state of `ok`, `stale`, `denied` or `unreachable`. **A failed read is shown as unknown, never as healthy.**

### Why the live updates are simple

The browser gets changes over Server-Sent Events, which needs only plain HTTPS. The agent uses long polling over HTTPS. The only WebSocket is Termix's own terminal.

## Data sources for Phase 1

| Need | Source | Why this one |
|---|---|---|
| Hosts: CPU, memory, disk | Beszel | Its agent already connects outward |
| Containers: state, health, image, stack | Beszel | Already collected; works through a filtered socket (`DOCKER_HOST`) |
| VMs and LXCs | Proxmox API | Token with separated privileges and the `PVEAuditor` role |
| Website and service uptime | Uptime Kuma | `/metrics` with an API key |
| Details and changes | A link to Portainer, Beszel, Kuma or Proxmox | Fleet does not rebuild those screens |

Beszel says its API structure may change in minor releases. Its adapter is therefore pinned to tested versions and checks the version before reading.

## Database

PostgreSQL, with Alembic migrations. Time-series history stays in Beszel; Fleet keeps current state only.

```mermaid
erDiagram
  site ||--o{ host : has
  source ||--o{ resource : reports
  host ||--o{ resource : runs
  host ||--o| agent : "Phase 3"
  host ||--o{ backup_report : has
  app_user ||--o{ role_grant : has
  app_user ||--o{ job : requests
  host ||--o{ job : targets
  job ||--o{ approval : needs
  job ||--o{ job_event : logs
  source ||--o| secret : uses
```

| Table | Main columns | Phase |
|---|---|---|
| `app_user` | id, oidc_subject (unique), display_name, disabled_at | 1 |
| `role_grant` | user_id, role (`viewer`, `operator`, `admin`), site_id (null = all) | 1 |
| `session` | id_hash, user_id, created_at, last_seen_at, expires_at, auth_time, revoked_at | 1 |
| `site` | id, name | 1 |
| `host` | id, site_id, name, kind (`physical`, `vm`, `lxc`), parent_host_id | 1 |
| `source` | id, secret_id, kind, base_url, tls_ca, enabled, version_seen, last_ok_at, last_error | 1 |
| `secret` | id, purpose, ciphertext, nonce, key_id, rotated_at | 1 |
| `resource` | id, source_id, host_id, kind, external_id, name, state, health, attrs (jsonb), observed_at; unique (source_id, kind, external_id) | 1 |
| `alert` | id, fingerprint, severity, opened_at, resolved_at, acknowledged_by | 1 |
| `audit_event` | id, at, actor, action, target, result, detail (jsonb), prev_hash, hash | 1 |
| `backup_report` | host_id, archive, made_at, verified_at, result, warnings, reported_at | 3 |
| `agent` | host_id, secret_id, version, last_seen_at, revoked_at | 3 |
| `enrollment` | token_hash, host_id, expires_at, used_at | 3 |
| `job` | id, host_id, action, args (jsonb), args_hash, risk, state, requested_by, expires_at, idempotency_key | 5 |
| `job_event` | job_id, seq, at, stream, text (redacted) | 5 |
| `approval` | job_id, args_hash, approved_by, auth_time, expires_at, decision | 5 |

Agent keys are stored encrypted in `secret`, like source credentials; see [SECURITY.md](SECURITY.md#agent). The database user that Core runs as may only insert and read `audit_event`, not change or delete it.

## Agent (Phase 3)

Only for what no existing tool knows: PatFixIt backup age, verified backups, available updates, `diagnose`.

1. An admin creates a one-time enrolment token, valid for 15 minutes.
2. The agent sends it once and receives its own key.
3. The agent asks `GET /agent/v1/jobs` over HTTPS and waits up to 30 seconds for an answer. **No port is opened on the host.**
4. It accepts only action names from a **root-owned policy file on that host**. Core cannot extend that list.
5. It calls a root-owned helper with checked arguments. It never builds a shell command from text.
6. It drops jobs that have expired, were already run, or name another host.

It is a single readable Python file without packages, run by systemd as its own user, not in the `docker` group. Proxmox nodes do not need it.

## Deployment

- **Development:** Dev Container with PostgreSQL and recorded, cleaned replies from each source. No real host needed.
- **Production:** Docker Compose. Images pinned by digest, non-root, read-only file system, `no-new-privileges`, no Docker socket. Database on an internal network without a published port.
- **HTTPS:** Nginx Proxy Manager in front, on the LAN or VPN. Cloudflare Tunnel with Access is an option, not the default.
- **CI (GitHub Actions):** ruff, mypy, pytest with a real PostgreSQL, a migration up-and-down test, TypeScript checks, Playwright, an OpenAPI diff, gitleaks and an image scan. Actions pinned to commit SHAs, as the existing workflow does.
- **Release:** a tag builds images for amd64 and arm64. You install a release by hand. CI has no access to your servers.

Do not run Fleet's only copy on the machine it watches most closely. If that host fails, Fleet fails too. Uptime Kuma on another machine should watch Fleet.

## Backup and restore of Fleet's own data

| What | How | Where |
|---|---|---|
| PostgreSQL | Nightly `pg_dump -Fc`, plus one before each upgrade | Encrypted with `age` to a second machine or NAS |
| Fleet master key | Once, by hand | Password manager, **never beside the database backup** |
| Pocket ID data | Nightly, with its own encryption key kept apart | Same as PostgreSQL |
| Compose file and settings | Git, without secrets | GitHub |
| Termix data | Nightly copy while stopped, or its own export | Same as PostgreSQL |

Keep 7 daily, 4 weekly and 6 monthly copies. Target: lose at most 24 hours of data, be back within an hour.

**Restore**
1. Install the same Fleet version on a clean host.
2. Put the master key back.
3. `pg_restore` into an empty database, then start Core. Migrations run.
4. Revoke all sessions. Cancel every job that was waiting. **A restored database must never replay an old action.**
5. Check that the audit chain is intact and every source answers.

If the master key is lost, the dashboard data survives but every source token must be entered again. If login is lost, a command on the host (`fleet admin recover`) creates one single-use admin link and writes it to the audit log.

A restore test runs in CI on every release, and by hand once a quarter. A backup that was never restored does not count as one.
