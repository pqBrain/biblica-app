<#
.SYNOPSIS
  Install or repair the Biblica web app on this Windows PC, for the current user (P8.5d).

.DESCRIPTION
  Run it from PowerShell (no administrator needed):

    powershell -ExecutionPolicy Bypass -File install.ps1 -DataSource "<OneDrive data folder or share link>" -ConfigFrom "<folder from the owner>"

  It is idempotent: run it again to repair or to update. Each step checks what is already there.
  Add -WhatIf to print every action without doing any of them.

  Steps:
   1. Tools: uv, ripgrep and cloudflared through winget; without winget, from their official
      download pages into %LOCALAPPDATA%\Biblica\bin. Python itself comes through uv.
   2. App: the latest release of github.com/pqBrain/biblica-app. SHA256SUMS.sig is checked with
      the public key written below (Ed25519), then each file's sha256. The zip is unpacked to
      %LOCALAPPDATA%\Biblica\app\<version>, and app\current points at it.
   3. Data: tools/release/datasync.py from that release syncs the signed data manifest from the
      owner's OneDrive into %LOCALAPPDATA%\Biblica\data (resumable, sha256 per shard). The
      source is a synced OneDrive folder, an https base URL, or a folder share link.
   4. Config, in %USERPROFILE%\.config\biblica: web.json (the PDF folder link, public host
      names, access key) and chat_about.md, from the owner's encrypted bundle on OneDrive
      (-Handover; the passphrase is asked once), readable by this user only. The cloudflared
      tunnel credentials go to %USERPROFILE%\.cloudflared, also readable by this user only.
   5. Task Scheduler: "Biblica Server" starts the server at logon. "Biblica Updater" starts
      tools/release/updater.py at logon (P8.5e): it checks at once, then hourly and when the
      "Kiểm tra cập nhật" button is pressed, and applies app and data updates by itself.
      "Biblica Tunnel" runs the tunnel connector, enabled and started (since P8.5k; -NoTunnel
      leaves it off, see below). Settings for the updater: %LOCALAPPDATA%\Biblica\install.json.
   6. Power: during work hours (default 07-19, Monday to Saturday), on AC power, the server
      launcher keeps the PC from sleeping (SetThreadExecutionState). No system setting is
      changed. -SetPowerPlan also sets "never sleep on AC" with powercfg.
   7. Checks: the server's --self-check, then /api/status on the local port, and a summary in
      Vietnamese.

  Tunnel. The PC is the only server (decision 0061), so its connector of the named tunnel
  "biblica" is enabled and started by default. While the owner's Mac is still connected too,
  Cloudflare spreads requests over both and the chat breaks ("split brain"): install the PC
  right before the cutover, then run tools/release/mac_retire.sh on the Mac at once
  (tools/release/cutover.md). -NoTunnel installs the connector but leaves it off.

.PARAMETER DataSource
  The data: the shared folder synced by OneDrive (for example
  "C:\Users\me\OneDrive - Contoso\Biblica\data"), an https base URL, or the folder's share link.
.PARAMETER Handover
  The owner's encrypted configuration bundle (tools/release/pc_handover.sh on the Mac):
  biblica-handover.json, its folder, or the folder's share link. Without it the installer looks
  for Biblica\handover\biblica-handover.json next to the OneDrive data folder. The bundle is
  signed (checked first) and encrypted; the installer asks once for its passphrase, which the
  owner sends over chat.
.PARAMETER HandoverPassphrase
  The passphrase as a SecureString, for unattended runs (tests). Otherwise it is asked for.
.PARAMETER HandoverPassphraseFile
  The passphrase in a file that is read once and deleted at once (BiblicaSetup.exe writes it
  to the user's own temp folder; never on the command line).
.PARAMETER ProgressFile
  Progress for BiblicaSetup.exe's progress page, one ASCII line per event: `P|<step>|<pct>|<mb>`,
  and at the end `D|<exit code>`. The summary goes to <ProgressFile>.summary.txt (UTF-8).
.PARAMETER NoPrompt
  Never ask (a hidden run): without a passphrase the configuration bundle is skipped and the
  existing configuration is kept.
.PARAMETER ConfigFrom
  Advanced: a plain folder with web.json, chat_about.md and tunnel\ instead of the bundle.
.PARAMETER Port
  Local port of the server (default 8770, the port the tunnel points at).
.PARAMETER Version
  App version to install, X.Y.Z, or "latest" (default).
.PARAMETER NoTunnel
  Install the tunnel connector but leave it off (tests, or a PC installed ahead of the cutover).
.PARAMETER StartTunnel
  Kept for older command lines: the tunnel starts by default now.
.PARAMETER ClaudeVersion
  The Claude Code CLI for "Hỏi Biblica" (P8.5g): `stable` (default), `latest` or an exact
  version, passed to the official installer (https://claude.ai/install.ps1); winget
  (Anthropic.ClaudeCode) is the fallback. Login is the user's own step in the browser
  (tools/release/claude-login.ps1, also in the tray menu); the installer never handles it.
.PARAMETER SkipClaude
  Do not install the Claude CLI.
.PARAMETER ReleaseDir
  Test only: a folder holding biblica-app-X.Y.Z.zip, SHA256SUMS and SHA256SUMS.sig instead of
  the GitHub release.
.PARAMETER TrustedKeyFile
  Test only: an Ed25519 public key (PEM) to trust instead of the release key below, for the app
  and the data.
.PARAMETER TrustedDataKeyFile
  Test only: a public key for the data manifest alone (the app keeps the release key).
.PARAMETER UpdateReleaseDir
  Test only: the updater takes new releases from this folder (one subfolder per version)
  instead of GitHub.
.PARAMETER TestPort
  Port of the updater's self-test server (default: -Port + 1).
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'An interactive installer prints to the console')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = 'ShouldProcess is called inside each step, on the script''s own -WhatIf')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', '', Justification = 'Script parameters are read inside the step functions')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingPlainTextForPassword', 'HandoverPassphraseFile', Justification = 'A path to a file read once and deleted, not the secret itself')]
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$DataSource,
    [string]$Handover,
    [securestring]$HandoverPassphrase,
    [string]$HandoverPassphraseFile,
    [string]$ProgressFile,
    [switch]$NoPrompt,
    [string]$ConfigFrom,
    [string]$PdfLink,
    [string[]]$PublicHost,
    [string]$ChatAbout,
    [int]$Port = 8770,
    [string]$Version = 'latest',
    [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA 'Biblica'),
    [string]$WorkHours = '07-19',
    [switch]$StartTunnel,
    [switch]$NoTunnel,
    [switch]$SetPowerPlan,
    [switch]$SkipTools,
    [string]$ClaudeVersion = 'stable',
    [switch]$SkipClaude,
    [switch]$SkipData,
    [switch]$NoTasks,
    [switch]$NoStart,
    [string]$ReleaseDir,
    [string]$TrustedKeyFile,
    [string]$TrustedDataKeyFile,
    [string]$UpdateReleaseDir,
    [int]$TestPort = 0,
    [int]$StartTimeoutSec = 900
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Repo = 'pqBrain/biblica-app'
# The release signing key (tools/release/signing.pub.pem, key id 5e3083c4f3b4bece). The tests
# check that this block equals that file.
$ReleasePublicKey = @'
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAJN3T5vng/8BLZMTlR0xrOxIJrQsJtdXVFc5zmEe855c=
-----END PUBLIC KEY-----
'@

