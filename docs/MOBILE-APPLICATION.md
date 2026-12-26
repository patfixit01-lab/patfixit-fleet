# Phone app

Status: approved on 25 December 2026, not built yet. Decision: **an installable web app (PWA) for the overview, and the Termix app for the terminal.** No own store app for now.

## Who does what

| Need | Answer | Phase |
|---|---|---|
| Overview, hosts, containers, VMs | Fleet PWA | 1 |
| Notifications | ntfy app, with a link into Fleet | 1 |
| Login | Passkey: Face ID, Touch ID or fingerprint | 1 |
| Backup status | Fleet PWA | 3 |
| Terminal, key rows, tabs | Termix app | 4 |
| Dictation | See [VOICE-COMMANDS.md](VOICE-COMMANDS.md) | 4 |
| Approve an action | Fleet PWA with passkey | 5 |

The Termix app is Apache-2.0, on the App Store and Google Play, and lists: extra key rows (Ctrl, navigation, symbols, tmux) with own keys per host, hardware keyboards, app lock, push messages, reconnecting sessions, and login by passkey or single sign-on. It has not been tried here on a real phone; that is the first step of Phase 4.

## Fleet PWA

- **Screens:** Overview (problems first), Hosts, Containers, Alerts, Backups (Phase 3), Approvals (Phase 5), Settings.
- **Phone first:** one column, large touch targets, readable in dark and light, usable by screen reader.
- **Offline:** shows the last overview with a clear "not live, from 18:04" mark. No action can be queued offline. The copy is deleted at logout.
- **Outside the house:** the VPN app must be on. Fleet says "cannot reach Fleet, is your VPN on?" instead of showing old data as new.
- **Notifications:** short text without secrets or addresses, for example "docker-1: 2 containers unhealthy".

## Limits

| Limit | Effect |
|---|---|
| Two apps instead of one | Fleet links to Termix; same login for both |
| iOS: added to the home screen by hand | A short guide in the app |
| Passkeys need a fixed HTTPS name | Decide the name before Phase 1. Changing it later means registering passkeys again |
| VPN on the phone | Tailscale or WireGuard app needed |

## If an own app is needed later

The gate is in the [roadmap](ROADMAP.md#phase-7-own-native-app-only-if-needed). The plan would be:

- Expo and React Native in the same repository, using the same generated API client.
- Login with the system browser and PKCE; short access token in memory; refresh token in the Keychain or Keystore, replaced at each use.
- Biometric lock, hidden in the app switcher, no secrets in notifications.
- Terminal: contribute to Termix, or reuse parts under its licence, before writing one.
- Android can be tested without a store. For iOS, an Apple developer account is needed for lasting installs or TestFlight.
- App review: give reviewers a demo server. Apple's rule 4.2.7 on remote desktop apps needs a closer look; other terminal apps are on the store, but approval is not guaranteed.
