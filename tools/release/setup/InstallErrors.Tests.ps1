# Pester 5 tests of install.ps1's error paths (P8.5l): run with Invoke-Pester tools/release/setup
# A failed install must leave its reason, in plain Vietnamese, in <ProgressFile>.summary.txt
# before the D line (BiblicaSetup.exe shows it), and a log in <InstallRoot>\logs.
# The unit tests load install.ps1's helper functions from its syntax tree (the script itself
# is not run); the end-to-end tests run it in a child PowerShell with a temporary profile.
BeforeAll {
    $script:Installer = (Resolve-Path (Join-Path $PSScriptRoot '..\install.ps1')).Path
    $tokens = $null; $parseErrors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:Installer, [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors) { throw "install.ps1 does not parse: $($parseErrors -join '; ')" }
    $functions = 'Get-Prop', 'Get-OneDriveRoot', 'Find-DataSource', 'Find-PartialDataFolder', 'Get-DataSourceMissingMessage',
        'New-InstallError', 'New-StepError', 'Format-InstallFailure', 'Format-SummaryText', 'New-RandomKey', 'Get-LocalOnlyNotice',
        'Get-GitHubHeader', 'Get-HttpStatus', 'Get-ReleaseTag', 'Get-PythonEnvHint', 'Get-Status', 'Format-LibraryCount',
        'New-BiblicaIconFile', 'Write-UrlShortcut', 'Write-LnkShortcut', 'Install-BiblicaShortcut', 'Add-Summary',
        'Find-EdgePath', 'Write-OpenShortcut'
    foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
        if ($functions -contains $f.Name) { . ([scriptblock]::Create($f.Extent.Text)) }
    }
    foreach ($a in $ast.EndBlock.Statements) {
        if ($a -is [System.Management.Automation.Language.AssignmentStatementAst] -and
            $a.Left -is [System.Management.Automation.Language.VariableExpressionAst] -and
            @('StepNames', 'StepHints', 'Utf8', 'PythonBuildHint', 'PythonEnvReason', 'PythonEnvHints', 'ShortcutNames') -contains $a.Left.VariablePath.UserPath) {
            . ([scriptblock]::Create($a.Extent.Text))
        }
    }
    $script:Ps = (Get-Process -Id $PID).Path

    function New-TempDir {
        $d = Join-Path ([System.IO.Path]::GetTempPath()) ('biblica-test-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $d -Force | Out-Null
        return $d
    }

    function Invoke-Installer([string]$ProfileDir, [hashtable]$Env, [string[]]$Arguments) {
        # install.ps1 in a child PowerShell with this profile and these OneDrive variables
        $names = 'USERPROFILE', 'LOCALAPPDATA', 'OneDrive', 'OneDriveCommercial', 'OneDriveConsumer'
        $saved = @{}
        foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
        $oldEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'      # the child's stderr must not stop Windows PowerShell 5.1
        try {
            foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $null, 'Process') }
            [Environment]::SetEnvironmentVariable('USERPROFILE', $ProfileDir, 'Process')
            [Environment]::SetEnvironmentVariable('LOCALAPPDATA', (Join-Path $ProfileDir 'AppData\Local'), 'Process')
            foreach ($k in $Env.Keys) { [Environment]::SetEnvironmentVariable($k, $Env[$k], 'Process') }
            $out = & $script:Ps -NoProfile -ExecutionPolicy Bypass -File $script:Installer @Arguments 2>&1 | ForEach-Object { "$_" }
            return @{ Code = $LASTEXITCODE; Out = ($out -join "`n") }
        } finally {
            $ErrorActionPreference = $oldEap
            foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $saved[$n], 'Process') }
        }
    }
}

