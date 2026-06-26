<#
.SYNOPSIS
    Headless service starter for the central-server (web server) deployment of
    the Enterprise Knowledge Hub.

.DESCRIPTION
    Starts the four backend processes WITHOUT visible windows, with each
    process's output redirected to a log file under deploy\logs. Unlike
    `deploy.ps1 -Mode Start` (which is for a logged-in developer and binds the
    backend and Streamlit to 0.0.0.0), this script binds everything to loopback:

        Ollama    127.0.0.1:11434   (default localhost bind)
        Qdrant    127.0.0.1:6333
        Backend   127.0.0.1:8000    (uvicorn --host 127.0.0.1)
        Streamlit 127.0.0.1:8502    (from frontend\.streamlit\config.toml)

    The only network-facing port is 8501, owned by the IIS reverse proxy that
    performs Windows Authentication and forwards to Streamlit on 8502. Run
    deploy\setup-server.ps1 once to install that proxy and register this script
    as an at-startup Scheduled Task.

    PIDs are tracked in deploy\.ekh-state.json using the same keys as
    deploy.ps1, so `.\deploy.ps1 -Mode Stop` (or this script with -Stop) cleans
    them up.

.PARAMETER Stop
    Stop the processes previously started by this script (or by deploy.ps1).

.EXAMPLE
    .\deploy\start-server.ps1
    Start all services headless and bound to loopback.

.EXAMPLE
    .\deploy\start-server.ps1 -Stop
    Stop the services.
#>
[CmdletBinding()]
param(
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

Import-Module (Join-Path $PSScriptRoot 'EKH.Common.psm1') -Force

$paths = Get-EkhPaths
$logDir = $paths.LogDir
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

# --------------------------------------------------------------------------- #
# Stop mode
# --------------------------------------------------------------------------- #
if ($Stop) {
    Write-Header 'Stopping server services'
    $keys = @(
        @{ Key = 'frontend_pid'; Name = 'Frontend (Streamlit)' },
        @{ Key = 'backend_pid'; Name = 'Backend (FastAPI)' },
        @{ Key = 'ollama_pid'; Name = 'Ollama' },
        @{ Key = 'qdrant_pid'; Name = 'Qdrant' }
    )
    foreach ($entry in $keys) {
        $pidValue = Get-StateValue -Key $entry.Key
        if ($pidValue) {
            Write-Step $entry.Name
            Stop-ProcessTree -ProcessId ([int]$pidValue)
            Set-StateValue -Key $entry.Key -Value $null
            Write-Ok "$($entry.Name) stopped."
        }
    }
    Write-Header 'Stopped'
    return
}

# --------------------------------------------------------------------------- #
# Resolve external executables (overridable via environment variables so the
# Scheduled Task account does not have to rely on PATH).
# --------------------------------------------------------------------------- #
function Resolve-Executable {
    param(
        [Parameter(Mandatory)][string]$Name,
        [string]$EnvOverride,
        [string[]]$Candidates = @()
    )
    if ($EnvOverride -and (Test-Path $EnvOverride)) { return $EnvOverride }
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($candidate in $Candidates) {
        if ($candidate -and (Test-Path $candidate)) { return $candidate }
    }
    return $null
}

$ollamaExe = Resolve-Executable -Name 'ollama' -EnvOverride $env:EKH_OLLAMA_EXE -Candidates @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
    'C:\Program Files\Ollama\ollama.exe'
)
# Streamlit runs under the system Python (where the frontend deps are installed).
$frontendPython = Resolve-Executable -Name 'python' -EnvOverride $env:EKH_FRONTEND_PYTHON

