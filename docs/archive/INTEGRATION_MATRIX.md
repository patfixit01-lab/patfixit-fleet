# Integration matrix

**Built** means that it is in the code and has a test. Everything else is a plan, and is not claimed to work.

## Between the three repositories

| From | To | How | Version | State |
|---|---|---|---|---|
| Fleet | A Linux server | SSH, with one key for each server that can start only Fleet's program | `"v": 1` in each answer | **Built** |
| Fleet | `patfixit.sh` in homelab | The server downloads one fixed commit and checks its SHA-256. Fleet uses exit codes, shows the output as text, and reads two lists: `list` and `config/apps.map` | Commit `803da3f`, PatFixIt 20.0.0 | **Built** |
| Fleet | Windows Console in public | The Console has no API | - | Open. Its rules for SAFE TO UNPLUG will move to Fleet, with the same test cases |
| Your programs | Fleet | [REST API](../API.md) with tokens | `/api/v1` | **Built** |

**Rule for changes:** when homelab's script changes `list`, `apps.map`, or the exit codes of `deploy`, `update`, `backup`, `remove`, `diagnose` or `cleanup`, Fleet has to be tested with it before its commit is raised. Fleet's CI does that on a real machine.

## With other products

| Product | For | How | State |
|---|---|---|---|
| Docker | Containers, logs, state | Through Fleet's program on the server. Fleet has no Docker socket | **Built** |
| Telegram, ntfy | Alerts | HTTPS | **Built**, tested with a stand-in, not with the real services |
| Proxmox VE | Hosts, VMs, LXC, backups | Its REST API with a token. First read-only, then start and stop | Next |
| Termix | Terminal | Own login | In the catalog. Not connected |
| Uptime Kuma, Beszel | Checks of websites, long history | To be checked | Planned |
| Ansible with Semaphore | Playbooks | Semaphore's API | Planned |
| MCP | AI assistants | On top of the API, read-only first | Planned |
| UniFi, NetBox | Network | UniFi's official API, NetBox's REST API | Planned |
| Windows | Servers and workstations | OpenSSH with PowerShell | Planned |
| Komodo, MeshCentral | Stacks, remote desktop | - | Only if Fleet's own way is not enough |

Interfaces and licenses of the planned ones have to be checked when their phase starts.
