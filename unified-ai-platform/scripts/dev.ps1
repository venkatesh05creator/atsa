# ASTA v2.0 Local Dev Launcher (Windows PowerShell)
# Loads optional gitignored unified-ai-platform/.env, starts Brain (127.0.0.1:8000)
# and Web Dashboard (127.0.0.1:5173).

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$WorkspaceRoot = Resolve-Path (Join-Path $RepoRoot "..")

# Load local gitignored .env if present (keys stay in process memory only)
$EnvFile = Join-Path $RepoRoot ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) { return }
        $idx = $line.IndexOf("=")
        if ($idx -gt 0) {
            $k = $line.Substring(0, $idx).Trim()
            $v = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
            if ($v) {
                [System.Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
    Write-Host "Loaded environment variables from unified-ai-platform\.env" -ForegroundColor DarkGray
}

$env:PYTHONPATH = @(
    (Join-Path $RepoRoot "services\brain\src"),
    (Join-Path $RepoRoot "services\model-router\src"),
    (Join-Path $RepoRoot "services\research\src"),
    (Join-Path $RepoRoot "services\voice\src"),
    (Join-Path $RepoRoot "apps\windows\src"),
    $RepoRoot
) -join ";"

# Generate one ephemeral CSPRNG token per launch (never written to disk)
if (-not $env:ASTA_SESSION_TOKEN) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:ASTA_SESSION_TOKEN = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

# Allow the local loopback dashboard to auto-connect without manual token entry
$env:ASTA_LOCAL_AUTO_AUTH = "1"

Write-Host ""
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host " ASTA Control Brain : http://127.0.0.1:8000" -ForegroundColor Green
Write-Host " ASTA Web Dashboard : http://127.0.0.1:5173" -ForegroundColor Green
Write-Host " Auto-Auth          : Enabled (loopback only)" -ForegroundColor Yellow
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host ""

$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$WebDir = Join-Path $RepoRoot "apps\web"

# Start Brain without --reload so file edits don't cause unexpected mid-session shutdowns
$BrainProc = Start-Process -FilePath $PythonExe -ArgumentList @(
    "-m", "uvicorn",
    "brain.server.app:create_app",
    "--factory",
    "--host", "127.0.0.1",
    "--port", "8000"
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
