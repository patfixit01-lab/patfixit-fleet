# PatFixIt Fleet

One dashboard for your self-hosted servers, in the browser on a computer or a phone.

> **Version 0.1, the foundation.** You can install it, log in and manage accounts. **It can't connect to servers yet,** so the dashboard shows "Not connected" instead of server numbers. That comes next, see [the plan](#the-plan).

![The overview page](docs/images/overview.png)

| Works now | Comes later |
|---|---|
| Installer for Ubuntu 24.04 and 26.04, with update, backup, restore and uninstall | Live CPU, memory, disk and containers of all servers |
| HTTPS on `https://<server-ip>:7777` | Alerts by Telegram and ntfy |
| Login with password and one-time code | Deploying and updating apps, with your approval |
| Sign-up page with approval by an admin, three roles | Power-off with SAFE TO UNPLUG |
| Audit log, device list, dark and light colors, phone layout | API tokens, MCP, terminal, voice input |

## Step 1: Prepare a server

You need a machine or VM with **Ubuntu Server 24.04 or 26.04**, 2 CPU cores, 2 GB memory and 10 GB free disk. It should always be on, and must not get its power from a PoE switch that you want to manage with Fleet later. You don't need Docker or PatFixIt on it.

Give it a fixed address in your router. Fleet and its certificate belong to that address.

## Step 2: Install

On the server:

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/patfixit01-lab/patfixit-fleet.git ~/patfixit-fleet
cd ~/patfixit-fleet
sudo ./install.sh install
```

It shows what it will do and asks first. If Docker is missing, it offers to install it from Ubuntu's own packages. It doesn't touch your firewall, SSH, router or other containers.

At the end you get two things:

```text
  Setup code: XXXX-XXXX-XXXX-XXXX
  Open:       https://192.0.2.10:7777
