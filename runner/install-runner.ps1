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
$token = Read-Host "Paste the runner token from the GitHub page (Settings > Actions > Runners > New self-hosted runner)"

if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
Set-Location $dir

if (-not (Test-Path ".\config.cmd")) {
    Write-Host "Downloading the GitHub Actions runner..."
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/actions/runner/releases/latest"
    $asset = $release.assets | Where-Object { $_.name -like "actions-runner-win-x64-*.zip" } | Select-Object -First 1
    if (-not $asset) { throw "Could not find the Windows x64 runner download." }
    $zip = Join-Path $dir $asset.name
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $dir -Force
    Remove-Item $zip
}

Write-Host "Registering this PC with the repo..."
& .\config.cmd --url $repoUrl --token $token --unattended --name "movie-pc" --labels "Windows,X64"

Write-Host ""
Write-Host "Starting the runner. Keep this window OPEN while you want the tool to work."
Write-Host "To stop it later, press Ctrl+C in this window."
& .\run.cmd
