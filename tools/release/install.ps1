<#
.SYNOPSIS
  Install or repair the Biblica web app on this Windows PC, for the current user (P8.5d).

.DESCRIPTION
  Run it from PowerShell (no administrator needed):

    powershell -ExecutionPolicy Bypass -File install.ps1 -DataSource "<OneDrive data folder or share link>" -ConfigFrom "<folder from the owner>"

  It is idempotent: run it again to repair or to update. Each step checks what is already there.
  Add -WhatIf to print every action without doing any of them.

  Every run (except -WhatIf) is logged to %LOCALAPPDATA%\Biblica\logs\install-<time>.log, a
  folder made first thing (P8.5l). A failure prints its reason and the fix in plain Vietnamese,
  and with -ProgressFile writes them to <ProgressFile>.summary.txt before the D line, so
  BiblicaSetup.exe shows them. Without -DataSource the data folder is looked for under every
  OneDrive root (OneDriveCommercial, OneDriveConsumer, OneDrive, the OneDrive client's accounts,
  %USERPROFILE%\OneDrive*); when it is missing the message lists what was searched and says
  whether only a personal OneDrive is signed in.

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
  and at the end `D|<exit code>`. The summary goes to <ProgressFile>.summary.txt (UTF-8), written
  before the D line; after a failure its first line is "LỖI: cài đặt chưa xong." and the reason.
