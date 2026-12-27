# PatFixIt Fleet: architecture

Status: **Built up to version 0.3: app, database, login, installer, live view, control, alerts and API tokens. The rest is planned.** [DECISIONS.md](../DECISIONS.md) wins where this document differs: the standard address is port 7777 without a proxy (7), and Fleet collects live metrics itself (10).

| Document | Content |
|---|---|
| [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) | Audit of the three repositories, and how they work together |
| [FRAMEWORK-EVALUATION.md](FRAMEWORK-EVALUATION.md) | Existing products, the technology stack, and the app integrations |
| [SECURITY_PLAN.md](SECURITY_PLAN.md) | Threats, login, credentials, approvals, audit |
| [INTEGRATION_MATRIX.md](INTEGRATION_MATRIX.md) | What is connected, how, and what is only planned |
| [DEVELOPMENT_STATUS.md](../DEVELOPMENT_STATUS.md) | What works today, and how it was tested |
| [API-DESIGN.md](API-DESIGN.md) | API, live events, database |
| [MOBILE-APPLICATION.md](MOBILE-APPLICATION.md) | Phone: web app first, native app later |
| [VOICE-COMMANDS.md](VOICE-COMMANDS.md) | Dictation that can't run anything |
| [IMPLEMENTATION_ROADMAP.md](../IMPLEMENTATION_ROADMAP.md) | Phases, size, risks, decisions |
| [BUILD-PROMPT.md](BUILD-PROMPT.md) | Prompt for building Fleet with an AI assistant, one approved phase at a time |

## The proposal in short

**Fleet is a thin control plane, not a new Portainer, Termix or Beszel.** Those already exist, and all three are in the PatFixIt catalog. Fleet builds what PatFixIt is good at, and none of the reviewed products showed:

- deploying from the PatFixIt catalog with a verified backup first and a rollback after;
- showing whether backups are really usable;
- **SAFE TO UNPLUG** and maintenance mode;
- one place for approvals and the audit log across all of it.

The rest is shown through adapters, with a link to the existing app for deep work.

## Diagram

```mermaid
flowchart TB
    subgraph clients["Clients"]
        web["Web app (PWA)<br/>desktop and phone"]
        native["Native app, later<br/>Expo"]
    end
    vpn["LAN or VPN"]
    npm["Nginx Proxy Manager<br/>HTTPS, access list"]
    subgraph fleet["Fleet host, Docker Compose"]
        core["fleet-core<br/>API, approvals, SAFE, scheduler"]
        db[("PostgreSQL")]
    end
    subgraph hosts["Managed Linux hosts"]
        gate["Host gate<br/>fixed list of actions"]
        engine["patfixit.sh"]
        docker["Docker"]
        shell["User shell"]
    end
    subgraph existing["Existing apps, through adapters"]
        pve["Proxmox VE"]
        mon["Beszel, Uptime Kuma"]
        edge["NPM, Cloudflare"]
    end
    term["Termix<br/>terminal, separate login"]
    ntfy["ntfy"]
    web --> vpn
    native --> vpn
    vpn --> npm
    npm --> core
    npm --> term
    core --> db
    core -- "SSH, pinned host keys" --> gate
    gate --> engine
    engine --> docker
    core -- "limited tokens" --> existing
    core --> ntfy
    term -- "SSH, its own keys" --> shell
```

## Components

| Component | Does | Does not |
|---|---|---|
| **fleet-core** (FastAPI) | API, login, roles, approvals, audit, scheduler, adapters, SAFE logic. Serves the web app | Hold a Docker socket, or accept free-form commands |
| **Web app** (React, Vite) | Dashboard, apps, backups, power, approvals. Phone layout first | Hold secrets, or decide what is allowed |
| **PostgreSQL** | State, job queue, audit | Keep more than 24 hours of metrics. Beszel does that |
| **Host gate** | A small root-owned program on each host. Runs only actions on its own list | Give a shell |
| **patfixit.sh** | Does the actual work, as today | Know about Fleet |
| **Termix** | Terminal, files, remote desktop | Share credentials with Fleet |

