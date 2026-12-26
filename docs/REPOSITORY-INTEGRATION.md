# Repository audit and integration

> **Updated after the audit ([D18](DECISIONS.md)):** the engine and the Console stay in `patfixit-public`. `patfixit-homelab` becomes the reference setup. The verdicts below follow that; the findings are as audited.

Audited 25 December 2026, read-only, from fresh clones. Public `main` at `f50c1ec`, homelab `main` at `ba1f781`.

## Result

| Repository | What it really is | Verdict |
|---|---|---|
| `patfixit-homelab` | PatFixIt 20.0.0: one Bash script (3,824 lines) that runs 36 apps | **Change** into the reference setup, without a copy of the script |
| `patfixit-public` | The same engine, plus an unmerged Windows Console | **Reuse and improve.** The only home of the engine and the Console |
| `patfixit-fleet` | **Empty on GitHub** when audited. No branch, no commit | **Build** Fleet here |

`patfixit.sh` is **byte for byte the same** in both repositories (Git object `da96add`). Only four files differ: `README.md`, `CHANGELOG.md`, `docs/BACKUP-RESTORE.md` and `.gitleaksignore`.

The local `patfixit-fleet` clone on this PC is not empty. Its unpublished `main` is a third copy of the engine, and it has Console branches.

### The repositories contradict each other

- Homelab's changelog says it is "now the only maintained repository".
- Public received the same engine change on 25 December, and three open pull requests ([23](https://github.com/patfixit01-lab/patfixit-public/pull/23), [24](https://github.com/patfixit01-lab/patfixit-public/pull/24), [25](https://github.com/patfixit01-lab/patfixit-public/pull/25)) add the Console there.
- The notice that would send visitors to homelab was never merged (`docs/moved-to-homelab`).

## What exists

| Area | Finding |
|---|---|
| Languages | Bash (engine, tests); PowerShell 5.1 and 7 with WPF (Console, unmerged). No Python, TypeScript, web or mobile code |
| Services | 36 apps, each with a Compose file the script generates. No Compose files or Dockerfiles in Git |
| API | None. Output is text; only `inventory --tsv` is easy to parse |
| CI | 13 jobs: ShellCheck, actionlint, gitleaks, Compose checks, real app deploys, backup, update rollback. Actions pinned to SHAs, read-only token. Latest `main` run passed in both repositories |
| Docs | README, security, backup, deployment, Docker socket, migration, troubleshooting. Checked by CI |
| Releases | None published, although a release job exists |
| Branch protection | **Off** on `main` in public and homelab |

## Verdict per item

| Item | Verdict | Note |
|---|---|---|
| `patfixit.sh` deploy, update, rollback | **Reuse** | Fleet calls it, never copies it |
| Backup, verify, restore | **Reuse** | Stronger than most tools: checks, database dumps, test restore |
| Filtered Docker sockets | **Reuse** | Same pattern for Beszel's agent |
| Test suite and CI | **Reuse** | Copy the CI habits to Fleet |
| ntfy alerts | **Integrate** | Fleet sends to the same place |
| `inventory`, `diagnose`, `sysinfo`, `update --check` | **Improve** | Need JSON output |
| JSON work on `feat/stage-d` (unmerged) | **Improve** | Has JSON for three commands. Port the idea; the branch is 54 commits behind |
| Confirmation without a terminal | **Improve first** | See S1 below |
| `proxmox` command | **Integrate** | Keep for the host; Fleet uses the Proxmox API |
| Portainer, Beszel, Uptime Kuma, Homarr, Termix, NPM | **Integrate** | Already in the catalog |
| Windows Console: SAFE TO UNPLUG logic | **Reuse** | Unique, tested. Stays in public |
| Console: scan, health, command menu | **Retire** later | Once Fleet covers it |
| Yacht, Filebrowser | **Retire** | The catalog itself marks them abandoned and archived |
| Homarr 0.x support | **Retire** later | Keeps a direct Docker socket |
| Merged branches in public | **Retire** | Clean up later; nothing is lost |

## Security and safety issues

No secret-shaped strings were found in the full history of either repository. That scan looks for known key formats only; CI's gitleaks scan also passes.

| # | Severity | Issue | Evidence | Fix |
|---|---|---|---|---|
| S1 | **High for Fleet** | `purge` and `restore` **skip their confirmation when there is no terminal**, which is how any agent would call them. `purge` deletes app data | Tested: the prompt function approves when input is not a terminal | Require `PATFIXIT_CONFIRM`, as `migrate-store` already does |
| S2 | **High for Fleet** | "Read-only" commands write as root: every command creates folders, rotates logs and may rewrite cron scripts | Read | A real read-only path |
| S3 | **High for Fleet** | No fixed install path, and the data folder depends on the sudo user. A root rule for a script in a user-writable clone equals root for that user | Read; the wrong-folder case was tested in the earlier proposal | Root-owned `/usr/local/bin/patfixit` with a fixed data folder |
| S4 | Medium | `update` takes no lock, unlike backup and restore | Read | One lock for all three |
| S5 | Medium | Portainer, Yacht, Dockhand and Watchtower hold the real Docker socket, which equals root. Documented | Read | Deploy only what is used; Fleet never gets it |
| S6 | Medium | 29 lines of the script use `:latest` images, so versions can change without a commit | Counted | `PIN_` settings exist; use them for what Fleet reads |
| S7 | Medium | Duplicati can read all data and backups, yet listens on all interfaces like a normal app | Read | Move it to `ADMIN_BIND` |
| S8 | Medium | Console accepts any SSH host key on first use, then sends the password. Documented | Read | Pin keys (its Phase 2) |
| S9 | Low | `SECURITY.md` says PatFixIt does not encrypt backups, but the second copy can be encrypted | Read | Correct the text |
| S10 | Low | No branch protection | Read from GitHub | Require a pull request and passing CI |

## How the repositories work together

```mermaid
flowchart LR
  P[patfixit-public<br/>engine, Console] -- "versioned JSON contract" --> F[patfixit-fleet<br/>Core, web app, agent]
  P -- "released version" --> H[patfixit-homelab<br/>reference setup]
  F -- "released version" --> H
```

The only link is a **contract**: the engine prints JSON with a `schema_version`, and Fleet says which versions it accepts. Public keeps the schema and example outputs. Fleet's CI tests against those examples. Public never depends on Fleet and works without it.

Changes needed in public, each its own pull request:

1. S1, the confirmation fix. Worth doing even without Fleet.
2. S2 and S3: fixed path and true read-only mode.
3. `--json` for `status`, `inventory`, `diagnose`, `update --check`, and a new `backups` list.
4. S4: one lock.

## Starting patfixit-fleet

Decided on 25 December 2026: `main` starts with only a README, so no third copy of the engine is published. A licence file is still missing; MIT would match the other repositories.

The local clone's own `main` and Console branches were not published. They share no history with the new `main`, so do not push them here. The Console belongs in public.

## Turning patfixit-homelab into the reference setup

Each step is a pull request of its own, after your approval.

1. Correct its changelog, which says homelab is the only maintained repository, and point its README to public.
2. Tag the last commit that holds the script.
3. Replace the script, tests and CI with Compose files and examples that install released versions of the engine and Fleet. No real names, addresses or secrets: the repository is public.

Step 3 waits until both have a release. Nothing is removed from the history.
