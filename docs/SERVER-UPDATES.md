# Updating the programs on your servers

`Add server` puts a program on each server. With control switched on, it runs as root. Fleet can put a newer one there with one approval, but **only one that you signed**. The key to sign with stays on your own computer, so someone who takes over Fleet still can only use its fixed list of actions.

This works on **Linux servers with control**. Windows servers and "Look only" servers are updated by running `Add server` there again.

## Make your key, once

On your own Windows computer, **not** on the Fleet server. In PowerShell:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.ssh" | Out-Null
ssh-keygen -t ed25519 -C patfixit-release -f "$env:USERPROFILE\.ssh\patfixit-release"
```

It asks for a passphrase. Choose one and keep it in your password manager. You now have two files:

| File | What it is |
|---|---|
| `patfixit-release` | the **private key**. It never leaves your computer and your backup. Never send it to anyone, and never put it in the repository |
| `patfixit-release.pub` | the public key. Anyone may see it |

**Back it up now.** This opens the folder. Copy `patfixit-release` to a USB stick that you keep somewhere else, or attach it to an entry in your password manager:

```powershell
explorer "$env:USERPROFILE\.ssh"
```

Then give Fleet the public key. This shows its one line, which belongs in the repository as `backend/fleet/agent/release.pub`:

```powershell
Get-Content "$env:USERPROFILE\.ssh\patfixit-release.pub"
```

Send that line to whoever works on the repository, or add the file yourself in a pull request. Do this **before** the release that your servers are added with.

## Sign before a release

Only when `backend/fleet/agent/programs.txt` changed. It lists the server programs: a number, and the SHA-256 of each.

Once, if `git` is missing (open a new PowerShell window afterwards):

```powershell
winget install --id Git.Git -e
```

Once:

```powershell
git clone https://github.com/patfixit01-lab/patfixit-fleet.git "$env:USERPROFILE\patfixit-fleet"
```

Each time, after the release's pull request is merged:

```powershell
cd "$env:USERPROFILE\patfixit-fleet"
git switch main
git pull --ff-only
Get-Content backend\fleet\agent\programs.txt
ssh-keygen -Y sign -f "$env:USERPROFILE\.ssh\patfixit-release" -n patfixit-fleet backend\fleet\agent\programs.txt
```

The last command asks for your passphrase and writes `programs.txt.sig` next to the list. If it asks to overwrite an old one, answer `y`. The signature may be public. Send it to the repository in a pull request (GitHub asks you to log in the first time):

```powershell
git switch -c "sign-$(Get-Date -Format yyyyMMdd-HHmm)"
git add backend/fleet/agent/programs.txt.sig
git -c user.name=patfixit01-lab -c user.email=patfixit01-lab@users.noreply.github.com commit -m "Sign the server programs"
git push -u origin HEAD
```

Merge it, then [make the release](RELEASES.md#make-the-release).

## Update your servers

1. Update Fleet: `sudo ./install.sh upgrade`.
2. Open **Servers**. When a signed, newer program is there, press **Update it** and type your code.

Fleet updates one server first, then the others one after the other. Each server checks the signature and the SHA-256 of every file, refuses a number that is not higher than its own, and puts the old program back when the new one doesn't answer. The first failure stops the rest.

## What to know

- A server gets your public key when it is added. A server that was added before needs `Add server` once more.
- A rollback of Fleet leaves the newer program on the servers.
- Lost the private key, or someone else may have it: make a new one, put the new public key in the repository, release, and run `Add server` again on every server.
- The sudo rules, the account and the SSH key stay as `Add server` made them.

## Later: moving Fleet (item 6)

Each server accepts Fleet's key from Fleet's address only. Before a move, a signed program gets one more fixed action that adds the new address next to the old one.

## For developers

After a change to `act.py`, `collect.py` or the version of `patfixit.sh`: raise `AGENT_VERSION` in `reports.py` and `VERSION` in `collect.py`, and run `deploy/server-programs.py`. A test fails when the list doesn't fit.
