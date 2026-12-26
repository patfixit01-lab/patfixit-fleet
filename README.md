# PatFixIt Fleet

One place to see and manage your machines and self-hosted apps, from a computer or a phone.

> **Planning stage.** Nothing is built yet, so there is nothing to install. For a working tool today, use [PatFixIt](https://github.com/patfixit01-lab/patfixit-public).

## What it will do

- **Overview:** hosts, containers, apps, live load and the age of each backup on one page.
- **Joining:** one command on a server and one approval. Its dashboard card and alerts follow by themselves.
- **Alerts** by Telegram and ntfy.
- **API and MCP:** programs and AI assistants can read and propose, never act.
- **Safe changes:** deploy and update apps with a verified backup first and a rollback if it fails.
- **Approvals:** risky actions show a plan and need a fresh login check. Everything goes in an audit log.
- **SAFE TO UNPLUG:** says when a device has really shut down, or says that it can't tell.
- **Maintenance mode** for planned work.

## What it won't do

Fleet is a thin control plane. It doesn't replace Portainer, Termix or Beszel; it shows their data or links to them. It accepts no free-form commands, holds no Docker socket, and is meant for your LAN or VPN, not the open internet.

## How it will work

```text
Browser or phone -> HTTPS, port 7777 -> Fleet -> SSH -> host gate -> system, Docker, patfixit.sh
```

Fleet reaches each host over SSH with a pinned host key. A small program there, the host gate, runs only a fixed list of actions and never gives a shell. If Fleet is down, `patfixit.sh` and its nightly backups keep working.

Planned stack: FastAPI, PostgreSQL, React with Vite, Docker Compose.

## Plan

| Phase | Result |
|---|---|
| F1 | Base: installer, login with a one-time code, audit log, empty dashboard |
| F2 | Live read-only view of hosts, containers and apps, alerts, API and MCP |
| F3 | Actions with approval |
| F4 | Power and SAFE TO UNPLUG |

F1 to F4 make a complete product. F3 needs a PatFixIt release with `--json` output first; F1 and F2 don't. Later phases are in the [roadmap](docs/ROADMAP.md).

## Documents

| Document | About |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Start here: parts and how an action runs |
| [Decisions](docs/DECISIONS.md) | What is decided |
| [Roadmap](docs/ROADMAP.md) | Phases and risks |
| [Security](docs/SECURITY.md) | Threats, login, roles, approvals |
| [API and database](docs/API-DESIGN.md) | Endpoints, events, tables |
| [Phone](docs/MOBILE-APPLICATION.md) | Web app first, native app later |
| [Voice input](docs/VOICE-COMMANDS.md) | Dictation that never runs anything |
| [Framework evaluation](docs/FRAMEWORK-EVALUATION.md) | What was compared, and why |
| [Repositories](docs/REPOSITORY-INTEGRATION.md) | How the three fit together |

## The three repositories

| Repository | Role |
|---|---|
| [patfixit-public](https://github.com/patfixit01-lab/patfixit-public) | The engine: `patfixit.sh` and the app catalog |
| **patfixit-fleet** | This platform. Uses released engine versions, never a copy |
| [patfixit-homelab](https://github.com/patfixit01-lab/patfixit-homelab) | Planned: a reference setup that installs both |
