# Discovery and integrations

Open **Command center**, then the box **Infrastructure discovery**. It works the same for Linux and Windows servers.

## What it finds

| Kind | From | A change is |
|---|---|---|
| Servers | Connected servers | Another system version or kernel. It moved to another address |
| Containers and Compose projects | Docker | New, gone, back, another image, port, project or dependency |
| Apps outside Docker | Services that listen on the network | New, gone, another port |
| Services | systemd, or Windows services that start with Windows | New |
| Network cards | The server | Another address |
| Virtual machines | Proxmox and Hyper-V on that server, by name | New, gone, another name |
| Other devices | Addresses that your servers have talked to | New, another address |

- **The first look is the baseline.** From then on you get changes.
- **It costs your servers nothing extra:** it compares what they send anyway. Nothing is scanned, and nothing is logged in to.
- **What can't be read is not "gone".** An offline server or a Docker that doesn't answer is listed as an error, and the others go on.
- Passwords stay where they are: environment variables of containers and the settings of virtual machines never leave the server.

## Integrations

Fleet recognizes about 60 products by image or service name and sorts them into modules: Server Management, Security Operations, Backup and Disaster Recovery, Network Operations, Application Management, Virtualization, Monitoring, Automation and Mobile Operations. One app can be in several.

| State | Means |
|---|---|
| Not checked | Fleet could check it. **Add integration** shows exactly what it would do, and an admin approves |
| Checked | Fleet looks once a minute whether it answers. After two misses it is a problem of that server, with an alert |
| Can't be checked | It has no port that Fleet can reach |
| Set aside | An admin said it isn't needed |

**An integration is a health check today.** It sends no password and changes nothing. Managing an app through its own API is not built yet. For those apps, **Details** names the smallest access that it would need.

**Any other system,** such as storage, a printer or a switch: open **Devices**, **Check it**, and choose a port. Nothing is installed there. To control a device that is a Linux or Windows server, use **Add as server**.

## Settings

| Setting | Standard |
|---|---|
| Minutes between two looks | 5 (1 to 1440) |
| When a known app is found | Ask me. "Check it by itself" adds health checks of known products only |
| Send changes by Telegram and ntfy | On, but not for devices and single services |
| Leave out | Names of servers, containers or services, or addresses |

## Rights

| Action | Role |
|---|---|
| See everything here | viewer |
| Scan now, mark as reviewed | operator |
| Approve or remove a check, set aside, settings | admin |

Changes, approvals and settings are in the audit log. Changes are also under **Activity**. They stay for 90 days, and things that are gone for 30 days.

## Limits

- Changes between two looks that are undone before the second one are not seen.
- A phone with a changing hardware address shows up as a new device each time.
- Devices show up only when a connected server has talked to them lately.
- SOC, BDR and NOC pages don't exist yet. Their data is ready: filter by module here, or use `GET /inventory?module=...`.
