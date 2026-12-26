# Windows servers

Windows Server 2019 or later, Windows 10 (1809 or later) and 11. Tested on Windows Server 2022 and 2025.

## Connect one

1. In Fleet: **Servers**, **Add server**, **Windows**. Choose **Look and control** or **Look only**, then **Make a join code**.
2. On the Windows server, open PowerShell with **Run as administrator**, paste the command and type the code.
3. Back in Fleet: compare the fingerprint and click **Approve**.

The command checks that the downloaded file is exactly the one from your Fleet before it runs it.

## What it changes on the server

| What | Why |
|---|---|
| Local account `patfixit-fleet`, an administrator with a random password that nobody knows | Windows shows its services to administrators only |
| One line in `C:\ProgramData\ssh\administrators_authorized_keys` | Fleet's key. It works from Fleet's address only and starts one program, not a shell |
| `C:\ProgramData\patfixit-fleet` | That program. Only administrators and SYSTEM can read or change it |
| With control: the scheduled task `PatFixIt Fleet`, without a schedule | It runs one action, so that it goes on when the connection is lost |
| Only if SSH was off: Windows' own OpenSSH server, on, with a firewall rule for Fleet's address only | Fleet's way in |

If SSH was running already, its settings and the firewall stay as they are.

## What works

| | Linux | Windows |
|---|---|---|
| CPU, memory, disks, network, uptime | Yes | Yes |
| Containers, apps outside Docker, discovery | Yes | Yes |
| Start, stop, restart containers and services, logs | Yes | Yes |
| Restart and switch off | Yes | Yes |
| Command line | `systemctl`, `journalctl`, `docker` | The same, and `Get-Service`, `Start-Service`, `Stop-Service`, `Restart-Service`, `Restart-Computer`, `Stop-Computer` |
| Apps of the PatFixIt catalog, backup, updates, check-up | Yes | No |

Fleet reads Windows servers every 20 seconds instead of 10, because PowerShell takes longer to start.

## Safety

- **On Windows, the fixed list in Fleet's program is the only limit.** On Linux, `sudo` is a second one. Connect only servers where that is fine for you.
- Services that Windows or Fleet needs can't be stopped.
- **Domain controllers are refused.** They have no local accounts.
- Each action is in the Windows event log, under Application, source `PatFixIt Fleet`.

## Disconnect

Remove the server in Fleet, then on the server, in PowerShell as administrator:

```powershell
powershell -ExecutionPolicy Bypass -File C:\ProgramData\patfixit-fleet\remove.ps1
```

OpenSSH stays. To switch it off: `Stop-Service sshd; Set-Service sshd -StartupType Disabled`

## If something goes wrong

| You see | Do this |
|---|---|
| "This is not the file from Fleet" | Something changed the download. Make a new join code and copy the command again |
| "No answer over SSH" | Let Fleet in: `New-NetFirewallRule -DisplayName 'SSH from PatFixIt Fleet' -Direction Inbound -Protocol TCP -LocalPort 22 -RemoteAddress FLEET-ADDRESS -Action Allow` |
| "The server refuses Fleet's key" | `Get-WinEvent OpenSSH/Operational -MaxEvents 10` says why |
