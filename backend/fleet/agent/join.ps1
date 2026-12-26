# Connects this Windows server to PatFixIt Fleet at https://@ADDRESS@:7777. Fleet can then read its state.
# With -Control it can also run the actions listed in act.ps1. Without it, it can't change anything.
# Undo with: powershell -ExecutionPolicy Bypass -File C:\ProgramData\patfixit-fleet\remove.ps1
param([switch]$Control)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Fleet = '@ADDRESS@'
$Certificate = '@CERTIFICATE@'
$Account = 'patfixit-fleet'
$Task = 'PatFixIt Fleet'
$Dir = Join-Path $env:ProgramData 'patfixit-fleet'
$Ssh = Join-Path $env:ProgramData 'ssh'
$Keys = Join-Path $Ssh 'administrators_authorized_keys'
$Rule = 'OpenSSH-Server-In-TCP'
$AdminsSid = 'S-1-5-32-544'; $SystemSid = 'S-1-5-18'

$Gate = @'
@GATE@
'@
$Act = @'
@ACT@
'@
$Remove = @'
# Disconnects this server from PatFixIt Fleet and removes everything that join.ps1 added. OpenSSH stays.
$ErrorActionPreference = 'Continue'
$me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host 'Run this in PowerShell as administrator.'; exit 1 }
$keys = Join-Path $env:ProgramData 'ssh\administrators_authorized_keys'
if (Test-Path $keys) { [IO.File]::WriteAllLines($keys, [string[]]@([IO.File]::ReadAllLines($keys) | Where-Object { $_ -notmatch ' patfixit-fleet$' })) }
if (Get-ScheduledTask -TaskName 'PatFixIt Fleet' -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName 'PatFixIt Fleet' -Confirm:$false }
if (Get-LocalUser patfixit-fleet -ErrorAction SilentlyContinue) { Remove-LocalUser patfixit-fleet }
Remove-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList' -Name patfixit-fleet -ErrorAction SilentlyContinue
if ([Diagnostics.EventLog]::SourceExists('PatFixIt Fleet')) { [Diagnostics.EventLog]::DeleteEventSource('PatFixIt Fleet') }
Set-Location $env:SystemRoot
Remove-Item (Join-Path $env:ProgramData 'patfixit-fleet') -Recurse -Force
Write-Host 'Removed. Also remove this server on the Fleet page. If you do not need SSH here any more: Stop-Service sshd; Set-Service sshd -StartupType Disabled'
'@

function Stop-Here([string]$text) { Write-Host "ERROR: $text" -ForegroundColor Red; exit 1 }
function Ask([string]$text) { return (Read-Host "$text [y/N]") -match '^(y|yes)$' }

$me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Stop-Here 'Open PowerShell with "Run as administrator" and try again.' }
if ([Environment]::OSVersion.Version.Build -lt 17763) { Stop-Here 'Fleet needs Windows Server 2019, Windows 10 version 1809, or later.' }
if ((Get-CimInstance Win32_ComputerSystem).DomainRole -ge 4) { Stop-Here 'This is a domain controller. It has no local accounts, so Fleet would need an account for the whole domain. That is not supported.' }
if ($Dir -match '\s') { Stop-Here "The folder $Dir has a space in its name. Fleet can't use it." }

# This server's own address, as Fleet sees it
$udp = New-Object Net.Sockets.Socket ([Net.Sockets.AddressFamily]::InterNetwork, [Net.Sockets.SocketType]::Dgram, [Net.Sockets.ProtocolType]::Udp)
try { $udp.Connect($Fleet, 7777); $self = $udp.LocalEndPoint.Address.ToString() } catch { Stop-Here "Can't find a way to $Fleet" } finally { $udp.Close() }

$sshd = Get-Service sshd -ErrorAction SilentlyContinue
$new = -not $sshd -or $sshd.Status -ne 'Running'
Write-Host @"
This connects $env:COMPUTERNAME ($self) to PatFixIt Fleet at https://${Fleet}:7777

It adds:
  - the local account $Account, with a random password that nobody knows. Windows shows services to administrators
    only, so it is an administrator. Its SSH key works from Fleet only and can start one program, not a shell
  - ${Dir}: that program. It prints load, memory, disks, services and containers
  - one line in $Keys