.PARAMETER NoPrompt
  Never ask (a hidden run, as BiblicaSetup.exe runs it): without a passphrase the configuration
  bundle is skipped and the existing configuration is kept. Since P8.5l the Setup never asks
  for the passphrase: a new install is local-only (http://127.0.0.1:<port>) with a web.json made
  here, and the owner's bundle is imported later with -ConfigOnly.
.PARAMETER ConfigOnly
  Only import the owner's encrypted configuration bundle (P8.5l, decision 0073): verify, ask or
  read the passphrase, write web.json, chat_about.md and the tunnel, register and start the
  tunnel task (-NoTunnel: registered, off), restart the server so it loads the public host
  names. The tray menu "Nhập cấu hình từ máy Mac…" runs it with -HandoverPassphraseFile, at the
  cutover (tools/release/cutover.md). Nothing else is installed or changed.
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
.PARAMETER HealthHost
  P8.23 server switch (decision 0117): the host name of this machine's own tunnel where only
  /api/version is routed (for example pc-origin.<zone>), checked by /admin before it switches the
  site to this machine. Default: `health_host` of switch.json in the owner's bundle.
.PARAMETER MachineName
  P8.23: this machine's name in /admin (heartbeat). Default: `machine` of switch.json, else pc-server.
.PARAMETER PackagesSource
  P8.21/P8.23: where the updater takes per-book data packages from, written to install.json
  `packages_source`: the synced `Biblica/work/packages` folder or its share link. Default: the value
  already in install.json, else none (the updater then looks for `work/packages` next to a local
  data folder).
.PARAMETER ClaudeVersion
  The Claude Code CLI for "Hỏi Biblica" (P8.5g): `stable` (default), `latest` or an exact
  version, passed to the official installer (https://claude.ai/install.ps1); winget
  (Anthropic.ClaudeCode) is the fallback. Login is the user's own step in the browser
  (tools/release/claude-login.ps1, also in the tray menu); the installer never handles it.
.PARAMETER Python
  The interpreter of every `uv run` here, in the launchers and in the updater (P8.5l): a uv
  Python request, default cpython-3.13-windows-x86_64-none (x64 CPython managed by uv, also on
  Windows on Arm, where torch and sqlite-vec have no win_arm64 wheels). Set as UV_PYTHON with
  UV_PYTHON_PREFERENCE=only-managed, so uv never picks a prerelease or a system Python, and
  UV_NO_BUILD=1 (wheels only: a missing wheel fails at once with uv's reason, never a compile).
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
    [switch]$ConfigOnly,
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
    [string]$HealthHost,
    [string]$MachineName,
    [string]$PackagesSource,
    [switch]$SetPowerPlan,
    [switch]$SkipTools,
    [string]$ClaudeVersion = 'stable',
    [string]$Python = 'cpython-3.13-windows-x86_64-none',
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
# P8.5l: one interpreter for every uv run (children inherit it; the launchers set the same)
$env:UV_PYTHON = $Python
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_NO_BUILD = '1'                       # wheels only: the PC has no compiler, a source build cannot work

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Add-Summary([string]$Text) { $Summary.Add($Text) | Out-Null }
function Add-Warning([string]$Text) { $Warnings.Add($Text) | Out-Null; Write-Warning $Text }

$ProgressWeights = @{ tools = 0; app = 10; data = 25; config = 85; tasks = 90; checks = 93; done = 100 }
function Write-InstallProgress([string]$Step, [string]$Label, [double]$Pct = -1, [double]$Mb = -1) {
    # One ASCII line per event for BiblicaSetup.exe (no-op without -ProgressFile); the exe has
    # its own Vietnamese label per step, $Label is for the console
    $script:CurrentStep = $Step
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

function Invoke-Capture([string]$Exe, [string[]]$Arguments, [switch]$WithStderr, [switch]$SplitStderr) {
    # Native programs write progress to stderr; under ErrorActionPreference=Stop, Windows
    # PowerShell 5.1 would turn that into a terminating error. Returns @{ Out; Err; Code }:
    # -WithStderr mixes stderr into Out, -SplitStderr keeps it apart in Err (for error messages).
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $err = @()
    try {
        if ($WithStderr) { $o = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } }
        elseif ($SplitStderr) {
            $ef = [System.IO.Path]::GetTempFileName()
            try {
                $o = & $Exe @Arguments 2>$ef
                $code = $LASTEXITCODE
                $err = @(Get-Content -LiteralPath $ef -ErrorAction SilentlyContinue | ForEach-Object { "$_" })
            } finally { Remove-Item -LiteralPath $ef -Force -ErrorAction SilentlyContinue }
        }
        else { $o = & $Exe @Arguments 2>$null }
        if (-not $SplitStderr) { $code = $LASTEXITCODE }
    } finally { $ErrorActionPreference = $old }
    return @{ Out = @($o); Err = $err; Code = $code }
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

function Get-GitHubHeader {
    # api.github.com allows 60 unauthenticated requests an hour per IP (a CI runner's IP is
    # shared). BIBLICA_GITHUB_TOKEN is honoured only when set (CI sets it to github.token);
    # a user's PC never needs one.
    $h = @{ 'User-Agent' = 'biblica-installer'; 'Accept' = 'application/vnd.github+json' }
    if ($env:BIBLICA_GITHUB_TOKEN) { $h['Authorization'] = "Bearer $($env:BIBLICA_GITHUB_TOKEN)" }
    return $h
}

function Get-HttpStatus($ErrorRecord) {
    # The HTTP status of a failed Invoke-RestMethod/WebRequest (Windows PowerShell 5.1 and 7), or 0
    $r = $null
    try { $r = $ErrorRecord.Exception.Response } catch { $r = $null }
    if ($r -and $r.PSObject.Properties['StatusCode']) { try { return [int]$r.StatusCode } catch { return 0 } }
    return 0
}

function Invoke-GitHubApi([string]$Uri) {
    # One retry after 5 s when GitHub answers 403 or 429 (rate limit); other errors at once
    for ($try = 1; ; $try++) {
        try { return Invoke-RestMethod -UseBasicParsing -Uri $Uri -Headers (Get-GitHubHeader) -TimeoutSec 30 }
        catch {
            $code = Get-HttpStatus $_
            if ($try -ge 2 -or ($code -ne 403 -and $code -ne 429)) { throw }
            Write-Verbose "GitHub API $code on $Uri; retrying once in 5 s"
            Start-Sleep -Seconds 5
        }
    }
}

function Get-LatestTagFromRedirect([string]$OwnerRepo) {
    # Without the API: https://github.com/<repo>/releases/latest redirects to .../releases/tag/<tag>
    $req = [System.Net.HttpWebRequest]::Create("https://github.com/$OwnerRepo/releases/latest")
    $req.AllowAutoRedirect = $false
    $req.Method = 'HEAD'
    $req.UserAgent = 'biblica-installer'
    $req.Timeout = 30000
    $resp = $null
    try {
        try { $resp = $req.GetResponse() } catch [System.Net.WebException] { $resp = $_.Exception.Response; if (-not $resp) { throw } }
        $loc = $resp.Headers['Location']
    } finally { if ($resp) { $resp.Close() } }
    if ($loc -notmatch '/releases/tag/([^/?#]+)$') { throw "github.com/$OwnerRepo/releases/latest did not redirect to a release tag ($loc)" }
    return [uri]::UnescapeDataString($Matches[1])
}

function Get-ReleaseTag([string]$OwnerRepo, [string]$Want) {
    # The tag to install: $Want (X.Y.Z) as is, or "latest" from the API (token if set, one
    # retry), else from the github.com redirect when the API refuses (403/429: rate limit)
    if ($Want -ne 'latest') { return "v$Want" }
    try { return [string](Invoke-GitHubApi "https://api.github.com/repos/$OwnerRepo/releases/latest").tag_name }
    catch {
        $code = Get-HttpStatus $_
        if ($code -ne 403 -and $code -ne 429) { throw }
        Write-Verbose "GitHub API ${code}: the latest release from the github.com redirect instead"
        return Get-LatestTagFromRedirect $OwnerRepo
    }
}

function Get-GitHubAsset([string]$OwnerRepo, [string]$Pattern) {
    $rel = Invoke-GitHubApi "https://api.github.com/repos/$OwnerRepo/releases/latest"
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
    # P8.5l: the API only names the tag (with a fallback, Get-ReleaseTag); the files come from
    # the release download URLs, which have no API rate limit
    $tag = Get-ReleaseTag $Repo $Version
    $ver = $tag.TrimStart('v')
    $get = {
        param([string]$n)
        $u = "https://github.com/$Repo/releases/download/$tag/$([uri]::EscapeDataString($n))"
        try { Invoke-WebRequest -UseBasicParsing -Uri $u -OutFile (Join-Path $Into $n) -Headers @{ 'User-Agent' = 'biblica-installer' } }
        catch {
            if ((Get-HttpStatus $_) -eq 404) { throw "release $tag has no $n (not signed yet?)" }
            throw
        }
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
        # exit 1: the check ran and refused the release; any other code: uv could not run it
        # (no Python environment), which says nothing about the release (P8.5l)
        if ($r.Code -eq 1) { throw (New-StepError "release $ver REFUSED (uv run exit 1)" $r.Out) }
        if ($r.Code -ne 0) { throw (New-StepError "the release check of $ver could not run (uv run exit $($r.Code))" $r.Out) }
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
    $errLines = @(Get-Content -LiteralPath $errF -ErrorAction SilentlyContinue)
    $errLines | Select-Object -Last 5 | ForEach-Object { Write-Host "    $_" }
    Remove-Item -LiteralPath $outF, $errF -Force -ErrorAction SilentlyContinue
    if ($code -ne 0) { throw (New-StepError "data sync failed, exit $code (the current data, if any, is unchanged)" ($outLines + $errLines)) }
    $r = ($outLines | Where-Object { $_ -match '^\{' } | Select-Object -Last 1) | ConvertFrom-Json
    $what = if (Get-Prop $r 'up_to_date') { 'đã mới nhất' } else { "$(Get-Prop $r 'fetched_shards') phần tải về" }
    Add-Summary "Dữ liệu: phiên bản $(Get-Prop $r 'data_version') ($what)."
}

function Get-OneDriveRoot {
    # Every OneDrive folder of this user, with its kind: 'work' (OneDrive for work or school,
    # where the owner's shared Biblica folder lives), 'personal' or 'unknown'. From the
    # environment (OneDriveCommercial, OneDriveConsumer, OneDrive), the OneDrive client's
    # accounts in the registry (UserFolder of Business1.., Personal) and %USERPROFILE%\OneDrive*.
    param([string]$AccountsKey = 'HKCU:\Software\Microsoft\OneDrive\Accounts')
    $found = New-Object System.Collections.Generic.List[object]
    $add = {
        param([string]$Path, [string]$Kind, [string]$From)
        if (-not $Path) { return }
        $full = $Path.TrimEnd('\', '/')
        $same = @($found | Where-Object { $_.Path -eq $full })
        if ($same.Count) {
            if ($same[0].Kind -eq 'unknown' -and $Kind -ne 'unknown') { $same[0].Kind = $Kind }
            return
        }
        $found.Add([pscustomobject]@{ Path = $full; Kind = $Kind; From = $From; Exists = [bool](Test-Path -LiteralPath $full) }) | Out-Null
    }
    & $add $env:OneDriveCommercial 'work' 'OneDriveCommercial'
    & $add $env:OneDriveConsumer 'personal' 'OneDriveConsumer'
    if ($AccountsKey -and (Test-Path -LiteralPath $AccountsKey -ErrorAction SilentlyContinue)) {
        foreach ($k in @(Get-ChildItem -LiteralPath $AccountsKey -ErrorAction SilentlyContinue)) {
            $folder = Get-Prop (Get-ItemProperty -LiteralPath $k.PSPath -ErrorAction SilentlyContinue) 'UserFolder'
            $kind = if ($k.PSChildName -eq 'Personal') { 'personal' } elseif ($k.PSChildName -like 'Business*') { 'work' } else { 'unknown' }
            & $add $folder $kind "registry $($k.PSChildName)"
        }
    }
    & $add $env:OneDrive 'unknown' 'OneDrive'
    if ($env:USERPROFILE -and (Test-Path -LiteralPath $env:USERPROFILE)) {
        foreach ($d in @(Get-ChildItem -LiteralPath $env:USERPROFILE -Directory -Filter 'OneDrive*' -ErrorAction SilentlyContinue)) {
            $kind = if ($d.Name -like 'OneDrive - *') { 'work' } elseif ($d.Name -eq 'OneDrive') { 'personal' } else { 'unknown' }
            & $add $d.FullName $kind 'USERPROFILE'
        }
    }
    return $found.ToArray()
}

function Find-DataSource {
    # The shared data folder added to OneDrive ("Add shortcut to My files"): a folder holding a
    # Biblica data manifest, at most three levels below a OneDrive root.
    param([object[]]$Roots = @(Get-OneDriveRoot))
    foreach ($r in @($Roots | Where-Object { $_.Exists })) {
        $hits = @(Get-ChildItem -LiteralPath $r.Path -Filter 'manifest.json' -Recurse -Depth 3 -ErrorAction SilentlyContinue)
        foreach ($m in $hits) {
            try {
                $j = [System.IO.File]::ReadAllText($m.FullName, $Utf8) | ConvertFrom-Json
                if ((Get-Prop $j 'kind') -eq 'biblica-data') { return $m.DirectoryName }
            } catch { continue }
        }
    }
    return $null
}

function Find-PartialDataFolder {
    # Folders named Biblica below a OneDrive root that hold no data manifest yet
    # (the shortcut is there but OneDrive has not synced it): named in the error message.
    param([object[]]$Roots)
    $out = @()
    foreach ($r in @($Roots | Where-Object { $_.Exists })) {
        $out += @(Get-ChildItem -LiteralPath $r.Path -Directory -Recurse -Depth 2 -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -eq 'Biblica' } | ForEach-Object { $_.FullName })
    }
    return $out
}

function Get-DataSourceMissingMessage {
    # The reason and the fix, in plain Vietnamese, when no Biblica data folder is found: what was
    # searched, whether only a personal OneDrive is signed in, then step by step what to do.
    param([object[]]$Roots, [string[]]$Partial)
    $kindName = @{ work = 'OneDrive công việc hoặc trường học'; personal = 'OneDrive cá nhân'; unknown = 'OneDrive' }
    $L = New-Object System.Collections.Generic.List[string]
    $L.Add('Không tìm thấy thư mục dữ liệu Biblica trong OneDrive của máy này.')
    $L.Add('Đã tìm trong:')
    if (@($Roots).Count -eq 0) {
        $L.Add('  (không có thư mục OneDrive nào: OneDrive chưa đăng nhập trên máy này)')
    }
    foreach ($r in @($Roots)) {
        $L.Add("  - $($r.Path) ($($kindName[$r.Kind])$(if (-not $r.Exists) { ', thư mục không tồn tại' }))")
    }
    $existing = @(@($Roots) | Where-Object { $_.Exists })
    $work = @($existing | Where-Object { $_.Kind -eq 'work' })
    $start = 1
    if ($existing.Count -gt 0 -and $work.Count -eq 0) {
        $L.Add('Máy này chỉ đăng nhập OneDrive cá nhân. Thư mục dữ liệu Biblica được chia sẻ qua OneDrive công việc hoặc trường học, nên cần đăng nhập thêm tài khoản đã nhận lời mời chia sẻ.')
    } elseif ($existing.Count -eq 0) {
        $L.Add('Chưa có OneDrive nào trên máy này. Cần đăng nhập OneDrive bằng tài khoản công việc hoặc trường học đã nhận lời mời chia sẻ thư mục Biblica.')
    } else {
        $L.Add('OneDrive công việc hoặc trường học đã đăng nhập, nhưng chưa có thư mục Biblica trong đó: làm từ bước 2.')
        $start = 2
    }
    if (@($Partial).Count -gt 0) {
        $L.Add('Đã thấy thư mục Biblica nhưng chưa có dữ liệu (manifest.json); có thể OneDrive đang đồng bộ: chờ xong rồi chạy lại.')
        foreach ($p in @($Partial)) { $L.Add("  - $p") }
    }
    $L.Add('Cách sửa:')
    $steps = @(
        'Bấm biểu tượng đám mây OneDrive cạnh đồng hồ > Cài đặt (bánh răng) > Tài khoản > Thêm tài khoản, rồi đăng nhập bằng tài khoản công việc hoặc trường học đã nhận lời mời chia sẻ thư mục Biblica.',
        'Mở đường liên kết chia sẻ thư mục mà người quản trị đã gửi (email hoặc tin nhắn), đăng nhập cùng tài khoản đó.',
        'Trên thư mục Biblica, bấm "Thêm lối tắt vào Tệp của tôi" (Add shortcut to My files).',
        'Chờ OneDrive đồng bộ xong (biểu tượng đám mây không còn mũi tên xoay).',
        'Chạy lại BiblicaSetup.'
    )
    for ($i = $start; $i -le $steps.Count; $i++) { $L.Add("  $i. $($steps[$i - 1])") }
    $L.Add('Cách khác (người quản trị): chỉ rõ thư mục dữ liệu bằng -DataSource "<thư mục hoặc đường liên kết chia sẻ>" khi chạy install.ps1, hoặc BiblicaSetup.exe /INSTALLARGS="-DataSource ""<thư mục>""".')
    return ($L -join "`r`n")
}

function New-InstallError([string]$Text) {
    # An error whose message is already written for the user (plain Vietnamese, with the fix):
    # Format-InstallFailure shows it as is.
    $ex = New-Object System.Exception $Text
    $ex.Data['biblica_user_message'] = $true
    return $ex
}

function New-StepError([string]$Text, [object[]]$Output) {
    # A technical error with the last lines of the command that failed (uv, datasync, the
    # server): Format-InstallFailure shows them under the reason (P8.5l).
    $ex = New-Object System.Exception $Text
    $lines = @(@($Output) | ForEach-Object { "$_".TrimEnd() } | Where-Object { $_ })
    if ($lines.Count -gt 12) { $lines = $lines[($lines.Count - 12)..($lines.Count - 1)] }
    $ex.Data['biblica_output'] = [string[]]@($lines | ForEach-Object { if ($_.Length -gt 300) { $_.Substring(0, 300) + '…' } else { $_ } })
    return $ex
}

$PythonBuildHint = 'Không cài được thư viện Python cho máy này: không có bản dựng sẵn cho phiên bản Python đang dùng (máy không có trình biên dịch). Tải BiblicaSetup mới nhất (chọn sẵn Python 3.13 x64) rồi chạy lại. Nếu vẫn lỗi, bấm "Sao chép nội dung lỗi" và gửi cho người quản trị.'

$PythonEnvReason = 'Không tạo được môi trường Python cho Biblica trên máy này (lỗi trên máy, không phải lỗi mạng hay lỗi bản phát hành).'
$PythonEnvHints = @(
    @{ Match = 'os error 448|untrusted mount point'; Text = 'Windows chặn liên kết thư mục của Python (os error 448, RedirectionGuard). Tải BiblicaSetup mới nhất (đã sửa lỗi này) rồi chạy lại. Nếu vẫn lỗi, bấm "Sao chép nội dung lỗi" và gửi cho người quản trị.' },
    @{ Match = 'Failed to (create|install|download|find|query|inspect) Python|No interpreter found|Failed to create (the )?virtual environment|python-build-standalone|Python interpreter'; Text = 'Chạy lại BiblicaSetup. Nếu vẫn lỗi, bấm "Sao chép nội dung lỗi" và gửi cho người quản trị.' }
)

function Get-PythonEnvHint([string[]]$Output) {
    # The hint for a failure of uv's Python environment (not the network, not the release), or $null
    $t = ($Output -join "`n")
    foreach ($h in $PythonEnvHints) { if ($t -match $h.Match) { return $h.Text } }
    return $null
}

$StepNames = @{
    start = 'chuẩn bị'; tools = 'cài công cụ'; app = 'tải ứng dụng'; data = 'tải dữ liệu'
    config = 'mở gói cấu hình'; tasks = 'đăng ký tác vụ tự chạy'; checks = 'kiểm tra máy chủ'
}
$StepHints = @{
    start  = 'Chạy lại BiblicaSetup.'
    tools  = 'Cần mạng Internet để tải uv, ripgrep và cloudflared. Kiểm tra kết nối mạng rồi chạy lại BiblicaSetup.'
    app    = 'Không tải hoặc không kiểm tra được bản phát hành Biblica từ GitHub. Kiểm tra kết nối mạng rồi chạy lại BiblicaSetup.'
    data   = 'Không đồng bộ được dữ liệu từ OneDrive. Chờ OneDrive đồng bộ xong, kiểm tra ổ C còn trống khoảng 10 GB, rồi chạy lại BiblicaSetup. Dữ liệu cũ (nếu có) vẫn giữ nguyên.'
    config = 'Không mở được gói cấu hình. Kiểm tra mật khẩu người quản trị gửi (6 nhóm 4 ký tự) rồi chạy lại BiblicaSetup.'
    tasks  = 'Không đăng ký được tác vụ tự chạy. Đăng xuất, đăng nhập lại Windows rồi chạy lại BiblicaSetup.'
    checks = 'Máy chủ Biblica chưa khởi động được. Khởi động lại máy rồi chạy lại BiblicaSetup.'
}

function Format-InstallFailure {
    # The failure as the user reads it in BiblicaSetup's dialog: the reason, what to do, and where
    # the log is. An error made by New-InstallError is shown as is; any other gets the step it
    # stopped at, its technical message and the step's hint.
    param($ErrorRecord, [string]$Step, [string]$LogFile)
    $ex = if ($ErrorRecord -is [System.Management.Automation.ErrorRecord]) { $ErrorRecord.Exception } else { $ErrorRecord }
    $L = New-Object System.Collections.Generic.List[string]
    if ($ex -is [System.Exception] -and $ex.Data.Contains('biblica_user_message')) {
        $L.Add($ex.Message)
    } else {
        $name = if ($Step -and $StepNames.ContainsKey($Step)) { $StepNames[$Step] } else { $StepNames['start'] }
        $hint = if ($Step -and $StepHints.ContainsKey($Step)) { $StepHints[$Step] } else { $StepHints['start'] }
        $msg = if ($ex -is [System.Exception]) { $ex.Message } else { "$ErrorRecord" }
        $out = @(if ($ex -is [System.Exception] -and $ex.Data.Contains('biblica_output')) { $ex.Data['biblica_output'] })
        $L.Add("Cài đặt dừng ở bước: $name.")
        $L.Add("Lý do (kỹ thuật): $msg")
        $envHint = Get-PythonEnvHint $out
        if (($out -join "`n") -match 'link\.exe|maturin|cargo|[Ff]ailed to build|No solution found|no (usable |matching )?wheels|building from source is disabled') { $L.Add($PythonBuildHint) }
        elseif ($envHint) { $L.Add($PythonEnvReason); $L.Add($envHint) }
        if (-not $envHint) { $L.Add($hint) }        # the step's advice (network, OneDrive...) is wrong for a local Python error
        if ($out.Count) {
            $L.Add('Các dòng cuối của lệnh bị lỗi:')
            foreach ($o in $out) { $L.Add("    $o") }
        }
    }
    if ($LogFile) { $L.Add("Nếu vẫn lỗi, gửi tệp nhật ký này cho người quản trị: $LogFile") }
    return ($L -join "`r`n")
}

function Format-SummaryText {
    # <ProgressFile>.summary.txt: the failure first (if any), then what was done and the warnings
    param([string[]]$Done, [string[]]$Warn, [string]$Failure, [string]$LogFile)
    $L = New-Object System.Collections.Generic.List[string]
    if ($Failure) {
        $L.Add('LỖI: cài đặt chưa xong.')
        foreach ($x in ($Failure -split "`r?`n")) { $L.Add($x) }
        $L.Add('')
    }
    foreach ($x in @($Done)) { if ($x) { $L.Add("- $x") } }
    foreach ($x in @($Warn)) { if ($x) { $L.Add("! $x") } }
    if ($LogFile -and -not $Failure) { $L.Add("Nhật ký: $LogFile") }
    return ($L -join "`r`n")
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

# P8.23 (decision 0117): the Mac <-> PC server switch. switch.json (in the owner's bundle, then kept in $ConfigDir)
# names this machine in /admin, its health host (the tunnel routes only /api/version there) and the heartbeat URL;
# heartbeat.secret is the admin Worker's HEARTBEAT_SECRET. Both optional: without them nothing changes.
function Get-SwitchConfig {
    $s = @{}
    foreach ($src in @((Join-Path $ConfigDir 'switch.json'), $(if ($ConfigFrom) { Join-Path $ConfigFrom 'switch.json' }))) {
        if ($src -and (Test-Path -LiteralPath $src)) {
            $j = [System.IO.File]::ReadAllText($src, $Utf8) | ConvertFrom-Json
            foreach ($p in $j.PSObject.Properties) { if ($p.Value) { $s[$p.Name] = ([string]$p.Value).Trim() } }
        }
    }
    if ($HealthHost) { $s['health_host'] = $HealthHost.Trim().ToLowerInvariant() }
    if ($MachineName) { $s['machine'] = $MachineName.Trim().ToLowerInvariant() }
    if ($s['health_host'] -and $s['health_host'] -cnotmatch '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') { throw "switch.json: health_host is not a host name" }
    if ($s['machine'] -and $s['machine'] -cnotmatch '^[a-z0-9][a-z0-9._-]{0,39}$') { throw 'switch.json: machine: 1-40 characters a-z 0-9 . _ -' }
    if ($s['heartbeat_url'] -and $s['heartbeat_url'] -cnotmatch '^https://[a-z0-9.-]+/admin/api/heartbeat$') { throw 'switch.json: heartbeat_url must be https://<public_host>/admin/api/heartbeat' }
    return $s
}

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
    foreach ($r in @(Get-OneDriveRoot | Where-Object { $_.Exists } | ForEach-Object { $_.Path })) {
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
        # the normal Setup (P8.5l): no passphrase asked; the bundle is imported at the cutover
        Write-Verbose "configuration bundle $(Format-Link $src) not imported (no passphrase)"
        return $null
    }
    if (-not $src) {
        Write-Verbose 'no configuration bundle (Biblica\handover) in OneDrive'
        return $null
    }
    if (-not $PSCmdlet.ShouldProcess((Format-Link $src), 'verify the owner''s signed configuration bundle, ask its passphrase, decrypt it')) { return $null }
    $py = Join-Path $InstallRoot 'app\current\tools\release\handover.py'
    $pub = if ($TrustedKeyFile) { $TrustedKeyFile } else { Join-Path $InstallRoot 'app\current\tools\release\signing.pub.pem' }
    $v = Invoke-Capture $Uv @('run', '--quiet', '--script', $py, 'verify', $src, '--pubkey', $pub) -WithStderr
    if ($v.Code -ne 0) { throw (New-StepError "the configuration bundle is REFUSED (uv run exit $($v.Code))" $v.Out) }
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
            if ($HandoverPassphrase -or $msg -notmatch 'wrong passphrase|24 letters') { throw (New-StepError "the configuration bundle could not be opened (exit $($r.Code))" $r.Out) }
            Write-Warning "Mật khẩu không đúng (lần $try/3)."
        }
        throw 'wrong passphrase three times'
    } catch {
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }   # no plain copy left behind
        throw
    }
}

function New-RandomKey {
    # 32 random bytes, base64url without padding (43 characters), like secrets.token_urlsafe(32)
    $b = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($b) } finally { $rng.Dispose() }
    return ([Convert]::ToBase64String($b).TrimEnd('=').Replace('+', '-').Replace('/', '_'))
}

function Get-LocalOnlyNotice {
    return "Trang web Biblica hiện chỉ dùng trên máy này (http://127.0.0.1:$Port). Trang công khai chỉ bật khi chuyển máy chủ: lúc đó người quản trị nhập cấu hình từ máy Mac (chuột phải biểu tượng B cạnh đồng hồ > Nhập cấu hình từ máy Mac…)."
}

function Get-InstalledDataSource {
    # data_source of install.json (a local folder only), to find the bundle next to the data
    try {
        $j = [System.IO.File]::ReadAllText((Join-Path $InstallRoot 'install.json'), $Utf8) | ConvertFrom-Json
        $d = Get-Prop $j 'data_source'
        if ($d -and $d -notmatch '^https?://') { return [string]$d }
    } catch { Write-Verbose "install.json: $_" }
    return $null
}

function Restart-BiblicaServer {
    # The launcher starts server.py again when it exits: stop only the live server on $Port
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    if (-not $PSCmdlet.ShouldProcess("server.py on port $Port", 'restart (the launcher starts it again)')) { return }
    $procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine -like "*server.py*" -and $_.CommandLine -like "*--port $Port*" -and $_.CommandLine -like "*$InstallRoot*" })
    # Stop-Process, not taskkill: under ErrorActionPreference=Stop, Windows PowerShell 5.1 turns
    # taskkill's "process not found" on stderr into a terminating error (the uv parent and its
    # python child both match, and killing one can end the other first)
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    if (-not $procs.Count -and -not $NoTasks) {
        try { Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Server' } catch { Write-Verbose "start: $_" }
    }
}

