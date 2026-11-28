<#
.SYNOPSIS
  The Biblica icon next to the clock (P8.5i).
.DESCRIPTION
  Windows PowerShell 5.1 with WinForms NotifyIcon: no new dependency, nothing to install. The
  installer's task "Biblica Tray" starts it at logon:
      powershell -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File biblica-tray.ps1
  It talks only to the local server (GET /api/status, POST /api/update/check) and to Task
  Scheduler for "Khởi động lại máy chủ": no new privileges. "Thoát biểu tượng" closes the icon
  only; the server keeps running.
  -Once prints the state as JSON and exits (CI, no UI).
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'The -Once mode prints for CI')]
param([int]$Port = 0, [switch]$Once)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'TrayState.psm1') -Force
$root = Join-Path $env:LOCALAPPDATA 'Biblica'
if (-not $Port) {
    try { $Port = [int]((Get-Content -Raw (Join-Path $root 'install.json') | ConvertFrom-Json).port) } catch { $Port = 8770 }
    if (-not $Port) { $Port = 8770 }
}
$base = "http://127.0.0.1:$Port"

$script:claudeAt = [datetime]::MinValue; $script:claudeOk = $null
function Get-ClaudeLogin($Status) {
    # P8.5g: the chat's login state. The server's /api/status `chat` field when it has one
    # (P8.3l), else `claude auth status` (exit 0 = logged in), at most every 5 minutes.
    $c = if ($Status) { $Status.PSObject.Properties['chat'] } else { $null }
    if ($c -and $c.Value -and $c.Value.PSObject.Properties['cli_logged_in']) { return $c.Value.cli_logged_in }
    if (((Get-Date) - $script:claudeAt).TotalMinutes -lt 5) { return $script:claudeOk }
    $script:claudeAt = Get-Date
    $exe = Get-Command claude.exe -ErrorAction SilentlyContinue
    foreach ($c in @((Join-Path $env:USERPROFILE '.local\bin\claude.exe'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\claude.exe'))) {
        if (-not $exe) { $exe = Get-Item $c -ErrorAction SilentlyContinue }
    }
    if (-not $exe) { $script:claudeOk = $null; return $null }
    $path = if ($exe.PSObject.Properties['Source']) { $exe.Source } else { $exe.FullName }
    & $path auth status *> $null
    $script:claudeOk = ($LASTEXITCODE -eq 0)
    return $script:claudeOk
}

function Get-Status {
    try { return Invoke-RestMethod -UseBasicParsing -TimeoutSec 4 -Uri "$base/api/status" } catch { return $null }
}

if ($Once) {
    $s = Get-Status
    $st = Get-TrayState $s ($(if ($s) { 0 } else { 999 }))
    @{ state = $st; tooltip = (Get-TrayTooltip $s $st); port = $Port; claude_logged_in = (Get-ClaudeLogin $s); chat_note = (Get-ChatNote (Get-ClaudeLogin $s)) } | ConvertTo-Json -Compress | Write-Host
    exit 0
}

# one icon per user session
$mutex = New-Object System.Threading.Mutex($false, "Local\BiblicaTray")
if (-not $mutex.WaitOne(0)) { exit 0 }

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Get-StateIcon([string]$Color, [string]$Mark) {
    # A round icon with a letter, drawn at run time (no icon files in the repo)
    $bmp = New-Object System.Drawing.Bitmap 32, 32
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'
    $g.Clear([System.Drawing.Color]::Transparent)
    $g.FillEllipse((New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml($Color))), 1, 1, 30, 30)
    $f = New-Object System.Drawing.Font('Segoe UI', 15, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
    $sf = New-Object System.Drawing.StringFormat
    $sf.Alignment = 'Center'; $sf.LineAlignment = 'Center'
    $g.DrawString($Mark, $f, [System.Drawing.Brushes]::White, (New-Object System.Drawing.RectangleF(0, 1, 32, 32)), $sf)
    $g.Dispose()
    return [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
}
$icons = @{
    running  = Get-StateIcon '#2E7D32' 'B'
    starting = Get-StateIcon '#757575' 'B'
    updating = Get-StateIcon '#1565C0' ([string][char]0x2191)
    error    = Get-StateIcon '#C62828' '!'
}

$ni = New-Object System.Windows.Forms.NotifyIcon
$ni.Icon = $icons.starting
$ni.Text = 'Biblica'
$ni.Visible = $true

$menu = New-Object System.Windows.Forms.ContextMenuStrip
function Add-Item([string]$Text, [scriptblock]$Do) {
    $it = $menu.Items.Add($Text)
    $it.add_Click($Do)
    return $it
}
$open = Add-Item 'Mở Biblica' { Start-Process $base }
$open.Font = New-Object System.Drawing.Font($open.Font, [System.Drawing.FontStyle]::Bold)
Add-Item 'Kiểm tra cập nhật' {
    try {
        $r = Invoke-RestMethod -UseBasicParsing -Method Post -Uri "$base/api/update/check" -ContentType 'application/json' -Body '{}' -Headers @{ Origin = $base }
        $msg = if ($r.recorded) { 'Đã gửi yêu cầu; trình cập nhật kiểm tra trong vài giây.' } else { "$($r.note)$($r.error)" }
    } catch { $msg = "Không gửi được: $($_.Exception.Message)" }
    $ni.ShowBalloonTip(5000, 'Biblica', $msg, 'Info')
} | Out-Null
Add-Item 'Trạng thái…' {
    $s = Get-Status
    $txt = if ($s) {
        $u = $s.update
        $last = if ($u -and $u.last) { "`nLần cập nhật gần nhất: $($u.last.message_vi)" } else { '' }
        "Ứng dụng: $($s.app_version)`nDữ liệu: $($s.data_version)`nSách: $($s.books)`nMô hình: $(if ($s.models_ready -and -not $s.preload_error) { 'sẵn sàng' } else { 'chưa sẵn sàng' })`nTrợ lý: $(Get-ChatNote (Get-ClaudeLogin $s))`nTrình cập nhật: $(if ($u) { $u.state } else { 'chưa chạy' })$last"
    } else { "Máy chủ không trả lời trên cổng $Port." }
    [System.Windows.Forms.MessageBox]::Show($txt, 'Biblica: trạng thái') | Out-Null
} | Out-Null
Add-Item 'Khởi động lại máy chủ' {
    try {
        Stop-ScheduledTask -TaskPath '\Biblica\' -TaskName 'Biblica Server' -ErrorAction SilentlyContinue
        Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine -like "*$root*server.py*" } |
            ForEach-Object { & taskkill.exe /PID $_.ProcessId /T /F 2>$null | Out-Null }
        Start-ScheduledTask -TaskPath '\Biblica\' -TaskName 'Biblica Server'
        $ni.ShowBalloonTip(4000, 'Biblica', 'Đang khởi động lại máy chủ…', 'Info')
    } catch { $ni.ShowBalloonTip(5000, 'Biblica', "Không khởi động lại được: $($_.Exception.Message)", 'Error') }
} | Out-Null
Add-Item 'Đăng nhập lại Claude' {
    $login = Join-Path $root 'app\current\tools\release\claude-login.ps1'
    Start-Process powershell.exe -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$login`"")
} | Out-Null
Add-Item 'Mở thư mục nhật ký' { Start-Process explorer.exe (Join-Path $root 'logs') } | Out-Null
$menu.Items.Add('-') | Out-Null
Add-Item 'Thoát biểu tượng' { $ni.Visible = $false; [System.Windows.Forms.Application]::Exit() } | Out-Null
$ni.ContextMenuStrip = $menu
$ni.add_MouseDoubleClick({ Start-Process $base })

$chatWarned = $false
$seen = $null
try { $s0 = Get-Status; if ($s0 -and $s0.update -and $s0.update.last) { $seen = $s0.update.last.at } } catch { $seen = $null }
$lastOk = Get-Date
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.add_Tick({
    $s = Get-Status
    if ($s) { $script:lastOk = Get-Date }
    $st = Get-TrayState $s ((Get-Date) - $script:lastOk).TotalSeconds
    $ni.Icon = $icons[$st]
    $ni.Text = Get-TrayTooltip $s $st
    if (-not $script:chatWarned -and $s -and (Get-ClaudeLogin $s) -eq $false) {
        $script:chatWarned = $true
        $ni.ShowBalloonTip(10000, 'Biblica: trợ lý chưa đăng nhập', 'Bấm chuột phải biểu tượng > Đăng nhập lại Claude.', 'Warning')
    }
    $b = if ($s) { Get-TrayBalloon $s $script:seen } else { $null }
    if ($b) {
        $script:seen = $b.At
        if ($b.Title) { $ni.ShowBalloonTip(8000, $b.Title, $b.Text, $b.Icon) }
    }
})
$timer.Start()
[System.Windows.Forms.Application]::Run()
$timer.Stop()
$ni.Dispose()
$mutex.ReleaseMutex()
