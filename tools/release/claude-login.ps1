<#
.SYNOPSIS
  Log in the Claude Code CLI for "Hỏi Biblica" (P8.5g). The user completes the login in the
  browser; this script never sees a password or a token.
.DESCRIPTION
  BiblicaSetup.exe runs it after the install ("Đăng nhập Claude"), and so does the tray menu
  ("Đăng nhập lại Claude"). It runs `claude auth login`, which opens the browser, then shows
  `claude auth status`.
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'An interactive console window')]
param()
$ErrorActionPreference = 'Continue'
$env:Path = (@((Join-Path $env:USERPROFILE '.local\bin'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'), [Environment]::GetEnvironmentVariable('Path', 'User'), [Environment]::GetEnvironmentVariable('Path', 'Machine')) | Where-Object { $_ }) -join ';'
$claude = Get-Command claude.exe -ErrorAction SilentlyContinue
if (-not $claude) {
    Write-Host 'Chưa có Claude CLI trên máy này. Chạy lại BiblicaSetup.exe để cài.' -ForegroundColor Yellow
    Read-Host 'Nhấn Enter để đóng' | Out-Null
    exit 1
}
Write-Host 'Đăng nhập Claude cho trợ lý "Hỏi Biblica".' -ForegroundColor Cyan
Write-Host 'Trình duyệt sẽ mở trang đăng nhập của Claude. Đăng nhập bằng tài khoản Claude của bạn rồi quay lại đây.'
& $claude.Source auth login
Write-Host ''
& $claude.Source auth status --text
if ($LASTEXITCODE -eq 0) { Write-Host 'Đã đăng nhập. Trợ lý sẵn sàng.' -ForegroundColor Green }
else { Write-Host 'Chưa đăng nhập được. Có thể thử lại từ biểu tượng cạnh đồng hồ.' -ForegroundColor Yellow }
Read-Host 'Nhấn Enter để đóng' | Out-Null
