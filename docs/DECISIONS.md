# Decisions

Decided on 25 December 2026. They answer the open questions in [ROADMAP.md](ROADMAP.md#decisions-needed). Change one by adding a line, not by rewriting an old one.

| # | Decision |
|---|---|
| 1 | Fleet is a thin control plane, not a new Portainer, Termix or Beszel |
| 2 | Termix is the first terminal: up to date, LAN and VPN only, with its own SSH keys |
| 3 | The phone starts as a web app (PWA). A native Expo app comes later |
| 4 | Fleet is reachable from LAN and VPN only, behind Nginx Proxy Manager with HTTPS and an access list |
| 5 | `patfixit-homelab` becomes the reference setup, without a copy of the script |
| 6 | Fleet runs on an always-on machine that is not powered by the PoE switch |

These documents replace the first plan in this repository, which made homelab the home of the engine and used Pocket ID and its own agent.

## Checked since the documents were written

- **Termix's old address still gets updates.** On 25 December 2026 it served the same image as `ghcr.io/termix-ssh/termix` (26.12.2). [Pull request 26](https://github.com/patfixit01-lab/patfixit-public/pull/26) in patfixit-public changes the catalog.
- **2.5.1 is no longer a safe minimum for Termix.** Later versions fixed more flaws, so use 26.12.2 or newer.
- **This repository is no longer empty.** It holds a README and these documents.
