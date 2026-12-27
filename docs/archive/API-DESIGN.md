# API and database

> This is the design from before it was built. What works today is in [API.md](../API.md).

REST with JSON under `/api/v1`, described by OpenAPI. Client code for the web and native app is generated from that description.

## Rules

- **No endpoint takes a command.** Clients choose an action by name, with checked parameters.
- Every change is an **operation** that can be followed, and is either planned or approved, never both in one call.
- Changes carry an `Idempotency-Key`, so a double tap or a retry on a bad connection starts nothing twice.
- Errors use one format (RFC 9457) with a stable code. They hold no secrets or internal paths.
- Lists are paged with a cursor. Times are UTC.
- Rights are checked on the server for every request, against the host in question.

## Main endpoints

| Method and path | Does | Role |
|---|---|---|
| `POST /auth/login`, `POST /auth/totp` | Log in with password and one-time code | - |
| `POST /auth/passkey/options`, `POST /auth/passkey/verify` | Log in with a passkey, only with a hostname | - |
| `POST /auth/step-up` | Fresh check for risky actions | Any |
| `GET /auth/sessions`, `DELETE /auth/sessions/{id}` | See and end sessions | Any |
| `GET /hosts`, `GET /hosts/{id}` | Hosts with state and time of the last check | Viewer |
| `POST /hosts` | Start enrolment, returns the host key to compare | Admin |
| `POST /hosts/{id}/trust` | Pin the host key | Admin |
| `GET /hosts/{id}/apps` | Deployed apps and state | Viewer |
| `GET /hosts/{id}/apps/{app}/logs` | Last lines, limited | Operator |
| `GET /hosts/{id}/backups` | Age, checksum result, last restore test | Viewer |
| `GET /catalog` | Apps that can be deployed | Viewer |
| `POST /operations/plan` | What would happen. Changes nothing | Operator |
| `POST /operations/{id}/approve` | Approve this plan and start | By risk level |
| `POST /operations/{id}/cancel` | Cancel before it starts | Operator |
| `GET /operations/{id}`, `GET /operations/{id}/output` | Progress and output | Operator |
| `GET /integrations`, `GET /integrations/{id}/resources` | Data from adapters | Viewer |
| `GET /alerts`, `POST /alerts/{id}/ack` | Alerts | Viewer, Operator |
| `GET /audit` | Audit log | Admin |
| `GET /events` | Live updates | Any |

## An operation

```json
POST /api/v1/operations/plan
{ "host": "h_01", "action": "app.update", "params": { "app": "immich" } }

201 Created
{
  "id": "op_7f3",
  "risk": 2,
  "summary": "Update immich on demo-host",
  "effects": ["New image for 2 containers", "Verified backup first", "Rolls back if it fails"],
  "requires": ["confirm", "step_up"],
  "plan_hash": "sha256:...",
  "expires_at": "2026-12-25T20:05:00Z"
}
```

Approval sends `plan_hash` back. If anything changed since, it fails with `plan_changed` and a new plan is needed.

```text
planned -> approved -> running -> succeeded
   |           |           |----> failed -> rolled_back
   v           v           '----> unknown   (connection lost)
expired    cancelled
```

`unknown` needs a person. The core checks the host's state and shows it, but doesn't decide.

## Live events

`GET /events` is a server-sent event stream. Each event has an ID, so a client that reconnects gets what it missed.

`host.state`, `operation.changed`, `operation.output`, `alert.raised`, `power.phase`

`power.phase` carries `valid_until`, a few seconds ahead. A client must take SAFE away when that time passes without a new event.

Nginx Proxy Manager buffers responses by default. The stream sends `X-Accel-Buffering: no` and a regular heartbeat.

## Between core and host gate

One JSON request on standard input, JSON lines on standard output.

```json
{"v": 1, "op": "op_7f3", "action": "app.update", "params": {"app": "immich"}}
```

```json
{"v": 1, "type": "output", "text": "..."}
{"v": 1, "type": "result", "exit": 0, "engine": "21.0.0"}
```

The gate refuses unknown actions, unknown fields, app names outside the catalog, requests over 8 KB, and an operation number it has seen before.

**Needed from `patfixit.sh` before F3:** `--json` for `status`, `health`, `inventory`, `update --check`, `verify-backup` and `diagnose`, with a version number in the format.

## Database

| Table | Holds | Notes |
|---|---|---|
| `users`, `passkeys`, `totp` | People and login | One-time code secrets are encrypted |
| `sessions` | Web and app sessions | Only a hash of the token |
| `roles`, `host_grants` | Who may do what, where | |
| `hosts` | Name, address, pinned host key, engine version, allowed risk level | |
| `credentials` | Encrypted secrets | Never returned by the API |
| `host_state` | Latest state for each host | One row each, overwritten |
| `apps`, `backups` | Last known apps and backup checks | A cache. The host has the truth |
| `operations`, `operation_output` | Actions and their output | Output is deleted after 30 days |
| `approvals` | Who approved which plan hash | |
| `integrations`, `resources` | Adapters and their cached data | |
| `alerts` | Open and past alerts | |
| `audit_log` | See [SECURITY_PLAN.md](SECURITY_PLAN.md) | Add only |
| `jobs` | Queue and schedule | Claimed with `FOR UPDATE SKIP LOCKED` |

- Three database roles: one owns the tables and upgrades them, one is used by the core, one only reads the audit log for export.
- Hosts are the source of truth. If the cache is lost, the next check fills it again.
- Fleet keeps 24 hours of metrics. Longer history stays in Beszel.
