# PatFixIt Fleet, on a managed Windows server with control: the fixed list of actions. gate.ps1 loads this file.
# It takes one JSON request on standard input. There is no way to pass a command, an option or a path.
$ActVersion = 1
$Ops = Join-Path $Here 'ops'
$TaskName = 'PatFixIt Fleet'
$Actions = @{
    'container.start' = 'container'; 'container.stop' = 'container'; 'container.restart' = 'container'
    'service.start' = 'service'; 'service.stop' = 'service'; 'service.restart' = 'service'
    'host.reboot' = ''; 'host.poweroff' = ''
}
$Views = @{
    'hostname' = ''; 'uptime' = ''; 'df' = ''; 'free' = ''; 'docker.ps' = ''; 'docker.stats' = ''
    'docker.logs' = 'container'; 'docker.inspect' = 'container'; 'service.list' = ''; 'service.failed' = ''
    'service.status' = 'service'; 'service.logs' = 'service'
}
$Names = @{ container = '^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\z'; service = '^[A-Za-z0-9][A-Za-z0-9_.$ -]{0,99}\z' }
# Without these, Windows or Fleet's way to it would be gone. They are never stopped.
$Needed = '^(sshd|docker|com\.docker\.service|containerd|RpcSs|RpcEptMapper|DcomLaunch|LSM|SamSs|Netlogon|NTDS|Kdc|DNS|Dhcp|' +
    'Dnscache|EventLog|EventSystem|Winmgmt|Schedule|nsi|NlaSvc|netprofm|BFE|mpssvc|CryptSvc|KeyIso|gpsvc|ProfSvc|UserManager|' +
    'Power|PlugPlay|BrokerInfrastructure|SystemEventsBroker|CoreMessagingRegistrar|LanmanServer|LanmanWorkstation|WinDefend|' +
    'WlanSvc|TermService|Tailscale|ZeroTierOneService|WireGuard.*|OpenVPN.*|vmms|vmcompute|HvHost|ClusSvc)$'

function Refuse([string]$text) { throw "FLEET: $text" }

function Get-ServiceExactly([string]$name) {
    $s = Get-CimInstance Win32_Service -Filter "Name='$name'"
    if (-not $s) { Refuse 'There is no such service on the server.' }
    return $s
}

function Get-ContainerExactly([string]$name) {
    $docker = Get-DockerPath
    if (-not $docker) { Refuse 'Docker is not installed on this server.' }
    $r = Run $docker "inspect --type container $name"
    $c = if ($r.code -eq 0) { ConvertFrom-Json $r.out | Select-Object -First 1 }
    if (-not $c -or $c.Name -cne "/$name") { Refuse 'There is no container with this name on the server.' }
    return $c
}

function Assert-Target([string]$kind, $target) {
    if (-not $kind) { if ($target) { Refuse 'This takes no name.' }; return }
    if ($target -isnot [string] -or $target -cnotmatch $Names[$kind]) { Refuse 'This name is not valid.' }
    if ($kind -eq 'container') { [void](Get-ContainerExactly $target) } else { [void](Get-ServiceExactly $target) }
}

function Get-Folder($op) {
    if ($op -isnot [string] -or $op -cnotmatch '^[0-9a-f]{32}\z') { Refuse 'Bad operation number.' }
    return Join-Path $Ops $op
}

