# PatFixIt Fleet, on a managed Windows server. This is the only thing that Fleet's SSH key can start.
# Fleet sends one of these on standard input: the word "host", the word "containers", or a request that starts with "{".
# Anything else gives the same as "host". Both words only read. Requests work only when control was switched on (act.ps1).
# Works with Windows PowerShell 5.1, which is part of Windows. ASCII only.
param([switch]$Work)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$ReportVersion = 3
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Send($data) {
    $bytes = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $data -Depth 6 -Compress))
    $out = [Console]::OpenStandardOutput()
    $out.Write($bytes, 0, $bytes.Length)
    $out.Flush()
}

# Starts one program without a shell. $arguments never holds text that was not checked before.
function Run([string]$program, [string]$arguments, [int]$seconds = 20) {
    $p = New-Object Diagnostics.Process
    $i = $p.StartInfo
    $i.FileName = $program; $i.Arguments = $arguments
    $i.UseShellExecute = $false; $i.CreateNoWindow = $true
    $i.RedirectStandardInput = $true; $i.RedirectStandardOutput = $true; $i.RedirectStandardError = $true
    $i.StandardOutputEncoding = [Text.Encoding]::UTF8; $i.StandardErrorEncoding = [Text.Encoding]::UTF8
    [void]$p.Start()
    $p.StandardInput.Close()
    $out = $p.StandardOutput.ReadToEndAsync(); $err = $p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit($seconds * 1000)) {
        try { $p.Kill() } catch { }
        return @{ code = 124; out = ''; err = 'Stopped: this took too long.' }
    }
    $p.WaitForExit()
    return @{ code = $p.ExitCode; out = $out.Result; err = $err.Result }
}

function Get-DockerPath {
    $found = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { return $found.Path }
}

# Automatic services that stopped with an error. 1077 means: not started since the last start of Windows.
function Get-FailedServices {
    @(Get-CimInstance Win32_Service -Filter "StartMode='Auto' AND State='Stopped'" -Property Name, ExitCode |
        Where-Object { $_.ExitCode -ne 0 -and $_.ExitCode -ne 1077 } | ForEach-Object { [string]$_.Name })
}

