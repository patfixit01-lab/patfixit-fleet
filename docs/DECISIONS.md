# Decision log

Short record of what was decided and why. All were **approved** on 25 December 2026; the open questions below are not settled. Change a decision by adding a line, not by rewriting an old one.

| # | Decision | Why | What would change it |
|---|---|---|---|
| D1 | Fleet combines existing tools; it does not replace them | Beszel, Uptime Kuma and Portainer already do this well | A needed fact that no tool offers |
| D2 | First release is read-only | Useful early, and a mistake cannot break anything | None |
| D3 | `patfixit-homelab` is the only home of `patfixit.sh` | Three identical copies exist today and will drift | None |
| D4 | The engine stays in Bash | It works and its tests pass in CI | Fleet needing something Bash cannot do safely |
| D5 | FastAPI for the backend, not NestJS | One language for backend and agent; small service | You only want to maintain TypeScript |
| D6 | React with Vite, not Next.js | Everything is behind a login; no server rendering needed | A public website |
| D7 | PostgreSQL, no Redis | Jobs, state and audit fit in one database to back up | Measured queue or fan-out problems |
| D8 | PWA first, no own native app | No Apple fee; Termix already has a native app | The gate in [ROADMAP.md](ROADMAP.md#phase-7-own-native-app-only-if-needed) |
| D9 | Termix for the terminal | Web, iOS, Android, passkeys; already in the PatFixIt catalog | The security check in Phase 4 fails |
| D10 | Pocket ID for login, not Authentik or Keycloak | Passkeys only, light | You need LDAP, SAML or password logins |
| D11 | Own agent only for PatFixIt data, from Phase 3 | Beszel's agent already covers metrics | Komodo or Beszel offering safe custom commands |
| D12 | The agent calls out; hosts open no port | Hard requirement | None |
| D13 | Approval needs a fresh passkey check and covers one exact job | A stolen session is not enough to destroy data | None |
| D14 | Dictation inserts text and never sends Enter | Hard requirement | None |
| D15 | LAN or VPN only by default | Fleet reaches everything, so it should be hard to reach | You need access without a VPN |
| D16 | AI is off by default, reads redacted data and can only suggest | Logs are untrusted text and may contain secrets | None |
| D17 | `patfixit-fleet` `main` starts with only a README (decided by you, 25 December 2026) | No third copy of the engine | None |
| D18 | **Replaces D3 and answers Q2.** `patfixit-public` is the only home of `patfixit.sh` and the Windows Console. `patfixit-homelab` becomes the reference setup, without a copy of the script (decided by you, 25 December 2026) | Public has the full history, the open Console pull requests and the Console CI | None |

## Changed from earlier plans

An earlier proposal and the roadmap in `patfixit-public` say a server and an agent are "not planned until someone needs them", with Windows Console work first. This brief asks for both. Fleet follows the brief but keeps the earlier limits: network or VPN only, no stored device passwords, and a fixed list of actions.

## Open, needs an answer

| # | Question | Default |
|---|---|---|
| Q2 | Where does the Windows Console live? | Answered by D18: `patfixit-public` |
| Q3 | The unfilled CONTEXT answers | The assumptions in [ARCHITECTURE.md](ARCHITECTURE.md#assumptions) |