function Invoke-ConfigImport {
    # -ConfigOnly (P8.5l, decision 0073): the owner's bundle, nothing else
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    if (-not $DataSource) { $script:DataSource = Get-InstalledDataSource }
    Write-Step 'Nhập cấu hình từ máy Mac'; Write-InstallProgress 'config' 'Nhập cấu hình từ máy Mac'
    $uv = Find-Tool 'uv.exe'; $cf = Find-Tool 'cloudflared.exe'
    if (-not $uv) { throw (New-InstallError 'Biblica chưa được cài trên máy này (không thấy uv). Chạy BiblicaSetup trước, rồi mới nhập cấu hình.') }
    if ($ConfigFrom) { $dir = $null }
    else {
        $src = if ($Handover) { $Handover } else { Find-Handover }
        if (-not $src) {
            throw (New-InstallError "Không tìm thấy gói cấu hình (Biblica\handover\biblica-handover.json) trong OneDrive.`r`nCách sửa: trên máy Mac, người quản trị chạy tools/release/pc_handover.sh; chờ OneDrive trên máy này đồng bộ xong, rồi nhập lại.")
        }
        if ($NoPrompt -and -not $HandoverPassphrase -and -not $HandoverPassphraseFile) {
            throw (New-InstallError 'Chưa có mật khẩu của gói cấu hình. Nhập lại và gõ mật khẩu người quản trị gửi (6 nhóm 4 ký tự).')
        }
        $dir = Open-Handover $uv
        if ($dir) { $script:ConfigFrom = $dir }
    }
    try {
        Install-Config
        $haveTunnel = $false
        if ($cf -or $IsDryRun) { $haveTunnel = Install-Tunnel }
    } finally {
        if ($dir -and (Test-Path -LiteralPath $dir)) { Remove-Item -LiteralPath $dir -Recurse -Force }   # the plain copies
    }
    if ($haveTunnel -and -not $NoTasks -and $PSCmdlet.ShouldProcess('Biblica Tunnel', 'register' + $(if (-not $NoTunnel) { ' and start' }))) {
        $logon = New-ScheduledTaskTrigger -AtLogOn -User "$($env:USERDOMAIN)\$($env:USERNAME)"
        Register-BiblicaTask 'Biblica Tunnel' $cf "tunnel --config `"$(Join-Path $CfDir 'config.yml')`" run" (-not $NoTunnel) @($logon)
        if (-not $NoTunnel) {
            Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Tunnel'
            Add-TunnelNotice
        } else { Add-Summary 'Tunnel: đã đăng ký, đang tắt (-NoTunnel).' }
    }
    Install-Heartbeat
    if (-not $NoStart) { Restart-BiblicaServer }
    Add-Summary 'Đã nhập cấu hình từ máy Mac; máy chủ khởi động lại để dùng cấu hình mới.'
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
    $sw = Get-SwitchConfig
    if ($sw['health_host']) {
        # P8.23: the server answers a request that came through the tunnel only for a host it knows (server.py
        # classify); the health host goes last, so the first public host stays the site's
        $cfg['public_hosts'] = [string[]]@(@(@($cfg['public_hosts']) + $sw['health_host']) | Where-Object { $_ } | Select-Object -Unique)
    }
    # P8.23: keep switch.json and the heartbeat secret from the bundle (the bundle's plain copies are deleted after this)
    if ($sw.Count) {
        $swPath = Join-Path $ConfigDir 'switch.json'
        Write-TextFile $swPath (([pscustomobject]$sw) | ConvertTo-Json)
        Set-PrivateAcl $swPath
    }
    $hbSrc = if ($ConfigFrom) { Join-Path $ConfigFrom 'heartbeat.secret' } else { $null }
    if ($hbSrc -and (Test-Path -LiteralPath $hbSrc)) {
        $hbDst = Join-Path $ConfigDir 'admin-worker-heartbeat.secret'
        Copy-Item -LiteralPath $hbSrc -Destination $hbDst -Force
        Set-PrivateAcl $hbDst
    }
    if (-not ($cfg.ContainsKey('web_token') -and $cfg['web_token'])) {
        # P8.5l: a web.json made here when there is no bundle: a random key of its own (43
        # characters, the server's minimum is 32), used only if the key gate is turned on later
        $cfg['web_token'] = New-RandomKey
    }
    Write-TextFile $webPath ($cfg | ConvertTo-Json -Depth 5)
    Set-PrivateAcl $webPath
    $about = if ($ChatAbout) { $ChatAbout } elseif ($ConfigFrom) { Join-Path $ConfigFrom 'chat_about.md' } else { $null }
    $aboutDst = Join-Path $ConfigDir 'chat_about.md'
    if ($about -and (Test-Path -LiteralPath $about)) {
        Copy-Item -LiteralPath $about -Destination $aboutDst -Force
        Set-PrivateAcl $aboutDst
    } elseif (-not (Test-Path -LiteralPath $aboutDst)) {
        Write-Verbose 'chat_about.md: none, the assistant uses its neutral introduction'
    }
    $hasLink = [bool]($cfg.ContainsKey('pdf_source_link') -and $cfg['pdf_source_link'])
    Add-Summary ("Cấu hình: $webPath" + $(if ($hasLink) { ' (có đường dẫn thư mục PDF)' } else { ' (chưa có đường dẫn thư mục PDF: đặt trong trang Cài đặt nếu cần)' }))
    if (-not (@($cfg['public_hosts']) | Where-Object { $_ })) { Add-Summary (Get-LocalOnlyNotice) }
}

function Add-TunnelNotice {
    # P8.23: a tunnel of its own (switch.json with a health host) only takes the site when /admin switches the DNS
    if ((Get-SwitchConfig)['health_host']) {
        Add-Summary 'Tunnel riêng của máy này đang chạy (dự phòng). Site chỉ chuyển sang máy này khi quản trị viên bấm "Chuyển máy chủ" trong /admin.'
    } else {
        Add-Warning 'Tunnel trên máy này ĐANG CHẠY. Nếu máy Mac vẫn còn phục vụ trang web, hãy báo người quản trị chạy mac_retire.sh ngay (tools/release/cutover.md).'
    }
}

function Install-Tunnel {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    $src = if ($ConfigFrom) { Join-Path $ConfigFrom 'tunnel' } else { $null }
    if (-not $src) { Write-Verbose 'no tunnel configuration (local-only)'; return $false }
    if (-not (Test-Path -LiteralPath (Join-Path $src 'config.yml'))) {
        Add-Warning 'Gói cấu hình không có tunnel (tunnel\config.yml): bỏ qua tunnel.'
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
    # P8.23: metrics on a fixed local port (the heartbeat reads /ready there), and the health host routes only
    # /api/version, so /admin can check this machine through its own tunnel before it switches the site here
    $hh = (Get-SwitchConfig)['health_host']
    $lines = @('# Biblica tunnel connector (written by install.ps1, P8.5d; P8.23 metrics and health host)', "tunnel: $tunnel", "credentials-file: $credDst", 'no-autoupdate: true', 'metrics: 127.0.0.1:20241', 'ingress:')
    foreach ($h in $hosts) { if ($h -eq $hh) { continue }; $lines += "  - hostname: $h"; $lines += "    service: http://127.0.0.1:$Port" }
    if ($hh) { $lines += "  - hostname: $hh"; $lines += '    path: "^/api/version$"'; $lines += "    service: http://127.0.0.1:$Port" }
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
$env:UV_PYTHON = '__PYTHON__'; $env:UV_PYTHON_PREFERENCE = 'only-managed'; $env:UV_NO_BUILD = '1'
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
$env:UV_PYTHON = '__PYTHON__'; $env:UV_PYTHON_PREFERENCE = 'only-managed'; $env:UV_NO_BUILD = '1'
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
    $pkg = if ($PackagesSource) { $PackagesSource.Trim() } elseif ($old.ContainsKey('packages_source')) { $old['packages_source'] } else { $null }
    if ($pkg) { $cfg['packages_source'] = $pkg }
    if ($UpdateReleaseDir) { $cfg['release_dir'] = $UpdateReleaseDir }
    if ($TrustedKeyFile) { $cfg['trusted_key'] = $TrustedKeyFile }
    if ($TrustedDataKeyFile) { $cfg['trusted_data_key'] = $TrustedDataKeyFile }
    Write-TextFile $path ($cfg | ConvertTo-Json -Depth 4)
    Set-PrivateAcl $path                          # a share link in data_source is a capability
}

$HeartbeatLauncher = @'
# Biblica heartbeat launcher (written by install.ps1, P8.23). Task Scheduler runs it at logon.
# It runs app\current\tools\admin-worker\heartbeat.py --loop 60: this machine's heartbeat to the always-on
# /admin, with its own tunnel for the Mac <-> PC switch (decision 0117), and starts it again if it stops.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$env:Path = (@((Join-Path $root 'bin'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'), (Join-Path $env:USERPROFILE '.local\bin'), [Environment]::GetEnvironmentVariable('Path', 'User'), [Environment]::GetEnvironmentVariable('Path', 'Machine')) | Where-Object { $_ }) -join ';'
$env:UV_PYTHON = '__PYTHON__'; $env:UV_PYTHON_PREFERENCE = 'only-managed'; $env:UV_NO_BUILD = '1'
$uv = (Get-Command uv.exe -ErrorAction Stop).Source
$env:PYTHONUTF8 = '1'
$cfg = Join-Path $env:USERPROFILE '.config\biblica'
$tunnelCfg = Join-Path $env:USERPROFILE '.cloudflared\config.yml'
while ($true) {
    $stamp = Get-Date -Format 'yyyyMMdd'
    $hb = Join-Path $root 'app\current\tools\admin-worker\heartbeat.py'
    $a = @('run', '--quiet', '--script', "`"$hb`"", '--loop', '60', '--machine', '__MACHINE__', '--kind', 'server', '--url', '__URL__',
        '--secret-file', "`"$(Join-Path $cfg 'admin-worker-heartbeat.secret')`"", '--version-from', 'http://127.0.0.1:__PORT__/api/version',
        '--admins-config-dir', "`"$cfg`"", '--tunnel-config', "`"$tunnelCfg`"", '--tunnel-ready-url', 'http://127.0.0.1:20241/ready'__HEALTH__)
    $p = Start-Process -FilePath $uv -ArgumentList $a -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir "heartbeat-$stamp.out.log") -RedirectStandardError (Join-Path $logDir "heartbeat-$stamp.err.log")
    $p.WaitForExit()
    Add-Content -LiteralPath (Join-Path $logDir 'launcher.log') -Value "$(Get-Date -Format s) heartbeat exited with $($p.ExitCode)"
    Start-Sleep -Seconds 60
}
'@