```

If the server has several addresses, choose one: `sudo ./install.sh install --address 192.0.2.10`

## Step 3: Trust the certificate

Fleet makes its own certificate, so your browser warns you until you trust it. You do this once for each device. The certificate authority can sign for this one address only.

On the server, make a copy that you can fetch:

```bash
sudo install -m 644 /opt/patfixit-fleet/ca.crt /tmp/fleet-ca.crt
```

**Windows** (PowerShell):

```powershell
scp user@192.0.2.10:/tmp/fleet-ca.crt $HOME\fleet-ca.crt
certutil -user -addstore Root $HOME\fleet-ca.crt
```

**Linux:** Chrome and Firefox keep their own list. Fetch the file with `scp`, then open the browser's settings, search for "certificates", and import it as an authority for websites.

**iPhone and Android:** see [the installation guide](docs/UBUNTU-INSTALLATION.md#trust-the-certificate-on-a-phone).

Close the browser completely and open it again.

## Step 4: Make the first admin

1. Open the address from step 2.
2. Type the setup code, a user name and a password of at least 12 characters.
3. Log in. Scan the QR code with Apple Passwords, Google Authenticator or a similar app, and type the 6-digit code.
4. **Save the 10 recovery codes.** They are shown only once. Each one logs you in once without your phone.

The setup code works for 24 hours. For a new one: `sudo ./install.sh setup-code`

## Step 5: Put it on your phone

Your phone has to be on the same network or VPN, and trust the certificate.

- **iPhone:** open the address in Safari, then Share, Add to Home Screen.
- **Android:** open it in Chrome, then the menu, Add to Home screen.

<img src="docs/images/phone.png" alt="The overview page on a phone" width="260">

## Step 6: Let other people in

1. They open the address and choose **Request an account**.
2. You see "1 account is waiting" on the overview. Open **Users**, choose a role and click **Approve**.
3. They log in and set up their own authenticator.

| Role | Can |
|---|---|
| viewer | Look |
| operator | Look, and later run approved actions |
| admin | Everything: accounts, settings, audit log |

To stop new requests, untick "People on this network can request an account" under **Users**.

## Everyday commands

Run them in `~/patfixit-fleet`:

| Command | Does |
|---|---|
| `sudo ./install.sh status` | Is it running, certificate, last backup, audit log check |
| `sudo ./install.sh logs` | Last messages of the server |
| `sudo ./install.sh backup` | Back up the database |
| `sudo ./install.sh restore FILE` | Put a backup back. Backs up the current state first |
| `sudo ./install.sh reset-user NAME` | New password when someone is locked out |
| `git pull && sudo ./install.sh install` | Update. Makes a backup first |
| `sudo ./install.sh uninstall` | Remove Fleet, **keep** the data |

**Copy backups to another machine,** and keep `/opt/patfixit-fleet/secrets/master_key` in a different place. Without that key, a restored Fleet can't read the one-time code setups.

## If something goes wrong

| You see | Do this |
|---|---|
| "Port 7777 is in use already" | The message names the program. Stop it, or use another machine |
| The page doesn't open | Same network or VPN? Then `sudo ./install.sh status` |
| Certificate warning | Step 3 is missing on this device, or the server got a new address |
| "This address is not set up for Fleet" | Use exactly the address from step 2 |
| "Too many attempts" | Wait 15 minutes |
| The one-time code is always wrong | Check the clock: `timedatectl` on the server must say it is synchronized |
| Installation failed | The last lines are on the screen, everything is in `/var/log/patfixit-fleet.log` |

More in [the installation guide](docs/UBUNTU-INSTALLATION.md#troubleshooting).

## Check your servers today

`tools/fleet-probe.sh` shows CPU, memory, disk and containers of your servers over SSH. It changes nothing on them:

```bash
./tools/fleet-probe.sh user@192.0.2.20 user@192.0.2.21
```

## Is it safe?

- It listens on one private address only. The installer refuses a public one. **Don't forward port 7777 on your router.**
- The first admin needs a code from the server, so a stranger can't take over a new installation.
- Everyone needs a one-time code. Guessing is stopped after 5 attempts.
- It stores no passwords in readable form, and has no access to Docker or to your servers.

Details and limits: [security and operations](docs/SECURITY-AND-OPERATIONS.md).

## The plan

| Phase | Result | State |
|---|---|---|
| F1 | Installer, login, accounts, audit log | **This version** |
| F2 | Live view of servers, containers and apps, then alerts, API and MCP | Next |
| F3 | Actions with approval, app catalog, backups. Needs `--json` in PatFixIt | Planned |
| F4 | Power and SAFE TO UNPLUG. Needs a test on real hardware | Planned |

The full list is in the [roadmap](docs/ROADMAP.md). Fleet doesn't replace Portainer, Termix, Beszel or Uptime Kuma; it will show their data or link to them.

## For developers

FastAPI and PostgreSQL in `backend/`, React in `web/`, installer in `install.sh` and `deploy/`.

```bash
python3 -m venv .venv && .venv/bin/pip install --require-hashes -r backend/requirements-dev.lock
createdb fleet_test
cd backend && FLEET_TEST_DATABASE_URL="postgresql+psycopg:///fleet_test" ../.venv/bin/python -m pytest
cd ../web && npm ci && npm run build
```

The tests empty that database. `deploy/test-install.sh` tests the installer on a throwaway machine.

Documents: [architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md), [roadmap](docs/ROADMAP.md), [security design](docs/SECURITY.md), [API](docs/API-DESIGN.md), [PAT-OS migration](docs/PAT-OS-MIGRATION.md), [master prompt](docs/BUILD-PROMPT.md).

| Repository | Role |
|---|---|
| [patfixit-public](https://github.com/patfixit01-lab/patfixit-public) | `patfixit.sh` with its app catalog, and the Windows Console |
| **patfixit-fleet** | This web dashboard |
| [patfixit-homelab](https://github.com/patfixit01-lab/patfixit-homelab) | Planned: a reference setup |
