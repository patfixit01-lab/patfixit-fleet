# Security architecture

Fleet can change every machine it manages. The design assumes that one part will fail some day, and limits what that part can do.

## What we defend against

| Threat | Main defence | What is left |
|---|---|---|
| Stolen password | Passkey, or password with one-time code. Fresh check for risky actions | A one-time code can be phished. A passkey can't in the same way |
| Stolen phone or open browser | Short sessions, device list, remote logout, fresh check | Reading is possible until the session ends |
| **Fleet core taken over** | Hosts accept only listed actions. Destructive ones are off by default | The attacker can use every action a host allows |
| Someone between core and host | Host keys shown at enrolment and pinned. A changed key blocks the host | The first check depends on the user comparing it |
| Harmful text in logs or names | Shown as plain text, control characters removed | - |
| Instructions hidden in logs, aimed at the AI | The AI can't act | It can still give bad advice |
| Bad update of Fleet | Signed images fixed by digest, pull requests with CI | A compromised maintainer account |
| Page opened from the internet | LAN or VPN only by default, access list on the proxy | A wrong proxy setting. Fleet warns when it sees a public address |

## Login and roles

- **Password with a one-time code,** required for everyone. Passkeys are offered when Fleet has a hostname, because they don't work on an IP address.
- The first admin needs a setup code that the installer prints on the Fleet host, so no "first visitor becomes admin". Other accounts can be requested on the sign-up page and have no access until an admin approves them.
- **Web:** random session ID in a `Secure`, `HttpOnly`, `SameSite=Strict` cookie, stored hashed. Ends after 30 minutes idle and 12 hours in total. Every change needs a CSRF token.
- **Native app:** access token for 10 minutes, and a refresh token that changes at each use. Reuse of an old one ends the session. Kept in the phone's secure storage.
- **Limits:** attempts are slowed down for each account and address. Forwarded addresses are only trusted from the configured proxy.

| Role | Can |
|---|---|
| Viewer | See status, alerts and backup age. No logs, because they can hold secrets |
| Operator | Also logs, `diagnose`, and actions up to risk level 2, on assigned hosts |
| Admin | Also users, hosts, credentials and risk level 3 |

## Risk levels

| Level | Examples | Needs |
|---|---|---|
| 0 Read | status, health, logs, `update --check` | Login |
| 1 Safe change | backup now, verify a backup, start an app | Confirmation |
| 2 Disruptive | update, deploy, restart, remove (keeps data), reboot, power off | Shown plan, confirmation, **fresh passkey or code** |
| 3 Destructive | purge, restore, delete images or snapshots | All of level 2, typing the name, a verified recent backup where one applies, **and permission set on the host** |
| Never remote | uninstall, `migrate-store --cleanup`, changes to the gate itself | A terminal on the host |

- An approval is for one operation, with fixed parameters, for 5 minutes, once.
- `patfixit.sh` doesn't ask when there is no terminal. **The gate therefore refuses level 2 and 3 without an operation number, and the core never relies on the script to ask.**
- Scheduled jobs may only do levels 0 and 1. A scheduled update needs a separate decision for each host.
- With one admin there is no second pair of eyes. A rule for two people can be turned on when there are more.

## Host access

- One SSH key for each host, tied to the gate. It gives no shell. (Planned were two. Both would be stored in the same place, so the second adds nothing.)
- The gate's program, its settings and the script it runs belong to root and are not writable by others. `sudo` allows that one program only.
- The gate keeps its own local log, so an attacker in the core can't erase what happened on the host.
- One lock for each host. Two operations never run at once.
- **No management port is opened.** SSH stays limited to the LAN or VPN.

## Terminal

A terminal is unlimited by nature, so the rules above can't apply to it. It stays separate: Termix with its own login and its own keys. Taking over one doesn't open the other. The Fleet audit log says when the terminal was opened from Fleet, not what was typed.

## Credentials

- Encrypted with envelope encryption: a key for each record, wrapped by a master key, using an established library.
- The master key is a file, readable by the core only, mounted as a Compose secret. Never in the database, an environment variable, a log or a backup of the database.
- Never shown again after saving, only replaced. Logs and errors pass through a filter for known secrets.
- **Limit:** a running core can use its credentials, so whoever controls the core can too. Encryption protects backups and stolen disks.

## Audit log

- Who, when, from where, which host, which action and parameters, who approved, the result. Refused and failed logins too.
- Written before the action starts. If it can't be written, the action doesn't run.
- The core's database role can add entries, but not change or delete them. Each entry holds the hash of the one before it.
- **Limit:** the database owner can still rewrite everything. A copy goes to another machine for that reason.
- Never recorded: passwords, tokens, full command output.

## Public access

LAN and VPN are the default. HTTPS works without opening anything, with a certificate by DNS challenge. If your router already forwards 80 and 443 to Nginx Proxy Manager, **a new proxy host can be reachable from the internet at once.** Add the access list before saving it, and test from mobile data with the VPN off.

If public access is ever wanted, put Cloudflare Access or a similar login in front, and leave levels 2 and 3 to LAN and VPN.

## Before the first real host

1. Tests of the gate with hostile input, including fuzzing.
2. A review of login, approvals and the gate by someone who didn't write them.
3. A restore of Fleet on a new machine, done once for real.
4. A written way to cut Fleet off: remove two lines from `authorized_keys`.
