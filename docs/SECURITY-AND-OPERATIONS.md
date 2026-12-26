# Security and operations

What is built in version 0.1. The design for later phases is in [SECURITY.md](SECURITY.md).

## Boundaries

| Part | Can | Can't |
|---|---|---|
| Browser | Use the API with a session | See secrets, or run commands |
| App container | Read its database and 4 secret files | Write to its own files, use Docker, become root. It holds no key to any server |
| Database container | Be reached by the app | Be reached from outside, or reach the network |
| Installer (root) | Manage Fleet's own Docker project and folder | Touch firewall, SSH or other containers. It has no code for that |

## Protection

- **Network:** one private address, HTTPS only. Requests for another host name are refused.
- **Passwords:** Argon2id. Unknown names take as long as wrong passwords and get the same answer.
- **One-time codes:** required for everyone, each works once. The setup is encrypted with the master key (AES-256-GCM).
- **Guessing:** after 5 failures for one name from one address, or 20 from one address, 15 minutes of waiting.
- **Sessions:** 30 minutes idle, 12 hours in total. Only a hash is stored. A new role, a new password or switching off an account ends them.
- **Other websites:** strict cookie, CSRF token, origin check, and a content policy that allows scripts from Fleet only.
- **Audit log:** a database trigger refuses changes, and each entry holds the hash of the one before it. `install.sh status` checks the chain.

## Destructive operations

| Command | Protection |
|---|---|
| `restore` | Checksum, key check, question, backup of the current state, all or nothing |
| `uninstall` | Question. Keeps the data |
| `uninstall --delete-data` | You type `delete my data`. `--yes` is not enough |
| `reset-user` | Question. Needs root on the server |

Fleet has no other destructive operation. It never prunes Docker.

## When something happens

| Event | Do this |
|---|---|
| Someone left, or a phone was lost | Users, Switch off. Ends all sessions at once |
| Admin locked out | `sudo ./install.sh reset-user NAME` |
| You suspect a break-in | `sudo ./install.sh uninstall` stops it and keeps the evidence |
| The server is gone | [Restore on a new machine](UBUNTU-INSTALLATION.md#backup-and-restore). You need a backup **and** the master key |

## Known limits

- Someone with root on the server can read everything and rewrite the audit log.
- A one-time code can be phished. Passkeys can't, but they need a host name and are not built yet.
- Images follow a version tag (`postgres:17-alpine`), not a fixed digest. An update can bring a newer minor version.
- Approving an account needs no fresh one-time code yet.
- There is no alert for failed logins yet. Look in the audit log.
- Nobody but the author has reviewed this code. Do that before Fleet gets access to real servers.
