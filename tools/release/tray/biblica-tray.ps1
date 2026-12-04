<#
.SYNOPSIS
  The Biblica icon next to the clock (P8.5i).
.DESCRIPTION
  Windows PowerShell 5.1 with WinForms NotifyIcon: no new dependency, nothing to install. The
  installer's task "Biblica Tray" starts it at logon:
      powershell -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File biblica-tray.ps1
  It talks only to the local server (GET /api/status, POST /api/update/check) and to Task
  Scheduler for "Khởi động lại máy chủ": no new privileges. "Thoát biểu tượng" closes the icon
  only; the server keeps running. "Nhập cấu hình từ máy Mac…" (P8.5l, decision 0073) asks the
  passphrase of the owner's encrypted bundle in a small window and runs
  app\current\tools\release\install.ps1 -ConfigOnly hidden (passphrase in a temp file the
  installer reads once and deletes), then shows its summary: only at the cutover.
  -Once prints the state as JSON and exits (CI, no UI).
  -Action import|update (P8.5l, the Start menu entries "Nhập cấu hình từ máy Mac" and "Kiểm tra
  cập nhật") does that one command in its own window and exits; the icon keeps running.
  On its first run the icon says where it is (one balloon) and asks Windows 11 to show it next
  to the clock instead of under the ^ arrow (NotifyIconSettings IsPromoted); Windows may still
  keep it there, and the user can drag it out.
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'The -Once mode prints for CI')]
param([int]$Port = 0, [switch]$Once, [ValidateSet('', 'import', 'update')][string]$Action = '')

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

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Invoke-UpdateCheck {
    try {
        $r = Invoke-RestMethod -UseBasicParsing -Method Post -Uri "$base/api/update/check" -ContentType 'application/json' -Body '{}' -Headers @{ Origin = $base }
        if ($r.recorded) { return 'Đã gửi yêu cầu; trình cập nhật kiểm tra trong vài giây.' }
        return "$($r.note)$($r.error)"
    } catch { return "Không gửi được: $($_.Exception.Message)" }
}

function Read-HandoverPassphrase {
    # A small window with a hidden text box; $null when cancelled or empty
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'Biblica: nhập cấu hình từ máy Mac'
    $f.FormBorderStyle = 'FixedDialog'; $f.StartPosition = 'CenterScreen'; $f.TopMost = $true
    $f.MaximizeBox = $false; $f.MinimizeBox = $false
    $f.ClientSize = New-Object System.Drawing.Size(440, 150)
    $l = New-Object System.Windows.Forms.Label
    $l.Text = 'Mật khẩu của gói cấu hình (người quản trị gửi qua tin nhắn, 6 nhóm 4 ký tự):'
    $l.SetBounds(12, 12, 416, 36)
    $t = New-Object System.Windows.Forms.TextBox
    $t.UseSystemPasswordChar = $true
    $t.SetBounds(12, 56, 416, 24)
    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = 'Nhập'; $ok.DialogResult = 'OK'; $ok.SetBounds(232, 104, 92, 30)
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'Huỷ'; $cancel.DialogResult = 'Cancel'; $cancel.SetBounds(336, 104, 92, 30)
    $f.AcceptButton = $ok; $f.CancelButton = $cancel
    $f.Controls.AddRange(@($l, $t, $ok, $cancel))
    $r = $f.ShowDialog()
    $v = $t.Text
    $f.Dispose()
    if ($r -eq 'OK' -and $v.Trim()) { return $v.Trim() }
    return $null
}

function Request-ConfigImport {
    # The warning, the passphrase, then install.ps1 -ConfigOnly hidden; $null when cancelled
    $warn = "Chỉ làm việc này khi chuyển trang web sang máy này, cùng người quản trị (tools/release/cutover.md).`n`nSau khi nhập, máy này mở trang web công khai (tunnel). Nếu máy Mac vẫn đang phục vụ, người quản trị phải chạy mac_retire.sh ngay sau đó.`n`nTiếp tục?"
    if ([System.Windows.Forms.MessageBox]::Show($warn, 'Biblica: nhập cấu hình từ máy Mac', 'OKCancel', 'Warning') -ne 'OK') { return $null }
    $pw = Read-HandoverPassphrase
    if (-not $pw) { return $null }
    $installer = Join-Path $root 'app\current\tools\release\install.ps1'
    $id = [guid]::NewGuid().ToString('N')
    $pass = Join-Path $env:TEMP "biblica-handover-$id.txt"
    $prog = Join-Path $env:TEMP "biblica-import-$id.txt"
    try {
        [System.IO.File]::WriteAllText($pass, $pw)
        $p = Start-Process powershell.exe -WindowStyle Hidden -PassThru -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
            '-File', "`"$installer`"", '-ConfigOnly', '-NoPrompt', '-Port', "$Port", '-HandoverPassphraseFile', "`"$pass`"", '-ProgressFile', "`"$prog`"")
        $null = $p.Handle                         # keeps ExitCode readable after the exit
        return @{ Proc = $p; Pass = $pass; Prog = $prog }
    } catch {
        Remove-Item -LiteralPath $pass -Force -ErrorAction SilentlyContinue
        [System.Windows.Forms.MessageBox]::Show("Không chạy được trình nhập cấu hình: $($_.Exception.Message)", 'Biblica', 'OK', 'Error') | Out-Null
        return $null
    }
}

