# Phone application

## Order

1. **Web app on the phone (PWA).** Built phone-first from the start, and installable on the home screen.
2. **Termix's app** for the terminal. It exists for iOS and Android today.
3. **Native app with Expo,** once the API is stable and the web app shows what is missing.

A native app before that would be built twice, because every change to the API or the screens would hit two apps.

### When to start the native app

At least one of these has to be true after some weeks of real use:

- alerts through ntfy aren't enough, for example because you want to approve from the notification;
- dictation in the web app is too weak, and you use it;
- unlocking with face or fingerprint for each risky action is wanted in the app itself.

## Screens

| Screen | Content |
|---|---|
| **Overview** | Problems first, then hosts. How old the data is, always |
| **Host** | State, apps, backups, power |
| **App** | State, version, logs, update, link to open it |
| **Operation** | Plan, approval, live output, what to do after a failure |
| **Power** | Large SAFE state that can't be confused with "off" |
| **Alerts** | Open first, one tap to the cause |
| **Terminal** | Termix at first |
| **Settings** | Devices, sessions, passkeys |

Rules for all of them:

- One column, buttons at least 44 points high, risky buttons away from the thumb's resting place.
- Risky actions need a second, different gesture and a fresh login check. A double tap never confirms.
- State is shown with words and an icon, not only color.
- **Offline shows the last data, clearly marked as old. SAFE is never shown offline**, and nothing is queued to run later.

## Terminal on a phone

| Need | Termix app | Own terminal, if ever built |
|---|---|---|
| Extra keys: Esc, Tab, Ctrl, arrows, pipe, slash, tilde | Has its own keyboard for SSH | Key bar above the keyboard |
| Several sessions | Yes, as tabs | Tabs |
| Reconnect | Background keep-alive | tmux on the host |
| Dictation | Listed as supported; test how it handles Enter | See [VOICE-COMMANDS.md](VOICE-COMMANDS.md) |

Phones stop apps in the background, so any terminal needs tmux on the host to survive a switch to another app.

## Native app, later

| Topic | Choice |
|---|---|
| Framework | Expo with development builds. The speech library doesn't run in Expo Go |
| Client | Generated from the API description, shared with the web app |
| Terminal | xterm.js inside a WebView. A fully native terminal is a project of its own |
| Token storage | iOS Keychain and Android Keystore through `expo-secure-store` |
| Unlock | Face or fingerprint for each risky action |
| Alerts | ntfy first. Own push only if approval from the notification is wanted |

**Things to know before starting**

- Apple's developer programme costs $99 a year, and remote push needs it. Android can be installed from a file.
- **Passkeys in a native app are tied to web addresses fixed when the app is built.** A self-hosted app has a different address for everyone, so login goes through the system browser, or by scanning a code from a logged-in computer.
- Push messages pass through Apple and Google. They say "Fleet needs attention", never host names or details.
- Apple may ask for a test server to review an app that needs one.
- The app reaches Fleet through the VPN. Approval from outside works only while the VPN is on.

## Tests

Browser tests at phone size in CI from the first screen. Before each release, by hand: one iPhone and one Android phone, on mobile data through the VPN, with a connection lost during an operation and during a SAFE countdown.
