# Biblica tray icon: the state logic, without any UI, so it can be tested headless (P8.5i).
# Input: the JSON of GET /api/status (or $null when the server does not answer) and how long it
# has not answered. Output: the state, the tooltip, and a balloon for a new updater event.

Set-StrictMode -Version 2.0

$script:BusyStates = @('downloading', 'testing', 'waiting_chat', 'applying')

function Get-Prop($Obj, [string]$Name) {
    if ($null -eq $Obj) { return $null }
    $p = $Obj.PSObject.Properties[$Name]
    if ($p) { return $p.Value }
    return $null
}

function Get-TrayState {
    <#
      .SYNOPSIS
        running | starting | updating | error, from /api/status.
      .PARAMETER Status
        The /api/status object, or $null when the server did not answer.
      .PARAMETER DownSeconds
        Seconds since the last answer (0 when it answers). Under 120 s without an answer is
        "starting" (the launcher restarts the server after an update), longer is "error".
    #>
    param($Status, [double]$DownSeconds = 0)
    if ($null -eq $Status) {
        if ($DownSeconds -lt 120) { return 'starting' }
        return 'error'
    }
    if (Get-Prop $Status 'preload_error') { return 'error' }
    $u = Get-Prop $Status 'update'
    $us = Get-Prop $u 'state'
    $last = Get-Prop $u 'last'
    if ($us -and $script:BusyStates -contains $us) { return 'updating' }
    if ((Get-Prop $last 'result') -eq 'postponed') { return 'updating' }       # ready, waiting for a chat answer to end
    if ((Get-Prop $Status 'index') -and -not (Get-Prop $Status 'models_ready')) { return 'starting' }
    return 'running'
}

function Get-TrayTooltip {
    param($Status, [string]$State)
    $label = @{ running = 'đang chạy'; starting = 'đang khởi động'; updating = 'đang cập nhật'; error = 'lỗi' }[$State]
    if ($null -eq $Status) { return "Biblica: $label" }
    $t = "Biblica $(Get-Prop $Status 'app_version'): $label`nDữ liệu $(Get-Prop $Status 'data_version')"
    if ($t.Length -gt 63) { $t = $t.Substring(0, 63) }                         # NotifyIcon.Text limit (.NET Framework)
    return $t
}

function Get-TrayBalloon {
    <#
      .SYNOPSIS
        A balloon (title, text, icon) for an updater event not shown yet, else $null.
      .PARAMETER SeenAt
        The `at` of the last event already shown.
    #>
    param($Status, [string]$SeenAt)
    $last = Get-Prop (Get-Prop $Status 'update') 'last'
    $at = Get-Prop $last 'at'
    if (-not $at -or $at -eq $SeenAt) { return $null }
    $r = Get-Prop $last 'result'
    $msg = [string](Get-Prop $last 'message_vi')
    switch ($r) {
        'applied' { return @{ At = $at; Title = 'Biblica đã được cập nhật'; Text = $msg; Icon = 'Info' } }
        'rolled_back' { return @{ At = $at; Title = 'Bản cập nhật Biblica bị huỷ'; Text = $msg; Icon = 'Warning' } }
        'refused' { return @{ At = $at; Title = 'Bản cập nhật Biblica bị từ chối'; Text = $msg; Icon = 'Warning' } }
        'error' { return @{ At = $at; Title = 'Lỗi khi cập nhật Biblica'; Text = $msg; Icon = 'Error' } }
        default { return @{ At = $at; Title = $null; Text = $null; Icon = $null } }   # remembered, not shown
    }
}

function Get-ChatNote {
    # The chat's login state in words: $true, $false or $null (no Claude CLI on this machine)
    param($LoggedIn)
    if ($null -eq $LoggedIn) { return 'chưa có Claude CLI (dùng khoá API trong /admin nếu có)' }
    if ($LoggedIn) { return 'đã đăng nhập Claude' }
    return 'CHƯA đăng nhập Claude (chuột phải > Đăng nhập lại Claude)'
}

function Select-TrayIconToPromote {
    # P8.5l: Windows 11 keeps one entry per notification icon under
    # HKCU\Control Panel\NotifyIconSettings\<id> (ExecutablePath, InitialTooltip, IsPromoted)
    # and hides new icons under the ^ arrow. Ours is the powershell.exe icon whose first tooltip
    # is "Biblica"; it is promoted (shown next to the clock) only when IsPromoted is not set
    # yet, so a user who hid it again keeps that choice.
    param([object[]]$Entries)
    foreach ($e in @($Entries)) {
        if (-not $e) { continue }
        $exe = [string](Get-Prop $e 'ExecutablePath')
        $tip = [string](Get-Prop $e 'InitialTooltip')
        if ($exe -match '(?i)\\(powershell|pwsh)\.exe$' -and $tip -like 'Biblica*' -and $null -eq (Get-Prop $e 'IsPromoted')) { $e }
    }
}

function Find-EdgePath {
    # P8.5z: msedge.exe, to open Biblica in its own window (Edge --app). The App Paths entries
    # first, then the usual folders. $null when none exists: the caller then opens the default
    # browser, as before, so a PC without Edge loses nothing. Same logic as install.ps1.
    param([string[]]$Candidates)
    if ($null -eq $Candidates) {
        $Candidates = @()
        foreach ($k in 'HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe',
            'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe') {
            try { $v = (Get-ItemProperty -LiteralPath $k -ErrorAction Stop).'(default)'; if ($v) { $Candidates += $v.Trim('"') } } catch { $null = $_ }
        }
        foreach ($d in ${env:ProgramFiles(x86)}, $env:ProgramFiles, $env:LOCALAPPDATA) {
            if ($d) { $Candidates += (Join-Path $d 'Microsoft\Edge\Application\msedge.exe') }
        }
    }
    foreach ($c in $Candidates) {
        if ($c -and $c -match '(?i)msedge\.exe$' -and (Test-Path -LiteralPath $c -PathType Leaf)) { return $c }
    }
    return $null
}

Export-ModuleMember -Function Get-TrayState, Get-TrayTooltip, Get-TrayBalloon, Get-ChatNote, Select-TrayIconToPromote, Find-EdgePath
