# ASTA v2.0 Local Dev Launcher (Windows PowerShell)
# Starts Brain FastAPI/WebSocket server on 127.0.0.1:8000 with auto-reload
# and Web Dashboard (Vite) on 127.0.0.1:5173.

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$WorkspaceRoot = Resolve-Path (Join-Path $RepoRoot "..")

$env:PYTHONPATH = @(
    (Join-Path $RepoRoot "services\brain\src"),
    (Join-Path $RepoRoot "services\model-router\src"),
    (Join-Path $RepoRoot "services\research\src"),
    (Join-Path $RepoRoot "services\voice\src"),
    (Join-Path $RepoRoot "apps\windows\src"),
    $RepoRoot
) -join ";"

# Generate one ephemeral CSPRNG token shared across uvicorn reloads (never written to disk)
if (-not $env:ASTA_SESSION_TOKEN) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:ASTA_SESSION_TOKEN = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

Write-Host ""
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host " ASTA Control Brain : http://127.0.0.1:8000" -ForegroundColor Green
Write-Host " ASTA Web Dashboard : http://127.0.0.1:5173" -ForegroundColor Green
Write-Host " ASTA_SESSION_TOKEN : $env:ASTA_SESSION_TOKEN" -ForegroundColor Yellow
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host ""

$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$WebDir = Join-Path $RepoRoot "apps\web"

$BrainProc = Start-Process -FilePath $PythonExe -ArgumentList @(
    "-m", "uvicorn",
    "brain.server.app:create_app",
    "--factory",
    "--host", "127.0.0.1",
    "--port", "8000",
    "--reload",
    "--reload-dir", (Join-Path $RepoRoot "services\brain\src")
) -WorkingDirectory $WorkspaceRoot -PassThru -NoNewWindow

try {
    Push-Location $WebDir
    npm run dev
} finally {
    Pop-Location
    if ($BrainProc -and -not $BrainProc.HasExited) {
        Stop-Process -Id $BrainProc.Id -Force
    }
}