"@
if ($new) {
    Write-Host @"
  - Windows' own SSH server (OpenSSH), which is $(if ($sshd) { 'off' } else { 'not installed' }) here. It will start with Windows. The firewall
    will let only Fleet ($Fleet) in to it
"@
} else { Write-Host '  It changes no SSH settings and no firewall rules.' }
if ($Control) {
    Write-Host @"

CONTROL IS ON. People you give the role operator or admin in Fleet can, on this server:
  - start, stop and restart containers and services, and read their logs
  - restart the server and switch it off
Fleet can't run any other command. Whoever takes over Fleet could use this list, so keep Fleet on your own network.
"@
}
Write-Host ''
$code = ([string](Read-Host 'Join code from Fleet (Enter to stop)')).Trim()
if (-not $code) { Write-Host 'Stopped. Nothing was changed.'; exit 3 }

if (-not $sshd) {
    Write-Host 'Installing OpenSSH Server from Windows. This can take some minutes.'
    try { [void](Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0') } catch { Stop-Here "Windows can't install OpenSSH Server: $($_.Exception.Message)" }
}
if ($new) {
    # First the firewall, so that SSH is never open to everyone.
    if (Get-NetFirewallRule -Name $Rule -ErrorAction SilentlyContinue) { Set-NetFirewallRule -Name $Rule -Enabled True -Profile Any -RemoteAddress $Fleet }
    else { [void](New-NetFirewallRule -Name $Rule -DisplayName 'OpenSSH Server (sshd)' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -Profile Any -RemoteAddress $Fleet) }
    Set-Service sshd -StartupType Automatic
    Start-Service sshd
}
$settings = [IO.File]::ReadAllText((Join-Path $Ssh 'sshd_config'))
if ($settings -match '(?im)^\s*PubkeyAuthentication\s+no') { Stop-Here 'This SSH server refuses keys (PubkeyAuthentication).' }
if ($settings -notmatch '(?im)^\s*AuthorizedKeysFile\s.*administrators_authorized_keys') { Stop-Here "sshd_config doesn't use administrators_authorized_keys any more. Fleet needs that setting from Windows." }
if ($settings -match '(?im)^\s*(AllowUsers|DenyUsers|DenyGroups)\s') { Write-Host "Note: this SSH server allows only some users. $Account has to be one of them, otherwise Fleet can't log in." }
$port = if ($settings -match '(?im)^\s*Port\s+(\d+)') { [int]$Matches[1] } else { 22 }
$hostKey = ''
foreach ($kind in 'ed25519', 'ecdsa') {
    $file = Join-Path $Ssh "ssh_host_${kind}_key.pub"
    if (Test-Path $file) { $hostKey = (([IO.File]::ReadAllText($file)).Trim() -split '\s+')[0..1] -join ' '; break }
}
if (-not $hostKey) { Stop-Here 'No ed25519 or ecdsa SSH host key found.' }

# The connection is checked against the certificate that came with this script. Nobody can answer in Fleet's place.
Add-Type -TypeDefinition @'
using System; using System.Net; using System.Net.Security; using System.Security.Cryptography; using System.Security.Cryptography.X509Certificates;
public static class FleetPin {
    static string want;
    static bool Check(object s, X509Certificate c, X509Chain h, SslPolicyErrors e) {
        using (var x = SHA256.Create()) return BitConverter.ToString(x.ComputeHash(c.GetRawCertData())).Replace("-", "") == want;
    }
    public static void On(string certificate) { want = certificate; ServicePointManager.ServerCertificateValidationCallback = Check; }
}
'@
[FleetPin]::On($Certificate)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Net.ServicePointManager]::Expect100Continue = $false
$body = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -Compress @{ code = $code; hostname = [string]$env:COMPUTERNAME; address = $self; port = $port; host_key = $hostKey; control = [bool]$Control }))
$web = [Net.WebRequest]::Create("https://${Fleet}:7777/api/v1/join")
$web.Method = 'POST'; $web.ContentType = 'application/json'; $web.Timeout = 20000; $web.Proxy = $null; $web.Headers.Add('X-Fleet', '1')
try {
    $stream = $web.GetRequestStream(); $stream.Write($body, 0, $body.Length); $stream.Close()
    $answer = (New-Object IO.StreamReader ($web.GetResponse().GetResponseStream())).ReadToEnd()
} catch {
    $failed = $_.Exception; while ($failed -and $failed -isnot [Net.WebException]) { $failed = $failed.InnerException }
    if (-not $failed -or -not $failed.Response) { Stop-Here "Fleet doesn't answer on https://${Fleet}:7777" }
    $said = (New-Object IO.StreamReader ($failed.Response.GetResponseStream())).ReadToEnd()
    try { $said = (ConvertFrom-Json $said).message } catch { $said = 'Fleet refused this.' }
    Stop-Here "$said Not connected."
}
$key = [string](ConvertFrom-Json $answer).key
if ($key -cnotmatch '^ssh-ed25519 [A-Za-z0-9+/=]{60,80}$') { Stop-Here 'Fleet sent a strange key. Not connected.' }

