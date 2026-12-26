# PAT-OS migration inventory

What the old script "PAT-OS Omega Absolute 2.2" did, and where it goes.

> **The script itself has not been read yet.** It was not supplied with the task, only a description of it. This table is based on that description. "Reusable" has to be checked against the code before anything is moved.

## Functions

| Old function | In Fleet | Decision | Main concern | State |
|---|---|---|---|---|
| System checks | `install.sh` | New | - | **Done** |
| CPU, memory, disk report | F2, host gate | New | Must work on remote servers | `tools/fleet-probe.sh` shows the data |
| Docker installation | `install.sh` | New | Ran a downloaded script as root | **Done**, from Ubuntu's packages |
| Docker network creation | Docker Compose | New | Removed and recreated an existing network with a fixed subnet | **Done**. Docker picks a free subnet; no network is replaced |
| Container deployment, Compose files | F3, through `patfixit.sh` | Reuse the engine | Two catalogs would drift apart | Planned |
| Application management | F3 | Redesign | Needs approval and rollback | Planned |
| Health checks | F2 | Redesign | "Running" is not "healthy" | Fleet's own check is done |
| Logging, error handling | Everywhere | New | Error handler could restart Docker and other services | **Done** for the installer: it stops, shows the reason and touches nothing else |
| Backup creation | F3 for apps, `install.sh` for Fleet | New | An archive is not a proven backup | Fleet's own backup is done and checked |
| Cleanup: `docker system prune -af --volumes` | F3, preview only | **Not taken over** | Deletes volumes with user data | Planned: report first, volumes never by default |
| Firewall: resets UFW | Later, read-only | **Not taken over** | Can lock you out of SSH | Not planned for F1 to F4 |
| SSL certificates | `install.sh` | New | - | **Done** |
| Performance tuning | - | Dropped | Unclear benefit, changes the host | - |
| Passwords in `passwords.txt` | Secret files, only for root | **Not taken over** | Readable passwords | **Done**. No weak fallback: without random data the installer stops |
| Terminal menus | Web app | Replaced | - | **Done** for accounts |

## Applications

The script advertised more than 42 apps. That number is not verified and is not claimed here. The nine named ones are compared with the PatFixIt catalog, which is tested in CI:

| App | In the PatFixIt catalog | Plan |
|---|---|---|
| Homarr, Portainer, Grafana, Jellyfin, Nextcloud, Vaultwarden | Yes | Use as they are |
| Prometheus | No | Decide in F3. Beszel covers most of it |
| Node Exporter | No | Decide with Prometheus |
| GitLab | No | Heavy: 4 GB memory or more. Only on request |

## Next step

Supply the script. Then each row gets checked against the code, and defects go into this table before any code moves.