# --------------------------------------------------------------------------- #
# Headless service launcher
# --------------------------------------------------------------------------- #
function Start-HiddenService {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][int]$Port,
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$StateKey,
        [Parameter(Mandatory)][string]$LogBase,
        [string]$HealthUrl
    )
    Write-Step $Name
    if (Test-Port -Port $Port) {
        Write-Ok "$Name already listening on :$Port (left as-is)."
        return
    }
    if (-not (Test-Path $FilePath)) {
        Write-Fail "$Name executable not found: $FilePath"
        return
    }
    $outLog = Join-Path $logDir "$LogBase.out.log"
    $errLog = Join-Path $logDir "$LogBase.err.log"
    $startArgs = @{
        FilePath               = $FilePath
        WorkingDirectory       = $WorkingDirectory
        WindowStyle            = 'Hidden'
        PassThru               = $true
        RedirectStandardOutput = $outLog
        RedirectStandardError  = $errLog
    }
    if ($ArgumentList.Count -gt 0) { $startArgs['ArgumentList'] = $ArgumentList }
    $proc = Start-Process @startArgs
    Set-StateValue -Key $StateKey -Value $proc.Id
    Write-Ok "Started $Name (PID $($proc.Id)). Logs: $LogBase.out.log / $LogBase.err.log"
    if ($HealthUrl) {
        if (Wait-Http -Url $HealthUrl -TimeoutSec 60) {
            Write-Ok "$Name is responding."
        }
        else {
            Write-WarnLine "$Name did not respond on $HealthUrl yet; check $errLog"
        }
    }
}

# --------------------------------------------------------------------------- #
# Start sequence
# --------------------------------------------------------------------------- #
Write-Header 'Starting server services (loopback-bound, headless)'

if (-not (Test-Path $paths.EnvBackend)) {
    Write-Fail 'backend\.env not found. Run: .\deploy.ps1 -Mode Setup'
    return
}
if (-not (Test-Path $paths.VenvPython)) {
    Write-Fail 'Backend virtual environment not found. Run: .\deploy.ps1 -Mode Setup'
    return
}
Sync-EnvFiles | Out-Null

# Qdrant (binds 127.0.0.1:6333 by default).
Start-HiddenService -Name 'Qdrant' -Port 6333 `
    -FilePath $paths.QdrantExe `
    -WorkingDirectory (Split-Path -Parent $paths.QdrantExe) `
    -StateKey 'qdrant_pid' -LogBase 'qdrant' `
    -HealthUrl 'http://127.0.0.1:6333/'

# Ollama (binds 127.0.0.1:11434 by default).
if ($ollamaExe) {
    Start-HiddenService -Name 'Ollama' -Port 11434 `
        -FilePath $ollamaExe -ArgumentList @('serve') `
        -WorkingDirectory $paths.RepoRoot `
        -StateKey 'ollama_pid' -LogBase 'ollama' `
        -HealthUrl 'http://127.0.0.1:11434/'
}
else {
    Write-Fail 'Ollama executable not found. Set EKH_OLLAMA_EXE or add ollama to PATH.'
}

# Backend (FastAPI) - bound to loopback only.
Start-HiddenService -Name 'Backend (FastAPI)' -Port 8000 `
    -FilePath $paths.VenvPython `
    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000') `
    -WorkingDirectory $paths.BackendDir `
    -StateKey 'backend_pid' -LogBase 'backend' `
    -HealthUrl 'http://127.0.0.1:8000/health'

# Frontend (Streamlit) - bound to 127.0.0.1:8502 via frontend\.streamlit\config.toml.
if ($frontendPython) {
    Start-HiddenService -Name 'Frontend (Streamlit)' -Port 8502 `
        -FilePath $frontendPython `
        -ArgumentList @('-m', 'streamlit', 'run', 'streamlit_app.py') `
        -WorkingDirectory $paths.FrontendDir `
        -StateKey 'frontend_pid' -LogBase 'frontend' `
        -HealthUrl 'http://127.0.0.1:8502/'
}
else {
    Write-Fail 'Python (for Streamlit) not found. Set EKH_FRONTEND_PYTHON or add python to PATH.'
}

Write-Header 'Server services started'
Write-Ok 'Private upstream:   http://127.0.0.1:8502  (Streamlit, proxied)'
Write-Ok 'Public entry point: http://<HOSTNAME>:8501 (IIS reverse proxy + Windows Auth)'
Write-Info 'Stop with: .\deploy\start-server.ps1 -Stop'
