<#
.SYNOPSIS
  Remove the Biblica web app from this Windows PC (P8.5d).

.DESCRIPTION
    powershell -ExecutionPolicy Bypass -File uninstall.ps1                 # keeps the data and the config
    powershell -ExecutionPolicy Bypass -File uninstall.ps1 -RemoveData     # also the data (several GB)
    powershell -ExecutionPolicy Bypass -File uninstall.ps1 -RemoveConfig   # also web.json, chat_about.md, tunnel files

  Stops and removes the three scheduled tasks (Biblica Server, Biblica Updater, Biblica Tunnel),
  stops the server and tunnel processes started from the install folder, and removes the app
  versions, the launcher, the logs and the tools copied to %LOCALAPPDATA%\Biblica\bin.
  The data (%LOCALAPPDATA%\Biblica\data) stays unless -RemoveData, so a re-install does not
  download it again. The config (%USERPROFILE%\.config\biblica and the tunnel files that
  install.ps1 wrote in %USERPROFILE%\.cloudflared) stays unless -RemoveConfig.
  Tools installed by winget (uv, ripgrep, cloudflared) and uv's Python stay: other programs may
  use them. -WhatIf prints every action without doing it.
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'An interactive uninstaller prints to the console')]
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA 'Biblica'),
    [switch]$RemoveData,
    [switch]$RemoveConfig
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$TaskPath = '\Biblica\'
$done = New-Object System.Collections.Generic.List[string]

foreach ($name in @('Biblica Server', 'Biblica Updater', 'Biblica Tray', 'Biblica Tunnel', 'Biblica Heartbeat')) {
    $t = Get-ScheduledTask -TaskPath $TaskPath -TaskName $name -ErrorAction SilentlyContinue
    if ($t -and $PSCmdlet.ShouldProcess($name, 'stop and unregister the scheduled task')) {
        Stop-ScheduledTask -TaskPath $TaskPath -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskPath $TaskPath -TaskName $name -Confirm:$false
        $done.Add("Đã gỡ tác vụ $name.") | Out-Null
    }
}

# Processes started from the install folder: the launcher (powershell), uv, the server (python), cloudflared
$rootLower = $InstallRoot.ToLowerInvariant()
# Only our own kinds of process: the setup's uninstaller (unins000.exe, run from a temp copy whose
# command line names the install folder) must not be stopped half way.
$ours = @('powershell.exe', 'pwsh.exe', 'uv.exe', 'python.exe', 'pythonw.exe', 'cloudflared.exe', 'rg.exe')
$procs = @(Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and $ours -contains $_.Name.ToLowerInvariant() -and
    $_.CommandLine.ToLowerInvariant().Contains($rootLower) -and $_.ProcessId -ne $PID
})
$cfConfig = Join-Path $env:USERPROFILE '.cloudflared\config.yml'
$procs += @(Get-CimInstance Win32_Process -Filter "Name = 'cloudflared.exe'" | Where-Object {
    $_.CommandLine -and $_.CommandLine.Contains($cfConfig)
})
# The launcher first (it would restart the server), then the rest; a child already stopped
# with its parent's tree is fine ("not found").
$ordered = @($procs | Where-Object { $_.Name -like 'powershell*' }) + @($procs | Where-Object { $_.Name -notlike 'powershell*' })
foreach ($p in ($ordered | Select-Object -Unique)) {
    if ($PSCmdlet.ShouldProcess("$($p.Name) $($p.ProcessId)", 'stop the process and its children')) {
        $old = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { & taskkill.exe /PID $p.ProcessId /T /F 2>&1 | Out-Null } finally { $ErrorActionPreference = $old }
    }
}
if ($procs) { $done.Add("Đã dừng $(@($procs).Count) tiến trình.") | Out-Null }