One core process and one database. No Redis, message broker, microservices or Kubernetes: a few hosts and a handful of users don't need them.

## How an action runs

Example: update Immich from a phone.

1. The app asks for a **plan**. The core runs `update --check immich` through the gate and shows what would change.
2. The core makes an **operation**: host, action, checked parameters, risk level, expiry.
3. The user approves. Disruptive actions need a fresh passkey or one-time code.
4. The core writes the audit entry, then calls the gate over SSH.
5. The gate checks the action again against its own list, then runs `patfixit.sh update immich`.
6. Output comes back live as plain text. The result, exit code and any rollback are stored.
7. On failure, the core offers `diagnose` and the app's logs beside the error.

If the connection is lost in between, the operation becomes **unknown**. It is never shown as succeeded, and never retried by itself.

## Infrastructure agent

**Start without an agent.** SSH is already on the hosts, is encrypted, and needs no new open port. The risk of SSH is the shell behind it, so Fleet's keys never get one:

```text
# authorized_keys of a dedicated user, one line for each key
restrict,command="/usr/local/lib/patfixit/gate read"    ssh-ed25519 AAAA... fleet-read
restrict,command="/usr/local/lib/patfixit/gate operate" ssh-ed25519 AAAA... fleet-operate
```

- `restrict` turns off terminals, port forwarding and agent forwarding.
- The gate reads one JSON request, checks action and parameters against a fixed list, and starts the program with separate arguments. No shell parses the request.
- The gate **and the copy of `patfixit.sh` it runs** belong to root. A clone in a user's home folder must never be what root runs remotely.
- The host decides what it allows. Destructive actions are off until its owner turns them on, on the host itself.

**An agent comes later, only if needed:** for hosts behind NAT, or live events that polling can't give. It would be one static Go program that connects **out** to the core over WebSocket and TLS. Its key pair is made on the host, enrolment uses a one-time token, and it has the same action list as the gate. It listens on no port. Komodo and Beszel both offer this outbound model today.

## SAFE TO UNPLUG

The rules in the Console stay exactly as they are and move to the core with the same test cases. Three are added:

1. The core never shows SAFE for the machine it runs on, or for a host that carries it.
2. The core must not get power from the PoE switch being worked on. The user confirms this for each device.
3. A client that loses the core stops showing SAFE at once. The state has a short expiry, so an old screen can't claim it.

The core has to be on the same network as the device, because the reference check depends on that. A Docker bridge can behave differently, so this is tested on a real network before the feature is offered.

## AI assistant

Optional, off by default. Fleet has to be fully useful without it.

- It gets **read-only** data about one problem: `diagnose`, logs, the failed operation. Known secrets are removed first, and the user sees what will be sent.
- Logs are untrusted text and can contain instructions. The assistant therefore **has no way to act**. It can suggest an action from the fixed list, which goes through the normal approval.
- The provider is a setting: a cloud API, or a local model so nothing leaves the network.
- Redaction can miss things. For sensitive hosts, use a local model or leave it off.

## Deployment

| | Development | Production |
|---|---|---|
| Start | Dev container, Compose with a fake host | Compose, images fixed by digest |
| Hosts | SSH container with a fake `poweroff` | Real hosts, enrolled one by one |
| HTTPS | Local certificate | Nginx Proxy Manager, certificate by DNS challenge |
| Data | Thrown away | Nightly dump, encrypted copy, restore test |

- **Database changes:** Alembic. CI upgrades a copy of the previous version each time. A verified backup comes before every upgrade.
- **Recovery:** the encryption key is kept outside the database backup. Without it, a restored Fleet can't use its stored credentials, and hosts have to be enrolled again. The restore guide says this first.
- **If Fleet is down,** `patfixit.sh`, cron backups and alerts keep working. They don't depend on it.
- **Fleet doesn't update its own host.** That stays a command in a terminal.

## GitHub Actions

Lint, types, unit tests, API contract, database upgrade, gate tests against a real `sshd`, browser tests at phone size, images for x86 and ARM64, dependency and secret scans. Releases come from a tag only, with signed images and a software list (SBOM).
