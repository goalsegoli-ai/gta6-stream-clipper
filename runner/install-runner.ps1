# GTA 6 Stream Clipper - one-time self-hosted runner setup (Windows)
# Run this in PowerShell on the PC that will act as the runner.
# It downloads GitHub's official Actions runner, registers it with the
# repo using the token shown on the repo's "New self-hosted runner" page,
# and starts it. Keep the final window open while jobs run.

$ErrorActionPreference = "Stop"

$repoUrl = "https://github.com/goalsegoli-ai/gta6-stream-clipper"
$dir = "D:\GTA6-Clipper\runner"

Write-Host ""
Write-Host "Repo: $repoUrl"
$line = Read-Host "Paste the FULL ./config.cmd line from the GitHub page (Configure section)"
if ($line -match "--token\s+(\S+)") {
    $token = $Matches[1]
} else {
    Write-Host ""
    Write-Host "Ye line ghalat hai. GitHub page par Configure section wali line paste karo - wo './config.cmd' se shuru hoti hai."
    Write-Host "This is the wrong line. Paste the line from the GitHub page that starts with ./config.cmd"
    exit 1
}

if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
Set-Location $dir

if (-not (Test-Path ".\config.cmd")) {
    Write-Host "Downloading the GitHub Actions runner..."
    $zipUrl = "https://github.com/actions/runner/releases/download/v2.338.2/actions-runner-win-x64-2.338.2.zip"
    $zip = Join-Path $dir "actions-runner-win-x64-2.338.2.zip"
    Invoke-WebRequest -Uri $zipUrl -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $dir -Force
    Remove-Item $zip
}

Write-Host "Registering this PC with the repo..."
& .\config.cmd --url $repoUrl --token $token --unattended --name "movie-pc" --labels "Windows,X64"

Write-Host ""
Write-Host "Starting the runner. Keep this window OPEN while you want the tool to work."
Write-Host "To stop it later, press Ctrl+C in this window."
& .\run.cmd
