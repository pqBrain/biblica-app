# Pester 5 tests of TrayState.psm1 (P8.5i): run with Invoke-Pester tools/release/tray
BeforeAll {
    Import-Module (Join-Path $PSScriptRoot 'TrayState.psm1') -Force
    function S([hashtable]$h) { return [pscustomobject]$h }
}

Describe 'Get-TrayState' {
    It 'is starting for a short outage and error for a long one' {
        Get-TrayState $null 10 | Should -Be 'starting'
        Get-TrayState $null 600 | Should -Be 'error'
    }
    It 'is running when the models are ready' {
        Get-TrayState (S @{ index = $true; models_ready = $true; preload_error = $null; update = $null }) | Should -Be 'running'
    }
    It 'is starting while the models load' {
        Get-TrayState (S @{ index = $true; models_ready = $false; preload_error = $null }) | Should -Be 'starting'
    }
    It 'is error when the preload failed' {
        Get-TrayState (S @{ index = $true; models_ready = $true; preload_error = 'no model' }) | Should -Be 'error'
    }
    It 'is updating while the updater works or waits for a chat' {
        foreach ($st in 'downloading', 'testing', 'waiting_chat', 'applying') {
            Get-TrayState (S @{ index = $true; models_ready = $true; update = (S @{ state = $st }) }) | Should -Be 'updating'
        }
        Get-TrayState (S @{ index = $true; models_ready = $true; update = (S @{ state = 'idle'; last = (S @{ result = 'postponed' }) }) }) | Should -Be 'updating'
    }
    It 'is running when idle after an update' {
        Get-TrayState (S @{ index = $true; models_ready = $true; update = (S @{ state = 'idle'; last = (S @{ result = 'applied' }) }) }) | Should -Be 'running'
    }
    It 'is running without an index (fresh data)' {
        Get-TrayState (S @{ index = $false; models_ready = $false }) | Should -Be 'running'
    }
}

Describe 'Get-TrayTooltip' {
    It 'shows the app and data versions' {
        $t = Get-TrayTooltip (S @{ app_version = '0.1.4'; data_version = '2026.11.28.3' }) 'running'
        $t | Should -Match '0\.1\.4'
        $t | Should -Match '2026\.11\.28\.3'
        $t.Length | Should -BeLessOrEqual 63
    }
}

Describe 'Get-TrayBalloon' {
    It 'shows an applied update once' {
        $s = S @{ update = (S @{ last = (S @{ at = '2026-11-28T20:00:00Z'; result = 'applied'; message_vi = 'Đã cập nhật' }) }) }
        $b = Get-TrayBalloon $s ''
        $b.Title | Should -Not -BeNullOrEmpty
        $b.Icon | Should -Be 'Info'
        Get-TrayBalloon $s $b.At | Should -BeNullOrEmpty
    }
    It 'warns on a rollback and a refusal, errors on an error' {
        foreach ($p in @(@('rolled_back', 'Warning'), @('refused', 'Warning'), @('error', 'Error'))) {
            $s = S @{ update = (S @{ last = (S @{ at = "t-$($p[0])"; result = $p[0]; message_vi = 'x' }) }) }
            (Get-TrayBalloon $s '').Icon | Should -Be $p[1]
        }
    }
    It 'remembers but does not show other events' {
        $s = S @{ update = (S @{ last = (S @{ at = 't'; result = 'postponed' }) }) }
        (Get-TrayBalloon $s '').Title | Should -BeNullOrEmpty
    }
    It 'is null without an updater' {
        Get-TrayBalloon (S @{ update = $null }) '' | Should -BeNullOrEmpty
    }
}

Describe 'Get-ChatNote' {
    It 'says logged in, not logged in, or no CLI' {
        Get-ChatNote $true | Should -Match 'đã đăng nhập'
        Get-ChatNote $false | Should -Match 'CHƯA'
        Get-ChatNote $null | Should -Match 'chưa có Claude CLI'
    }
}

Describe 'Select-TrayIconToPromote' {
    It 'picks the Biblica powershell icon that Windows has not been told about yet' {
        $e = @(
            (S @{ PSPath = 'a'; ExecutablePath = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'; InitialTooltip = 'Biblica' }),
            (S @{ PSPath = 'b'; ExecutablePath = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'; InitialTooltip = 'Other tool' }),
            (S @{ PSPath = 'c'; ExecutablePath = 'C:\Program Files\App\app.exe'; InitialTooltip = 'Biblica' }),
            (S @{ PSPath = 'd'; ExecutablePath = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'; InitialTooltip = 'Biblica: running'; IsPromoted = 0 })
        )
        @(Select-TrayIconToPromote $e | ForEach-Object PSPath) | Should -Be @('a')
    }
    It 'returns nothing for no entries' {
        @(Select-TrayIconToPromote @()).Count | Should -Be 0
        @(Select-TrayIconToPromote $null).Count | Should -Be 0
    }
}

Describe 'Find-EdgePath (P8.5z)' {
    It 'returns the first msedge.exe that exists, else nothing' {
        $d = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $d | Out-Null
        $e = Join-Path $d 'msedge.exe'; Set-Content -LiteralPath $e -Value ''
        Find-EdgePath -Candidates @((Join-Path $d 'x\msedge.exe'), $e) | Should -Be $e
        Find-EdgePath -Candidates @((Join-Path $d 'x\msedge.exe')) | Should -BeNullOrEmpty
        { Find-EdgePath } | Should -Not -Throw
        Remove-Item -LiteralPath $d -Recurse -Force
    }
    It 'the tray opens Biblica through it, with the browser as fallback' {
        $t = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'biblica-tray.ps1')
        $t | Should -Match '--app=\$base/'
        $t | Should -Match 'Start-Process "\$base/"'
        $t | Should -Match "Add-Item 'M\u1edf Biblica' \{ Open-Biblica \}"
        $t | Should -Match 'add_MouseDoubleClick\(\{ Open-Biblica \}\)'
    }
}