$Summary = New-Object System.Collections.Generic.List[string]
$Warnings = New-Object System.Collections.Generic.List[string]
$Utf8 = New-Object System.Text.UTF8Encoding $false
$IsDryRun = [bool]$WhatIfPreference

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Add-Summary([string]$Text) { $Summary.Add($Text) | Out-Null }
function Add-Warning([string]$Text) { $Warnings.Add($Text) | Out-Null; Write-Warning $Text }

$ProgressWeights = @{ tools = 0; app = 10; data = 25; config = 85; tasks = 90; checks = 93; done = 100 }
function Write-InstallProgress([string]$Step, [string]$Label, [double]$Pct = -1, [double]$Mb = -1) {
    # One ASCII line per event for BiblicaSetup.exe (no-op without -ProgressFile); the exe has
    # its own Vietnamese label per step, $Label is for the console
    if (-not $ProgressFile) { return }
    $p = if ($Pct -ge 0) { $Pct } else { $ProgressWeights[$Step] }
    $line = 'P|{0}|{1}|{2}' -f $Step, [int][math]::Round($p), $(if ($Mb -ge 0) { [int][math]::Round($Mb) } else { -1 })
    Write-Verbose $Label
    try { [System.IO.File]::AppendAllText($ProgressFile, $line + "`r`n", [System.Text.Encoding]::ASCII) } catch { Write-Verbose "progress: $_" }
}

function Write-TextFile([string]$Path, [string]$Text) {
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    [System.IO.File]::WriteAllText($Path, $Text, $Utf8)
}

function Set-PrivateAcl([string]$Path) {
    # Only this user may open the file (secrets: web.json, chat_about.md, tunnel credentials):
    # inheritance off, one rule (this user, full control), checked afterwards.
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl = New-Object System.Security.AccessControl.FileSecurity
    $acl.SetOwner($me)
    $acl.SetAccessRuleProtection($true, $false)
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($me, 'FullControl', 'Allow')))
    Set-Acl -LiteralPath $Path -AclObject $acl
    $rules = @((Get-Acl -LiteralPath $Path).Access)
    if ($rules.Count -ne 1 -or $rules[0].IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]) -ne $me) {
        throw "could not make $Path private"
    }
}

function Invoke-Capture([string]$Exe, [string[]]$Arguments, [switch]$WithStderr) {
    # Native programs write progress to stderr; under ErrorActionPreference=Stop, Windows
    # PowerShell 5.1 would turn that into a terminating error. Returns @{ Out; Code }.
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($WithStderr) { $o = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } }
        else { $o = & $Exe @Arguments 2>$null }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $old }
    return @{ Out = @($o); Code = $code }
}

# ------------------------------------------------------------------ 1. tools

$BinDir = Join-Path $InstallRoot 'bin'
$Arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'x64' }

function Update-PathFromSystem {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $links = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'
    $local = Join-Path $env:USERPROFILE '.local\bin'
    $env:Path = (@($BinDir, $links, $local, $user, $machine) | Where-Object { $_ }) -join ';'
}

function Find-Tool([string]$Exe) {
    Update-PathFromSystem
    $c = Get-Command $Exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { return $c.Source }
    return $null
}

function Get-GitHubAsset([string]$OwnerRepo, [string]$Pattern) {
    $rel = Invoke-RestMethod -UseBasicParsing -Uri "https://api.github.com/repos/$OwnerRepo/releases/latest" -Headers @{ 'User-Agent' = 'biblica-installer' }
    $a = $rel.assets | Where-Object { $_.name -match $Pattern } | Select-Object -First 1
    if (-not $a) { throw "no asset matching $Pattern in $OwnerRepo $($rel.tag_name)" }
    return $a
}

function Install-ToolFallback([string]$Name) {
    New-Item -ItemType Directory -Path $BinDir -Force | Out-Null
    switch ($Name) {
        'uv' {
            # Astral's official installer (to %USERPROFILE%\.local\bin)
            $s = Invoke-RestMethod -UseBasicParsing -Uri 'https://astral.sh/uv/install.ps1'
            & ([scriptblock]::Create($s)) | Out-Host
        }
        'rg' {
            $pat = if ($Arch -eq 'arm64') { 'aarch64-pc-windows-msvc\.zip$' } else { 'x86_64-pc-windows-msvc\.zip$' }
            $a = Get-GitHubAsset 'BurntSushi/ripgrep' $pat
            $zip = Join-Path $env:TEMP $a.name
            Invoke-WebRequest -UseBasicParsing -Uri $a.browser_download_url -OutFile $zip
            $tmp = Join-Path $env:TEMP ('rg-' + [guid]::NewGuid().ToString('N'))
            Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
            $exe = Get-ChildItem -LiteralPath $tmp -Recurse -Filter rg.exe | Select-Object -First 1
            Copy-Item -LiteralPath $exe.FullName -Destination (Join-Path $BinDir 'rg.exe') -Force
            Remove-Item -LiteralPath $tmp, $zip -Recurse -Force
        }
        'cloudflared' {
            $a = Get-GitHubAsset 'cloudflare/cloudflared' '^cloudflared-windows-amd64\.exe$'
            Invoke-WebRequest -UseBasicParsing -Uri $a.browser_download_url -OutFile (Join-Path $BinDir 'cloudflared.exe')
        }
    }
}