# The folder is made together with its rights, so that nobody else can put a file into it.
if (Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $Task -Confirm:$false }
if (Test-Path $Dir) { Remove-Item $Dir -Recurse -Force }
$rights = New-Object Security.AccessControl.DirectorySecurity
$rights.SetAccessRuleProtection($true, $false)
$rights.SetOwner((New-Object Security.Principal.SecurityIdentifier $AdminsSid))
foreach ($sid in $AdminsSid, $SystemSid) {
    $rights.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule ((New-Object Security.Principal.SecurityIdentifier $sid), 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')))
}
[void][IO.Directory]::CreateDirectory($Dir, $rights)
[IO.File]::WriteAllText((Join-Path $Dir 'gate.ps1'), $Gate)
[IO.File]::WriteAllText((Join-Path $Dir 'remove.ps1'), $Remove)
$program = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File $Dir\gate.ps1"
if ($Control) {
    [IO.File]::WriteAllText((Join-Path $Dir 'act.ps1'), $Act)
    $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "$program -Work"
    $options = New-ScheduledTaskSettingsSet -MultipleInstances Queue -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $who = New-ScheduledTaskPrincipal -UserId $SystemSid -LogonType ServiceAccount -RunLevel Highest
    [void](Register-ScheduledTask -TaskName $Task -Action $action -Settings $options -Principal $who -Description 'Runs one action that PatFixIt Fleet asked for. It has no schedule.')
    if (-not [Diagnostics.EventLog]::SourceExists($Task)) { [Diagnostics.EventLog]::CreateEventSource($Task, 'Application') }
}

if (-not (Get-LocalUser $Account -ErrorAction SilentlyContinue)) {
    $random = New-Object byte[] 48; $source = [Security.Cryptography.RandomNumberGenerator]::Create(); $source.GetBytes($random); $source.Dispose()
    $password = ConvertTo-SecureString ('aA1!' + [Convert]::ToBase64String($random)) -AsPlainText -Force
    [void](New-LocalUser $Account -Password $password -PasswordNeverExpires -UserMayNotChangePassword -AccountNeverExpires -Description 'PatFixIt Fleet, by SSH key only')
}
try { Add-LocalGroupMember -SID $AdminsSid -Member $Account } catch { if ($_.FullyQualifiedErrorId -notlike 'MemberExists*') { throw } }
$hidden = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList'  # not on the sign-in screen
if (-not (Test-Path $hidden)) { [void](New-Item $hidden -Force) }
[void](New-ItemProperty $hidden -Name $Account -Value 0 -PropertyType DWord -Force)

$line = "from=""$Fleet"",restrict,command=""powershell.exe $program"" $key patfixit-fleet"
$others = @(if (Test-Path $Keys) { [IO.File]::ReadAllLines($Keys) | Where-Object { $_.Trim() -and $_ -notmatch ' patfixit-fleet$' } })
if ($others.Count) {
    # Other people's keys are in this file. With wrong rights sshd ignores all of them, and that is not Fleet's to change.
    $strangers = @((Get-Acl $Keys).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object { @($AdminsSid, $SystemSid) -notcontains $_.IdentityReference.Value })
    $owner = (Get-Acl $Keys).GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($strangers.Count -or @($AdminsSid, $SystemSid) -notcontains $owner) { Stop-Here "$Keys belongs to, or has rights for, others than Administrators and SYSTEM, so SSH ignores it. Correct that and run this again." }
}
[IO.File]::WriteAllLines($Keys, [string[]]($others + $line))
if (-not $others.Count) {
    # sshd refuses this file when it belongs to a person instead of the group
    [void](& icacls.exe $Keys /setowner "*$AdminsSid"); [void](& icacls.exe $Keys /inheritance:r /grant "*${AdminsSid}:F" /grant "*${SystemSid}:F")
}

$test = 'host' | & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$Dir\gate.ps1"
if (-not ([string]$test).StartsWith('{')) { Stop-Here "The program for reading the state doesn't work here" }
$hash = [Security.Cryptography.SHA256]::Create()
$print = [Convert]::ToBase64String($hash.ComputeHash([Convert]::FromBase64String(($hostKey -split ' ')[1]))).TrimEnd('=')
Write-Host ''
Write-Host "Done. Now approve $env:COMPUTERNAME on the Fleet page, under Servers."
Write-Host "SSH fingerprint: SHA256:$print"
if (-not $new) { Write-Host "If Fleet then says 'No answer over SSH', let it in: New-NetFirewallRule -DisplayName 'SSH from PatFixIt Fleet' -Direction Inbound -Protocol TCP -LocalPort $port -RemoteAddress $Fleet -Action Allow" }
exit 0
