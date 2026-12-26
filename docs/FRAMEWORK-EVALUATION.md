# Framework evaluation

Checked on 25 December 2026 against project pages, licences and documentation. Items marked † were not verified and are general knowledge.

## The main question: build or reuse?

[Termix](https://github.com/Termix-SSH/Termix) is already in the PatFixIt catalog, and it now covers much of the original vision: web terminal, native iOS and Android apps, Docker, Proxmox, passkeys, roles, audit log, approvals and an AI assistant. It is Apache-2.0 and very active.

| Option | For | Against | Decision |
|---|---|---|---|
| Build everything | Full control | Repeats years of others' work; permanent security duty for one person | **No** |
| Termix only | Most features today | Knows nothing about PatFixIt backups; one tool would hold all access; 30 or more security advisories, several high, since November | **No** |
| **Small Fleet service, Termix for the terminal** | Small code base; either part can be replaced | Two tools to update | **Yes** |

The advisories also show that the project looks for and publishes its problems. They are the reason Fleet gives Termix no admin power by default.

## Other platforms

| Project | Good at | Licence | Decision |
|---|---|---|---|
| [Beszel](https://www.beszel.dev/) | Host and container status; agent can connect outward | MIT | **Use** as main source |
| [Uptime Kuma](https://github.com/louislam/uptime-kuma) | Uptime checks | MIT | **Use** |
| [Portainer CE](https://docs.portainer.io/) | Docker management | Zlib | **Link.** Role-based access is a Business feature, so a stored token would be too powerful |
| [Komodo](https://komo.do/docs/setup/connect-servers) | Compose across hosts; agent can connect outward | GPL-3.0 | **Not now.** It would be a second writer beside `patfixit.sh` |
| [Pulse](https://github.com/rcourtman/Pulse) | Proxmox monitoring | MIT | **Keep in mind** if the Proxmox adapter grows |
| [Arcane](https://github.com/getarcaneapp/arcane) | Docker management | BSD-3-Clause | **No**, overlaps Portainer |

## Phone: Expo/React Native or PWA

| | For | Against |
|---|---|---|
| **PWA** | No store, no yearly fee, one code base, instant updates | Weaker background use and speech recognition; must be added to the home screen by hand on iOS |
| **Expo** (SDK 58, React Native 0.88) | Native terminal keyboard, secure storage, on-device speech | Apple fee for store or TestFlight use†, app review, SDK upgrades several times a year |

**Decision: PWA first.** Termix's native app covers the terminal. Expo stays the choice if an own app is ever needed; the gate is in the [roadmap](ROADMAP.md#phase-7-own-native-app-only-if-needed).

## Web: Next.js or Vite

| | For | Against |
|---|---|---|
| Next.js | Server rendering, large ecosystem | A second server next to the API; strengths do not matter behind a login |
| **React with Vite** | Static files served by Core; one process less to secure | No server rendering |

**Decision: React with Vite and TypeScript.** The API client is generated from OpenAPI.

## Backend: FastAPI or NestJS

| | For | Against |
|---|---|---|
| **FastAPI** | Small, OpenAPI built in, same language as the agent, good for many API calls at once | Types are checked by tools, not by the language |
| NestJS | One language with the web app; firm structure | More framework than this service needs; the agent would need Node on each host |

**Decision: FastAPI**, with SQLAlchemy and Alembic. If you only want to maintain TypeScript, NestJS is a fair alternative and the design stays the same.

## Data

| | For | Against | Decision |
|---|---|---|---|
| **PostgreSQL** | Safe parallel jobs (`SKIP LOCKED`), strict permissions for the audit table, solid backup tools | One more container | **Yes** |
| SQLite | No server | One writer at a time; no permissions per table | No |
| Redis | Fast queue and messaging | Another store to secure and back up; Fleet's load does not need it | **No** |

## Terminal

| | For | Against |
|---|---|---|
| [xterm.js](https://github.com/xtermjs/xterm.js) | The standard web terminal, MIT | Only the screen. SSH, keys, sessions and reconnecting would be ours |
| **Termix** | All of that, plus phone apps | See the advisories above |
| Guacamole (in the catalog) | Also RDP and VNC | Weak on phones† |

**Decision: Termix.** xterm.js only if Termix fails its check and Fleet needs its own terminal.

## Login

| | For | Against |
|---|---|---|
| **[Pocket ID](https://github.com/pocket-id/pocket-id)** | Passkeys only, so always strong login; light; certified OpenID Connect; BSD-2-Clause | No passwords, LDAP or SAML; small project |
| Authentik | Many methods, flows and policies | Asks for 2 CPU cores and 2 GB RAM; more to configure and patch |
| Keycloak | Proven in large companies | About 1.25 GB RAM base; built for bigger needs |
| Own login code | No extra service | The riskiest code to write yourself |

**Decision: Pocket ID.** Fleet uses standard OpenID Connect, so changing later means new settings, not new code. **Check in Phase 1:** that a forced new passkey check returns a trustworthy `auth_time`, because approvals depend on it. Its changelog shows this feature exists and was recently fixed.

## Remaining choices

| Need | Decision | Why |
|---|---|---|
| Live updates | Server-Sent Events | One direction is enough; works through proxies |
| Background jobs | Table in PostgreSQL | A job and its audit line are saved together |
| Notifications | ntfy | Already in PatFixIt; has phone apps |
| Speech | Keyboard dictation first, then `expo-speech-recognition` if needed | See [VOICE-COMMANDS.md](VOICE-COMMANDS.md) |
| AI | Exchangeable provider: local (Ollama) or cloud | You decide if data may leave the house |
| Agent | Python standard library | Nothing to install on most Debian-based hosts† |

## Sources

[Termix](https://github.com/Termix-SSH/Termix) · [Termix advisories](https://github.com/Termix-SSH/Termix/security/advisories) · [Termix Mobile](https://github.com/Termix-SSH/Mobile) · [Beszel REST API](https://www.beszel.dev/guide/rest-api) · [Uptime Kuma API](https://github.com/louislam/uptime-kuma/wiki/Internal-API) · [Portainer roles](https://docs.portainer.io/sts/advanced/kubernetes-roles-and-bindings) · [Expo SDK 58](https://expo.dev/changelog/sdk-58) · [Authentik requirements](https://docs.goauthentik.io/install-config/install/docker-compose/) · [Keycloak sizing](https://www.keycloak.org/high-availability/single-cluster/concepts-memory-and-cpu-sizing) · [Proxmox permissions](https://pve.proxmox.com/pve-docs/chapter-pveum.html)
