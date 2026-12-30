# Regression checklist

Check this before every pull request. It lists what Fleet does today and must still do afterwards.

**How:** run the commands, wait for CI, then go through the areas that your change touches. Write in the pull request what you did **not** test. A stand-in for Docker or a server is not a real test.

## Run on your machine

The tests empty the database `fleet_test`. Set it up once as in the [README](../README.md#for-developers). All commands run in the folder of the repository.

```bash
shellcheck install.sh deploy/*.sh tools/*.sh backend/fleet/agent/join.sh
```

```bash
(cd backend && ../.venv/bin/ruff check . && ../.venv/bin/mypy && FLEET_TEST_DATABASE_URL="postgresql+psycopg:///fleet_test" ../.venv/bin/python -m pytest -q)
```

```bash
(cd web && npm ci && npm run build && npm audit --audit-level=high)
```

## What CI runs

| Job | Runs on | Covers |
|---|---|---|
| `test` | each pull request | The commands above, and known flaws in Python packages |
| `install` | each pull request, Ubuntu 22.04, 24.04, 26.04 | `deploy/test-install.sh`: the installer, and `web/e2e.py` in Chrome at desktop and phone size |
| `windows` | each pull request, Server 2022 and 2025 | `deploy/test_windows.py`: join, look, control, remove |
| `Every app` | each week, and when the catalog code changes | Each catalog app on x86 and ARM |

## Areas

"Test" names where it is checked by itself. An empty cell means: look at it by hand.

### Accounts and security

| Must still work | Test |
|---|---|
| Setup code makes the first admin, works 24 hours, is not in the log | `test_login`, `test-install` |
| Sign-up waits for an admin's approval, and can be switched off | `test_users`, `e2e` |
| Roles viewer, operator, admin, checked by the server and not only hidden in the page | `test_control`, `test_users` |
| Password and authenticator code, recovery codes, each code works once, guessing is slowed down | `test_login` |
| A new code for risky actions and for changes by admins | `test_control`, `test_small_fixes`, `e2e` |
| Sessions end when idle, after 12 hours, at logout and after a password change | `test_login`, `test_users` |
| Audit log has every change and no secrets, can't be changed, a changed entry is found | `test_users`, `e2e` |
| API tokens: read-only or everyday actions, never risky ones | `test_control`, [API](API.md) |
| Customers: each user sees only their own, in lists, filters and actions | `test_customers`, `e2e` |

### Servers

| Must still work | Test |
|---|---|
| A server joins only with a one-time code and an admin's approval | `test_servers`, `e2e` |
| Linux, with Look and control | `test_control`, `e2e` |
| Windows, with Look and control | `test_windows`, `windows` job |
| Look only can't change anything | `test_control`, `test_console` |
| State, details, 24-hour history | `test_details`, `test_servers` |
| Changed SSH host key or lost connection is shown, never counted as success | `test_control`, `test_servers`, `e2e` |

### Containers, services and apps

| Must still work | Test |
|---|---|
| List, health in plain words, logs, start, stop, restart | `test_console`, `test_details`, `e2e` |
| Fix button, and whether it helped | `test_details`, `e2e` |
| Catalog: install, update with rollback, remove with data kept | `test_center`, `e2e`, `Every app` |
| Open to the network, or on the server only | `test_center`, `e2e` |
| Several apps and several servers at once | `test_line`, `e2e` |

### Command center and actions

| Must still work | Test |
|---|---|
| Actions wait in line, can be cancelled, can be tried again | `test_line` |
| Live output, and the action goes on when you leave the page | `test_control`, `e2e` |
| Command line takes only the fixed list | `test_console`, `e2e` |
| System updates, backup test, check-up, clean-up | `test_console`, `test_msp`, `e2e` |
| Restart and switch off (never tried on a real server) | `test_msp`, `test_line` |

### Discovery, links and alerts

| Must still work | Test |
|---|---|
| Discovery: new, changed, gone, review | `test_discovery`, `e2e` |
| Integrations Center health checks | `test_discovery`, `e2e` |
| SSH button opens Termix (a real Termix was never tested) | `test_ssh_button`, `e2e` |
| Telegram and ntfy alerts (the real services were never tested) | `test_msp`, `test_backups` |
| Questions by Telegram: only the saved person, nothing can be changed (the real service was never tested) | `test_bot` |
| The same address at two customers, and neither takes the other's place | `test_addresses` |
| Ping to a monitor when Fleet is up (a real Uptime Kuma was never tested) | `test_ping` |

### Installer and updates

All of these are in `deploy/test-install.sh`, except where the cell is empty.

| Must still work | Test |
|---|---|
| `install`, and run again keeps address, port, data, accounts, certificates and volume | `test-install` |
| A warning 60 days before the certificate ends, on the overview and as an alert | `test_certificate` |
| Update of the server programs: only signed, never older, one server first, old one back on failure (never tried on a real server) | `test_server_updates` |
| `status` shows the running commit and the last backup, `uninstall` keeps the data | `test-install` |
| `logs` | |
| `backup`, `restore`, also of an older version | `test-install` |
| Wrong backup name lists the newest backups | `test-install` |
| Nightly backup with restore test and copy elsewhere | `test-install` |
| A failed or cut-off update goes back by itself, with its data | `test-install` |
| `--hostname`, `reset-user` | `test-install` |
| `upgrade`, `upgrade --check`, `rollback` | `test-install` |

### Page

| Must still work | Test |
|---|---|
| Phone size, without sideways scrolling | `e2e` |
| Every new button, menu and dialog works with the keyboard only: Tab, Enter, Escape | |

## Limits that stay

A change that breaks one of these needs the owner's yes first, and an entry in [DECISIONS](DECISIONS.md).

- Only actions on the fixed list. No free shell through the API.
- LAN or VPN only, HTTPS, port 7777. A reverse proxy name is optional.
- Password and one-time code, a new code for risky actions.
- No network scans, no automatic logins.
- AI, chat and voice may read and propose, never approve or run.
- Every change is in the audit log.