function Get-HostReport {
    $os = Get-CimInstance Win32_OperatingSystem
    $computer = Get-CimInstance Win32_ComputerSystem -Property Manufacturer, Model, NumberOfLogicalProcessors
    $total = [double]0; $idle = [double]0
    foreach ($core in @(Get-CimInstance Win32_PerfRawData_PerfOS_Processor | Where-Object { $_.Name -ne '_Total' })) {
        $total += [double]$core.Timestamp_Sys100NS / 10000; $idle += [double]$core.PercentIdleTime / 10000
    }
    $disks = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.Size -gt 0 } | Select-Object -First 20 |
        ForEach-Object { @{ mount = [string]$_.DeviceID; total = [long]$_.Size; used = [long]($_.Size - $_.FreeSpace); free = [long]$_.FreeSpace } })
    $swapTotal = [long]0; $swapUsed = [long]0
    foreach ($page in @(Get-CimInstance Win32_PageFileUsage)) { $swapTotal += [long]$page.AllocatedBaseSize * 1MB; $swapUsed += [long]$page.CurrentUsage * 1MB }
    $in = [long]0; $sent = [long]0
    try {
        $real = @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetAdapter -Property Name, HardwareInterface |
            Where-Object { $_.HardwareInterface } | ForEach-Object { $_.Name })
        foreach ($card in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetAdapterStatisticsSettingData)) {
            if ($real -contains $card.Name) { $in += [long]$card.ReceivedBytes; $sent += [long]$card.SentBytes }
        }
    } catch { $in = [long]0; $sent = [long]0 }
    $restart = (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or
        (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')
    return @{
        v = $ReportVersion; platform = 'windows'; hostname = [string]$env:COMPUTERNAME
        os = ([string]$os.Caption).Trim(); kernel = [string]$os.Version; arch = [string]$os.OSArchitecture
        model = ("$($computer.Manufacturer) $($computer.Model)").Trim()
        uptime = [long]((Get-Date) - $os.LastBootUpTime).TotalSeconds; cores = [int]$computer.NumberOfLogicalProcessors
        cpu_total = [long]$total; cpu_idle = [long]$idle; load = 0
        memory_total = [long]$os.TotalVisibleMemorySize * 1024
        memory_used = [long]($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) * 1024
        swap_total = $swapTotal; swap_used = $swapUsed; disks = $disks; temperature = $null
        net_rx = $in; net_tx = $sent; failed_services = @(Get-FailedServices | Select-Object -First 20)
        reboot_required = [bool]$restart; low_voltage = $null
    }
}

function ConvertTo-Bytes([string]$text) {
    if ($text -match '^\s*([0-9.]+)\s*([KMGT]?)i?B') {
        $factor = switch ($Matches[2]) { 'K' { 1KB } 'M' { 1MB } 'G' { 1GB } 'T' { 1TB } default { 1 } }
        return [long]([double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture) * $factor)
    }
    return $null
}

function Get-Containers {
    $docker = Get-DockerPath
    if (-not $docker) { return @{ docker = 'missing'; containers = @() } }
    $ids = Run $docker 'ps -aq'
    if ($ids.code -ne 0) { return @{ docker = 'no answer'; containers = @() } }
    $list = @($ids.out -split '\s+' | Where-Object { $_ -match '^[0-9a-f]+$' } | Select-Object -First 300)
    if (-not $list.Count) { return @{ docker = 'ok'; containers = @() } }
    $ports = @{}; $use = @{}
    foreach ($line in (Run $docker 'ps -a --format {{.Names}}|{{.Ports}}').out -split "`r?`n") { $f = $line -split '\|', 2; if ($f.Count -eq 2) { $ports[$f[0]] = $f[1] } }
    foreach ($line in (Run $docker 'stats --no-stream --format {{.Name}}|{{.CPUPerc}}|{{.MemUsage}}').out -split "`r?`n") { $f = $line -split '\|', 3; if ($f.Count -eq 3) { $use[$f[0]] = $f } }
    $found = foreach ($c in (ConvertFrom-Json (Run $docker ('inspect --type container ' + ($list -join ' '))).out)) {
        # Named fields only. The rest holds environment variables with passwords, and stays here.
        $name = ([string]$c.Name).TrimStart('/'); $cpu = $null; $memory = $null; $project = ''; $health = ''
        if ($use[$name]) {
            $number = 0.0
            if ([double]::TryParse($use[$name][1].TrimEnd('%'), 'Float', [Globalization.CultureInfo]::InvariantCulture, [ref]$number)) { $cpu = $number }
            $memory = ConvertTo-Bytes ($use[$name][2] -split '/')[0]
        }
        if ($c.Config.Labels -and $c.Config.Labels.'com.docker.compose.project') { $project = [string]$c.Config.Labels.'com.docker.compose.project' }
        if ($c.State.PSObject.Properties['Health'] -and $c.State.Health) { $health = [string]$c.State.Health.Status }
        @{ name = $name; image = [string]$c.Config.Image; state = [string]$c.State.Status; health = $health
           restarts = [int]$c.RestartCount; started_at = [string]$c.State.StartedAt; exit_code = [int]([math]::Min([long]$c.State.ExitCode, 2147483647))
           project = $project; source = $(if ($c.Config.Labels) { [string]$c.Config.Labels.'org.opencontainers.image.source' } else { '' }); ports = [string]$ports[$name]; cpu = $cpu; memory = $memory }
    }
    return @{ docker = 'ok'; containers = @($found) }
}

# Services of their own that listen on the network. What Windows itself runs inside svchost.exe is not an app.
function Get-ListeningApps {
    $system = '^(sshd|ssh-agent|docker|com\.docker\.service|containerd|WinRM|Spooler|vmms|SNMP|TermService)$'
    $byId = @{}
    Get-CimInstance Win32_Service -Filter "State='Running'" -Property Name, DisplayName, ProcessId, PathName | ForEach-Object {
        $id = [int]$_.ProcessId; if (-not $byId.ContainsKey($id)) { $byId[$id] = @() }; $byId[$id] += $_ }
    $web = Get-CimInstance Win32_Service -Filter "Name='W3SVC' AND State='Running'" -Property Name, DisplayName
    $processes = @{}
    Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, CreationDate | ForEach-Object { $processes[[int]$_.ProcessId] = $_ }
    $found = @{}
    foreach ($c in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetTCPConnection -Filter 'State=2')) {
        $port = [int]$c.LocalPort
        if ($port -ge 49152 -or $c.LocalAddress -like '127.*' -or $c.LocalAddress -eq '::1') { continue }  # from 49152: Windows' own
        $id = [int]$c.OwningProcess; $service = $null
        if ($id -eq 4) {  # the web server of Windows answers from inside the kernel
            if ($web -and @(139, 445, 5985, 5986, 47001) -notcontains $port) { $service = $web }
        } else {
            for ($step = 0; $step -lt 5 -and $processes.ContainsKey($id); $step++) {  # such as postgres.exe below pg_ctl.exe
                if ($byId.ContainsKey($id)) { if ($byId[$id].Count -eq 1 -and $byId[$id][0].PathName -notmatch 'svchost\.exe|lsass\.exe') { $service = $byId[$id][0] }; break }
                $parent = [int]$processes[$id].ParentProcessId
                if (-not $processes.ContainsKey($parent) -or $processes[$parent].CreationDate -gt $processes[$id].CreationDate) { break }
                $id = $parent
            }
        }
        if (-not $service -or $service.Name -match $system) { continue }
        if (-not $found.ContainsKey($service.Name)) { $found[$service.Name] = @{ name = [string]$service.Name; description = [string]$service.DisplayName; ports = @() } }
        if ($found[$service.Name].ports -notcontains $port) { $found[$service.Name].ports += $port }
    }
    $apps = foreach ($name in ($found.Keys | Sort-Object | Select-Object -First 100)) { $a = $found[$name]; $a.ports = @($a.ports | Sort-Object | Select-Object -First 20); $a }
    return @($apps)
}

