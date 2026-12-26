# Fleet API

Status: approved on 25 December 2026, not built yet. FastAPI produces the OpenAPI file; this page sets the rules.

## Rules

- Base path `/api/v1` for the web app, `/agent/v1` for agents. Separate logins; neither works on the other.
- JSON, UTC times (RFC 3339), UUIDs, lists with a cursor.
- Errors use `application/problem+json` (RFC 9457) with a stable `code`.
- Anything that changes state needs a CSRF token. Creating a job needs an `Idempotency-Key`.
- New fields may appear in `v1`. Removing or changing one needs `v2`. CI compares the OpenAPI file with the last release.
- No endpoint accepts a free command. No endpoint returns a stored secret.

## Phase 1: read-only

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/auth/login`, `/auth/callback` | none | OpenID Connect login with PKCE |
| POST | `/auth/logout` | any | End the session |
| GET | `/me` | any | Name and roles |
| GET | `/overview` | viewer | Totals and problems first |
| GET | `/hosts`, `/hosts/{id}` | viewer | Hosts, VMs and LXCs |
| GET | `/resources?kind=&state=&host=` | viewer | Containers, guests, monitors |
| GET | `/alerts` | viewer | Open and past alerts |
| GET | `/events` | viewer | Live changes (Server-Sent Events) |
| GET, POST, PATCH, DELETE | `/sources` | admin | Connections; secrets can be written, not read |
| POST | `/sources/{id}/test` | admin | Test a connection |
| GET | `/audit` | admin | Audit log |
| GET | `/healthz`, `/readyz` | none | Status without details |

"Read-only" means towards your servers. Admins can still change Fleet's own settings.

```json
{
  "id": "6f0c…",
  "kind": "container",
  "name": "patfixit_immich",
  "host": { "id": "91ab…", "name": "docker-1" },
  "state": "running",
  "health": "healthy",
  "source": { "kind": "beszel", "status": "ok" },
  "observed_at": "2026-12-25T18:00:00Z",
  "links": { "open": "https://portainer.example.internal/" }
}
```

If a source stops answering, its records keep their last state and `source.status` becomes `stale`. The page must show that.

## Phase 3: agent and backups

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/hosts/{id}/enrollments` | One-time token (admin) |
| GET | `/api/v1/backups` | Age and result per host |
| POST | `/agent/v1/enroll` | Swap the token for a key |
| POST | `/agent/v1/reports` | Send JSON from the engine |
| GET | `/agent/v1/jobs?wait=30` | Wait for work (Phase 3: read-only reports) |
| POST | `/agent/v1/jobs/{id}/events` | Progress and result |

A report names the engine version and `schema_version`. An unknown version is refused with a clear message, never guessed.

## Phase 5: actions

| Method | Path | Role |
|---|---|---|
| GET | `/hosts/{id}/actions` | viewer |
| POST | `/jobs` | operator |
| GET | `/jobs/{id}` | viewer |
| POST | `/jobs/{id}/approve` | operator, new passkey check |
| POST | `/jobs/{id}/cancel` | operator |

```json
{ "host_id": "91ab…", "action": "app.update", "args": { "app": "ntfy" } }
```

```mermaid
stateDiagram-v2
  [*] --> awaiting_approval: high risk
  [*] --> queued: low or medium
  awaiting_approval --> queued: approved
  awaiting_approval --> expired: 5 minutes
  queued --> running: agent takes it
  queued --> expired: 5 minutes
  queued --> cancelled
  running --> succeeded
  running --> failed
  running --> unknown: agent lost
```

`unknown` is important: if contact is lost during an update, Fleet does not know the result, says so, and **does not try again by itself**.

First actions: `app.backup`, `backup.verify`, `app.restart`, `app.update`. Restart needs a new engine command, since today it exists only in the menu.

## Integrations

| Tool | Interface | Phase | What Fleet shows |
|---|---|---|---|
| Beszel | REST (PocketBase); may change in minor releases | 1 | Hosts, containers |
| Proxmox | Official REST | 1 | Nodes, VMs, LXCs, storage; backup jobs in 3 |
| Uptime Kuma | `/metrics` with API key. Its other interface is internal, so Fleet does not use it | 1 | Uptime |
| Portainer | Link only | 1 | "Open in Portainer" |
| Homarr | A link tile to Fleet; [Homarr has its own API](https://homarr.dev/docs/management/api/) | 1 | Fleet on your start page |
| Nginx Proxy Manager | REST; the project ships its own OpenAPI file | 3 | Proxy hosts, certificate expiry |
| Cloudflare | Official REST | 3 | Tunnel state, DNS records |
| Immich | Official REST with limited keys | 3 | Version, storage |
| Nextcloud | `serverinfo` | 3 | Version, storage, pending updates |
| Home Assistant | Official REST | 3 | Version, chosen sensors |
| Activepieces | Webhooks. **API keys are a paid feature** | 5 | Fleet sends events to a flow |

Activepieces may receive events but may not start Fleet actions.
