# PatFixIt Fleet

One command center for all your self-hosted servers, in the browser on a computer or a phone. See them live, control them, and manage their apps for one customer or many.

> **Version 0.6.** Separate customers, a command center with fixes and several actions at once, tested nightly backups, and updates by release. Servers that you connected with an older version keep working. [Connect them again](#already-connected-with-an-older-version) to get what is new.

![A server with its control buttons, apps and containers](docs/images/server.png)

## What it can do

| Area | From the dashboard |
|---|---|
| **See** | CPU, memory, disk, temperature, network, services and containers of all servers, live, with a 24-hour chart and a list of what needs a look |
| **Every app on one page** | All containers of all servers, and apps outside Docker that listen on the network. Found by themselves, with buttons to open, start, stop, restart and read logs |
| **SSH button** | Opens your [Termix](https://github.com/Termix-SSH/Termix) for a full shell, and gives you the `ssh` command to copy. Termix has its own login and keys. Fleet finds a Termix on your servers by itself. Guacamole, for remote desktops, too |
| **Command line** | `docker ps`, `docker restart NAME`, `systemctl status NAME`, `journalctl -u NAME`, `df -h` and more, on one or many servers. Common maintenance commands are one click. A [fixed list](docs/SECURITY-AND-OPERATIONS.md#the-command-line), not a shell |
| **Discovery** | What is new, changed or gone on all servers, other devices in the network, and an [Integrations Center](docs/DISCOVERY.md) with a health check for each known app. Under Discovery, Settings you can make it ask first |
| **Windows** | State, services, containers, restart. Tested on Windows Server 2022 and 2025. Server 2019, Windows 10 and 11 should work, but were not tested. [Differences](docs/WINDOWS.md) |
| **Services** | List, status, logs, start, stop, restart |
| **Containers** | Click one to see its health in plain words, logs, health checks, what `systemctl` and `journalctl` say about it, what happened in the last 24 hours, memory and processes. Start, stop, restart, update, remove |
| **Fix** | Each problem that Fleet can solve has a Fix button. Afterwards Fleet asks the server again, and says "Fixed" or "didn't solve it", with the log |
| **Apps** | Install any of the 36 apps in the [PatFixIt](https://github.com/patfixit01-lab/patfixit-homelab) catalog, several in one go. Open them to your network, update with automatic rollback, remove (data stays). Each app says how to log in the first time |
| **Servers** | Back up and test the backup, check for and install system updates, run a check-up, clean up images, restart failed services, restart, switch off |
| **Command center** | Tabs: Apps, Install apps, Manage servers, Command line, Many servers, Discovery, Phone. On many servers, updates go one server at a time and stop when one fails. **Phone** shows each server's problems and apps, broken ones first, with large buttons to open an app, start or restart a container, read its logs, back up and open Termix |
| **Customers** | Group servers by customer, search, select a whole customer. Each user sees only the customers that an admin chose for them |
| **Alerts** | Telegram and ntfy: when a problem stays, and when it is over. [Ask by Telegram](#ask-fleet-by-telegram) how the servers are. A ping to Uptime Kuma, so that you also hear when [Fleet itself is down](#hear-when-fleet-is-down) |
| **API** | Tokens for your own scripts, read-only or with everyday actions. See [the API](docs/API.md) |
| **People** | Password with one-time code, sign-up with approval, three roles, activity list and audit log |

**Not built yet:** a full terminal, managing Proxmox and other apps through their own API, MCP, and SAFE TO UNPLUG. See [the plan](#the-plan).

![The command center: one action, many servers](docs/images/command-center.png)

## What's new in 0.6

| New | What it means for you |
|---|---|
| **Separate customers** | Each user sees only the customers that an admin chose for them |
| **Command center** | Install and manage apps on several servers at once, see everything about a container, fix problems with one button |
| **Nightly backups** | Each one is tested, and a copy can go to another machine |
| **Updates by release** | `upgrade` installs the newest release, and `rollback` undoes it |
| **Better protection** | The app can't change the audit log. The images it runs on are pinned |
| **Reverse proxy** | Fleet can answer to a name of your own |

Everything in detail, also what was not tested yet: [changelog](CHANGELOG.md). Known weak points and the next steps: [engineering review](docs/ENGINEERING-REVIEW.md).

## How it works

```mermaid
flowchart LR
  You[Browser or phone] -->|HTTPS, port 7777| Fleet
  subgraph Controller [Your Fleet machine]
    Fleet --- DB[(Database)]
  end
  Fleet -->|SSH| L[Linux servers]
  Fleet -->|SSH| W[Windows servers]
  Fleet -->|only checks you approved| A[Apps and devices]
  Fleet -->|alerts| T[Telegram, ntfy]
```

1. **One machine runs Fleet.** All others are only connected to it. Install Fleet once, not on every server.
2. **Connecting:** you make a code in Fleet and run one command on the server. You compare a fingerprint and approve.
3. **Looking:** Fleet logs in over SSH and reads the state, every 10 seconds on Linux and every 20 on Windows. Containers and services come every 30 or 60 seconds.
4. **Doing:** you press a button or type a command. Fleet turns it into one action from a fixed list, and the server checks that list again. Each action runs once, also when the connection breaks.
5. **Noticing:** every 5 minutes Fleet compares the reports with what was there before. It doesn't scan your network.
6. **Telling you:** a problem that stays for 2 minutes sends an alert, and another message says when it is over.

**When Fleet is off, your servers and apps go on as before.** Only the dashboard and its alerts are missing. A monitor outside Fleet can [tell you](#hear-when-fleet-is-down).

## Step 1: Prepare a server

You need a machine or VM with **Ubuntu Server 22.04, 24.04 or 26.04**, 2 CPU cores, 2 GB memory and 10 GB free disk. It should always be on, and must not get its power from a PoE switch that you want to manage with Fleet later. You don't need Docker or PatFixIt on it.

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

The certificate itself lasts about two years and is renewed when you install or update. 60 days before it ends, the overview says so, and Telegram or ntfy tell you.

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

## Step 5: Connect your servers

Do this for each server, also for the one that Fleet runs on. It needs Linux with SSH and Python 3.9 or later, or [Windows](docs/WINDOWS.md).

1. In Fleet: **Servers**, **Add server**. Choose **Look and control** or **Look only**, then **Make a join code**.
2. Copy the command and run it on the server that you want to connect, not on the one with Fleet, unless you connect that one. It shows what it will add, and asks for the join code.
3. Back in Fleet: compare the fingerprint and click **Approve**.

The first numbers appear after a few seconds, and all its apps within a minute, in Docker or not. Apps that you add there later show up on their own.

**What Fleet gets there:** a user `patfixit-fleet` whose SSH key can only start one small program, from Fleet's address. It can't open a shell.

- **Look only:** the program prints the state and can't change anything.
- **Look and control:** it can also run a [fixed list of actions](docs/SECURITY-AND-OPERATIONS.md#the-actions) as root. No other command is possible. Fleet brings its own copy of `patfixit.sh`, a version it was tested with, and works on the PatFixIt data you already have.

### Already connected with an older version?

Update Fleet, then connect each server again with **Look and control**. That brings Fleet's new program to it. Its customer and history stay; a name you changed goes back to the host name.

Linux servers with control, added again once after you [made your signing key](docs/SERVER-UPDATES.md), can later be updated from the **Servers** page with one approval.

**To disconnect:** remove the server in Fleet, then run `sudo /usr/local/lib/patfixit-fleet/remove` on it.

## Step 6: Put it on your phone

Your phone has to be on the same network or VPN, and trust the certificate. Away from home, [Twingate](docs/TWINGATE.md) works without an open port.

- **iPhone:** open the address in Safari, then Share, Add to Home Screen.
- **Android:** open it in Chrome, then the menu, Add to Home screen.

<img src="docs/images/phone.png" alt="The overview page on a phone" width="260">

## Step 7: Let other people in

1. They open the address and choose **Request an account**.
2. You see "1 account is waiting" on the overview. Open **Users**, choose a role and click **Approve**.
3. They log in and set up their own authenticator.

| Role | Can |
|---|---|
| viewer | Look |
| operator | Also use the command line, start, stop and restart containers and services, read logs, back up, check and update apps |
| admin | Everything: also install and remove apps, clean up, restart or switch off servers, connect servers, accounts, alerts, tokens, audit log |

Stopping, installing, updating, removing, restarting a server and switching it off ask for a **new one-time code** when the last one is older than 5 minutes. So do changes of accounts, servers, alerts, tokens and discovery.

To stop new requests, untick "People on this network can request an account" under **Users**.

## Step 8: Control your servers

1. **One server:** open it under **Servers**. The buttons are at the top, apps and containers below. Each action says what it does and asks first.
2. **All servers:** open **Command center**. **Apps** lists everything that runs. **Install apps** puts several apps on a server. **Manage servers** has every button for one server. **Many servers** starts one action on all of them.
3. **Follow it:** output appears live. You can leave the page; the action goes on and stays under **Activity** for 30 days.
4. **Customers:** open a server, scroll to **Name and customer**. Then choose under **Users** who sees which customer.
5. **Alerts:** open **Settings**, fill in Telegram or ntfy, and press **Send a test**.

"Not known" means that the connection was lost and Fleet can't tell how it ended. Look on the server before you try again.

## Two customers with the same addresses

Many networks use addresses such as `192.168.1.10`. Fleet keeps one server per address **for each customer**, so choose the customer on the **Add server** page. A join code only ever takes over a server of its own customer. So when you connect a customer's server again after installing it anew, choose the customer; without it, you get a second entry instead.

**That alone does not let Fleet reach both.** Fleet connects to the address that the server reports, and from Fleet's network one address leads to one machine only. If both report the same one, Fleet checks each machine's SSH key, stops talking to the one it can't reach, and says so. To reach both, give each server an address of its own as Fleet sees it: a VPN on the server, such as Tailscale or WireGuard, does that. Routing two identical networks with address translation in a router is not enough, because the server still reports its local address.

## Ask Fleet by Telegram

The bot that sends you alerts can answer questions as well. Fleet asks Telegram for new messages, so no port is opened.

1. Set up Telegram under **Settings**, **Alerts**, and check that **Send a test** arrives.
2. Tick **Answer my questions** and press **Save Telegram**.
3. Write `/help` to your bot. An answer takes a few seconds.
4. For a menu in Telegram, send `/setcommands` to @BotFather, choose your bot, and send this as one message:

```text
status - All servers
problems - What is wrong now
containers - The containers of a server
help - What I can tell you
```

| You write | Fleet answers |
|---|---|
| `/status` | Each server: online or not, processor, memory, containers running |
| `/problems` | What is wrong now, worst first |
| `/containers superz` | The containers of that server. A part of its name is enough |

Dictated words such as "Status." work too. **Nothing can be changed or approved this way.** Only the person with the saved chat number gets an answer, for all customers, and only in the private chat with the bot, never in a group. Whoever can open that person's Telegram can ask too.

Give Fleet a bot of its own: when another program reads the same bot's messages, Telegram lets only one of them. The page then says so.

## Hear when Fleet is down

Fleet can't send an alert when it is off. So it calls a monitor every minute, and the monitor tells you when the calls stop.

1. In [Uptime Kuma](https://github.com/louislam/uptime-kuma), add a monitor of the type **Push**. Keep its heartbeat interval at 60 seconds, give it 2 or 3 retries, and set up where it sends its message.
2. Copy its push address into Fleet: **Settings**, **Alerts**, **When Fleet is down**, **Save ping**.
3. Press **Send a test**. The monitor turns green.

Run the monitor on **another machine** than Fleet, or both are gone together. Any service that expects a regular call to an address works, such as Healthchecks. The address holds a secret, so Fleet stores it encrypted and doesn't show it again. With `https`, the monitor needs a certificate that is trusted publicly.

## Everyday commands

Run them in `~/patfixit-fleet`:

| Command | Does |
|---|---|
| `sudo ./install.sh status` | Is it running, certificate, last backup, audit log check |
| `sudo ./install.sh logs` | Last messages of the server |
| `sudo ./install.sh schedule on` | A backup each night, with a restore test. An alert when one fails or is late |
| `sudo ./install.sh backup-target USER@MACHINE` | Send a copy of each nightly backup to another machine, over SSH |
| `sudo ./install.sh backup` | Back up the database now |
| `sudo ./install.sh restore FILE` | Put a backup back, also one from an older version. Backs up the current state first |
| `sudo ./install.sh reset-user NAME` | New password when someone is locked out |
| `sudo ./install.sh upgrade` | [Update](#update) to the newest release. Makes a backup first, and goes back by itself when it fails |
| `sudo ./install.sh upgrade --check` | Only look whether there is a newer one |
| `sudo ./install.sh upgrade --main` | The newest version of `main` instead, which is not released yet |
| `sudo ./install.sh rollback` | Undo the last update, with the data from before it |
| `sudo ./install.sh install --hostname NAME` | Also answer to a name, for a [reverse proxy](docs/UBUNTU-INSTALLATION.md#behind-a-reverse-proxy) |
| `sudo ./install.sh uninstall` | Remove Fleet, **keep** the data |

**Switch on nightly backups with a copy on another machine** ([how](docs/BACKUPS.md)), and keep `/opt/patfixit-fleet/secrets/master_key` in a different place. Without that key, a restored Fleet can't read the one-time code setups.

## Update

```bash
cd ~/patfixit-fleet
sudo ./install.sh upgrade
```

It takes the newest [release](docs/RELEASES.md). As long as there is none, it takes the newest version of `main`. It shows what is new and asks first. Then it makes a backup, builds the new version while Fleet goes on, and restarts Fleet. Address, accounts, data and certificate stay. If the update fails, the version from before runs again with its data.

Then:

1. `sudo ./install.sh status` shows the version and release that run, and whether Fleet is healthy.
2. When the [changelog](CHANGELOG.md) says so, [connect your servers again](#already-connected-with-an-older-version).

**"Unknown command: upgrade"?** Your version is from before this command. Update once like this, and use `upgrade` from then on:

```bash
cd ~/patfixit-fleet
git switch main && git pull --ff-only && sudo ./install.sh install
```

**Only if the new version gives you trouble,** go back. It is not a part of updating, and what changed in Fleet since the update is lost:

```bash
sudo ./install.sh rollback
```

It knows the version and the backup from before the last `upgrade`. More in [the installation guide](docs/UBUNTU-INSTALLATION.md#update).

## If something goes wrong

| You see | Do this |
|---|---|
| "This server doesn't have Fleet's address any more" | The router gave it another one. Give it the old one back, and fix it there |
| "Port 7777 is in use already" | The message names the program. Stop it, or use another machine |
| The page doesn't open | Same network or VPN? Then `sudo ./install.sh status` |
| Certificate warning | Step 3 is missing on this device, or the server got a new address |
| "This address is not set up for Fleet" | Use exactly the address from step 2. For a name of your own, [tell Fleet that name](docs/UBUNTU-INSTALLATION.md#behind-a-reverse-proxy) |
| "Too many attempts" | Wait 15 minutes |
| "The server refuses Fleet's key" | Is `AllowUsers` or `AllowGroups` set in its SSH settings? Add `patfixit-fleet` |
| A new server stays "No answer over SSH" | Its firewall has to allow SSH from Fleet's address |
| "The SSH host key changed" | Installed again? Then connect it again. If not, find out who answers at that address |
| "Fleet can only look at this server" | [Connect it again](#already-connected-with-an-older-version) with control |
| "Fleet's program there is older" | [Connect it again](#already-connected-with-an-older-version) |
| A server is missing in the command center | The box at the top of that page says why |
| "Belongs to another server that is connected already" | Two servers have used one address. Remove the old one in Fleet, then connect the new one |
| "Waits until the actions before it are done" | One at a time for each server. It starts by itself, within 6 hours, or press Cancel |
| "Waits: Someone changes apps with patfixit.sh in a terminal" | It starts by itself when that is done |
| "Another action is still running" | Restarting a server and switching it off never wait. Try again when the server has nothing to do |
| The one-time code is always wrong | Check the clock: `timedatectl` on the server must say it is synchronized |
| "Files in ... were changed" during an update | The message names them. `git stash` puts your changes aside, then run it again |
| "There is no backup ..." | The message lists the newest ones. Use one of those names |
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
- Fleet can start only the actions on its list, and each server checks that list again. The command line is compared with a list too. There is no free command and no shell.
- **With control switched on, whoever takes over Fleet can use that list on your servers,** including installing apps and switching servers off. Keep Fleet on your own network, and connect servers that only need watching as "Look only".
- It checks the SSH host key of each server every time, and stops when it changed.
- It never reads the environment variables of containers, because they hold passwords.
- The app can add to the audit log but not change it: it logs in to the database with fewer rights than the owner.
- The images it is built from and runs on are pinned by digest. Newer ones arrive with updates of Fleet.

Details and limits: [security and operations](docs/SECURITY-AND-OPERATIONS.md).

## The plan

| Phase | Result | State |
|---|---|---|
| F1, F2a | Installer, login, accounts, live view | Done |
| F2b, F2c | Alerts by Telegram and ntfy, API tokens | Done. MCP comes later |
| F3 | Control, app catalog, backups, command center, customers, services, command line | Done |
| 0.5 | Windows servers, discovery, Integrations Center, safe updates | Done |
| 0.6 | Customers kept apart, command center, nightly backups, releases | **This version** |
| Next | [Tested backups](docs/superpowers/specs/2026-12-31-tested-backups-design.md) for every server: overview, restore tests, alerts, a report for each customer | Planned |
| Later | Schedules for checks, a second lock between customers in the database | Planned |
| F4 | SAFE TO UNPLUG and maintenance mode. Needs a test on real hardware | Planned |
| F5, F6 | Proxmox, and a decision about a terminal | Planned |

The full list is in the [roadmap](docs/IMPLEMENTATION_ROADMAP.md). Fleet doesn't replace Portainer, Termix, Beszel or Uptime Kuma; it will show their data or link to them.

## For developers

FastAPI and PostgreSQL in `backend/`, React in `web/`, installer in `install.sh` and `deploy/`.

```bash
python3 -m venv .venv && .venv/bin/pip install --require-hashes -r backend/requirements-dev.lock
createdb fleet_test
cd backend && FLEET_TEST_DATABASE_URL="postgresql+psycopg:///fleet_test" ../.venv/bin/python -m pytest
cd ../web && npm ci && npm run build
```

The tests empty that database, and need a database user that may create roles. `deploy/test-install.sh` tests the installer on a throwaway machine.

Documents: [security and operations](docs/SECURITY-AND-OPERATIONS.md), [API](docs/API.md), [decisions](docs/DECISIONS.md), [what is tested](docs/DEVELOPMENT_STATUS.md), [review and next steps](docs/ENGINEERING-REVIEW.md), [roadmap](docs/IMPLEMENTATION_ROADMAP.md), [regression checklist](docs/REGRESSION.md), [old plans](docs/archive/README.md).

| Repository | Role |
|---|---|
| [patfixit-public](https://github.com/patfixit01-lab/patfixit-public) | `patfixit.sh` for use without Fleet, and the Windows Console |
| **patfixit-fleet** | This web dashboard |
| [patfixit-homelab](https://github.com/patfixit01-lab/patfixit-homelab) | `patfixit.sh` with the app catalog. Fleet uses a fixed, checked version of it |
