# API

Everything the dashboard does goes through `https://<fleet-address>:7777/api/v1`. Your own programs use the same API with a token.

## Make a token

**Settings**, **API tokens**. It is shown once and ends after the days you choose, or when the admin who made it is no longer an admin.

| Token | Can |
|---|---|
| Look only | Read servers, containers, numbers and activity |
| Look, start, restart, back up and check | Also start and restart containers, read logs, list apps, back up, check for updates, run a check-up |

Stopping, installing, updating, removing, restarting a server and switching it off always need a person with a one-time code. A token can't do them, and can't touch accounts, settings or the audit log.

## Use it

```bash
FLEET=https://192.0.2.10:7777/api/v1
TOKEN=pfleet_...
api() { curl -sS --cacert fleet-ca.crt -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' "$@"; }

api $FLEET/overview                                   # numbers for all servers
api $FLEET/hosts                                      # servers with load, disk and problems
api $FLEET/hosts/1                                    # one server with containers and history
api $FLEET/hosts/1/apps                               # apps in the catalog, and what is installed
api $FLEET/hosts/1/containers/patfixit_ntfy/logs      # last 300 lines
api $FLEET/running                                    # every app on every server
api $FLEET/hosts/1/services                           # services of one server
api "$FLEET/hosts/1/containers/patfixit_ntfy/logs?lines=50"
api $FLEET/discovery                                  # last scan, errors, numbers
api "$FLEET/discovery/changes?open_only=true"          # what changed and nobody has looked at
api "$FLEET/inventory?module=Security%20Operations"    # also by kind= and host_id=
api $FLEET/integrations                               # known apps, their modules and health
api $FLEET/actions                                    # what this token may start

api -X POST $FLEET/hosts/1/operations -d '{"action": "container.restart", "target": "patfixit_ntfy"}'
api -X POST $FLEET/hosts/1/console -d '{"line": "docker ps"}'      # look only. For changes use operations
api -X POST $FLEET/hosts/1/refresh                    # read this server now
api -X POST $FLEET/operations -d '{"action": "apps.backup", "host_ids": [1, 2, 3]}'
api -X POST $FLEET/operations/list -d '{"action": "container.restart", "items": [{"host_id": 1, "target": "patfixit_ntfy"}, {"host_id": 2, "target": "patfixit_ntfy"}]}'
api $FLEET/operations/ID                              # state and output
```

`fleet-ca.crt` is the certificate file from [step 3 of the README](../README.md#step-3-trust-the-certificate).

## Answers

- An action is accepted with `202` and an `id`. Ask for that `id` until `status` is `succeeded`, `failed` or `unknown`. `unknown` means the connection was lost: look at the server before you try again.
- Errors look like `{"code": "busy", "message": "Another action is still running on this server."}`. Use `code` in programs.
- **A server does one thing at a time.** An action that has to wait is accepted with status `queued` and a note. Restarting a server and switching it off never wait: they answer `busy`. The same action for the same thing waits only once: `waits_already`.
- `POST /operations/list` starts the same action for several apps, also on several servers. It gives one entry for each: the action, or `error`. For `container.start`, `container.stop`, `container.restart`, `app.deploy` and `app.update`, at most 200.
- `POST /operations` gives one entry for each server: the action, or `error` with the reason it was not started there.

## Command tools

Two scripts in `tools/`, Python only. Link them into a folder on your PATH, for example `~/.local/bin`.

`fleet` uses a token. Put these two lines in `~/.config/patfixit/fleet.env` and run `chmod 600` on it:

```
FLEET_URL=https://192.0.2.10:7777
FLEET_TOKEN=pfleet_...
```

Put Fleet's certificate beside it as `fleet-ca.crt`. Then: `fleet status`, `fleet problems`, `fleet apps`, `fleet logs NAME`,
`fleet start NAME`, `fleet restart NAME`, `fleet backup`. `fleet install NAME` only says where to approve it.

`healthcheck` needs no token and changes nothing. It reports containers, published ports, disk, memory, firewall,
the age of each app's newest backup, and whether Fleet installs from the same
`patfixit.sh`. It exits with 1 when something is broken. Backup folders belong to root: run it with `sudo` to
see them.