function Show-ImportResult($Im) {
    Remove-Item -LiteralPath $Im.Pass -Force -ErrorAction SilentlyContinue     # normally deleted by install.ps1 at once
    $sum = ''
    try { $sum = [System.IO.File]::ReadAllText("$($Im.Prog).summary.txt", [System.Text.Encoding]::UTF8) } catch { $sum = '' }
    Remove-Item -LiteralPath $Im.Prog, "$($Im.Prog).summary.txt" -Force -ErrorAction SilentlyContinue
    $ok = $Im.Proc.ExitCode -eq 0
    if (-not $sum) { $sum = if ($ok) { 'Đã nhập cấu hình.' } else { "Nhập cấu hình chưa xong (mã $($Im.Proc.ExitCode)). Xem nhật ký trong $(Join-Path $root 'logs')." } }
    [System.Windows.Forms.MessageBox]::Show($sum, 'Biblica: nhập cấu hình từ máy Mac', 'OK', $(if ($ok) { 'Information' } else { 'Error' })) | Out-Null
}

if ($Action) {
    # a Start menu entry: one command in its own process, then exit (the icon keeps running)
    if ($Action -eq 'update') {
        [System.Windows.Forms.MessageBox]::Show((Invoke-UpdateCheck), 'Biblica: kiểm tra cập nhật', 'OK', 'Information') | Out-Null
    } elseif ($Action -eq 'import') {
        $im = Request-ConfigImport
        if ($im) { $im.Proc.WaitForExit(); Show-ImportResult $im }
    }
    exit 0
}

# one icon per user session
$mutex = New-Object System.Threading.Mutex($false, "Local\BiblicaTray")
if (-not $mutex.WaitOne(0)) { exit 0 }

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
function Open-Biblica {
    # P8.5z: Biblica in its own window (Edge --app); the default browser when Edge is missing
    # or does not start
    $edge = Find-EdgePath
    if ($edge) {
        try { Start-Process -FilePath $edge -ArgumentList "--app=$base/"; return } catch { $null = $_ }
    }
    Start-Process "$base/"
}
$open = Add-Item 'Mở Biblica' { Open-Biblica }
$open.Font = New-Object System.Drawing.Font($open.Font, [System.Drawing.FontStyle]::Bold)
Add-Item 'Kiểm tra cập nhật' { $ni.ShowBalloonTip(5000, 'Biblica', (Invoke-UpdateCheck), 'Info') } | Out-Null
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
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }   # taskkill's stderr would stop the handler
        Start-ScheduledTask -TaskPath '\Biblica\' -TaskName 'Biblica Server'
        $ni.ShowBalloonTip(4000, 'Biblica', 'Đang khởi động lại máy chủ…', 'Info')
    } catch { $ni.ShowBalloonTip(5000, 'Biblica', "Không khởi động lại được: $($_.Exception.Message)", 'Error') }
} | Out-Null
Add-Item 'Đăng nhập lại Claude' {
    $login = Join-Path $root 'app\current\tools\release\claude-login.ps1'
    Start-Process powershell.exe -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$login`"")
} | Out-Null
$script:import = $null
Add-Item 'Nhập cấu hình từ máy Mac…' {
    if ($script:import) { $ni.ShowBalloonTip(4000, 'Biblica', 'Đang nhập cấu hình…', 'Info'); return }
    $script:import = Request-ConfigImport
    if ($script:import) { $ni.ShowBalloonTip(5000, 'Biblica', 'Đang nhập cấu hình từ máy Mac…', 'Info') }
} | Out-Null
Add-Item 'Mở thư mục nhật ký' { Start-Process explorer.exe (Join-Path $root 'logs') } | Out-Null
$menu.Items.Add('-') | Out-Null
Add-Item 'Thoát biểu tượng' { $ni.Visible = $false; [System.Windows.Forms.Application]::Exit() } | Out-Null
$ni.ContextMenuStrip = $menu
$ni.add_MouseDoubleClick({ Open-Biblica })

# P8.5l: the first run says where the icon is, once, and promotes it for 2 minutes at most
$welcomeMark = Join-Path $root 'tray-welcome.done'
$promotedMark = Join-Path $root 'tray-promoted.done'
$script:promoteTicks = if (Test-Path -LiteralPath $promotedMark) { 0 } else { 24 }
if (-not (Test-Path -LiteralPath $welcomeMark)) {
    $ni.ShowBalloonTip(15000, 'Biblica đang chạy', 'Biểu tượng chữ B ở đây, cạnh đồng hồ: bấm đúp để mở Biblica, chuột phải để xem các lệnh. Nếu không thấy, bấm mũi tên ^.', 'Info')
    New-Item -ItemType File -Path $welcomeMark -Force -ErrorAction SilentlyContinue | Out-Null
}

$chatWarned = $false
$seen = $null
try { $s0 = Get-Status; if ($s0 -and $s0.update -and $s0.update.last) { $seen = $s0.update.last.at } } catch { $seen = $null }
$lastOk = Get-Date
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.add_Tick({
    if ($script:import -and $script:import.Proc.HasExited) {
        $im = $script:import; $script:import = $null
        Show-ImportResult $im
    }
    if ($script:promoteTicks -gt 0) {
        # P8.5l: Explorer writes the icon's NotifyIconSettings entry shortly after it appears
        $script:promoteTicks--
        try {
            $keys = @(Get-ChildItem 'HKCU:\Control Panel\NotifyIconSettings' -ErrorAction Stop | ForEach-Object { Get-ItemProperty -LiteralPath $_.PSPath })
            foreach ($k in @(Select-TrayIconToPromote $keys)) {
                Set-ItemProperty -LiteralPath $k.PSPath -Name 'IsPromoted' -Value 1 -Type DWord
                $script:promoteTicks = 0
            }
        } catch { $script:promoteTicks = 0 }            # not Windows 11: nothing to promote
        if ($script:promoteTicks -eq 0) { New-Item -ItemType File -Path $promotedMark -Force -ErrorAction SilentlyContinue | Out-Null }
    }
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