function Get-FleetTask {
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    return $service.GetFolder('\').GetTask($TaskName)
}

function Get-State([string]$folder) {
    if (Test-Path (Join-Path $folder 'exit')) { return 'done' }
    $age = (Get-Date) - (Get-Item (Join-Path $folder 'request.json')).LastWriteTime
    if ($age.TotalSeconds -lt 30 -or @(2, 4) -contains (Get-FleetTask).State) { return 'running' }  # 2 queued, 4 running
    if (Test-Path (Join-Path $folder 'exit')) { return 'done' }
    return 'interrupted'
}

function Start-Operation($op, $action, $target) {
    $folder = Get-Folder $op
    if (Test-Path $folder) { return @{ state = 'known' } }  # asked twice, for example after a lost connection. It never runs twice.
    if ($action -isnot [string] -or -not $Actions.ContainsKey($action)) { Refuse 'This action is not on the list of this server.' }
    if ($action -eq 'service.stop' -and $target -is [string] -and $target -match $Needed) { Refuse 'Windows or Fleet needs this service. It can be restarted, but not stopped.' }
    Assert-Target $Actions[$action] $target
    [void](New-Item -ItemType Directory -Force $Ops)
    try { $lock = [IO.File]::Open((Join-Path $Ops 'lock'), 'OpenOrCreate', 'ReadWrite', 'None') } catch { Refuse 'Another action is still running on this server.' }
    try {
        $all = @(Get-ChildItem $Ops -Directory | Sort-Object LastWriteTime -Descending)
        if ($all.Count -and (Get-State $all[0].FullName) -eq 'running') { Refuse 'Another action is still running on this server.' }
        $all | Select-Object -Skip 50 | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        [void](New-Item -ItemType Directory $folder)
        [IO.File]::WriteAllText((Join-Path $folder 'request.json'), (ConvertTo-Json -Compress @{ action = $action; target = [string]$target }))
        [IO.File]::WriteAllText((Join-Path $Ops 'next'), $op)
        try { Write-EventLog -LogName Application -Source $TaskName -EventId 1 -Message "$action $target ($op)" } catch { }
        # A scheduled task does the work, so it goes on when the connection is lost.
        [void](Get-FleetTask).Run($null)
    } finally { $lock.Close() }
    return @{ state = 'started' }
}

function Invoke-Work {
    $next = Join-Path $Ops 'next'
    if (-not (Test-Path $next)) { return }
    $op = [IO.File]::ReadAllText($next)
    Remove-Item $next -Force
    $folder = Get-Folder $op
    $r = ConvertFrom-Json ([IO.File]::ReadAllText((Join-Path $folder 'request.json')))
    $code = 1; $text = ''
    try {
        $name = [string]$r.target
        switch -CaseSensitive ([string]$r.action) {
            { $_ -clike 'container.*' } {
                $x = Run (Get-DockerPath) "$($_.Substring(10)) $name" 180
                $code = $x.code; $text = $x.out + $x.err
            }
            'service.start' { Start-Service -Name $name -WarningAction SilentlyContinue; $code = 0 }
            'service.stop' { Stop-Service -Name $name -WarningAction SilentlyContinue; $code = 0 }
            'service.restart' { Restart-Service -Name $name -WarningAction SilentlyContinue; $code = 0 }
            'host.reboot' { $x = Run "$env:SystemRoot\System32\shutdown.exe" '/r /t 5 /d p:0:0'; $code = $x.code; $text = $x.out + $x.err }
            'host.poweroff' { $x = Run "$env:SystemRoot\System32\shutdown.exe" '/s /t 5 /d p:0:0'; $code = $x.code; $text = $x.out + $x.err }
        }
        if ($r.action -clike 'service.*') { $text = "$name is $(([string](Get-Service -Name $name).Status).ToLower())`n" }
    } catch { $code = 1; $text = "$($_.Exception.Message)`n" }
    if ($text.Length -gt 20000) { $text = $text.Substring($text.Length - 20000) }
    [IO.File]::WriteAllBytes((Join-Path $folder 'output'), [Text.Encoding]::UTF8.GetBytes($text))
    [IO.File]::WriteAllText((Join-Path $folder 'exit.new'), [string]$code)
    Move-Item (Join-Path $folder 'exit.new') (Join-Path $folder 'exit')
}

function Get-Progress($op, $offset) {
    $folder = Get-Folder $op
    if (($offset -isnot [int] -and $offset -isnot [long]) -or $offset -lt 0) { Refuse 'Bad offset.' }
    if (-not (Test-Path (Join-Path $folder 'request.json'))) { return @{ state = 'missing' } }
    $state = Get-State $folder
    $code = $null; $text = ''; $end = [long]$offset
    if ($state -eq 'done') {
        $code = [int][IO.File]::ReadAllText((Join-Path $folder 'exit'))
        $bytes = [IO.File]::ReadAllBytes((Join-Path $folder 'output'))
        if ($bytes.Length -gt $offset) { $text = [Text.Encoding]::UTF8.GetString($bytes, [int]$offset, $bytes.Length - [int]$offset); $end = [long]$bytes.Length }
    }
    return @{ state = $state; exit = $code; text = $text; offset = $end }
}

function Get-Logs([string]$name, [int]$lines) {
    $r = Run (Get-DockerPath) "logs --tail $lines $name" 25
    return @{ text = $r.out + $r.err; exit = $r.code }
}

function Format-Text($data) { return (($data | Out-String -Width 200).Trim("`r", "`n") -replace "`r", '') + "`n" }

function Get-View($name, $target, $lines) {
    if ($name -isnot [string] -or -not $Views.ContainsKey($name)) { Refuse 'This command is not on the list of this server.' }
    if (($lines -isnot [int] -and $lines -isnot [long]) -or $lines -lt 1 -or $lines -gt 2000) { Refuse 'Choose 1 to 2000 lines.' }
    Assert-Target $Views[$name] $target
    if ($name -like 'docker.*' -and -not (Get-DockerPath)) { Refuse 'Docker is not installed on this server.' }
    $text = ''; $code = 0
    switch ($name) {
        'hostname' { $text = "$env:COMPUTERNAME`n" }
        'uptime' {
            $up = (Get-Date) - (Get-CimInstance Win32_OperatingSystem -Property LastBootUpTime).LastBootUpTime
            $cpu = (Get-CimInstance Win32_Processor -Property LoadPercentage | Measure-Object LoadPercentage -Average).Average
            $text = 'up {0} days, {1:00}:{2:00}, CPU load {3:0}%' -f [math]::Floor($up.TotalDays), $up.Hours, $up.Minutes, $cpu + "`n"
        }
        'df' {
            $text = Format-Text (Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.Size -gt 0 } | Format-Table -AutoSize @{ n = 'Drive'; e = { $_.DeviceID } },
                @{ n = 'Name'; e = { $_.VolumeName } }, @{ n = 'Type'; e = { $_.FileSystem } }, @{ n = 'Size GB'; e = { '{0:n1}' -f ($_.Size / 1GB) }; a = 'Right' },
                @{ n = 'Free GB'; e = { '{0:n1}' -f ($_.FreeSpace / 1GB) }; a = 'Right' }, @{ n = 'Used'; e = { '{0:p0}' -f (1 - $_.FreeSpace / $_.Size) }; a = 'Right' })
        }
        'free' {
            $os = Get-CimInstance Win32_OperatingSystem
            $text = "Memory: {0:n1} GB of {1:n1} GB used, {2:n1} GB free`nWith page file: {3:n1} GB of {4:n1} GB used`n" -f (($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) / 1MB),
                ($os.TotalVisibleMemorySize / 1MB), ($os.FreePhysicalMemory / 1MB), (($os.TotalVirtualMemorySize - $os.FreeVirtualMemory) / 1MB), ($os.TotalVirtualMemorySize / 1MB)
        }
        'docker.ps' { $r = Run (Get-DockerPath) '"ps" "-a" "--format" "table {{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}"'; $text = $r.out + $r.err; $code = $r.code }
        'docker.stats' { $r = Run (Get-DockerPath) 'stats --no-stream' 25; $text = $r.out + $r.err; $code = $r.code }
        'docker.logs' { return Get-Logs $target ([int]$lines) }
        'docker.inspect' {
            $c = Get-ContainerExactly $target  # named fields only, never the environment variables
            $ports = @($c.NetworkSettings.Ports.PSObject.Properties | ForEach-Object { $_.Name + $(if ($_.Value) { '->' + (@($_.Value | ForEach-Object { $_.HostPort }) -join ',') }) })
            $text = "Name:     $target`nImage:    $($c.Config.Image)`nCreated:  $($c.Created)`nState:    $($c.State.Status)`nStarted:  $($c.State.StartedAt)`nExit code: $($c.State.ExitCode)`n" +
                "Restarts: $($c.RestartCount), policy $($c.HostConfig.RestartPolicy.Name)`nNetworks: $(@($c.NetworkSettings.Networks.PSObject.Properties | ForEach-Object { $_.Name }) -join ' ')`n" +
                "Ports:    $($ports -join ' ')`nMounts:`n$(@($c.Mounts | ForEach-Object { "  $($_.Source) -> $($_.Destination)`n" }) -join '')"
        }
        'service.list' { $text = Format-Text (Get-CimInstance Win32_Service -Filter "State='Running'" | Sort-Object Name | Format-Table -AutoSize Name, State, StartMode, DisplayName) }
        'service.failed' {
            $failed = @(Get-FailedServices)
            $text = if ($failed.Count) { ($failed -join "`n") + "`n" } else { "No automatic service stopped with an error.`n" }
        }
        'service.status' { $text = Format-Text (Get-ServiceExactly $target | Format-List Name, DisplayName, State, StartMode, StartName, ProcessId, ExitCode, PathName) }
        'service.logs' {
            $shown = [string](Get-ServiceExactly $target).DisplayName
            $events = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; ProviderName = 'Service Control Manager' } -MaxEvents 3000 -ErrorAction SilentlyContinue |
                Where-Object { $_.Message -and $_.Message.Contains($shown) })
            foreach ($source in @($target, $shown | Select-Object -Unique)) {
                try { $events += @(Get-WinEvent -FilterHashtable @{ LogName = 'Application'; ProviderName = $source } -MaxEvents $lines -ErrorAction Stop) } catch { }
            }
            $events = @($events | Sort-Object TimeCreated | Select-Object -Last $lines)
            $text = (@($events | ForEach-Object { '{0:yyyy-MM-dd HH:mm:ss} {1}: {2}' -f $_.TimeCreated, $_.LevelDisplayName, (([string]$_.Message) -replace '\s+', ' ') }) -join "`n") + "`n"
            if (-not $events.Count) { $text = "The event log has nothing about this service.`n" }
        }
    }
    if ($text.Length -gt 200000) { $text = $text.Substring($text.Length - 200000) }
    return @{ text = $text; exit = $code }
}