Describe 'Get-OneDriveRoot' {
    BeforeEach {
        $script:saved = @{}
        foreach ($n in 'USERPROFILE', 'OneDrive', 'OneDriveCommercial', 'OneDriveConsumer') {
            $script:saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process')
            [Environment]::SetEnvironmentVariable($n, $null, 'Process')
        }
        $script:profileDir = New-TempDir
        [Environment]::SetEnvironmentVariable('USERPROFILE', $script:profileDir, 'Process')
    }
    AfterEach {
        foreach ($n in $script:saved.Keys) { [Environment]::SetEnvironmentVariable($n, $script:saved[$n], 'Process') }
        Remove-Item -LiteralPath $script:profileDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    It 'finds no root on a PC without OneDrive' {
        @(Get-OneDriveRoot -AccountsKey '') | Should -HaveCount 0
    }
    It 'names the personal and the work folder by their kind, once each' {
        $personal = Join-Path $script:profileDir 'OneDrive'
        $work = Join-Path $script:profileDir 'OneDrive - Contoso'
        New-Item -ItemType Directory -Path $personal, $work -Force | Out-Null
        $env:OneDrive = $personal
        $env:OneDriveConsumer = $personal
        $env:OneDriveCommercial = $work
        $r = @(Get-OneDriveRoot -AccountsKey '')
        $r | Should -HaveCount 2
        ($r | Where-Object { $_.Path -eq $work }).Kind | Should -Be 'work'
        ($r | Where-Object { $_.Path -eq $personal }).Kind | Should -Be 'personal'
        @($r | Where-Object { -not $_.Exists }) | Should -HaveCount 0
    }
    It 'keeps a root named by the environment that does not exist, marked missing' {
        $env:OneDriveCommercial = Join-Path $script:profileDir 'OneDrive - Gone'
        $r = @(Get-OneDriveRoot -AccountsKey '')
        $r | Should -HaveCount 1
        $r[0].Exists | Should -BeFalse
    }
    It 'finds the data folder below a root and a folder still syncing' {
        $work = Join-Path $script:profileDir 'OneDrive - Contoso'
        $data = Join-Path $work 'Shared\Biblica\data'
        New-Item -ItemType Directory -Path $data -Force | Out-Null
        $r = @(Get-OneDriveRoot -AccountsKey '')
        Find-DataSource $r | Should -BeNullOrEmpty
        @(Find-PartialDataFolder $r) | Should -Contain (Join-Path $work 'Shared\Biblica')
        [System.IO.File]::WriteAllText((Join-Path $data 'manifest.json'), '{"kind": "biblica-data"}')
        Find-DataSource $r | Should -Be $data
    }
}

Describe 'Get-DataSourceMissingMessage' {
    It 'says when only a personal OneDrive is signed in, lists what was searched and the steps' {
        $roots = @([pscustomobject]@{ Path = 'C:\Users\u\OneDrive'; Kind = 'personal'; From = 'OneDrive'; Exists = $true })
        $m = Get-DataSourceMissingMessage $roots @()
        $m | Should -Match 'Không tìm thấy thư mục dữ liệu Biblica'
        $m | Should -Match ([regex]::Escape('C:\Users\u\OneDrive (OneDrive cá nhân)'))
        $m | Should -Match 'chỉ đăng nhập OneDrive cá nhân'
        $m | Should -Match '1\. Bấm biểu tượng đám mây OneDrive'
        $m | Should -Match 'Add shortcut to My files'
        $m | Should -Match '5\. Chạy lại BiblicaSetup'
        $m | Should -Match '-DataSource'
    }
    It 'says that OneDrive is not signed in when no root exists' {
        $m = Get-DataSourceMissingMessage @() @()
        $m | Should -Match 'OneDrive chưa đăng nhập'
        $m | Should -Match 'Chưa có OneDrive nào'
        $m | Should -Not -Match 'chỉ đăng nhập OneDrive cá nhân'
    }
    It 'starts at step 2 when the work OneDrive is there, and names a folder still syncing' {
        $roots = @([pscustomobject]@{ Path = 'C:\Users\u\OneDrive - Org'; Kind = 'work'; From = 'OneDriveCommercial'; Exists = $true })
        $m = Get-DataSourceMissingMessage $roots @('C:\Users\u\OneDrive - Org\Biblica')
        $m | Should -Match 'làm từ bước 2'
        $m | Should -Not -Match '1\. Bấm biểu tượng'
        $m | Should -Match '2\. Mở đường liên kết chia sẻ'
        $m | Should -Match 'OneDrive đang đồng bộ'
        $m | Should -Match ([regex]::Escape('OneDrive - Org\Biblica'))
    }
    It 'marks a searched root that does not exist' {
        $roots = @([pscustomobject]@{ Path = 'C:\x'; Kind = 'work'; From = 'OneDriveCommercial'; Exists = $false })
        Get-DataSourceMissingMessage $roots @() | Should -Match 'thư mục không tồn tại'
    }
}

Describe 'Format-InstallFailure and Format-SummaryText' {
    It 'shows a message written for the user as is, with the log' {
        $er = New-Object System.Management.Automation.ErrorRecord (New-InstallError 'Lý do rõ ràng.'), 'x', 'NotSpecified', $null
        $t = Format-InstallFailure $er 'start' 'C:\log\install-1.log'
        $t | Should -Match '^Lý do rõ ràng\.'
        $t | Should -Not -Match 'Lý do \(kỹ thuật\)'
        $t | Should -Match ([regex]::Escape('C:\log\install-1.log'))
    }
    It 'gives any other error its step, the technical message and the step hint' {
        $er = New-Object System.Management.Automation.ErrorRecord (New-Object System.Exception 'data sync failed'), 'x', 'NotSpecified', $null
        $t = Format-InstallFailure $er 'data' $null
        $t | Should -Match 'Cài đặt dừng ở bước: tải dữ liệu\.'
        $t | Should -Match 'Lý do \(kỹ thuật\): data sync failed'
        $t | Should -Match 'Chờ OneDrive đồng bộ xong'
        $t | Should -Not -Match 'nhật ký'
    }
    It 'falls back to the first step for an unknown one' {
        $er = New-Object System.Management.Automation.ErrorRecord (New-Object System.Exception 'boom'), 'x', 'NotSpecified', $null
        Format-InstallFailure $er 'nope' $null | Should -Match 'bước: chuẩn bị'
    }
    It 'shows the last lines of the failing command, at most 12, with the Python hint for a source build' {
        $out = @(1..20 | ForEach-Object { "line $_" }) + @('', 'error: linker `link.exe` not found')
        $er = New-Object System.Management.Automation.ErrorRecord (New-StepError 'release 1.0 REFUSED (uv run exit 1)' $out), 'x', 'NotSpecified', $null
        $t = Format-InstallFailure $er 'app' $null
        $t | Should -Match 'Cài đặt dừng ở bước: tải ứng dụng\.'
        $t | Should -Match 'Các dòng cuối của lệnh bị lỗi:'
        $t | Should -Match 'link\.exe` not found'
        $t | Should -Match 'line 20'
        $t | Should -Not -Match 'line 9\b'
        $t | Should -Match 'Không cài được thư viện Python'
    }
    It 'gives the Python hint when uv refuses a build (UV_NO_BUILD)' {
        $er = New-Object System.Management.Automation.ErrorRecord (New-StepError 'x' @('Because torch==2.15.0 has no usable wheels and building from source is disabled')), 'x', 'NotSpecified', $null
        Format-InstallFailure $er 'checks' $null | Should -Match 'Không cài được thư viện Python'
    }
    It 'names a local Python environment failure as such, not a network one (field test, os error 448)' {
        $out = @('error: Failed to create Python minor version link directory',
            '  Caused by: The path cannot be traversed because it contains an untrusted mount point. (os error 448)')
        $er = New-Object System.Management.Automation.ErrorRecord (New-StepError 'the release check of 0.1.8 could not run (uv run exit 2)' $out), 'x', 'NotSpecified', $null
        $t = Format-InstallFailure $er 'app' $null
        $t | Should -Match 'Không tạo được môi trường Python'
        $t | Should -Match 'RedirectionGuard'
        $t | Should -Not -Match 'Kiểm tra kết nối mạng'
        $t | Should -Match 'os error 448'
    }
    It 'keeps the network advice for a download failure' {
        $er = New-Object System.Management.Automation.ErrorRecord (New-Object System.Exception 'Unable to connect to the remote server'), 'x', 'NotSpecified', $null
        $t = Format-InstallFailure $er 'app' $null
        $t | Should -Match 'Kiểm tra kết nối mạng'
        $t | Should -Not -Match 'môi trường Python'
    }
    It 'gives no Python hint for other command output' {
        $er = New-Object System.Management.Automation.ErrorRecord (New-StepError 'data sync failed, exit 2' @('bad signature')), 'x', 'NotSpecified', $null
        $t = Format-InstallFailure $er 'data' $null
        $t | Should -Match '    bad signature'
        $t | Should -Not -Match 'thư viện Python'
    }
    It 'puts the failure first, then what was done and the warnings' {
        $t = Format-SummaryText @('Ứng dụng: 1.0') @('cảnh báo') "Dòng 1`r`nDòng 2" 'C:\l.log'
        $lines = $t -split "`r`n"
        $lines[0] | Should -Be 'LỖI: cài đặt chưa xong.'
        $lines[1] | Should -Be 'Dòng 1'
        $lines[2] | Should -Be 'Dòng 2'
        $t | Should -Match '- Ứng dụng: 1\.0'
        $t | Should -Match '! cảnh báo'
    }
    It 'names the log after a success' {
        Format-SummaryText @('ok') @() $null 'C:\l.log' | Should -Match 'Nhật ký: C:\\l\.log'
    }
}

Describe 'Local-only install without the owner''s bundle (decision 0073)' {
    It 'makes a random 43-character url-safe key, different each time' {
        $a = New-RandomKey; $b = New-RandomKey
        $a | Should -Match '^[A-Za-z0-9_-]{43}$'
        $a | Should -Not -Be $b
    }
    It 'says the site is local-only until the cutover imports the configuration' {
        $Port = 8770
        $n = Get-LocalOnlyNotice
        $n | Should -Match 'chỉ dùng trên máy này \(http://127\.0\.0\.1:8770\)'
        $n | Should -Match 'Nhập cấu hình từ máy Mac'
    }
    It 'biblica.iss has no [Code] line starting with "[" (Inno reads it as a section tag)' {
        $lines = [System.IO.File]::ReadAllLines((Join-Path $PSScriptRoot 'biblica.iss'))
        $code = [array]::IndexOf($lines, '[Code]')
        $code | Should -BeGreaterThan 0
        @($lines[($code + 1)..($lines.Count - 1)] | Where-Object { $_ -match '^\s*\[' }) | Should -HaveCount 0
    }
    It 'BiblicaSetup runs without RedirectionGuard (decision 0074)' {
        [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot 'biblica.iss')) | Should -Match '(?m)^RedirectionGuard=no\s*$'
    }
    It 'BiblicaSetup asks no passphrase' {
        $iss = [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot 'biblica.iss'))
        $iss | Should -Not -Match 'CreateInputQueryPage|HandoverPassphraseFile|PassPage'
    }
    It 'the tray imports the bundle with -ConfigOnly and a passphrase file' {
        $tray = [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\tray\biblica-tray.ps1'))
        $tray | Should -Match 'Nhập cấu hình từ máy Mac'
        $tray | Should -Match "'-ConfigOnly'"
        $tray | Should -Match "'-HandoverPassphraseFile'"
    }
}