function Install-ClaudeCli {
    # The official native installer (per user, %USERPROFILE%\.local\bin\claude.exe), pinned to
    # $ClaudeVersion; winget as fallback. The installer does not touch PATH: add its folder to
    # the user PATH once. Verified with `claude --version`; the login state by `claude auth status`.
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    $have = Find-Tool 'claude.exe'
    if (-not $have) {
        if (-not $PSCmdlet.ShouldProcess('Claude Code CLI', "install ($ClaudeVersion, official installer, else winget)")) { return $null }
        try {
            $s = Invoke-RestMethod -UseBasicParsing -Uri 'https://claude.ai/install.ps1'
            & ([scriptblock]::Create($s)) $ClaudeVersion | Out-Host
        } catch { Write-Warning "official Claude installer: $($_.Exception.Message)" }
        $have = Find-Tool 'claude.exe'
        if (-not $have) {
            $winget = Find-Tool 'winget.exe'
            if ($winget) {
                & $winget install --id Anthropic.ClaudeCode --exact --scope user --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Host
                $have = Find-Tool 'claude.exe'
            }
        }
    }
    if (-not $have) { Add-Warning 'Chưa cài được Claude CLI: trợ lý "Hỏi Biblica" sẽ dùng khoá API (nếu có) trong trang /admin.'; return $null }
    $bin = Split-Path -Parent $have
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (($bin -like "$env:USERPROFILE*") -and -not (($userPath -split ';') -contains $bin) -and $PSCmdlet.ShouldProcess('user PATH', "add $bin")) {
        [Environment]::SetEnvironmentVariable('Path', (@($userPath, $bin) | Where-Object { $_ }) -join ';', 'User')
    }
    $v = Invoke-Capture $have @('--version')
    if ($v.Code -ne 0) { Add-Warning "claude --version không chạy (mã $($v.Code))."; return $have }
    $st = Invoke-Capture $have @('auth', 'status', '--text')
    $logged = if ($st.Code -eq 0) { 'đã đăng nhập' } else { 'CHƯA đăng nhập (chuột phải biểu tượng cạnh đồng hồ > Đăng nhập lại Claude)' }
    Add-Summary "Claude CLI: $(($v.Out | Select-Object -First 1)), $logged."
    return $have
}

function Install-Tool {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Name, [string]$Exe, [string]$WingetId)
    $have = Find-Tool $Exe
    if ($have) { Write-Host "    ${Name}: $have"; return $have }
    if (-not $PSCmdlet.ShouldProcess($Name, 'install (winget, else the official download)')) { return $null }
    $winget = Find-Tool 'winget.exe'
    $done = $false
    if ($winget) {
        & $winget install --id $WingetId --exact --scope user --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Host
        if (Find-Tool $Exe) { $done = $true }
        else {
            & $winget install --id $WingetId --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Host
            if (Find-Tool $Exe) { $done = $true }
        }
    }
    if (-not $done) { Install-ToolFallback $Name }
    $have = Find-Tool $Exe
    if (-not $have) { throw "$Name could not be installed" }
    Write-Host "    ${Name}: $have"
    return $have
}

# ------------------------------------------------------------------ 2. app

$VerifyPy = @'
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42"]
# ///
# Release check of the Biblica installer: Ed25519 signature of SHA256SUMS, then every file's
# sha256 (the same rules as tools/release/verify.py, which is inside the zip being checked).
import base64, hashlib, json, sys
from pathlib import Path
from cryptography.hazmat.primitives import serialization
folder, pem = Path(sys.argv[1]), Path(sys.argv[2]).read_bytes()
pub = serialization.load_pem_public_key(pem)
raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
kid = hashlib.sha256(raw).hexdigest()[:16]
sums = (folder / "SHA256SUMS").read_bytes()
sig = json.loads((folder / "SHA256SUMS.sig").read_text(encoding="utf-8"))
if sig.get("alg") != "ed25519" or sig.get("key_id") != kid:
    sys.exit(f"signature by key {sig.get('key_id')!r}, expected {kid}")
pub.verify(base64.b64decode(sig["sig"], validate=True), sums)
names = []
for line in sums.decode("utf-8").splitlines():
    if not line.strip():
        continue
    digest, name = line.split(maxsplit=1)
    name = name.lstrip("*")
    if "/" in name or "\\" in name or name.startswith("."):
        sys.exit(f"unsafe name {name!r}")
    h = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    if h != digest.lower():
        sys.exit(f"{name}: sha256 differs")
    names.append(name)
print("verified:", kid, *names)
'@

function Get-ReleaseFileSet([string]$Into) {
    New-Item -ItemType Directory -Path $Into -Force | Out-Null
    if ($ReleaseDir) {
        Copy-Item -Path (Join-Path $ReleaseDir '*') -Destination $Into -Force
        $zip = Get-ChildItem -LiteralPath $Into -Filter 'biblica-app-*.zip' | Select-Object -First 1
        return ($zip.Name -replace '^biblica-app-(.+)\.zip$', '$1')
    }
    $uri = if ($Version -eq 'latest') { "https://api.github.com/repos/$Repo/releases/latest" } else { "https://api.github.com/repos/$Repo/releases/tags/v$Version" }
    $rel = Invoke-RestMethod -UseBasicParsing -Uri $uri -Headers @{ 'User-Agent' = 'biblica-installer' }
    $ver = $rel.tag_name.TrimStart('v')
    $get = {
        param([string]$n)
        $a = $rel.assets | Where-Object { $_.name -eq $n } | Select-Object -First 1
        if (-not $a) { throw "release $($rel.tag_name) has no $n (not signed yet?)" }
        Invoke-WebRequest -UseBasicParsing -Uri $a.browser_download_url -OutFile (Join-Path $Into $n)
    }
    & $get 'SHA256SUMS'
    & $get 'SHA256SUMS.sig'
    # every file SHA256SUMS lists (the zip, and BiblicaSetup.exe since P8.5i): all are checked
    foreach ($line in [System.IO.File]::ReadAllLines((Join-Path $Into 'SHA256SUMS'))) {
        $n = ($line -split '\s+', 2)[1]
        if ($n) { & $get $n.TrimStart('*') }
    }
    return $ver
}

function Set-Junction([string]$Link, [string]$Target) {
    if (Test-Path -LiteralPath $Link) {
        $item = Get-Item -LiteralPath $Link -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            [System.IO.Directory]::Delete($Link)          # the link only, never the target
        } else { throw "$Link exists and is not a link" }
    }
    New-Item -ItemType Junction -Path $Link -Target $Target | Out-Null
}

function Install-App {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Uv)
    $appRoot = Join-Path $InstallRoot 'app'
    $dl = Join-Path $InstallRoot ('downloads\' + [guid]::NewGuid().ToString('N'))
    if (-not $PSCmdlet.ShouldProcess("$appRoot\<version>", "download the $Version release of $Repo, verify its signature, unpack")) {
        return $null
    }
    try {
        $ver = Get-ReleaseFileSet $dl
        $pem = Join-Path $dl 'trusted.pub.pem'
        if ($TrustedKeyFile) { Copy-Item -LiteralPath $TrustedKeyFile -Destination $pem -Force }
        else { Write-TextFile $pem $ReleasePublicKey }
        $vpy = Join-Path $dl 'verify_release.py'
        Write-TextFile $vpy $VerifyPy
        $r = Invoke-Capture $Uv @('run', '--quiet', '--script', $vpy, $dl, $pem) -WithStderr
        if ($r.Code -ne 0) { throw "release $ver REFUSED: $($r.Out -join ' ')" }
        Write-Host "    $($r.Out -join ' ')"
        $dest = Join-Path $appRoot $ver
        if (-not (Test-Path -LiteralPath (Join-Path $dest 'VERSION'))) {
            $tmp = "$dest.tmp"
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
            Expand-Archive -LiteralPath (Join-Path $dl "biblica-app-$ver.zip") -DestinationPath $tmp -Force
            $inner = Join-Path $tmp "biblica-app-$ver"
            if (-not (Test-Path -LiteralPath (Join-Path $inner 'VERSION'))) { throw "the zip has no biblica-app-$ver/VERSION" }
            if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }
            Move-Item -LiteralPath $inner -Destination $dest
            Remove-Item -LiteralPath $tmp -Recurse -Force
        }
        Set-Junction (Join-Path $appRoot 'current') $dest
        Write-TextFile (Join-Path $appRoot 'current.txt') "$ver`n"
        # keep the two newest versions
        Get-ChildItem -LiteralPath $appRoot -Directory | Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' } |
            Sort-Object { [version]$_.Name } -Descending | Select-Object -Skip 2 |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
    } finally {
        if (Test-Path -LiteralPath $dl) { Remove-Item -LiteralPath $dl -Recurse -Force }   # also after a refused release
    }
    return $ver
}