function Get-Services {
    $list = foreach ($s in (Get-CimInstance Win32_Service | Sort-Object Name)) {
        if ($s.Name -cnotmatch $Names.service) { continue }
        $failed = $s.StartMode -eq 'Auto' -and $s.State -eq 'Stopped' -and $s.ExitCode -ne 0 -and $s.ExitCode -ne 1077
        @{ name = [string]$s.Name; description = [string]$s.DisplayName; sub = $(if ($failed) { 'failed' } else { ([string]$s.State).ToLower() })
           active = $(if ($s.State -eq 'Running') { 'active' } elseif ($failed) { 'failed' } else { 'inactive' }); safe = [bool]($s.Name -notmatch $Needed) }
    }
    return @{ services = @($list | Select-Object -First 500) }
}

function Get-Answer {
    try {
        $in = [Console]::OpenStandardInput(); $buffer = New-Object byte[] 8193; $n = 0
        while ($n -lt $buffer.Length -and ($got = $in.Read($buffer, $n, $buffer.Length - $n)) -gt 0) { $n += $got }
        if ($n -gt 8192) { Refuse 'This request is too large.' }
        try { $r = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString($buffer, 0, $n)) } catch { Refuse 'This request can not be read.' }
        if ($r -isnot [Management.Automation.PSCustomObject]) { Refuse 'This request is not valid.' }
        $keys = (@($r.PSObject.Properties | ForEach-Object { $_.Name }) | Sort-Object) -join ' '
        $wanted = @{ start = 'action do op target'; follow = 'do offset op'; logs = 'do target'; view = 'do lines name target'; services = 'do' }
        if ($r.do -isnot [string] -or -not $wanted.ContainsKey($r.do) -or $wanted[$r.do] -cne $keys) { Refuse 'This request is not valid.' }
        $answer = switch ($r.do) {
            'start' { Start-Operation $r.op $r.action $r.target }
            'follow' { Get-Progress $r.op $r.offset }
            'logs' { Assert-Target 'container' $r.target; Get-Logs $r.target 300 }
            'view' { Get-View $r.name $r.target $r.lines }
            'services' { Get-Services }
        }
    } catch {
        $message = [string]$_.Exception.Message
        $answer = @{ error = $(if ($message.StartsWith('FLEET: ')) { $message.Substring(7) } else { "This did not work on the server ($($_.Exception.GetType().Name))." }) }
    }
    $answer.v = $ActVersion
    return $answer
}