Describe 'GitHub release lookup (rate limits)' {
    BeforeAll {
        function New-HttpError([int]$Code) {
            # an error record shaped like Invoke-RestMethod's, with Response.StatusCode
            $ex = New-Object System.Exception "HTTP $Code"
            $ex | Add-Member -NotePropertyName Response -NotePropertyValue ([pscustomobject]@{ StatusCode = $Code })
            return New-Object System.Management.Automation.ErrorRecord $ex, 'x', 'NotSpecified', $null
        }
    }
    It 'sends a token only when BIBLICA_GITHUB_TOKEN is set' {
        $old = $env:BIBLICA_GITHUB_TOKEN
        try {
            $env:BIBLICA_GITHUB_TOKEN = $null
            (Get-GitHubHeader).ContainsKey('Authorization') | Should -BeFalse
            $env:BIBLICA_GITHUB_TOKEN = 'abc'
            (Get-GitHubHeader)['Authorization'] | Should -Be 'Bearer abc'
        } finally { $env:BIBLICA_GITHUB_TOKEN = $old }
    }
    It 'reads the status of an HTTP error, 0 for others' {
        Get-HttpStatus (New-HttpError 429) | Should -Be 429
        Get-HttpStatus (New-Object System.Management.Automation.ErrorRecord (New-Object System.Exception 'x'), 'x', 'NotSpecified', $null) | Should -Be 0
    }
    It 'takes a pinned version as is, without GitHub' {
        function Invoke-GitHubApi { throw 'no call expected' }
        Get-ReleaseTag 'o/r' '1.2.3' | Should -Be 'v1.2.3'
    }
    It 'falls back to the releases/latest redirect when the API answers 403 or 429' {
        foreach ($code in 403, 429) {
            $script:err = New-HttpError $code
            function Invoke-GitHubApi { throw $script:err }
            function Get-LatestTagFromRedirect { 'v9.8.7' }
            Get-ReleaseTag 'o/r' 'latest' | Should -Be 'v9.8.7'
        }
    }
    It 'does not hide other API errors' {
        $script:err = New-HttpError 404
        function Invoke-GitHubApi { throw $script:err }
        function Get-LatestTagFromRedirect { 'v9.8.7' }
        { Get-ReleaseTag 'o/r' 'latest' } | Should -Throw
    }
}

