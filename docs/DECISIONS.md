# Decisions

Decided on 25 December 2026. They answer the open questions in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md#decisions-needed). Change one by adding a line, not by rewriting an old one.

| # | Decision |
|---|---|
| 1 | Fleet is a thin control plane, not a new Portainer, Termix or Beszel |
| 2 | Termix is the first terminal: up to date, LAN and VPN only, with its own SSH keys |
| 3 | The phone starts as a web app (PWA). A native Expo app comes later |
| 4 | Fleet is reachable from LAN and VPN only, behind Nginx Proxy Manager with HTTPS and an access list |
| 5 | `patfixit-homelab` becomes the reference setup, without a copy of the script |
| 6 | Fleet runs on an always-on machine that is not powered by the PoE switch |
| 7 | **Changes 4.** The standard address is `https://<server-ip>:7777`, on the LAN or VPN address only. Nginx Proxy Manager with a hostname is optional |
| 8 | HTTPS always, also on the IP address, with a local certificate authority made by the installer |
| 9 | Password with a one-time code (TOTP) is the standard login, and required for everyone. Passkeys need a hostname, so they are offered only there. New accounts wait for an admin |
| 10 | **Adds to 1.** Fleet collects live metrics itself, over SSH, and keeps 24 hours. Longer history stays in Beszel |
| 11 | Alerts go to Telegram and ntfy, and are on by default for every approved host. Telegram can't change or approve anything |
| 12 | Fleet has API tokens and an MCP server. AI can read and propose, never approve or run |
| 13 | F1 and F2 don't wait for `--json`. The gate reads the system and Docker directly, and uses `inventory --tsv`. Backup details and all actions still wait for a tagged release with `--json` |
| 14 | A server joins with a one-time token and one approval by an admin. Nothing is scanned and logged in to |
| 15 | Fleet is installed with one `install.sh`, on Ubuntu 24.04. Docker comes from Ubuntu's packages, not from a downloaded script |
| 16 | The app deployment of PAT-OS is not rebuilt. Fleet uses the catalog of `patfixit.sh`, so there is one catalog to maintain |
| 17 | **Adds to 15.** Ubuntu 26.04 is supported as well. The same installation test runs on both |
| 18 | **Changes 13.** Actions don't wait for `--json`. The server reports exit codes and shows the output as text; Fleet never reads meaning from text made for people, except the app list |
| 19 | **Changes 5 and the operate key.** Servers get `patfixit.sh` from a fixed commit of `patfixit-homelab`, checked by SHA-256. One SSH key for each server instead of two |
| 20 | Control is chosen for each server when it joins. "Look only" stays possible |
| 21 | Asking and approving are one step on the page, with a new one-time code for risky actions. A second person is not needed |
| 22 | Fleet serves several customers of one MSP: servers are grouped by customer. Rights for each customer come later |
| 23 | **Adds to 17.** Ubuntu 22.04 is supported as well, as long as it gets security updates. An update is never refused because of the system |
| 24 | **Keeps 2 and 14.** The dashboard has a command line with a fixed list of commands, not a terminal. A full shell stays in Termix until the terminal is decided |
| 25 | Servers are read and controlled over SSH from Fleet, not by an agent that connects to Fleet. The specification for remote servers preferred outbound connections, so that a server needs no public port. It needs none here either: only SSH, from Fleet's address, on the LAN or VPN. One key for each server, a checked host key and the join code give both sides their identity |
| 26 | Windows uses the same SSH connection, with Windows' own SSH server. No agent service of its own. Domain controllers are refused, because Fleet would need an account for the whole domain |
| 27 | **Keeps 14.** Discovery compares what connected servers send. It never scans the network and never logs in to something it found. Other devices come from the address tables that servers have anyway |
| 28 | An integration is a health check without a password for now. Each connection to an API of another product comes on its own, with its own approval and the smallest right that product has |
| 29 | The SSH button of a server opens the owner's Termix. Fleet itself still opens no shell (27 December 2026) |
| 30 | A user sees only the customers that an admin chose. Another customer's server answers like one that doesn't exist (27 December 2026) |
| 31 | Fleet checks the health of apps it knows without asking first. It sends no password and changes nothing. Changes this from "ask" to "auto" for new installations (27 December 2026) |
| 32 | An admin can open an app to the network that PatFixIt keeps on its server. It takes a new code and never works for databases (27 December 2026) |
| 33 | **Adds to 19 and 25.** Fleet can update the program on a server with control. Only a program that the owner signed with a key that is not on Fleet, never an older one, one server first (29 December 2026) |
| 34 | **Adds to 11.** One person can ask Fleet by Telegram how the servers are. Read only, off by default, and never in a group (29 December 2026) |

## Open

- **A terminal and voice input inside Fleet** are in the newest specification (its phase 5). Decision 2 keeps the terminal in Termix. This is decided at F6, not before.
- **Beszel, Uptime Kuma, Prometheus and Grafana:** the specification wants to connect them early. They are planned for F5, after Fleet's own live view.

These documents replace the first plan in this repository, which made homelab the home of the engine and used Pocket ID and its own agent.

## Checked since the documents were written

- **Termix's old address still gets updates.** On 25 December 2026 it served the same image as `ghcr.io/termix-ssh/termix` (26.12.2). [Pull request 26](https://github.com/patfixit01-lab/patfixit-public/pull/26) in patfixit-public changes the catalog.
- **2.5.1 is no longer a safe minimum for Termix.** Later versions fixed more flaws, so use 26.12.2 or newer.
- **This repository is no longer empty.** It holds a README and these documents.
