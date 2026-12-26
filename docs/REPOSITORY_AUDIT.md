# Repository audit

## State on 26 December 2026

Checked from fresh clones. The first audit, from the day before, follows below and is still right where this section says nothing else.

| | patfixit-fleet | patfixit-homelab | patfixit-public |
|---|---|---|---|
| `main` | `632e1d3`, version 0.2 | `803da3f`, PatFixIt 20.0.0 | `a786933`, PatFixIt 20.0.0 |
| Holds | FastAPI, PostgreSQL, React, installer | `patfixit.sh` with 36 apps, tests, docs | The same, plus the Windows Console (PowerShell, WPF) |
| Works | Tested by installing it on Ubuntu 24.04 and 26.04 in CI | 17 CI jobs, with real deployments, backup and restore | 13 script jobs and one for the Console |

**What changed since the first audit**

- Fleet is no longer empty. Version 0.3 is in pull request 14.
- Homelab has a guide for Nginx Proxy Manager.
- **The two copies of `patfixit.sh` differ in one line:** the address of the Termix image. Public has the new one, homelab still has the old one.

**Still open**

| Finding | Where | What to do |
|---|---|---|
| Two copies of `patfixit.sh` drift apart | public, homelab | Decide where it lives. Until then, bring the Termix line over to homelab |
| Fleet downloads `patfixit.sh` from homelab, although an earlier decision wanted no copy there | fleet, homelab | Follows from the decision above. It is one constant in Fleet |
| No tagged release anywhere, so Fleet pins a commit | all | Tag the next version |
| Activepieces gets the server's LAN address, so webhooks from outside can't work | public, homelab | Documented in homelab. A setting would be better |
| The Console has no interface for other programs | public | Nothing to connect to yet. See the [integration matrix](INTEGRATION_MATRIX.md) |

## First audit

Checked on 25 December 2026 from fresh clones, plus GitHub's API for `patfixit-public`.

## What is there

| | patfixit-public | patfixit-homelab | patfixit-fleet |
|---|---|---|---|
| State | Active | A copy of public | **Empty: no commits, no branches** |
| `main` | `f50c1ec`, version 20.0.0 | `ba1f781`, version 20.0.0 | - |
| Code | Bash: `patfixit.sh` (about 3,800 lines), plus about 2,000 lines of tests and tools | **The same `patfixit.sh`, byte for byte** | - |
| Open pull requests | #23 and #24: Console, PowerShell and WPF. #25: docs | Not checked: no API access | - |
| Tags and releases | **None** | Not checked for releases | - |

The two copies differ in four files only: `README.md` (links), `CHANGELOG.md` (one line), `docs/BACKUP-RESTORE.md` and `.gitleaksignore`.

## What the code offers

- **Apps:** 36 in one catalog inside `patfixit.sh`. Compose files are generated, so no repository holds a Dockerfile or a Compose file.
- **Interfaces:** a command line with documented exit codes. **No API and no JSON.** `inventory --tsv` is the only output made for programs.
- **Outside services:** ntfy alerts, image registries, and Proxmox's own tools (read-only, only on the Proxmox host).
- **CI:** 14 jobs plus a release job. They cover real deployments, backup and restore, ARM64, socket filtering and secret scanning. This is the strongest part of the project.
- **Docs:** thorough, and partly checked against the script by a test.

## Findings

Ordered by importance.