Describe 'server readiness poll (P8.5l)' {
    BeforeAll {
        function Get-FreePort {
            $l = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
            $l.Start(); $p = $l.LocalEndpoint.Port; $l.Stop()
            return $p
        }
    }
    It 'a server that does not answer yet: $null, and nothing in the transcript' {
        $script:Port = Get-FreePort
        $tr = Join-Path (New-TempDir) 'transcript.txt'
        Start-Transcript -LiteralPath $tr -Force | Out-Null
        try {
            $a = Get-Status -TimeoutSec 1
            $b = Get-Status -TimeoutSec 1
        } finally { Stop-Transcript | Out-Null }
        $a | Should -BeNullOrEmpty
        $b | Should -BeNullOrEmpty
        (Get-Content -Raw -LiteralPath $tr) | Should -Not -Match 'TerminatingError|Unable to connect|refused'
    }
    It 'reads /api/status when the server answers' {
        $script:Port = Get-FreePort
        # a raw TcpListener: HttpListener needs a URL reservation (administrator) on Windows
        $job = Start-Job -ArgumentList $script:Port -ScriptBlock {
            param($p)
            $l = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p)
            $l.Start()
            $c = $l.AcceptTcpClient()
            $s = $c.GetStream()
            $buf = New-Object byte[] 4096
            $null = $s.Read($buf, 0, $buf.Length)
            $body = [System.Text.Encoding]::UTF8.GetBytes('{"books": 544, "models_ready": true, "app_version": "0.1.9"}')
            $head = [System.Text.Encoding]::ASCII.GetBytes("HTTP/1.1 200 OK`r`nContent-Type: application/json; charset=utf-8`r`nContent-Length: $($body.Length)`r`nConnection: close`r`n`r`n")
            $s.Write($head, 0, $head.Length); $s.Write($body, 0, $body.Length); $s.Flush()
            $c.Close(); $l.Stop()
        }
        try {
            $st = $null
            foreach ($i in 1..120) { $st = Get-Status -TimeoutSec 2; if ($st) { break }; Start-Sleep -Milliseconds 250 }
            $st | Should -Not -BeNullOrEmpty
            $st.books | Should -Be 544
            $st.models_ready | Should -BeTrue
        } finally { Stop-Job $job -ErrorAction SilentlyContinue; Remove-Job $job -Force -ErrorAction SilentlyContinue }
    }
    It 'labels the book count as the sidebar shows it, with what it is made of' {
        $st = [pscustomobject]@{ books = 544; books_pdf = 517; bible_text_files = 410; files = 954 }
        $t = Format-LibraryCount $st
        $t | Should -Match '^544 s\u00e1ch b\u00ecnh gi\u1ea3i'
        $t | Should -Match '517 t\u1eeb PDF'
        $t | Should -Match '410 t\u1ec7p b\u1ea3n v\u0103n Kinh Th\u00e1nh'
        $t | Should -Match '954 t\u1ec7p th\u01b0 vi\u1ec7n'
        Format-LibraryCount ([pscustomobject]@{ books = 544 }) | Should -Match '^544 s\u00e1ch b\u00ecnh gi\u1ea3i$'
    }
}