$appCurrent = Join-Path $InstallRoot 'app\current'
if ((Test-Path -LiteralPath $appCurrent) -and $PSCmdlet.ShouldProcess($appCurrent, 'remove the link')) {
    [System.IO.Directory]::Delete($appCurrent)          # the junction only, never its target
}
# P8.5l: the shortcuts install.ps1 wrote (Start menu > Biblica, Desktop "Biblica" as .url or,
# since P8.5z, .lnk, and the single Start menu entry of earlier versions)
$programs = [Environment]::GetFolderPath('Programs')
$desktop = [Environment]::GetFolderPath('Desktop')
foreach ($p in @((Join-Path $programs 'Biblica'), (Join-Path $programs 'Biblica.url'), (Join-Path $desktop 'Biblica.url'), (Join-Path $desktop 'Biblica.lnk'))) {
    if ((Test-Path -LiteralPath $p) -and $PSCmdlet.ShouldProcess($p, 'remove the shortcut')) {
        Remove-Item -LiteralPath $p -Recurse -Force
        $done.Add("Đã xoá lối tắt $p.") | Out-Null
    }
}

foreach ($rel in @('app', 'bin', 'logs', 'downloads', 'update', 'run-server.ps1', 'run-updater.ps1', 'install.json', 'handover-tmp', 'biblica.ico', 'tray-welcome.done', 'tray-promoted.done')) {
    $p = Join-Path $InstallRoot $rel
    if ((Test-Path -LiteralPath $p) -and $PSCmdlet.ShouldProcess($p, 'remove')) {
        Remove-Item -LiteralPath $p -Recurse -Force
        $done.Add("Đã xoá $p.") | Out-Null
    }
}

$data = Join-Path $InstallRoot 'data'
if ($RemoveData) {
    if ((Test-Path -LiteralPath $data) -and $PSCmdlet.ShouldProcess($data, 'remove the data')) {
        Remove-Item -LiteralPath $data -Recurse -Force
        $done.Add("Đã xoá dữ liệu $data.") | Out-Null
    }
} elseif (Test-Path -LiteralPath $data) {
    $done.Add("Giữ dữ liệu $data (thêm -RemoveData để xoá).") | Out-Null
}

$cfg = Join-Path $env:USERPROFILE '.config\biblica'
if ($RemoveConfig) {
    if ((Test-Path -LiteralPath $cfg) -and $PSCmdlet.ShouldProcess($cfg, 'remove web.json, chat_about.md')) {
        Remove-Item -LiteralPath $cfg -Recurse -Force
        $done.Add("Đã xoá cấu hình $cfg.") | Out-Null
    }
    if (Test-Path -LiteralPath $cfConfig) {
        $yml = Get-Content -Raw -LiteralPath $cfConfig
        if ($yml -match 'written by install\.ps1') {
            $cred = ([regex]::Match($yml, '(?m)^credentials-file:\s*(.+?)\s*$')).Groups[1].Value
            if ($PSCmdlet.ShouldProcess($cfConfig, 'remove the tunnel config and credentials written by install.ps1')) {
                if ($cred -and (Test-Path -LiteralPath $cred)) { Remove-Item -LiteralPath $cred -Force }
                Remove-Item -LiteralPath $cfConfig -Force
                $done.Add('Đã xoá cấu hình tunnel.') | Out-Null
            }
        }
    }
} elseif (Test-Path -LiteralPath $cfg) {
    $done.Add("Giữ cấu hình $cfg (thêm -RemoveConfig để xoá).") | Out-Null
}

if (Test-Path -LiteralPath $InstallRoot) {
    $left = @(Get-ChildItem -LiteralPath $InstallRoot -Force)
    if ($RemoveData -or -not $left) {
        # Everything under the install folder is the installer's (with -RemoveData the data too)
        if ($PSCmdlet.ShouldProcess($InstallRoot, 'remove the install folder')) {
            if ($left) { $done.Add("Đã xoá phần còn lại: $(($left | ForEach-Object Name) -join ', ').") | Out-Null }
            Remove-Item -LiteralPath $InstallRoot -Recurse -Force
        }
    }
}

Write-Host '================ Gỡ cài đặt Biblica ================' -ForegroundColor Green
foreach ($d in $done) { Write-Host "  - $d" }
if (-not $done.Count) { Write-Host '  - Không có gì để gỡ.' }
Write-Host '====================================================' -ForegroundColor Green
