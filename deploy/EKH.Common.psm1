<#
.SYNOPSIS
    Shared helper functions for the Enterprise Knowledge Hub deployment tooling.

.DESCRIPTION
    Loaded by deploy.ps1. Provides logging, confirmation prompts, prerequisite
    detection, .env synchronisation/validation, port/health checks, windowed
    service launching, process-tree termination, and deployment state tracking.

    Targets Windows PowerShell 5.1 (no PS7-only syntax such as ternary or null
    coalescing operators).
#>

Set-StrictMode -Version Latest

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
function Get-EkhPaths {
    <#
        Resolve every important path relative to the repository root (the parent
        of this module's deploy/ folder). Returns a single object so callers can
        do $paths = Get-EkhPaths; $paths.VenvPython etc.
    #>
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $backend = Join-Path $repoRoot 'backend'
    $frontend = Join-Path $repoRoot 'frontend'
    $deployDir = $PSScriptRoot

    # Qdrant executable location is configurable via the EKH_QDRANT_EXE env var.
    $qdrantExe = $env:EKH_QDRANT_EXE
    if ([string]::IsNullOrWhiteSpace($qdrantExe)) {
        $qdrantExe = 'C:\qdrant\qdrant.exe'
    }

    [pscustomobject]@{
        RepoRoot     = $repoRoot
        BackendDir   = $backend
        FrontendDir  = $frontend
        DeployDir    = $deployDir
        VenvDir      = Join-Path $backend '.venv'
        VenvPython   = Join-Path $backend '.venv\Scripts\python.exe'
        EnvExample   = Join-Path $backend '.env.example'
        EnvBackend   = Join-Path $backend '.env'
        EnvRoot      = Join-Path $repoRoot '.env'
        KnowledgeYaml = Join-Path $repoRoot 'knowledge_sources.yaml'
        StateFile    = Join-Path $deployDir '.ekh-state.json'
        LogDir       = Join-Path $deployDir 'logs'
        QdrantExe    = $qdrantExe
        UploadsDir   = Join-Path $repoRoot 'data\uploads'
        ModelsDir    = Join-Path $repoRoot 'models'
    }
}

# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
function Write-Header {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host "  $Text" -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan
}

function Write-Step {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host ''
    Write-Host "==> $Text" -ForegroundColor White
}

function Write-Ok {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "    [OK]   $Text" -ForegroundColor Green
}

function Write-Fail {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "    [FAIL] $Text" -ForegroundColor Red
}

function Write-WarnLine {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "    [WARN] $Text" -ForegroundColor Yellow
}

function Write-Info {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "    $Text" -ForegroundColor Gray
}

# --------------------------------------------------------------------------- #
# Prompts / confirmation gates
# --------------------------------------------------------------------------- #
function Confirm-Continue {
    <#
        Yes/No gate. Returns $true only when the user explicitly answers yes.
        Honours -DefaultYes to make Enter mean "yes".
    #>
    param(
        [Parameter(Mandatory)][string]$Message,
        [switch]$DefaultYes
    )
    if ($DefaultYes) {
        $suffix = ' [Y/n] '
    }
    else {
        $suffix = ' [y/N] '
    }
    while ($true) {
        $answer = Read-Host -Prompt ($Message + $suffix)
        if ([string]::IsNullOrWhiteSpace($answer)) {
            return [bool]$DefaultYes
        }
        switch -Regex ($answer.Trim().ToLowerInvariant()) {
            '^(y|yes)$' { return $true }
            '^(n|no)$'  { return $false }
            default     { Write-WarnLine 'Please answer y or n.' }
        }
    }
}

function Wait-ForUser {
    <#
        Hard pause until the user presses Enter. Used after opening a file for
        manual editing (.env, knowledge_sources.yaml).
    #>
    param([string]$Message = 'Press Enter to continue once you are done...')
    Read-Host -Prompt "    $Message" | Out-Null
}

function Open-AndWait {
    <#
        Open a file in the configured editor (EDITOR env var, else notepad),
        print guidance, and block until the user confirms they are finished.
    #>
    param(
        [Parameter(Mandatory)][string]$Path,
        [string[]]$Guidance = @()
    )
    foreach ($line in $Guidance) {
        Write-Info $line
    }

    $editor = $env:EDITOR
    if ([string]::IsNullOrWhiteSpace($editor)) {
        $editor = 'notepad'
    }

    try {
        Start-Process -FilePath $editor -ArgumentList $Path -ErrorAction Stop | Out-Null
        Write-Info "Opened '$Path' in $editor."
    }
    catch {
        Write-WarnLine "Could not auto-open the editor. Please open this file manually:"
        Write-Info $Path
    }
    Wait-ForUser
}

# --------------------------------------------------------------------------- #
# Deployment state
# --------------------------------------------------------------------------- #
function Get-State {
    <# Read the deployment state file, returning an empty object if absent. #>
    $paths = Get-EkhPaths
    if (Test-Path $paths.StateFile) {
        try {
            return (Get-Content -Raw -Path $paths.StateFile | ConvertFrom-Json)
        }
        catch {
            Write-WarnLine "State file was unreadable; starting fresh."
        }
    }
    return [pscustomobject]@{}
}

function Set-StateValue {
    <#
        Persist a single key/value into the deployment state file. Values are
        typically timestamps (phase completion) or PIDs (running services).
    #>
    param(
        [Parameter(Mandatory)][string]$Key,
        [Parameter(Mandatory)]$Value
    )
    $paths = Get-EkhPaths
    $state = Get-State
    # ConvertFrom-Json objects are immutable-ish; rebuild as a hashtable.
    $table = @{}
    foreach ($prop in $state.PSObject.Properties) {
        $table[$prop.Name] = $prop.Value
    }
    $table[$Key] = $Value
    if (-not (Test-Path $paths.DeployDir)) {
        New-Item -ItemType Directory -Force -Path $paths.DeployDir | Out-Null
    }
    $table | ConvertTo-Json -Depth 6 | Set-Content -Path $paths.StateFile -Encoding UTF8
}

function Get-StateValue {
    param([Parameter(Mandatory)][string]$Key)
    $state = Get-State
    $prop = $state.PSObject.Properties[$Key]
    if ($null -ne $prop) {
        return $prop.Value
    }
    return $null
}

# --------------------------------------------------------------------------- #
# Low-level checks
# --------------------------------------------------------------------------- #
function Test-CommandExists {
    param([Parameter(Mandatory)][string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Test-Port {
    <# Return $true if a TCP listener is accepting connections on the port. #>
    param(
        [Parameter(Mandatory)][int]$Port,
        [string]$EkhHost = '127.0.0.1',
        [int]$TimeoutMs = 600
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect($EkhHost, $Port, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne($TimeoutMs)) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

function Wait-Http {
    <#
        Poll an HTTP endpoint until it responds (any status) or the timeout
        elapses. Used to confirm Qdrant / backend / frontend are live.
    #>
    param(
        [Parameter(Mandatory)][string]$Url,
        [int]$TimeoutSec = 60
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 | Out-Null
            return $true
        }
        catch {
            # A 4xx/5xx still means the server is up and answering.
            if ($_.Exception.Response) {
                return $true
            }
            Start-Sleep -Milliseconds 800
        }
    }
    return $false
}

function Get-PythonVersion {
    <# Returns a [version] for the python on PATH, or $null if unavailable. #>
    try {
        $raw = (& python --version) 2>&1
        if ($raw -match '(\d+)\.(\d+)\.(\d+)') {
            return [version]("{0}.{1}.{2}" -f $Matches[1], $Matches[2], $Matches[3])
        }
    }
    catch { }
    return $null
}

function Test-OdbcDriver18 {
    <# Detect the exact "ODBC Driver 18 for SQL Server" driver. #>
    $target = 'ODBC Driver 18 for SQL Server'
    try {
        $drivers = Get-OdbcDriver -ErrorAction Stop
        if ($drivers | Where-Object { $_.Name -eq $target }) {
            return $true
        }
    }
    catch {
        # Fall back to the registry if the ODBC cmdlets are unavailable.
        $keys = @(
            'HKLM:\SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers',
            'HKLM:\SOFTWARE\WOW6432Node\ODBC\ODBCINST.INI\ODBC Drivers'
        )
        foreach ($key in $keys) {
            if (Test-Path $key) {
                $prop = Get-ItemProperty -Path $key -ErrorAction SilentlyContinue
                if ($prop -and $prop.PSObject.Properties[$target]) {
                    return $true
                }
            }
        }
    }
    return $false
}

function Test-SqlServerPresent {
    <#
        Best-effort detection that a SQL Server engine is installed/running:
        a service whose name starts with MSSQL, or port 1433 listening.
    #>
    $svc = Get-Service -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like 'MSSQL*' -and $_.Status -eq 'Running' }
    if ($svc) {
        return $true
    }
    return (Test-Port -Port 1433)
}

# --------------------------------------------------------------------------- #
# Prerequisites
# --------------------------------------------------------------------------- #
function Test-Prereqs {
    <#
        Detect all machine-level prerequisites. Returns an array of result
        objects: Name, Ok, Critical, Detail, Fix. Nothing is installed here —
        detection and guidance only.
    #>
    $results = @()
    $paths = Get-EkhPaths

    # Python 3.11+
    $pyVer = Get-PythonVersion
    if ($pyVer -and $pyVer -ge [version]'3.11.0') {
        $results += [pscustomobject]@{ Name = 'Python 3.11+'; Ok = $true; Critical = $true; Detail = "Found $pyVer"; Fix = '' }
    }
    elseif ($pyVer) {
        $results += [pscustomobject]@{ Name = 'Python 3.11+'; Ok = $false; Critical = $true; Detail = "Found $pyVer (too old)"; Fix = 'Install Python 3.11+ from https://www.python.org/downloads/ and tick "Add python.exe to PATH".' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Python 3.11+'; Ok = $false; Critical = $true; Detail = 'python not found on PATH'; Fix = 'Install Python 3.11+ from https://www.python.org/downloads/ and tick "Add python.exe to PATH".' }
    }

    # Git
    if (Test-CommandExists 'git') {
        $results += [pscustomobject]@{ Name = 'Git'; Ok = $true; Critical = $false; Detail = 'git found'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Git'; Ok = $false; Critical = $false; Detail = 'git not found'; Fix = 'Optional. Install from https://git-scm.com/download/win if you need to pull source updates.' }
    }

    # ODBC Driver 18
    if (Test-OdbcDriver18) {
        $results += [pscustomobject]@{ Name = 'ODBC Driver 18 for SQL Server'; Ok = $true; Critical = $true; Detail = 'driver present'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'ODBC Driver 18 for SQL Server'; Ok = $false; Critical = $true; Detail = 'driver not found'; Fix = 'Install "ODBC Driver 18 for SQL Server" from Microsoft (search the exact name).' }
    }

    # SQL Server engine
    if (Test-SqlServerPresent) {
        $results += [pscustomobject]@{ Name = 'SQL Server'; Ok = $true; Critical = $true; Detail = 'engine running / port 1433 open'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'SQL Server'; Ok = $false; Critical = $true; Detail = 'no running MSSQL service or 1433 listener'; Fix = 'Install SQL Server Developer/Express and ensure the service is running. Note your server name (e.g. localhost\SQLEXPRESS).' }
    }

    # Qdrant executable
    if (Test-Path $paths.QdrantExe) {
        $results += [pscustomobject]@{ Name = 'Qdrant'; Ok = $true; Critical = $true; Detail = "exe at $($paths.QdrantExe)"; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Qdrant'; Ok = $false; Critical = $true; Detail = "not found at $($paths.QdrantExe)"; Fix = 'Download qdrant-x86_64-pc-windows-msvc.zip from https://github.com/qdrant/qdrant/releases/latest and extract qdrant.exe to C:\qdrant (or set EKH_QDRANT_EXE).' }
    }

    # Ollama
    if (Test-CommandExists 'ollama') {
        $results += [pscustomobject]@{ Name = 'Ollama'; Ok = $true; Critical = $true; Detail = 'ollama found'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Ollama'; Ok = $false; Critical = $true; Detail = 'ollama not found'; Fix = 'Install Ollama for Windows from https://ollama.com.' }
    }

    return $results
}

function Show-PrereqTable {
    <# Pretty-print prerequisite results and return $false if a critical one failed. #>
    param([Parameter(Mandatory)][array]$Results)
    $allCriticalOk = $true
    foreach ($r in $Results) {
        if ($r.Ok) {
            Write-Ok ("{0,-32} {1}" -f $r.Name, $r.Detail)
        }
        elseif ($r.Critical) {
            Write-Fail ("{0,-32} {1}" -f $r.Name, $r.Detail)
            Write-Info ("       Fix: " + $r.Fix)
            $allCriticalOk = $false
        }
        else {
            Write-WarnLine ("{0,-32} {1}" -f $r.Name, $r.Detail)
            Write-Info ("       Fix: " + $r.Fix)
        }
    }
    return $allCriticalOk
}

# --------------------------------------------------------------------------- #
# Python invocation
# --------------------------------------------------------------------------- #
function Invoke-EkhPython {
    <#
        Run the venv python with PYTHONPATH=backend set, from a chosen working
        directory. Returns an object { ExitCode, Output }. Used for migrations,
        scripts.*, and the .env SQL validation.
    #>
    param(
        [Parameter(Mandatory)][string[]]$Arguments,
        [string]$WorkingDirectory,
        [switch]$PassThruOutput
    )
    $paths = Get-EkhPaths
    if (-not (Test-Path $paths.VenvPython)) {
        throw "Virtual environment python not found at $($paths.VenvPython). Run Setup first."
    }
    if ([string]::IsNullOrWhiteSpace($WorkingDirectory)) {
        $WorkingDirectory = $paths.RepoRoot
    }

    $prevPythonPath = $env:PYTHONPATH
    $prevLocation = Get-Location
    $env:PYTHONPATH = $paths.BackendDir
    try {
        Set-Location $WorkingDirectory
        if ($PassThruOutput) {
            & $paths.VenvPython @Arguments
            $code = $LASTEXITCODE
            return [pscustomobject]@{ ExitCode = $code; Output = '' }
        }
        else {
            $output = & $paths.VenvPython @Arguments 2>&1 | Out-String
            $code = $LASTEXITCODE
            return [pscustomobject]@{ ExitCode = $code; Output = $output }
        }
    }
    finally {
        Set-Location $prevLocation
        $env:PYTHONPATH = $prevPythonPath
    }
}

# --------------------------------------------------------------------------- #
# .env handling
# --------------------------------------------------------------------------- #
function Get-FileHashSafe {
    param([string]$Path)
    if (Test-Path $Path) {
        return (Get-FileHash -Path $Path -Algorithm SHA256).Hash
    }
    return $null
}

function Sync-EnvFiles {
    <#
        Ensure the repo-root .env matches backend/.env. The offline ingestion
        scripts run from the repo root and read .env relative to the CWD, so the
        two copies must stay identical. Returns $true if a copy was made.
    #>
    $paths = Get-EkhPaths
    if (-not (Test-Path $paths.EnvBackend)) {
        Write-WarnLine "backend/.env does not exist yet; nothing to sync."
        return $false
    }
    $backendHash = Get-FileHashSafe $paths.EnvBackend
    $rootHash = Get-FileHashSafe $paths.EnvRoot
    if ($backendHash -ne $rootHash) {
        Copy-Item -Path $paths.EnvBackend -Destination $paths.EnvRoot -Force
        Write-Ok "Synced backend\.env -> .env (repo root)."
        return $true
    }
    Write-Info "Root .env already in sync with backend\.env."
    return $false
}

function Test-SqlConnection {
    <#
        Validate the configured SQL Server connection using the venv python and
        the application's own settings (so it exercises the real connection
        string). Returns an object { Ok, Message }.
    #>
    $paths = Get-EkhPaths
    $oneLiner = @(
        'import app.config as cfg',
        'from sqlalchemy import create_engine, text',
        'e = create_engine(cfg.get_settings().sqlalchemy_url)',
        "c = e.connect(); c.execute(text('SELECT 1')); c.close()",
        "print('SQL_OK')"
    ) -join '; '

    $result = Invoke-EkhPython -Arguments @('-c', $oneLiner) -WorkingDirectory $paths.BackendDir
    if ($result.ExitCode -eq 0 -and $result.Output -match 'SQL_OK') {
        return [pscustomobject]@{ Ok = $true; Message = 'SQL Server connection succeeded.' }
    }
    return [pscustomobject]@{ Ok = $false; Message = $result.Output.Trim() }
}

# --------------------------------------------------------------------------- #
# Service windows
# --------------------------------------------------------------------------- #
function Start-ServiceWindow {
    <#
        Launch a long-running service in its own visible PowerShell window so
        its logs are visible. Returns the spawned process (its Id is tracked in
        state for later Stop). Closing the window stops the service.
    #>
    param(
        [Parameter(Mandatory)][string]$Title,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$Command
    )
    $inner = "`$host.UI.RawUI.WindowTitle = '$Title'; Set-Location '$WorkingDirectory'; $Command"
    $proc = Start-Process -FilePath 'powershell.exe' `
        -ArgumentList @('-NoExit', '-NoProfile', '-Command', $inner) `
        -PassThru -WindowStyle Normal
    Write-Ok "Started '$Title' (PID $($proc.Id))."
    return $proc
}

function Stop-ProcessTree {
    <# Stop a process and all of its descendants (e.g. the powershell window
        plus the python/uvicorn child it spawned). #>
    param([Parameter(Mandatory)][int]$ProcessId)
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $ProcessId" -ErrorAction SilentlyContinue
    foreach ($child in $children) {
        Stop-ProcessTree -ProcessId ([int]$child.ProcessId)
    }
    try {
        Stop-Process -Id $ProcessId -Force -ErrorAction Stop
    }
    catch {
        # Already gone; ignore.
    }
}

Export-ModuleMember -Function `
    Get-EkhPaths, Write-Header, Write-Step, Write-Ok, Write-Fail, Write-WarnLine, Write-Info, `
    Confirm-Continue, Wait-ForUser, Open-AndWait, `
    Get-State, Set-StateValue, Get-StateValue, `
    Test-CommandExists, Test-Port, Wait-Http, Get-PythonVersion, Test-OdbcDriver18, Test-SqlServerPresent, `
    Test-Prereqs, Show-PrereqTable, `
    Invoke-EkhPython, Sync-EnvFiles, Test-SqlConnection, `
    Start-ServiceWindow, Stop-ProcessTree