Describe 'shortcuts and the tray icon (P8.5l)' {
    It 'the Setup makes only the uninstall entry, in the same Start menu folder, and removes the folder' {
        $iss = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'biblica.iss')
        $iss | Should -Not -Match '(?m)^\[INI\]'
        $iss | Should -Match ([regex]::Escape("Name: `"{userprograms}\Biblica\$($ShortcutNames.remove)`"; Filename: `"{uninstallexe}`""))
        $iss | Should -Match ([regex]::Escape('Type: filesandordirs; Name: "{userprograms}\Biblica"'))
    }
    It 'install.ps1 starts the tray at the end and tells where the icon is' {
        $src = Get-Content -Raw -Encoding UTF8 $script:Installer
        $src | Should -Match "Start-ScheduledTask -TaskPath \`$TaskPath -TaskName 'Biblica Tray'"
        $src | Should -Match 'try \{ Install-BiblicaShortcut \}'
        $src | Should -Match 'm\u0169i t\u00ean \^'
    }
    It 'the Start menu entries run the tray commands the menu has' {
        $tray = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot '..\tray\biblica-tray.ps1')
        $tray | Should -Match "ValidateSet\('', 'import', 'update'\)"
        $tray | Should -Match 'tray-welcome\.done'
        $tray | Should -Match 'Select-TrayIconToPromote'
    }
    It 'writes the shortcuts with the app icon (Windows only)' -Skip:($env:OS -ne 'Windows_NT') {
        $script:InstallRoot = New-TempDir
        $script:Port = 8770
        $script:Summary = New-Object System.Collections.Generic.List[string]
        $sm = Join-Path (New-TempDir) 'Biblica'
        $desk = New-TempDir
        Install-BiblicaShortcut -StartMenu $sm -Desktop $desk
        $ico = Join-Path $script:InstallRoot 'biblica.ico'
        $b = [System.IO.File]::ReadAllBytes($ico)
        @($b[0], $b[1], $b[2], $b[3], $b[4]) | Should -Be @(0, 0, 1, 0, 5)
        $names = @(Get-ChildItem -LiteralPath $sm | ForEach-Object Name | Sort-Object)
        $openExt = if (Find-EdgePath) { 'lnk' } else { 'url' }                      # P8.5z
        $want = @("$($ShortcutNames.open).$openExt") + @('claude', 'import', 'update', 'logs', 'remove' | ForEach-Object { "$($ShortcutNames[$_]).lnk" })
        $names | Should -Be @($want | Sort-Object)
        Test-Path -LiteralPath (Join-Path $desk "Biblica.$openExt") | Should -BeTrue
        if ($openExt -eq 'url') {
            foreach ($u in @((Join-Path $sm 'Biblica.url'), (Join-Path $desk 'Biblica.url'))) {
                $t = Get-Content -Raw -LiteralPath $u
                $t | Should -Match 'URL=http://127\.0\.0\.1:8770/'
                $t | Should -Match ([regex]::Escape("IconFile=$ico"))
            }
        }
        $sh = New-Object -ComObject WScript.Shell
        function Read-Lnk([string]$Name) {
            # WScript.Shell reads only ANSI paths too: a copy under an ASCII name
            $t = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N') + '.lnk')
            Copy-Item -LiteralPath (Join-Path $sm "$Name.lnk") -Destination $t
            $l = $sh.CreateShortcut($t)
            $o = [pscustomobject]@{ TargetPath = $l.TargetPath; Arguments = $l.Arguments; IconLocation = $l.IconLocation }
            Remove-Item -LiteralPath $t
            return $o
        }
        if ($openExt -eq 'lnk') {
            $o = Read-Lnk $ShortcutNames.open
            $o.TargetPath | Should -Match 'msedge\.exe$'
            $o.Arguments | Should -Be '--app=http://127.0.0.1:8770/'
            $o.IconLocation | Should -Be "$ico,0"
        }
        $imp = Read-Lnk $ShortcutNames.import
        $imp.TargetPath | Should -Match 'powershell\.exe$'
        $imp.Arguments | Should -Match 'biblica-tray\.ps1" -Port 8770 -Action import'
        $imp.IconLocation | Should -Be "$ico,0"
        (Read-Lnk $ShortcutNames.update).Arguments | Should -Match '-Action update'
        (Read-Lnk $ShortcutNames.logs).TargetPath | Should -Match 'explorer\.exe$'
        (Read-Lnk $ShortcutNames.remove).Arguments | Should -Match 'uninstall\.ps1'
        Install-BiblicaShortcut -StartMenu $sm -Desktop $desk                    # a rerun repairs, no error
        @(Get-ChildItem -LiteralPath $sm).Count | Should -Be 6
    }
}