# This server's own network cards, and the devices it has talked to lately. Sends nothing into the network.
function Get-Network {
    $own = @(); $cards = @()
    foreach ($c in @(Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=True')) {
        if ($c.Description -match 'Hyper-V Virtual Ethernet|Loopback' -and -not $c.DefaultIPGateway) { continue }
        $cards += [int]$c.InterfaceIndex
        $own += @{ name = [string]$c.Description; mac = ([string]$c.MACAddress).ToLower(); addresses = @($c.IPAddress | Where-Object { $_ -and $_ -notlike 'fe80*' } | ForEach-Object { [string]$_ }) }
    }
    $seen = @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetNeighbor -Filter 'AddressFamily=2' |
        Where-Object { $cards -contains [int]$_.InterfaceIndex -and @(2, 3, 4, 5) -contains [int]$_.State -and $_.LinkLayerAddress -match '^([0-9A-F]{2}-){5}[0-9A-F]{2}$' } |
        Select-Object -First 500 | ForEach-Object { @{ ip = [string]$_.IPAddress; mac = $_.LinkLayerAddress.ToLower().Replace('-', ':') } })
    return @{ interfaces = $own; neighbors = $seen }
}

# Services that start with Windows. Those that come and go on demand would only be noise.
function Get-Units {
    @(Get-CimInstance Win32_Service -Filter "State='Running' AND StartMode='Auto'" -Property Name | ForEach-Object { [string]$_.Name } |
        Where-Object { $_ -notmatch '_[0-9a-f]{4,}$' } | Sort-Object | Select-Object -First 500)
}

function Get-Guests {  # Hyper-V. Nothing when it is not installed
    try { @(Get-CimInstance -Namespace root/virtualization/v2 -ClassName Msvm_ComputerSystem -ErrorAction Stop | Where-Object { $_.Name -match '^[0-9A-F-]{36}$' } |
        Select-Object -First 500 | ForEach-Object { @{ id = [string]$_.Name; name = [string]$_.ElementName; type = 'vm' } }) } catch { }
}

if ($Work) { . (Join-Path $Here 'act.ps1'); Invoke-Work; exit 0 }  # started by the scheduled task, never by Fleet's key
$in = [Console]::OpenStandardInput(); $buffer = New-Object byte[] 8193; $n = 0
while ($n -lt $buffer.Length -and ($got = $in.Read($buffer, $n, $buffer.Length - $n)) -gt 0) { $n += $got }
$Request = [Text.Encoding]::UTF8.GetString($buffer, 0, $n)
switch -CaseSensitive ($(if ($Request.StartsWith('{')) { 'request' } else { $Request.Trim() })) {
    'request' {
        if (Test-Path (Join-Path $Here 'act.ps1')) { . (Join-Path $Here 'act.ps1'); Send (Get-Answer) }
        else { Send @{ v = 1; error = 'Control is switched off on this server.' } }
    }
    'containers' { $r = Get-Containers; $r.v = $ReportVersion; $r.services = @(Get-ListeningApps); $r.units = @(Get-Units)
        $n = Get-Network; $r.interfaces = @($n.interfaces); $r.neighbors = @($n.neighbors); $r.guests = @(Get-Guests); Send $r }
    default { Send (Get-HostReport) }
}
exit 0
