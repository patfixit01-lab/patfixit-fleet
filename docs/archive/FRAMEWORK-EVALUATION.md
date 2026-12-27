# Framework evaluation

Existing products come first. Technology is only chosen for what is left to build. Product facts were looked up in December 2026; points marked (J) are engineering judgement.

## 1. Existing products

| Product | Covers | Problem for Fleet | Verdict |
|---|---|---|---|
| **Termix** (Apache 2.0) | Terminal, files, remote desktop, Docker over SSH, Proxmox import, automations, roles, TOTP, passkeys, audit. **iOS and Android apps** | Holds SSH credentials for everything, and has a run of published flaws | **Integrate** for the terminal, kept apart from Fleet |
| **Komodo** (GPL-3.0) | Docker and Compose on many servers, agent, full API | Owns the deploy process, so it would replace PatFixIt's backup and rollback steps | Don't adopt. Learn from its agent |
| **Portainer** | Docker management, API | Same, and needs full Docker access | User's choice |
| **Beszel** | Host and container metrics. Its agent can't run commands | API stability isn't promised | **Integrate** for metrics |
| **Pulse** (MIT, paid tiers) | Proxmox and Docker monitoring, AI chat | Its phone access is in a paid tier | Optional for Proxmox-heavy setups |
| **Uptime Kuma** | Uptime checks | Its main API is internal | **Integrate**, reading only |

**The closest match is Termix.** It already has most of the vision's terminal and phone parts. Rebuilding those would take the most work and add the least. Fleet should build its own terminal only if the gate in [IMPLEMENTATION_ROADMAP.md](../IMPLEMENTATION_ROADMAP.md) says so.

### The Termix risk

| Flaw | Effect | Fixed |
|---|---|---|
| CVE-2025-59951 | The official Docker image gave out stored SSH hosts and passwords without login | 2025 |
| CVE-2026-45743 | One user could use another user's SSH session | 2026 |
| CVE-2026-45744, CVE-2026-45748 | Command injection on connected hosts | 2.3.2 |
| CVE-2026-53548 | A logged-in user could read other users' SSH passwords | 2026 |
| CVE-2026-79761 | Command injection when deploying a key | 2.5.1 |

That is a reason to contain it, not proof that a self-built terminal would be safer: web terminals are hard, and a new one has had no outside review. Conditions for using it:

- LAN or VPN only, never public. A fixed version, updated quickly.
- Its own SSH keys. Never Fleet's, and preferably keys that need a passphrase or a sudo password.
- One user for each person.

## 2. Technology for what is left

### Backend

| | For | Against |
|---|---|---|
| **FastAPI** (Python) | API description built in. Mature SSH (AsyncSSH), passkey and database libraries. Readable for an infrastructure engineer (J) | Second language beside TypeScript |
| NestJS (TypeScript) | One language with the web app | Much structure for one small service (J). Weaker SSH libraries (J) |
| Go | One small file to deploy | Slower to build forms and rules (J) |

**Choice: FastAPI.** The client code is generated from the API description, so sharing a language with the web app matters less.

### Web app

| | For | Against |
|---|---|---|
| **React with Vite** | Static files served by the core. No extra server | No server rendering, which an app behind a login doesn't need |
| Next.js | Strong for public sites | A second server process to run and patch, with no gain here |

**Choice: React and Vite, as an installable web app (PWA).**

### Phone

| | For | Against |
|---|---|---|
| **PWA first** | One codebase, no store, works on both phones | Weaker background use and dictation control |
| Expo, React Native | Native feel, biometrics, on-device dictation | A second app to maintain. Apple's programme costs $99 a year, and remote push needs it |

**Choice: PWA first, then Expo.** See [MOBILE-APPLICATION.md](MOBILE-APPLICATION.md).

### The rest