Describe 'the Biblica shortcut opens an Edge window, else the browser (P8.5z)' {
    BeforeEach {
        $script:dir = New-TempDir
        $script:ico = Join-Path $script:dir 'biblica.ico'
        $script:InstallRoot = $script:dir
    }
    It 'finds msedge.exe among the candidates and skips missing or wrong files' {
        $edge = Join-Path $script:dir 'msedge.exe'; Set-Content -LiteralPath $edge -Value ''
        $other = Join-Path $script:dir 'chrome.exe'; Set-Content -LiteralPath $other -Value ''
        Find-EdgePath -Candidates @((Join-Path $script:dir 'none\msedge.exe'), $other, $edge) | Should -Be $edge
        Find-EdgePath -Candidates @((Join-Path $script:dir 'none\msedge.exe'), $script:dir) | Should -BeNullOrEmpty
        Find-EdgePath -Candidates @() | Should -BeNullOrEmpty
    }
    It 'the search on this machine never throws' {
        { Find-EdgePath } | Should -Not -Throw
    }
    It 'without Edge writes the Internet shortcut, as before' {
        Write-OpenShortcut $script:dir 'Biblica' 'http://127.0.0.1:8770/' $script:ico $null | Should -Be 'browser'
        (Get-Content -Raw -LiteralPath (Join-Path $script:dir 'Biblica.url')) | Should -Match 'URL=http://127\.0\.0\.1:8770/'
        Test-Path -LiteralPath (Join-Path $script:dir 'Biblica.lnk') | Should -BeFalse
    }
    It 'falls back to the Internet shortcut when the .lnk cannot be written, and the install goes on' {
        Mock Write-LnkShortcut { throw 'COM refused' }
        Write-OpenShortcut $script:dir 'Biblica' 'http://127.0.0.1:8770/' $script:ico 'C:\Edge\msedge.exe' | Should -Be 'browser'
        Test-Path -LiteralPath (Join-Path $script:dir 'Biblica.url') | Should -BeTrue
    }
    It 'with Edge writes the app-window .lnk and removes the old .url (upgrade)' {
        Set-Content -LiteralPath (Join-Path $script:dir 'Biblica.url') -Value 'old'
        Mock Write-LnkShortcut { param($Path, $Target, $Arguments) Set-Content -LiteralPath $Path -Value "$Target $Arguments" }
        Write-OpenShortcut $script:dir 'Biblica' 'http://127.0.0.1:8770/' $script:ico 'C:\Edge\msedge.exe' | Should -Be 'app'
        (Get-Content -Raw -LiteralPath (Join-Path $script:dir 'Biblica.lnk')) | Should -Match 'msedge\.exe --app=http://127\.0\.0\.1:8770/'
        Test-Path -LiteralPath (Join-Path $script:dir 'Biblica.url') | Should -BeFalse
    }
    It 'going back to the browser removes the .lnk (Edge uninstalled later)' {
        Set-Content -LiteralPath (Join-Path $script:dir 'Biblica.lnk') -Value 'old'
        Write-OpenShortcut $script:dir 'Biblica' 'http://127.0.0.1:8770/' $script:ico $null | Should -Be 'browser'
        Test-Path -LiteralPath (Join-Path $script:dir 'Biblica.lnk') | Should -BeFalse
    }
    It 'the uninstallers remove both forms of the Desktop shortcut' {
        $un = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot '..\uninstall.ps1')
        $un | Should -Match "Join-Path \`$desktop 'Biblica\.url'"
        $un | Should -Match "Join-Path \`$desktop 'Biblica\.lnk'"
        $iss = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'biblica.iss')
        $iss | Should -Match ([regex]::Escape('Type: files; Name: "{userdesktop}\Biblica.lnk"'))
        $iss | Should -Match ([regex]::Escape('Type: files; Name: "{userdesktop}\Biblica.url"'))
    }
}