# ------------------------------------------------------------------ 3. data

function Sync-Data {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Uv, [string]$AppVer)
    $data = Join-Path $InstallRoot 'data'
    if (-not $PSCmdlet.ShouldProcess($data, "sync the signed data manifest from $(Format-Link $DataSource)")) { return }
    $py = Join-Path $InstallRoot 'app\current\tools\release\datasync.py'
    $args2 = @('run', '--quiet', '--script', $py, $DataSource, $data, '--app-version', $AppVer, '--json')
    $dataKey = if ($TrustedDataKeyFile) { $TrustedDataKeyFile } else { $TrustedKeyFile }
    if ($dataKey) { $args2 += @('--pubkey', $dataKey) }
    # Run the sync in the background and report the MB fetched so far (BiblicaSetup.exe shows it)
    $total = 0
    try {
        if ($DataSource -notmatch '^https?://') {
            $m = [System.IO.File]::ReadAllText((Join-Path $DataSource 'manifest.json'), $Utf8) | ConvertFrom-Json
            $total = [double](Get-Prop $m 'total_size') / 1MB
        }
    } catch { $total = 0 }
    $outF = [System.IO.Path]::GetTempFileName(); $errF = [System.IO.Path]::GetTempFileName()
    $argLine = ($args2 | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }) -join ' '
    $p = Start-Process -FilePath $Uv -ArgumentList $argLine -NoNewWindow -PassThru -RedirectStandardOutput $outF -RedirectStandardError $errF
    $null = $p.Handle                                 # keeps ExitCode readable after the exit
    $staging = Join-Path $data 'staging'
    while (-not $p.HasExited) {
        Start-Sleep -Seconds 2
        $bytes = [double]0
        if (Test-Path -LiteralPath $staging) {
            try {
                foreach ($f in [System.IO.Directory]::EnumerateFiles($staging, '*', 'AllDirectories')) {
                    try { $bytes += (New-Object System.IO.FileInfo $f).Length } catch { continue }
                }
            } catch { $bytes = 0 }                     # files come and go while the sync runs
        }
        $mb = $bytes / 1MB
        $pct = if ($total -gt 0) { 25 + 60 * [math]::Min(1, $mb / $total) } else { 25 }
        Write-InstallProgress 'data' $(if ($total -gt 0) { "Đang tải dữ liệu: $([math]::Round($mb)) / $([math]::Round($total)) MB" } else { "Đang tải dữ liệu: $([math]::Round($mb)) MB" }) $pct $mb
    }
    $p.WaitForExit()
    $code = $p.ExitCode
    $outLines = @(Get-Content -LiteralPath $outF -ErrorAction SilentlyContinue)
    Get-Content -LiteralPath $errF -ErrorAction SilentlyContinue | Select-Object -Last 5 | ForEach-Object { Write-Host "    $_" }
    Remove-Item -LiteralPath $outF, $errF -Force -ErrorAction SilentlyContinue
    if ($code -ne 0) { throw "data sync failed (the current data, if any, is unchanged)" }
    $r = ($outLines | Where-Object { $_ -match '^\{' } | Select-Object -Last 1) | ConvertFrom-Json
    $what = if (Get-Prop $r 'up_to_date') { 'đã mới nhất' } else { "$(Get-Prop $r 'fetched_shards') phần tải về" }
    Add-Summary "Dữ liệu: phiên bản $(Get-Prop $r 'data_version') ($what)."
}