| Need | Choice | Considered | Why |
|---|---|---|---|
| Database | **PostgreSQL** | SQLite | A separate database role can be limited to *adding* audit entries, and it can hold the job queue. SQLite is simpler, and the fallback if memory is tight |
| Queue and cache | **None extra** | Redis | PostgreSQL is enough at this size |
| Jobs | Worker inside the core | Celery | One process to run |
| Live updates | **Server-sent events** | WebSocket | One direction is enough, and it reconnects by itself. WebSocket only for a terminal |
| Terminal | **Termix**, xterm.js if built later | - | See above |
| Login | Passkeys with a one-time code as fallback, from known libraries | Authentik, Authelia | No extra service for a few users. OpenID Connect can be added |
| Host access | SSH and the host gate | Ansible, own agent | Ansible is good for setup, but gives the core full shell rights |
| Speech | The phone's own recognizer, on the device | Whisper server | Audio stays on the phone |
| AI | Small provider interface | Agent frameworks | Only reads and suggests |
| Alerts | **ntfy** | Own push service | In use already, with apps for both phones |

## 3. Integrations

Every adapter has the same small shape: check, list, details, and named actions if any. It has its own limited credential and time limit. One that fails shows "unavailable" and stops nothing else.

| App | Interface | First version | Notes |
|---|---|---|---|
| Docker | Through `patfixit.sh` and the gate | Status, logs, deploy, update | No Docker socket in Fleet |
| Proxmox VE | REST API with tokens | Read: guests, storage, backups. Later start and stop | Token with `PVEAuditor`, plus `VM.PowerMgmt` later. Rights must be set on the user **and** the token. Token consoles reportedly need 9.0.13 or newer |
| Nginx Proxy Manager | REST API with a schema in its source | Read: hosts, certificate expiry | Login uses an account, so make a separate one with view rights |
| Cloudflare | Documented API | Read: DNS records, tunnel state | Token for one zone, read-only |
| Beszel | PocketBase API | Read: current load, alerts | Not promised to stay stable. Test each version |
| Uptime Kuma | `/metrics` with an API key | Read: up or down | The full interface is internal. Don't build on it |
| Portainer | Documented API | Link only | Would overlap with PatFixIt |
| Homarr | API in 1.x | Link; Fleet as a tile on its board | It is a dashboard itself |
| Home Assistant | REST API with a token | Later: offer SAFE state and alerts | Its tokens have the full rights of their user |
| Immich | Documented API with limited keys | Version and health | Content isn't Fleet's business |
| Nextcloud | Status page, server info | Version, maintenance mode | Same |
| Activepieces | Webhooks | Send events out | Incoming events can never start an action |

**Order:** Docker through PatFixIt, Proxmox, Uptime Kuma, Beszel, Nginx Proxy Manager, Cloudflare. The others are links until someone needs more. Interfaces for Cloudflare, Homarr, Home Assistant, Immich, Nextcloud, Activepieces and Portainer are from general knowledge and have to be checked when each adapter is built.

## Sources

- Termix: [repository](https://github.com/Termix-SSH/Termix), [releases](https://github.com/Termix-SSH/Termix/releases), [iOS app](https://apps.apple.com/app/id6752672071)
- Termix flaws: [CVE-2025-59951](https://www.tenable.com/cve/CVE-2025-59951), [CVE-2026-45743](https://www.sentinelone.com/vulnerability-database/cve-2026-45743/), [CVE-2026-45744](https://www.tenable.com/cve/CVE-2026-45744), [CVE-2026-45748](https://osv.dev/vulnerability/CVE-2026-45748), [CVE-2026-53548](https://osv.dev/vulnerability/CVE-2026-53548), [CVE-2026-79761](https://www.sentinelone.com/vulnerability-database/cve-2026-79761/)
- Komodo: [connecting servers](https://komo.do/docs/setup/connect-servers), [comparison with Portainer](https://lumadock.com/tutorials/portainer-vs-komodo)
- Beszel: [security](https://www.beszel.dev/guide/security), [REST API](https://www.beszel.dev/guide/rest-api)
- Pulse: [repository](https://github.com/rcourtman/Pulse)
- Uptime Kuma: [internal API](https://github.com/louislam/uptime-kuma/wiki/Internal-API)
- Nginx Proxy Manager: [API schema](https://github.com/NginxProxyManager/nginx-proxy-manager/tree/develop/backend/schema)
- Proxmox: [token rights and consoles](https://community.royalapps.com/t/royalts-proxmox-module-auth-methods/2350)
- Expo: [Apple's free and paid programme](https://expo.dev/blog/apple-developer-program-explained-free-vs-paid), [speech recognition](https://github.com/jamsch/expo-speech-recognition)