Describe 'install.ps1 end to end' {
    BeforeEach {
        $script:tmp = New-TempDir
        $script:profileDir = Join-Path $script:tmp 'home'
        $script:root = Join-Path $script:tmp 'root'
        $script:prog = Join-Path $script:tmp 'progress.txt'
        New-Item -ItemType Directory -Path $script:profileDir -Force | Out-Null
    }
    AfterEach { Remove-Item -LiteralPath $script:tmp -Recurse -Force -ErrorAction SilentlyContinue }

    It 'without the OneDrive data folder: fails, the summary carries the reason before D|1, the log exists' {
        $personal = Join-Path $script:profileDir 'OneDrive'
        New-Item -ItemType Directory -Path $personal -Force | Out-Null
        $r = Invoke-Installer $script:profileDir @{ OneDrive = $personal; OneDriveConsumer = $personal } @(
            '-NoPrompt', '-ProgressFile', $script:prog, '-InstallRoot', $script:root, '-SkipTools', '-NoTasks', '-NoStart')
        $r.Code | Should -Not -Be 0
        $lines = @(Get-Content -LiteralPath $script:prog)
        $lines[-1] | Should -Be 'D|1'
        $summary = [System.IO.File]::ReadAllText("$script:prog.summary.txt", [System.Text.Encoding]::UTF8)
        $summary | Should -Match '^LỖI: cài đặt chưa xong\.'
        $summary | Should -Match 'Không tìm thấy thư mục dữ liệu Biblica'
        $summary | Should -Match ([regex]::Escape($personal))
        $summary | Should -Match 'Add shortcut to My files'
        $logs = @(Get-ChildItem -LiteralPath (Join-Path $script:root 'logs') -Filter 'install-*.log')
        $logs | Should -HaveCount 1
        $summary | Should -Match ([regex]::Escape($logs[0].FullName))
        [System.IO.File]::ReadAllText($logs[0].FullName) | Should -Match 'Không tìm thấy thư mục dữ liệu Biblica'
    }
    It 'a later step that fails: the summary names the step and the technical reason' {
        $data = Join-Path $script:tmp 'data'
        $rel = Join-Path $script:tmp 'empty-release'
        New-Item -ItemType Directory -Path $data, $rel -Force | Out-Null
        $r = Invoke-Installer $script:profileDir @{} @(
            '-NoPrompt', '-ProgressFile', $script:prog, '-InstallRoot', $script:root, '-DataSource', $data, '-ReleaseDir', $rel,
            '-SkipTools', '-SkipClaude', '-NoTasks', '-NoStart')
        $r.Code | Should -Not -Be 0
        @(Get-Content -LiteralPath $script:prog)[-1] | Should -Be 'D|1'
        $summary = [System.IO.File]::ReadAllText("$script:prog.summary.txt", [System.Text.Encoding]::UTF8)
        $summary | Should -Match 'Cài đặt dừng ở bước: (cài công cụ|tải ứng dụng)\.'
        $summary | Should -Match 'Lý do \(kỹ thuật\): '
        Test-Path -LiteralPath (Join-Path $script:root 'logs') | Should -BeTrue
    }
    It 'writes the pinned interpreter into the three launchers (web, updater, heartbeat)' {
        $data = Join-Path $script:tmp 'data'
        New-Item -ItemType Directory -Path $data -Force | Out-Null
        $tokens = $null; $errs = $null
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:Installer, [ref]$tokens, [ref]$errs)
        $param = $ast.ParamBlock.Parameters | Where-Object { $_.Name.VariablePath.UserPath -eq 'Python' }
        $param.DefaultValue.Value | Should -Be 'cpython-3.13-windows-x86_64-none'
        $text = [System.IO.File]::ReadAllText($script:Installer)
        ([regex]::Matches($text, [regex]::Escape("`$env:UV_PYTHON = '__PYTHON__'; `$env:UV_PYTHON_PREFERENCE = 'only-managed'; `$env:UV_NO_BUILD = '1'"))).Count | Should -Be 3
        $text | Should -Match ([regex]::Escape(".Replace('__PYTHON__', `$Python)"))
        $updater = [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\updater.py'))
        $updater | Should -Match ([regex]::Escape('PC_PYTHON = "cpython-3.13-windows-x86_64-none"'))
    }
    It '-ConfigOnly without a bundle stops with the reason and touches no data' {
        $r = Invoke-Installer $script:profileDir @{} @('-ConfigOnly', '-NoPrompt', '-ProgressFile', $script:prog, '-InstallRoot', $script:root, '-NoTasks', '-NoStart')
        $r.Code | Should -Not -Be 0
        @(Get-Content -LiteralPath $script:prog)[-1] | Should -Be 'D|1'
        $summary = [System.IO.File]::ReadAllText("$script:prog.summary.txt", [System.Text.Encoding]::UTF8)
        $summary | Should -Match '^LỖI: cài đặt chưa xong\.'
        $summary | Should -Match '(Không tìm thấy gói cấu hình|Biblica chưa được cài trên máy này)'
        $summary | Should -Not -Match 'thư mục dữ liệu Biblica'
        Test-Path -LiteralPath (Join-Path $script:root 'data') | Should -BeFalse
    }
    It '-WhatIf without data creates no folder and no log' {
        $r = Invoke-Installer $script:profileDir @{} @('-WhatIf', '-NoPrompt', '-InstallRoot', $script:root, '-SkipTools', '-NoTasks', '-NoStart')
        $r.Code | Should -Be 0 -Because $r.Out
        Test-Path -LiteralPath $script:root | Should -BeFalse
    }
}