| # | Finding | Where | What to do |
|---|---|---|---|
| 1 | **Termix is pulled from the project's old address**, `ghcr.io/lukegus/termix:latest`. The project now publishes `ghcr.io/termix-ssh/termix`. Several serious flaws were published in 2025 and 2026; one was fixed only in 2.5.1. **Not checked: whether the old address still gets updates**, because the registry was not reachable from the audit | public, homelab | Check the running version now. Then change the address in a small pull request |
| 2 | **Whoever can push to `main` can reach root on every host that updates from it.** `main` has no protection or rules | public (homelab not checked) | Require a pull request and passing CI |
| 3 | The Console trusts any SSH host key at first contact, then sends the password | public, #23 and #24 | Planned already: Console phase 2 |
| 4 | **`purge`, `restore` and `cleanup` don't ask when there is no terminal.** Right for cron, dangerous for a remote caller | `ask_tty` in `patfixit.sh` | Fleet's gate has to enforce approval itself |
| 5 | `SECURITY_PLAN.md` points to private vulnerability reports, but that feature is off | public | Turn it on in the settings |
| 6 | No tags or releases, although the release job exists. Nothing can depend on a version | public | Tag the next version |
| 7 | Most images use `:latest`, so a deploy can't be repeated exactly | Catalog | Keep the default, record the digest, use the existing `PIN_` settings |
| 8 | Portainer, Dockhand, Yacht and Watchtower get the full Docker socket, and cAdvisor can reach it | Catalog | Documented already. Fleet must not add another |
| 9 | `SECURITY_PLAN.md` says PatFixIt doesn't encrypt backups. Since 20.0.0 the second copy can be encrypted | public, homelab | Correct the sentence |
| 10 | **Both repositories claim to be the maintained one.** Homelab's changelog says public moved there; the project now says the opposite | homelab | See "Moving homelab over" |

A secret scan with gitleaks found nothing in the 93 commits of public or the 11 of homelab that it read.

## Reuse, improve, integrate, retire

| Part | Verdict | Why |
|---|---|---|
| `patfixit.sh` | **Reuse** as the engine | Tested with real deployments. A rewrite would lose that |
| Its output | **Improve:** add `--json` | Fleet must not read text made for people |
| Backup, verify, rollback | **Reuse** | The reason to use PatFixIt |
| Filtered Docker socket | **Reuse** | Solves read-only access already |
| Console SAFE logic | **Reuse the rules**, port the code | The tests become shared cases for both versions |
| Console window (WPF) | **Retire later** | Windows only. Keep it until the web version does the same |
| Termix, Beszel, Uptime Kuma, Dozzle, ntfy | **Integrate** | In the catalog already |
| Yacht, File Browser | **Retire** for new installs | Both abandoned upstream |
| Portainer, Dockhand | Keep as the user's choice | Fleet needs neither |
| Copy of the script in homelab | **Retire** | Two copies will drift apart |

## How the three work together

```text
patfixit-public     The engine: patfixit.sh, catalog, host gate, Console until retired.
      |             Publishes tagged releases, a JSON schema and checksums.
      v
patfixit-fleet      The platform: core, web app, adapters, native app later.
      |             Uses a released engine version. Never copies the script.
      v
patfixit-homelab    The reference setup: Compose files and examples that install
                    released versions of both. No application code.
```

**Rules**

1. Code lives in one place. A second copy fails review.
2. Fleet depends on a released engine version, and checks the version on each host.
3. The JSON format has a version and a schema in public. Fleet's CI tests the oldest and the newest supported engine.
4. Real names, addresses and secrets go in none of them, because all three are public. Your own inventory lives in Fleet's database, or in a separate **private** repository.

### Moving homelab over

Needs your approval. Correct the changelog note, point the README to public, tag the last commit, then replace the script with the reference setup in a pull request. History stays. If you don't want a reference setup, archive the repository instead.

## Keeping them in step

| When | Then |
|---|---|
| Public publishes a release | A scheduled job in Fleet opens a pull request with the new version and runs the contract tests |
| Fleet publishes a release | The same kind of job in homelab opens a pull request with the new image digests |
| CI fails on `main` in any of them | One alert to ntfy |

Nothing merges by itself. Each repository looks for updates on its own schedule, so none needs a token that can write to another.

`self-update` for hosts is built on the local branch `phase-1c-update-check` and paused. Once releases exist, it should follow signed releases instead of `main`.