function Find-DataSource {
    # The shared data folder added to OneDrive ("Add shortcut to My files"): a folder holding a
    # Biblica data manifest, at most three levels below a OneDrive root.
    $roots = @($env:OneDriveCommercial, $env:OneDrive) + @(Get-ChildItem -LiteralPath $env:USERPROFILE -Directory -Filter 'OneDrive*' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    foreach ($r in ($roots | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique)) {
        $hits = @(Get-ChildItem -LiteralPath $r -Filter 'manifest.json' -Recurse -Depth 3 -ErrorAction SilentlyContinue)
        foreach ($m in $hits) {
            try {
                $j = [System.IO.File]::ReadAllText($m.FullName, $Utf8) | ConvertFrom-Json
                if ($j.kind -eq 'biblica-data') { return $m.DirectoryName }
            } catch { continue }
        }
    }
    return $null
}

function Get-Prop($Obj, [string]$Name) {
    # A JSON property or $null (Set-StrictMode refuses a missing one)
    if ($null -eq $Obj) { return $null }
    $p = $Obj.PSObject.Properties[$Name]
    if ($p) { return $p.Value }
    return $null
}

function Format-Link([string]$s) {
    if ($s -match '^https?://') { return ($s -replace '^(https?://[^/]+/).*$', '$1…') }
    return $s
}

# ------------------------------------------------------------------ 4. config and tunnel

$ConfigDir = Join-Path $env:USERPROFILE '.config\biblica'
$CfDir = Join-Path $env:USERPROFILE '.cloudflared'

function Invoke-WithStdin([string]$Exe, [string[]]$Arguments, [string]$Stdin) {
    # Run a program with one line on stdin (a secret: never in argv or the environment).
    # Windows PowerShell 5.1 does not pass piped input reliably to a native program that
    # starts another one (uv starts python), so the process is started directly.
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = ($Arguments | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $p.StandardInput.WriteLine($Stdin)
    $p.StandardInput.Close()
    $errTask = $p.StandardError.ReadToEndAsync()
    $out = $p.StandardOutput.ReadToEnd()
    $p.WaitForExit()
    return @{ Out = @(($out + "`n" + $errTask.Result) -split "`r?`n" | Where-Object { $_ }); Code = $p.ExitCode }
}

function Set-PrivateDirAcl([string]$Path) {
    # A folder only this user may open; files created in it inherit the rule.
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl = New-Object System.Security.AccessControl.DirectorySecurity
    $acl.SetOwner($me)
    $acl.SetAccessRuleProtection($true, $false)
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($me, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')))
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Find-Handover {
    # Biblica\handover\biblica-handover.json next to the data folder, or under a OneDrive root
    if ($DataSource -and -not ($DataSource -match '^https?://')) {
        $c = Join-Path (Split-Path -Parent $DataSource) 'handover\biblica-handover.json'
        if (Test-Path -LiteralPath $c) { return $c }
    }
    $roots = @($env:OneDriveCommercial, $env:OneDrive) + @(Get-ChildItem -LiteralPath $env:USERPROFILE -Directory -Filter 'OneDrive*' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    foreach ($r in ($roots | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique)) {
        $hit = Get-ChildItem -LiteralPath $r -Filter 'biblica-handover.json' -Recurse -Depth 4 -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

function Open-Handover {
    # Verify the bundle's signature, ask the passphrase (3 tries), decrypt into a private
    # folder that then serves as -ConfigFrom. Nothing on OneDrive is changed.
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Uv)
    if ($ConfigFrom) { return $null }
    $src = if ($Handover) { $Handover } else { Find-Handover }
    if ($src -and $NoPrompt -and -not $HandoverPassphrase -and -not $HandoverPassphraseFile) {
        Add-Warning 'Không có mật khẩu gói cấu hình: giữ cấu hình hiện có.'
        return $null
    }
    if (-not $src) {
        Add-Warning 'Không tìm thấy gói cấu hình (Biblica\handover) trong OneDrive: bỏ qua web.json, chat_about.md và tunnel.'
        return $null
    }
    if (-not $PSCmdlet.ShouldProcess((Format-Link $src), 'verify the owner''s signed configuration bundle, ask its passphrase, decrypt it')) { return $null }
    $py = Join-Path $InstallRoot 'app\current\tools\release\handover.py'
    $pub = if ($TrustedKeyFile) { $TrustedKeyFile } else { Join-Path $InstallRoot 'app\current\tools\release\signing.pub.pem' }
    $v = Invoke-Capture $Uv @('run', '--quiet', '--script', $py, 'verify', $src, '--pubkey', $pub) -WithStderr
    if ($v.Code -ne 0) { throw "the configuration bundle is REFUSED: $($v.Out -join ' ')" }
    $tmp = Join-Path $InstallRoot 'handover-tmp'
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    Set-PrivateDirAcl $tmp
    $applied = Join-Path $InstallRoot 'handover-applied.json'
    try {
        if ($HandoverPassphraseFile -and -not $HandoverPassphrase) {
            # read once, delete at once (written by BiblicaSetup.exe into the user's temp folder)
            $ss = New-Object System.Security.SecureString
            foreach ($c in [System.IO.File]::ReadAllText($HandoverPassphraseFile).Trim().ToCharArray()) { $ss.AppendChar($c) }
            $ss.MakeReadOnly()
            Remove-Item -LiteralPath $HandoverPassphraseFile -Force -ErrorAction SilentlyContinue
            $HandoverPassphrase = $ss
        }
        for ($try = 1; $try -le 3; $try++) {
            $sec = if ($HandoverPassphrase) { $HandoverPassphrase } else { Read-Host -AsSecureString 'Mật khẩu của gói cấu hình (người quản trị gửi qua tin nhắn)' }
            $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
            try {
                $r = Invoke-WithStdin $Uv @('run', '--quiet', '--script', $py, 'unpack', $src, $tmp, '--pubkey', $pub, '--applied', $applied) `
                    ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr))
            } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
            if ($r.Code -eq 0) {
                $j = ($r.Out | Where-Object { $_ -match '^\{' } | Select-Object -Last 1) | ConvertFrom-Json
                Add-Summary "Gói cấu hình: chữ ký đúng, đã giải mã $(@($j.files).Count) tệp (tạo lúc $($j.created_at))."
                return $tmp
            }
            $msg = ($r.Out -join ' ')
            if ($HandoverPassphrase -or $msg -notmatch 'wrong passphrase|24 letters') { throw "the configuration bundle could not be opened: $msg" }
            Write-Warning "Mật khẩu không đúng (lần $try/3)."
        }
        throw 'wrong passphrase three times'
    } catch {
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }   # no plain copy left behind
        throw
    }
}

function Install-Config {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    if (-not $PSCmdlet.ShouldProcess($ConfigDir, 'write web.json and chat_about.md, readable by this user only')) { return }
    New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null
    $webPath = Join-Path $ConfigDir 'web.json'
    $cfg = @{}
    foreach ($src in @($webPath, $(if ($ConfigFrom) { Join-Path $ConfigFrom 'web.json' }))) {
        if ($src -and (Test-Path -LiteralPath $src)) {
            $j = [System.IO.File]::ReadAllText($src, $Utf8) | ConvertFrom-Json
            foreach ($p in $j.PSObject.Properties) { $cfg[$p.Name] = $p.Value }
        }
    }
    if ($PdfLink) { $cfg['pdf_source_link'] = $PdfLink; if (-not $cfg.ContainsKey('pdf_source_mode')) { $cfg['pdf_source_mode'] = 'auto' } }
    if ($PublicHost) { $cfg['public_hosts'] = [string[]]$PublicHost }
    if ($cfg.ContainsKey('public_hosts')) { $cfg['public_hosts'] = [string[]]@($cfg['public_hosts']) }
    Write-TextFile $webPath ($cfg | ConvertTo-Json -Depth 5)
    Set-PrivateAcl $webPath
    $about = if ($ChatAbout) { $ChatAbout } elseif ($ConfigFrom) { Join-Path $ConfigFrom 'chat_about.md' } else { $null }
    $aboutDst = Join-Path $ConfigDir 'chat_about.md'
    if ($about -and (Test-Path -LiteralPath $about)) {
        Copy-Item -LiteralPath $about -Destination $aboutDst -Force
        Set-PrivateAcl $aboutDst
    } elseif (-not (Test-Path -LiteralPath $aboutDst)) {
        Add-Warning 'chat_about.md chưa có: trợ lý dùng đoạn giới thiệu trung tính.'
    }
    $hasLink = [bool]($cfg.ContainsKey('pdf_source_link') -and $cfg['pdf_source_link'])
    Add-Summary ("Cấu hình: $webPath" + $(if ($hasLink) { ' (có đường dẫn thư mục PDF)' } else { ' (CHƯA có đường dẫn thư mục PDF)' }))
}

function Install-Tunnel {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    $src = if ($ConfigFrom) { Join-Path $ConfigFrom 'tunnel' } else { $null }
    if (-not $src -or -not (Test-Path -LiteralPath (Join-Path $src 'config.yml'))) {
        Add-Warning 'Chưa có cấu hình tunnel (-ConfigFrom ...\tunnel): bỏ qua tunnel.'
        return $false
    }
    if (-not $PSCmdlet.ShouldProcess($CfDir, 'write the tunnel config and credentials (this user only)')) { return $false }
    New-Item -ItemType Directory -Path $CfDir -Force | Out-Null
    $yml = [System.IO.File]::ReadAllText((Join-Path $src 'config.yml'), $Utf8)
    $tunnel = ([regex]::Match($yml, '(?m)^tunnel:\s*(\S+)')).Groups[1].Value
    $hosts = [regex]::Matches($yml, '(?m)^\s*-\s*hostname:\s*(\S+)') | ForEach-Object { $_.Groups[1].Value }
    if (-not $tunnel) { throw "no 'tunnel:' in $src\config.yml" }
    $cred = Get-ChildItem -LiteralPath $src -Filter '*.json' | Where-Object { $_.BaseName -eq $tunnel } | Select-Object -First 1
    if (-not $cred) { throw "credentials file $tunnel.json missing in $src" }
    $credDst = Join-Path $CfDir $cred.Name
    Copy-Item -LiteralPath $cred.FullName -Destination $credDst -Force
    Set-PrivateAcl $credDst
    $lines = @('# Biblica tunnel connector (written by install.ps1, P8.5d)', "tunnel: $tunnel", "credentials-file: $credDst", 'no-autoupdate: true', 'ingress:')
    foreach ($h in $hosts) { $lines += "  - hostname: $h"; $lines += "    service: http://127.0.0.1:$Port" }
    $lines += '  - service: http_status:404'
    $cfgPath = Join-Path $CfDir 'config.yml'
    Write-TextFile $cfgPath (($lines -join "`n") + "`n")
    Set-PrivateAcl $cfgPath
    return $true
}

# ------------------------------------------------------------------ 5. launcher and tasks

$Launcher = @'
# Biblica server launcher (written by install.ps1, P8.5d). Task Scheduler runs it at logon.
# It reads data\current.json, starts the server from app\current, restarts it if it stops,
# and during work hours on AC power keeps the PC awake (no system setting is changed).
param([int]$Port = __PORT__, [string]$WorkHours = '__HOURS__')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
Add-Type -Namespace Biblica -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
Add-Type -AssemblyName System.Windows.Forms
$h = $WorkHours.Split('-'); $from = [int]$h[0]; $to = [int]$h[1]
$env:Path = (@((Join-Path $root 'bin'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'), (Join-Path $env:USERPROFILE '.local\bin'), [Environment]::GetEnvironmentVariable('Path', 'User'), [Environment]::GetEnvironmentVariable('Path', 'Machine')) | Where-Object { $_ }) -join ';'
$uv = (Get-Command uv.exe -ErrorAction Stop).Source
$rg = Get-Command rg.exe -ErrorAction SilentlyContinue
if ($rg) { $env:RG = $rg.Source }
$delay = 5
while ($true) {
    $cur = Get-Content -Raw -LiteralPath (Join-Path $root 'data\current.json') -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($cur) {
        $data = Join-Path (Join-Path $root 'data') $cur.path
        $env:BIBLICA_DATA = $data
        $env:HF_HUB_CACHE = Join-Path $data 'models\hub'
    }
    $env:PYTHONUTF8 = '1'
    $server = Join-Path $root 'app\current\tools\webapp\server.py'
    $verFile = Join-Path $root 'app\current\VERSION'
    $ranVersion = (Get-Content -LiteralPath $verFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    $stamp = Get-Date -Format 'yyyyMMdd'
    $p = Start-Process -FilePath $uv -ArgumentList @('run', '--quiet', '--script', "`"$server`"", '--port', $Port) -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir "server-$stamp.out.log") -RedirectStandardError (Join-Path $logDir "server-$stamp.err.log")
    $started = Get-Date
    while (-not $p.HasExited) {
        $now = Get-Date
        $work = $now.DayOfWeek -ne 'Sunday' -and $now.Hour -ge $from -and $now.Hour -lt $to
        $ac = [System.Windows.Forms.SystemInformation]::PowerStatus.PowerLineStatus -ne 'Offline'
        if ($work -and $ac) { [Biblica.Power]::SetThreadExecutionState(0x00000001) | Out-Null }   # ES_SYSTEM_REQUIRED
        Start-Sleep -Seconds 30
    }
    Add-Content -LiteralPath (Join-Path $logDir 'launcher.log') -Value "$(Get-Date -Format s) server exited with $($p.ExitCode) after $([int]((Get-Date) - $started).TotalSeconds) s"
    if (((Get-Date) - $started).TotalSeconds -gt 300) { $delay = 5 } else { $delay = [Math]::Min($delay * 2, 300) }
    # back off after crashes, but start at once when app\current now points at another version
    # (the updater swapped it, or swapped back): a new version gets a fresh start
    $until = (Get-Date).AddSeconds($delay)
    while ((Get-Date) -lt $until) {
        Start-Sleep -Seconds 2
        $nowVersion = (Get-Content -LiteralPath $verFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($nowVersion -and $nowVersion -ne $ranVersion) { $delay = 5; break }
    }
}
'@

$TaskPath = '\Biblica\'

function Register-BiblicaTask([string]$Name, [string]$Exe, [string]$Arguments, [bool]$Enabled, [object[]]$Triggers) {
    $action = New-ScheduledTaskAction -Execute $Exe -Argument $Arguments -WorkingDirectory $InstallRoot
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId "$($env:USERDOMAIN)\$($env:USERNAME)" -LogonType Interactive -RunLevel Limited
    $t = Register-ScheduledTask -TaskName $Name -TaskPath $TaskPath -Action $action -Trigger $Triggers -Settings $settings -Principal $principal -Force
    if (-not $Enabled) { $t | Disable-ScheduledTask | Out-Null }
}

$UpdaterLauncher = @'
# Biblica updater launcher (written by install.ps1, P8.5e). Task Scheduler runs it at logon.
# It runs app\current\tools\release\updater.py watch (a check now, then hourly and when the
# UI button asks) and starts it again if it stops.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$env:Path = (@((Join-Path $root 'bin'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'), (Join-Path $env:USERPROFILE '.local\bin'), [Environment]::GetEnvironmentVariable('Path', 'User'), [Environment]::GetEnvironmentVariable('Path', 'Machine')) | Where-Object { $_ }) -join ';'
$uv = (Get-Command uv.exe -ErrorAction Stop).Source
$env:BIBLICA_INSTALL_ROOT = $root
$env:PYTHONUTF8 = '1'
while ($true) {
    $stamp = Get-Date -Format 'yyyyMMdd'
    $u = Join-Path $root 'app\current\tools\release\updater.py'
    $p = Start-Process -FilePath $uv -ArgumentList @('run', '--quiet', '--script', "`"$u`"", 'watch') -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir "updater-$stamp.out.log") -RedirectStandardError (Join-Path $logDir "updater-$stamp.err.log")
    $p.WaitForExit()
    Add-Content -LiteralPath (Join-Path $logDir 'launcher.log') -Value "$(Get-Date -Format s) updater exited with $($p.ExitCode)"
    Start-Sleep -Seconds 60
}
'@

function Write-InstallConfig {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    $path = Join-Path $InstallRoot 'install.json'
    if (-not $PSCmdlet.ShouldProcess($path, 'write the settings the updater reads (this user only)')) { return }
    $old = @{}
    if (Test-Path -LiteralPath $path) {
        $j = [System.IO.File]::ReadAllText($path, $Utf8) | ConvertFrom-Json
        foreach ($p in $j.PSObject.Properties) { $old[$p.Name] = $p.Value }
    }
    $tp = if ($TestPort) { $TestPort } else { $Port + 1 }
    $cfg = [ordered]@{ port = $Port; test_port = $tp; repo = $Repo; work_hours = $WorkHours; written_at = (Get-Date).ToUniversalTime().ToString('s') + 'Z' }
    $src = if ($DataSource) { $DataSource } elseif ($old.ContainsKey('data_source')) { $old['data_source'] } else { $null }
    if ($src) { $cfg['data_source'] = $src }
    if ($UpdateReleaseDir) { $cfg['release_dir'] = $UpdateReleaseDir }
    if ($TrustedKeyFile) { $cfg['trusted_key'] = $TrustedKeyFile }
    if ($TrustedDataKeyFile) { $cfg['trusted_data_key'] = $TrustedDataKeyFile }
    Write-TextFile $path ($cfg | ConvertTo-Json -Depth 4)
    Set-PrivateAcl $path                          # a share link in data_source is a capability
}

function Install-TaskSet {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([bool]$HaveTunnel, [string]$Cloudflared)
    $runner = Join-Path $InstallRoot 'run-server.ps1'
    if (-not $PSCmdlet.ShouldProcess($runner, 'write the server and updater launchers')) { return }
    Write-TextFile $runner ($Launcher.Replace('__PORT__', "$Port").Replace('__HOURS__', $WorkHours))
    $urunner = Join-Path $InstallRoot 'run-updater.ps1'
    Write-TextFile $urunner $UpdaterLauncher
    if ($NoTasks) { return }
    if (-not $PSCmdlet.ShouldProcess("Task Scheduler $TaskPath", 'register Biblica Server (at logon), Biblica Updater (disabled), Biblica Tunnel')) { return }
    $logon = New-ScheduledTaskTrigger -AtLogOn -User "$($env:USERDOMAIN)\$($env:USERNAME)"
    $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    Register-BiblicaTask 'Biblica Server' $ps "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`"" $true @($logon)
    Register-BiblicaTask 'Biblica Updater' $ps "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$urunner`"" $true @($logon)
    $tray = Join-Path $InstallRoot 'app\current\tools\release\tray\biblica-tray.ps1'
    Register-BiblicaTask 'Biblica Tray' $ps "-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$tray`" -Port $Port" $true @($logon)
    if ($HaveTunnel) {
        Register-BiblicaTask 'Biblica Tunnel' $Cloudflared "tunnel --config `"$(Join-Path $CfDir 'config.yml')`" run" (-not $NoTunnel) @($logon)
    }
    Add-Summary "Task Scheduler: Biblica Server, Biblica Updater và Biblica Tray (khi đăng nhập; tự cập nhật mỗi giờ; biểu tượng cạnh đồng hồ)$(if ($HaveTunnel) { ', Biblica Tunnel (' + $(if (-not $NoTunnel) { 'BẬT' } else { 'tắt' }) + ')' })."
}

function Set-Power {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    if (-not $SetPowerPlan) {
        Add-Summary "Chống ngủ: trong giờ làm việc ($WorkHours, thứ Hai đến thứ Bảy), khi cắm điện, máy không ngủ khi máy chủ đang chạy."
        return
    }
    if ($PSCmdlet.ShouldProcess('power plan', 'never sleep on AC (powercfg)')) {
        & powercfg.exe /change standby-timeout-ac 0
        if ($LASTEXITCODE -ne 0) { Add-Warning 'powercfg không đổi được (cần quyền quản trị?).' }
        else { Add-Summary 'Nguồn điện: không bao giờ ngủ khi cắm điện (powercfg).' }
    }
}

# ------------------------------------------------------------------ 6. start and checks

function Get-Status {
    try { return Invoke-RestMethod -UseBasicParsing -TimeoutSec 5 -Uri "http://127.0.0.1:$Port/api/status" } catch { return $null }
}

function Start-AndCheck {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    if ($NoStart) { return }
    if (-not $PSCmdlet.ShouldProcess("http://127.0.0.1:$Port", 'start the server and check /api/status')) { return }
    $runner = Join-Path $InstallRoot 'run-server.ps1'
    $st = Get-Status
    if ($st) {
        Add-Summary "Máy chủ đã chạy trên cổng $Port (phiên bản $(Get-Prop $st 'app_version')); bản mới chạy sau lần khởi động lại."
    } else {
        $startedByTask = $false
        if (-not $NoTasks) {
            try { Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Server'; $startedByTask = $true } catch { $startedByTask = $false }
        }
        $deadline = (Get-Date).AddSeconds(45)
        while (-not $st -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3; $st = Get-Status }
        $taskRuns = $false
        if ($startedByTask) {
            $tk = Get-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Server' -ErrorAction SilentlyContinue
            $taskRuns = [bool]($tk -and $tk.State -eq 'Running')    # still starting (first uv environment): wait, never a second launcher
        }
        if (-not $st -and -not $taskRuns) {
            if ($startedByTask) { Add-Warning 'Tác vụ đã chạy nhưng máy chủ chưa trả lời; chạy trình khởi động trực tiếp.' }
            $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
            Start-Process -FilePath $ps -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', "`"$runner`"") -WindowStyle Hidden | Out-Null
        }
    }
    $deadline = (Get-Date).AddSeconds($StartTimeoutSec)
    while ((Get-Date) -lt $deadline) {
        $st = Get-Status
        if ($st -and ((Get-Prop $st 'models_ready') -or -not (Get-Prop $st 'index'))) { break }
        Start-Sleep -Seconds 5
    }
    if (-not $st) { throw "the server did not answer on port $Port within $StartTimeoutSec s (logs: $InstallRoot\logs)" }
    Add-Summary "Máy chủ: http://127.0.0.1:$Port, ứng dụng $(Get-Prop $st 'app_version'), dữ liệu $(Get-Prop $st 'data_version'), $(Get-Prop $st 'books') sách, mô hình $(if (Get-Prop $st 'models_ready') { 'sẵn sàng' } else { 'CHƯA sẵn sàng' })."
}

function Invoke-SelfCheck {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Uv)
    if (-not $PSCmdlet.ShouldProcess('server.py --self-check', 'run')) { return }
    $cur = Get-Content -Raw -LiteralPath (Join-Path $InstallRoot 'data\current.json') -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($cur) {
        $env:BIBLICA_DATA = Join-Path (Join-Path $InstallRoot 'data') $cur.path
        $env:HF_HUB_CACHE = Join-Path $env:BIBLICA_DATA 'models\hub'
    }
    $rg = Get-Command rg.exe -ErrorAction SilentlyContinue
    if ($rg) { $env:RG = $rg.Source }
    $env:PYTHONUTF8 = '1'
    $c = Invoke-Capture $Uv @('run', '--quiet', '--script', (Join-Path $InstallRoot 'app\current\tools\webapp\server.py'), '--self-check')
    $ok = $c.Code -eq 0
    $j = $null
    try { $j = ($c.Out -join "`n") | ConvertFrom-Json } catch { $j = $null }
    if ($ok) { Add-Summary 'Tự kiểm tra (--self-check): đạt.' }
    else {
        $miss = if (Get-Prop $j 'missing') { ((Get-Prop $j 'missing') -join ', ') } else { 'xem kết quả ở trên' }
        Add-Warning "Tự kiểm tra (--self-check) chưa đạt: thiếu $miss."
    }
}

# ------------------------------------------------------------------ main

Write-Host "Biblica: cài đặt cho người dùng $env:USERNAME vào $InstallRoot$(if ($IsDryRun) { ' (chạy thử -WhatIf: không thay đổi gì)' })"
if (-not $SkipData -and -not $DataSource) {
    $DataSource = Find-DataSource
    if ($DataSource) { Write-Host "    Thư mục dữ liệu OneDrive: $DataSource" }
    elseif (-not $IsDryRun -and -not (Test-Path -LiteralPath (Join-Path $InstallRoot 'data\current.json'))) {
        throw 'Không tìm thấy thư mục dữ liệu Biblica trong OneDrive. Thêm lối tắt (Add shortcut to My files) cho thư mục được chia sẻ, chờ đồng bộ, hoặc chỉ rõ -DataSource.'
    }
}

$installCode = 1
try {
    $uv = $null; $cloudflared = $null
    Write-Step 'Công cụ (uv, ripgrep, cloudflared)'; Write-InstallProgress 'tools' 'Công cụ (uv, ripgrep, cloudflared)'
    if (-not $SkipTools) {
        $uv = Install-Tool 'uv' 'uv.exe' 'astral-sh.uv'
        Install-Tool 'ripgrep' 'rg.exe' 'BurntSushi.ripgrep.MSVC' | Out-Null
        $cloudflared = Install-Tool 'cloudflared' 'cloudflared.exe' 'Cloudflare.cloudflared'
        if (-not $SkipClaude) { Install-ClaudeCli | Out-Null }
    } else {
        $uv = Find-Tool 'uv.exe'; $cloudflared = Find-Tool 'cloudflared.exe'
    }
    if (-not $uv -and -not $IsDryRun) { throw 'uv is missing' }

    Write-Step 'Ứng dụng (bản phát hành có chữ ký)'; Write-InstallProgress 'app' 'Ứng dụng (bản phát hành có chữ ký)'
    $appVer = Install-App $uv
    if ($appVer) { Add-Summary "Ứng dụng: phiên bản $appVer (chữ ký và sha256 đúng), $InstallRoot\app\current." }

    Write-Step 'Dữ liệu (OneDrive, có chữ ký)'; Write-InstallProgress 'data' 'Dữ liệu (OneDrive, có chữ ký)'
    if (-not $SkipData -and $DataSource) { Sync-Data $uv $(if ($appVer) { $appVer } else { '0.0.0' }) }

    Write-Step 'Cấu hình và tunnel'; Write-InstallProgress 'config' 'Cấu hình và tunnel'
    $handoverDir = $null
    if ($uv) { $handoverDir = Open-Handover $uv }
    if ($handoverDir) { $ConfigFrom = $handoverDir }
    Install-Config
    $haveTunnel = $false
    if ($cloudflared -or $IsDryRun) { $haveTunnel = Install-Tunnel }

    if ($handoverDir -and (Test-Path -LiteralPath $handoverDir)) { Remove-Item -LiteralPath $handoverDir -Recurse -Force }   # the plain copies

    Write-Step 'Tác vụ tự chạy và nguồn điện'; Write-InstallProgress 'tasks' 'Tác vụ tự chạy và nguồn điện'
    Write-InstallConfig
    Install-TaskSet $haveTunnel $cloudflared
    Set-Power
    if (-not $NoTunnel -and $haveTunnel -and -not $NoTasks -and -not $NoStart -and $PSCmdlet.ShouldProcess('Biblica Tunnel', 'start')) {
        Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Tunnel'
        Add-Warning 'Tunnel trên máy này ĐANG CHẠY. Nếu máy Mac vẫn còn phục vụ trang web, hãy báo người quản trị chạy mac_retire.sh ngay (tools/release/cutover.md).'
    }

    Write-Step 'Kiểm tra'; Write-InstallProgress 'checks' 'Kiểm tra'
    Invoke-SelfCheck $uv
    Start-AndCheck
    if (-not $NoTasks -and -not $NoStart -and $PSCmdlet.ShouldProcess('Biblica Updater', 'start')) {
        $ut = Get-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Updater' -ErrorAction SilentlyContinue
        if ($ut -and $ut.State -ne 'Running') {
            try { Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Updater' } catch { Add-Warning 'Chưa chạy được trình cập nhật; nó sẽ chạy ở lần đăng nhập sau.' }
        }
        $tt = Get-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Tray' -ErrorAction SilentlyContinue
        if ($tt -and $tt.State -ne 'Running') {
            try { Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Tray' } catch { Add-Warning 'Chưa hiện được biểu tượng cạnh đồng hồ; nó sẽ hiện ở lần đăng nhập sau.' }
        }
    }

    $installCode = 0
} finally {
    if ($ProgressFile) {
        $txt = (@($Summary | ForEach-Object { "- $_" }) + @($Warnings | ForEach-Object { "! $_" })) -join "`r`n"
        try {
            [System.IO.File]::WriteAllText("$ProgressFile.summary.txt", $txt, (New-Object System.Text.UTF8Encoding $true))
            [System.IO.File]::AppendAllText($ProgressFile, "D|$installCode`r`n", [System.Text.Encoding]::ASCII)
        } catch { Write-Verbose "progress: $_" }
    }
}

Write-Host ''
Write-Host '================ Kết quả cài đặt Biblica ================' -ForegroundColor Green
foreach ($s in $Summary) { Write-Host "  - $s" }
if ($Warnings.Count) {
    Write-Host 'Cần chú ý:' -ForegroundColor Yellow
    foreach ($w in $Warnings) { Write-Host "  ! $w" -ForegroundColor Yellow }
}
if ($IsDryRun) { Write-Host '  (Chạy thử: chưa thay đổi gì trên máy.)' }
Write-Host '==========================================================' -ForegroundColor Green