function Install-Heartbeat {
    # P8.23 (decision 0117): the task "Biblica Heartbeat", when the owner's bundle brought the heartbeat secret.
    # The URL: switch.json heartbeat_url, else https://<first public host>/admin/api/heartbeat.
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    $secret = Join-Path $ConfigDir 'admin-worker-heartbeat.secret'
    if (-not (Test-Path -LiteralPath $secret)) { Write-Verbose 'no heartbeat secret: no heartbeat task'; return }
    $sw = Get-SwitchConfig
    $url = $sw['heartbeat_url']
    if (-not $url) {
        $webPath = Join-Path $ConfigDir 'web.json'
        $first = if (Test-Path -LiteralPath $webPath) { @(([System.IO.File]::ReadAllText($webPath, $Utf8) | ConvertFrom-Json).public_hosts) | Select-Object -First 1 } else { $null }
        if ($first -and ([string]$first).ToLowerInvariant() -cmatch '^[a-z0-9.-]+$') { $url = "https://$(([string]$first).ToLowerInvariant())/admin/api/heartbeat" }
    }
    if (-not $url) { Add-Warning 'Heartbeat: chưa bật (không biết địa chỉ trang, cần public_hosts trong web.json).'; return }
    $machine = if ($sw['machine']) { $sw['machine'] } else { 'pc-server' }
    $health = if ($sw['health_host']) { ", '--health-url', 'https://$($sw['health_host'])/api/version'" } else { '' }
    $runner = Join-Path $InstallRoot 'run-heartbeat.ps1'
    if (-not $PSCmdlet.ShouldProcess($runner, 'write the heartbeat launcher and register Biblica Heartbeat')) { return }
    Write-TextFile $runner ($HeartbeatLauncher.Replace('__PYTHON__', $Python).Replace('__PORT__', "$Port").Replace('__MACHINE__', $machine).Replace('__URL__', $url).Replace('__HEALTH__', $health))
    if ($NoTasks) { return }
    $logon = New-ScheduledTaskTrigger -AtLogOn -User "$($env:USERDOMAIN)\$($env:USERNAME)"
    $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    Register-BiblicaTask 'Biblica Heartbeat' $ps "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`"" $true @($logon)
    if (-not $NoStart) { Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Heartbeat' }
    Add-Summary "Heartbeat: máy $machine báo về trang /admin mỗi phút$(if ($sw['health_host']) { ', kèm tunnel riêng (chuyển máy chủ được từ /admin)' })."
}

function Install-TaskSet {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([bool]$HaveTunnel, [string]$Cloudflared)
    $runner = Join-Path $InstallRoot 'run-server.ps1'
    if (-not $PSCmdlet.ShouldProcess($runner, 'write the server and updater launchers')) { return }
    Write-TextFile $runner ($Launcher.Replace('__PORT__', "$Port").Replace('__HOURS__', $WorkHours).Replace('__PYTHON__', $Python))
    $urunner = Join-Path $InstallRoot 'run-updater.ps1'
    Write-TextFile $urunner $UpdaterLauncher.Replace('__PYTHON__', $Python)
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

# ------------------------------------------------------------------ 5b. shortcuts (P8.5l)

$ShortcutNames = [ordered]@{
    open    = 'Biblica'
    claude  = "Đăng nhập Claude"
    import  = "Nhập cấu hình từ máy Mac"
    update  = "Kiểm tra cập nhật"
    logs    = "Mở thư mục nhật ký"
    remove  = "Gỡ cài đặt"
}

function New-BiblicaIconFile([string]$Path) {
    # The app icon (a green round "B", as the tray draws it) as a .ico with PNG images
    # (16 to 256 px; Windows Vista and later read PNG inside .ico), drawn here: no icon file in
    # the release. Shortcuts point at it, so the Desktop "Biblica" is not the browser's icon.
    Add-Type -AssemblyName System.Drawing
    $sizes = @(16, 24, 32, 48, 256)
    $pngs = foreach ($n in $sizes) {
        $bmp = New-Object System.Drawing.Bitmap $n, $n
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.SmoothingMode = 'AntiAlias'; $g.TextRenderingHint = 'AntiAliasGridFit'
        $g.Clear([System.Drawing.Color]::Transparent)
        $g.FillEllipse((New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#2E7D32'))), 0, 0, ($n - 1), ($n - 1))
        $f = New-Object System.Drawing.Font('Segoe UI', [single]($n * 0.47), [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
        $sf = New-Object System.Drawing.StringFormat
        $sf.Alignment = 'Center'; $sf.LineAlignment = 'Center'
        $g.DrawString('B', $f, [System.Drawing.Brushes]::White, (New-Object System.Drawing.RectangleF(0, ($n * 0.03), $n, $n)), $sf)
        $g.Dispose()
        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose()
        , $ms.ToArray()
    }
    $out = New-Object System.IO.MemoryStream
    $w = New-Object System.IO.BinaryWriter $out
    $w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$sizes.Count)     # ICONDIR
    $offset = 6 + 16 * $sizes.Count
    for ($i = 0; $i -lt $sizes.Count; $i++) {                                       # ICONDIRENTRY
        $d = if ($sizes[$i] -ge 256) { 0 } else { $sizes[$i] }
        $w.Write([byte]$d); $w.Write([byte]$d); $w.Write([byte]0); $w.Write([byte]0)
        $w.Write([uint16]1); $w.Write([uint16]32)
        $w.Write([uint32]$pngs[$i].Length); $w.Write([uint32]$offset)
        $offset += $pngs[$i].Length
    }
    foreach ($b in $pngs) { $w.Write($b) }
    $w.Flush()
    [System.IO.File]::WriteAllBytes($Path, $out.ToArray())
    $w.Dispose()
}

function Write-UrlShortcut([string]$Path, [string]$Url, [string]$Icon) {
    # An Internet shortcut opens in the default browser; IconFile gives it the app icon.
    # INI files are ANSI unless they carry a UTF-16 BOM: UTF-16 when a path is not ASCII.
    $txt = "[InternetShortcut]`r`nURL=$Url`r`nIconFile=$Icon`r`nIconIndex=0`r`n"
    $enc = if ($txt -match '[^\x00-\x7F]') { [System.Text.Encoding]::Unicode } else { [System.Text.Encoding]::ASCII }
    [System.IO.File]::WriteAllText($Path, $txt, $enc)
}

function Write-LnkShortcut([string]$Path, [string]$Target, [string]$Arguments, [string]$Icon, [string]$Description) {
    # WScript.Shell saves only to a path in the ANSI code page ("Đăng nhập Claude.lnk" fails
    # with FileNotFoundException): save under an ASCII name, then rename
    $tmp = Join-Path (Split-Path -Parent $Path) ("biblica-" + [guid]::NewGuid().ToString('N') + '.lnk')
    $sh = New-Object -ComObject WScript.Shell
    $l = $sh.CreateShortcut($tmp)
    $l.TargetPath = $Target
    $l.Arguments = $Arguments
    $l.WorkingDirectory = $InstallRoot
    $l.IconLocation = "$Icon,0"
    $l.Description = $Description
    if ($Target -like '*powershell.exe') { $l.WindowStyle = 7 }                    # minimised
    $l.Save()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($sh)
    Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    Move-Item -LiteralPath $tmp -Destination $Path
}

function Find-EdgePath {
    # P8.5z: msedge.exe for the "Biblica" shortcut (Edge --app: its own window, no address bar).
    # $null when none exists. Same logic as Find-EdgePath in tray\TrayState.psm1.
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

function Write-OpenShortcut([string]$Dir, [string]$Name, [string]$Url, [string]$Icon, [string]$Edge) {
    # P8.5z: "Biblica" opens in its own Edge window (a .lnk to msedge.exe --app=<url>). Without
    # Edge, or if that .lnk cannot be written, it is the Internet shortcut of P8.5l (default
    # browser), so the install never fails here. One of the two is left, never both. The locals
    # are $lnkPath and $urlPath: PowerShell names ignore case, so $url would overwrite $Url.
    $lnkPath = Join-Path $Dir "$Name.lnk"
    $urlPath = Join-Path $Dir "$Name.url"
    if ($Edge) {
        try {
            Write-LnkShortcut $lnkPath $Edge "--app=$Url" $Icon 'Biblica'
            if (Test-Path -LiteralPath $lnkPath) {
                Remove-Item -LiteralPath $urlPath -Force -ErrorAction SilentlyContinue
                return 'app'
            }
        } catch { $null = $_ }
    }
    Write-UrlShortcut $urlPath $Url $Icon
    Remove-Item -LiteralPath $lnkPath -Force -ErrorAction SilentlyContinue
    return 'browser'
}

function Install-BiblicaShortcut {
    # Start menu > Biblica (open, Claude login, config import, update check, logs, uninstall)
    # and Desktop "Biblica", all with the app icon. Re-running repairs them. BiblicaSetup's
    # own [Icons] entry makes "Gỡ cài đặt" point at its uninstaller; without the Setup it runs
    # uninstall.ps1.
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$StartMenu = (Join-Path ([Environment]::GetFolderPath('Programs')) 'Biblica'),
        [string]$Desktop = [Environment]::GetFolderPath('Desktop'))
    if (-not $PSCmdlet.ShouldProcess($StartMenu, 'write the Start menu and Desktop shortcuts')) { return }
    $ico = Join-Path $InstallRoot 'biblica.ico'
    New-BiblicaIconFile $ico
    New-Item -ItemType Directory -Path $StartMenu -Force | Out-Null
    $rel = Join-Path $InstallRoot 'app\current\tools\release'
    $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $tray = Join-Path $rel 'tray\biblica-tray.ps1'
    $url = "http://127.0.0.1:$Port/"
    $n = $ShortcutNames
    $edge = Find-EdgePath
    $how = Write-OpenShortcut $StartMenu $n.open $url $ico $edge
    if ($Desktop) { $how = Write-OpenShortcut $Desktop $n.open $url $ico $edge }
    Write-LnkShortcut (Join-Path $StartMenu "$($n.claude).lnk") $ps "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $rel 'claude-login.ps1')`"" $ico 'Claude login for the Ask Biblica assistant'
    Write-LnkShortcut (Join-Path $StartMenu "$($n.import).lnk") $ps "-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$tray`" -Port $Port -Action import" $ico 'Import the configuration bundle from the Mac (cutover only)'
    Write-LnkShortcut (Join-Path $StartMenu "$($n.update).lnk") $ps "-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$tray`" -Port $Port -Action update" $ico 'Check for Biblica updates now'
    Write-LnkShortcut (Join-Path $StartMenu "$($n.logs).lnk") (Join-Path $env:SystemRoot 'explorer.exe') "`"$(Join-Path $InstallRoot 'logs')`"" $ico 'Open the Biblica log folder'
    $unins = Get-ChildItem -LiteralPath (Join-Path $InstallRoot 'setup') -Filter 'unins*.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    $removeLnk = Join-Path $StartMenu "$($n.remove).lnk"
    if ($unins) { Write-LnkShortcut $removeLnk $unins.FullName '' $ico 'Uninstall Biblica' }
    elseif (-not (Test-Path -LiteralPath $removeLnk)) {
        Write-LnkShortcut $removeLnk $ps "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $rel 'uninstall.ps1')`"" $ico 'Uninstall Biblica'
    }
    # the single Start menu entry and its Edge icon of earlier versions
    Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('Programs')) 'Biblica.url') -Force -ErrorAction SilentlyContinue
    Add-Summary "Lối tắt: Biblica trên Desktop và trong Start > Biblica ($(@($n.Values) -join ', '))."
    if ($how -eq 'browser') { Add-Summary 'Biblica mở trong trình duyệt mặc định (không tìm thấy Microsoft Edge để mở cửa sổ riêng).' }
}

# ------------------------------------------------------------------ 6. start and checks

function Get-Status {
    # P8.5l: a plain .NET request, not Invoke-RestMethod: while the server starts, every failed
    # poll of the cmdlet left a "PS>TerminatingError(Invoke-RestMethod)" line in the transcript,
    # even inside try/catch. A failed or not-yet-ready poll is $null, quietly.
    param([int]$TimeoutSec = 5)
    $resp = $null
    try {
        $req = [System.Net.WebRequest]::Create("http://127.0.0.1:$Port/api/status")
        $req.Timeout = $TimeoutSec * 1000
        $req.ReadWriteTimeout = $TimeoutSec * 1000
        $req.Proxy = $null
        $resp = $req.GetResponse()
        $rd = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
        $body = $rd.ReadToEnd()
        $rd.Close()
        return ($body | ConvertFrom-Json)
    } catch {
        return $null
    } finally {
        if ($resp) { $resp.Close() }
    }
}

function Format-LibraryCount($St) {
    # P8.5l: the same count the sidebar shows ("544 sách"), with what it is made of, so it
    # matches the server log and the Mac's numbers
    $b = Get-Prop $St 'books'
    $pdf = Get-Prop $St 'books_pdf'
    $bt = Get-Prop $St 'bible_text_files'
    $files = Get-Prop $St 'files'
    if ($null -eq $pdf -or $null -eq $files) { return "$b sách bình giải" }    # an older server
    return "$b sách bình giải ($pdf từ PDF, có trang đọc), $bt tệp bản văn Kinh Thánh; $files tệp thư viện"
}

function Start-AndCheck {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    if ($NoStart) { return }
    if (-not $PSCmdlet.ShouldProcess("http://127.0.0.1:$Port", 'start the server and check /api/status')) { return }
    $runner = Join-Path $InstallRoot 'run-server.ps1'
    $waitStart = Get-Date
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
    $waited = [int]((Get-Date) - $waitStart).TotalSeconds
    Write-Host ("Server check: {0} after {1} s on port {2}." -f $(if (-not $st) { 'no answer' } elseif (Get-Prop $st 'models_ready') { 'models ready' } else { 'answering, models not ready' }), $waited, $Port)
    if (-not $st) {
        $errLog = Get-ChildItem -LiteralPath (Join-Path $InstallRoot 'logs') -Filter 'server-*.err.log' -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime | Select-Object -Last 1
        $tail = if ($errLog) { @(Get-Content -LiteralPath $errLog.FullName -Tail 40 -ErrorAction SilentlyContinue) } else { @() }
        throw (New-StepError "the server did not answer on port $Port within $StartTimeoutSec s (logs: $InstallRoot\logs)" $tail)
    }
    Add-Summary "Máy chủ: http://127.0.0.1:$Port, ứng dụng $(Get-Prop $st 'app_version'), dữ liệu $(Get-Prop $st 'data_version'), $(Format-LibraryCount $st), mô hình $(if (Get-Prop $st 'models_ready') { 'sẵn sàng' } else { 'CHƯA sẵn sàng' })."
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
    $c = Invoke-Capture $Uv @('run', '--quiet', '--script', (Join-Path $InstallRoot 'app\current\tools\webapp\server.py'), '--self-check') -SplitStderr
    $ok = $c.Code -eq 0
    $j = $null
    try { $j = ($c.Out -join "`n") | ConvertFrom-Json } catch { $j = $null }
    # no JSON at all: the server's Python environment could not be built (P8.5l). Stop here with
    # uv's own last lines, rather than waiting for a server that cannot start.
    if (-not $ok -and -not $j) { throw (New-StepError "server.py --self-check could not run (uv run exit $($c.Code))" ($c.Out + $c.Err)) }
    if ($ok) { Add-Summary 'Tự kiểm tra (--self-check): đạt.' }
    else {
        $miss = if (Get-Prop $j 'missing') { ((Get-Prop $j 'missing') -join ', ') } else { 'xem kết quả ở trên' }
        Add-Warning "Tự kiểm tra (--self-check) chưa đạt: thiếu $miss."
    }
}

# ------------------------------------------------------------------ main

# Every run that changes something is logged to $InstallRoot\logs\install-<time>.log, created
# first thing, so a failure always leaves a log next to the reason BiblicaSetup.exe shows.
$CurrentStep = 'start'
$LogFile = $null
if (-not $IsDryRun) {
    try {
        $logDir = Join-Path $InstallRoot 'logs'
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        $LogFile = Join-Path $logDir ('install-{0}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
        Start-Transcript -LiteralPath $LogFile -Append | Out-Null
    } catch { $LogFile = $null; Write-Verbose "log: $_" }
}

$installCode = 1
$Failure = $null
try {
    Write-Host "Biblica: cài đặt cho người dùng $env:USERNAME vào $InstallRoot$(if ($IsDryRun) { ' (chạy thử -WhatIf: không thay đổi gì)' })"
    if (-not $SkipData -and -not $DataSource -and -not $ConfigOnly) {
        $roots = @(Get-OneDriveRoot)
        $DataSource = Find-DataSource $roots
        if ($DataSource) { Write-Host "    Thư mục dữ liệu OneDrive: $DataSource" }
        else {
            foreach ($r in $roots) { Write-Host "    OneDrive ($($r.Kind), $($r.From)): $($r.Path)$(if (-not $r.Exists) { ' (không tồn tại)' })" }
            if (-not $IsDryRun -and -not (Test-Path -LiteralPath (Join-Path $InstallRoot 'data\current.json'))) {
                throw (New-InstallError (Get-DataSourceMissingMessage $roots @(Find-PartialDataFolder $roots)))
            }
        }
    }

    if ($ConfigOnly) { Invoke-ConfigImport }
    else {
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
        Install-Heartbeat
        if (-not $NoTasks) {
            try { Install-BiblicaShortcut }
            catch { Add-Warning "Chưa tạo được lối tắt trong Start và trên Desktop ($($_.Exception.Message)); mở Biblica bằng biểu tượng chữ B cạnh đồng hồ." }
        }
        Set-Power
        if (-not $NoTunnel -and $haveTunnel -and -not $NoTasks -and -not $NoStart -and $PSCmdlet.ShouldProcess('Biblica Tunnel', 'start')) {
            Start-ScheduledTask -TaskPath $TaskPath -TaskName 'Biblica Tunnel'
            Add-TunnelNotice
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
            # P8.5l: Windows 11 puts a new icon under the ^ arrow next to the clock; the tray
            # asks Windows to show it (NotifyIconSettings IsPromoted) on its first run
            Add-Summary 'Biểu tượng chữ B ở cạnh đồng hồ (bấm đúp để mở Biblica, chuột phải để xem các lệnh). Nếu không thấy, bấm mũi tên ^ cạnh đồng hồ; có thể kéo biểu tượng ra thanh tác vụ để nó luôn hiện.'
        }

    }
    $installCode = 0
} catch {
    $err = $_
    try { $Failure = Format-InstallFailure $err $CurrentStep $LogFile }
    catch { $Failure = "Cài đặt dừng ở bước: $CurrentStep.`r`nLý do (kỹ thuật): $($err.Exception.Message)" }
    Write-Host ''
    Write-Host '================ Cài đặt Biblica CHƯA XONG ================' -ForegroundColor Red
    foreach ($x in ($Failure -split "`r?`n")) { Write-Host "  $x" -ForegroundColor Red }
    throw
} finally {
    if ($ProgressFile) {
        # the summary (with the reason on a failure) before the D line: BiblicaSetup.exe reads it
        # as soon as it sees D
        $txt = Format-SummaryText @($Summary) @($Warnings) $Failure $LogFile
        try { [System.IO.File]::WriteAllText("$ProgressFile.summary.txt", $txt, (New-Object System.Text.UTF8Encoding $true)) } catch { Write-Verbose "summary: $_" }
        try { [System.IO.File]::AppendAllText($ProgressFile, "D|$installCode`r`n", [System.Text.Encoding]::ASCII) } catch { Write-Verbose "progress: $_" }
    }
    if ($LogFile -and $Failure) { try { Stop-Transcript | Out-Null } catch { Write-Verbose "log: $_" } }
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
if ($LogFile) { try { Stop-Transcript | Out-Null } catch { Write-Verbose "log: $_" } }
