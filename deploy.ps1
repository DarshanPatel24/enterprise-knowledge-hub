<#
.SYNOPSIS
    Enterprise Knowledge Hub - guided, no-skip deployment script.

.DESCRIPTION
    A single, self-contained PowerShell script that automates the manual
    DEPLOYMENT_GUIDE.md procedure end to end. It walks EVERY step (1 -> 11) in
    order, every run, echoing the exact command it is about to run and streaming
    that command's real output - so what you see is identical to performing the
    guide by hand. There is NO "already done, skipping" state: every step is
    executed every time (the underlying operations are safe to re-run).

    The only machine-level software the script does NOT install for you is the
    prerequisites in Step 1 (Python, ODBC Driver 18, SQL Server, Qdrant, Ollama).
    It DETECTS them and stops with clear fix instructions if any are missing.

    Targets Windows PowerShell 5.1 (no PS7-only syntax).

.PARAMETER Start
    Skip setup and only start the five services, then health-check them (Step 10-11).

.PARAMETER Stop
    Stop the services this script started (discovered by listening port).

.PARAMETER Ingest
    Skip setup and only run ingestion (dry-run -> confirm -> real) (Step 9).

.PARAMETER Verify
    Skip setup and only run the smoke test + backend health check (Step 11).

.PARAMETER Yes
    Auto-accept every confirmation prompt (non-interactive). Editor pauses for
    .env / knowledge_sources.yaml review are skipped too.

.PARAMETER NoPrune
    Pass --no-prune to ingestion (keep documents whose source files were removed).

.PARAMETER DryRun
    With -Ingest, run only the dry-run preview (writes nothing) and stop. Used by
    the scheduled-task self-test (run-ingestion.ps1 -Test).

.EXAMPLE
    .\deploy.ps1
    Full guided setup, Step 1 through Step 11.

.EXAMPLE
    .\deploy.ps1 -Start
    Just start the stack for daily use.

.EXAMPLE
    .\deploy.ps1 -Stop
    Stop the stack.
#>
[CmdletBinding(DefaultParameterSetName = 'Setup')]
param(
    [Parameter(ParameterSetName = 'Start')][switch]$Start,
    [Parameter(ParameterSetName = 'Stop')][switch]$Stop,
    [Parameter(ParameterSetName = 'Ingest')][switch]$Ingest,
    [Parameter(ParameterSetName = 'Verify')][switch]$Verify,
    [switch]$Yes,
    [switch]$NoPrune,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$script:AutoYes = [bool]$Yes

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
function Get-EkhPaths {
    $repoRoot = $PSScriptRoot
    $backend = Join-Path $repoRoot 'backend'
    $frontend = Join-Path $repoRoot 'frontend'

    $qdrantExe = $env:EKH_QDRANT_EXE
    if ([string]::IsNullOrWhiteSpace($qdrantExe)) {
        $qdrantExe = 'C:\qdrant\qdrant.exe'
    }

    [pscustomobject]@{
        RepoRoot           = $repoRoot
        BackendDir         = $backend
        FrontendDir        = $frontend
        VenvDir            = Join-Path $backend '.venv'
        VenvPython         = Join-Path $backend '.venv\Scripts\python.exe'
        FrontendVenvPython = Join-Path $frontend '.venv\Scripts\python.exe'
        EnvExample         = Join-Path $backend '.env.example'
        EnvBackend         = Join-Path $backend '.env'
        EnvRoot            = Join-Path $repoRoot '.env'
        KnowledgeYaml      = Join-Path $repoRoot 'knowledge_sources.yaml'
        QdrantExe          = $qdrantExe
        UploadsDir         = Join-Path $repoRoot 'data\uploads'
        ModelsDir          = Join-Path $repoRoot 'models'
        ScriptsDir         = Join-Path $repoRoot 'scripts'
    }
}

$script:Paths = Get-EkhPaths

# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
function Write-Header {
    param([Parameter(Mandatory)][string]$Text)
    Write-Host ''
    Write-Host ('=' * 72) -ForegroundColor Cyan
    Write-Host "  $Text" -ForegroundColor Cyan
    Write-Host ('=' * 72) -ForegroundColor Cyan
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

function Write-Command {
    <# Echo the literal command we are about to run, like a guide code block. #>
    param([Parameter(Mandatory)][string]$Text)
    Write-Host "    > $Text" -ForegroundColor DarkCyan
}

# --------------------------------------------------------------------------- #
# Prompts
# --------------------------------------------------------------------------- #
function Confirm-Gate {
    param(
        [Parameter(Mandatory)][string]$Message,
        [switch]$DefaultYes
    )
    if ($script:AutoYes) {
        Write-Info "$Message [auto-yes]"
        return $true
    }
    if ($DefaultYes) { $suffix = ' [Y/n] ' } else { $suffix = ' [y/N] ' }
    while ($true) {
        $answer = Read-Host -Prompt ('    ' + $Message + $suffix)
        if ([string]::IsNullOrWhiteSpace($answer)) {
            return [bool]$DefaultYes
        }
        switch -Regex ($answer.Trim().ToLowerInvariant()) {
            '^(y|yes)$' { return $true }
            '^(n|no)$' { return $false }
            default { Write-WarnLine 'Please answer y or n.' }
        }
    }
}

function Open-AndWait {
    param(
        [Parameter(Mandatory)][string]$Path,
        [string[]]$Guidance = @()
    )
    foreach ($line in $Guidance) { Write-Info $line }
    if ($script:AutoYes) {
        Write-Info "Skipping interactive edit of '$Path' (-Yes). Using the file as-is."
        return
    }
    $editor = $env:EDITOR
    if ([string]::IsNullOrWhiteSpace($editor)) { $editor = 'notepad' }
    try {
        Start-Process -FilePath $editor -ArgumentList $Path -ErrorAction Stop | Out-Null
        Write-Info "Opened '$Path' in $editor."
    }
    catch {
        Write-WarnLine 'Could not auto-open the editor. Please open this file manually:'
        Write-Info $Path
    }
    Read-Host -Prompt '    Press Enter once you have saved your changes...' | Out-Null
}

# --------------------------------------------------------------------------- #
# Low-level checks
# --------------------------------------------------------------------------- #
function Test-CommandExists {
    param([Parameter(Mandatory)][string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Test-Port {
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
            if ($_.Exception.Response) { return $true }
            Start-Sleep -Milliseconds 800
        }
    }
    return $false
}

function Get-PythonVersion {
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
    $target = 'ODBC Driver 18 for SQL Server'
    try {
        $drivers = Get-OdbcDriver -ErrorAction Stop
        if ($drivers | Where-Object { $_.Name -eq $target }) { return $true }
    }
    catch {
        $keys = @(
            'HKLM:\SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers',
            'HKLM:\SOFTWARE\WOW6432Node\ODBC\ODBCINST.INI\ODBC Drivers'
        )
        foreach ($key in $keys) {
            if (Test-Path $key) {
                $prop = Get-ItemProperty -Path $key -ErrorAction SilentlyContinue
                if ($prop -and $prop.PSObject.Properties[$target]) { return $true }
            }
        }
    }
    return $false
}

function Test-SqlServerPresent {
    $svc = Get-Service -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like 'MSSQL*' -and $_.Status -eq 'Running' }
    if ($svc) { return $true }
    return (Test-Port -Port 1433)
}

# --------------------------------------------------------------------------- #
# Python invocation (PYTHONPATH=backend, optional live streaming)
# --------------------------------------------------------------------------- #
function Invoke-VenvPython {
    <#
        Run the venv python with PYTHONPATH=backend from a chosen working
        directory. By default output streams LIVE to the console (stderr merged
        with 2>&1 so structlog/JSON progress interleaves exactly like a manual
        run). With -Capture the output is returned for inspection instead.
        Returns { ExitCode, Output }.
    #>
    param(
        [Parameter(Mandatory)][string[]]$Arguments,
        [string]$WorkingDirectory,
        [switch]$Capture
    )
    if (-not (Test-Path $script:Paths.VenvPython)) {
        throw "Virtual environment python not found at $($script:Paths.VenvPython). Run setup first (.\deploy.ps1)."
    }
    if ([string]::IsNullOrWhiteSpace($WorkingDirectory)) {
        $WorkingDirectory = $script:Paths.RepoRoot
    }
    $prevPythonPath = $env:PYTHONPATH
    $prevUnbuffered = $env:PYTHONUNBUFFERED
    $prevLocation = Get-Location
    $hasNativePref = [bool](Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue)
    $prevNativePref = $null
    if ($hasNativePref) {
        $prevNativePref = $PSNativeCommandUseErrorActionPreference
        $PSNativeCommandUseErrorActionPreference = $false
    }
    $env:PYTHONPATH = $script:Paths.BackendDir
    $env:PYTHONUNBUFFERED = '1'
    # Temporarily lower ErrorActionPreference so that stderr output from
    # Python/Alembic (INFO logs written to stderr) is NOT converted into
    # terminating ErrorRecord objects by the 2>&1 merge. $LASTEXITCODE still
    # accurately reflects the native process exit code.
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        Set-Location $WorkingDirectory
        Write-Info ("Invoke-VenvPython CWD: " + (Get-Location).Path)
        if ($Capture) {
            # Stream live to the host AND capture the text, so steps that must
            # inspect output (SQL_OK / DATABASE_CREATED / smoke results) still
            # print line-by-line in real time instead of appearing only at the end.
            # ForEach-Object converts ErrorRecord objects (Python stderr lines
            # promoted by 2>&1) back to plain strings, suppressing the noisy
            # NativeCommandError / RemoteException display blocks while keeping
            # all output visible and $LASTEXITCODE unaffected.
            $streamed = @()
            & $script:Paths.VenvPython @Arguments 2>&1 | ForEach-Object {
                $line = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { $_ }
                Write-Host $line
                $streamed += $line
            }
            $code = $LASTEXITCODE
            $output = ($streamed | Out-String)
            return [pscustomobject]@{ ExitCode = $code; Output = $output }
        }
        else {
            # Stream straight to the host so progress prints LINE-BY-LINE in real
            # time (exactly like running the python command manually).
            & $script:Paths.VenvPython @Arguments 2>&1 | ForEach-Object {
                if ($_ -is [System.Management.Automation.ErrorRecord]) { Write-Host $_.ToString() } else { Write-Host $_ }
            }
            $code = $LASTEXITCODE
            return [pscustomobject]@{ ExitCode = $code; Output = '' }
        }
    }
    finally {
        Set-Location $prevLocation
        $env:PYTHONPATH = $prevPythonPath
        $env:PYTHONUNBUFFERED = $prevUnbuffered
        $ErrorActionPreference = $prevEAP
        if ($hasNativePref) {
            $PSNativeCommandUseErrorActionPreference = $prevNativePref
        }
    }
}

function Sync-EnvFiles {
    <# Copy backend\.env to the repo-root .env so ingestion (run from the root)
        and the API (run from backend) load identical settings. #>
    if (-not (Test-Path $script:Paths.EnvBackend)) {
        Write-WarnLine 'backend\.env does not exist yet; nothing to sync.'
        return
    }
    Write-Command 'Copy-Item backend\.env .env'
    Copy-Item -Path $script:Paths.EnvBackend -Destination $script:Paths.EnvRoot -Force
    Write-Ok 'Synced backend\.env -> .env (repo root).'
}

# --------------------------------------------------------------------------- #
# Service windows / process control
# --------------------------------------------------------------------------- #
function Start-ServiceWindow {
    param(
        [Parameter(Mandatory)][string]$Title,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$Command
    )
    $inner = "`$host.UI.RawUI.WindowTitle = '$Title'; Set-Location '$WorkingDirectory'; $Command"
    $proc = Start-Process -FilePath 'powershell.exe' `
        -ArgumentList @('-NoExit', '-NoProfile', '-Command', $inner) `
        -PassThru -WindowStyle Normal
    Write-Ok "Started '$Title' in its own window (PID $($proc.Id)). Leave it open."
    return $proc
}

function Get-PidByPort {
    param([Parameter(Mandatory)][int]$Port)
    try {
        $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
        if ($conns) {
            return ($conns | Select-Object -First 1 -ExpandProperty OwningProcess)
        }
    }
    catch {
        $line = netstat -ano -p tcp | Select-String (":{0}\s" -f $Port)
        if ($line) {
            $parts = ($line[0].ToString().Trim() -split '\s+')
            if ($parts.Length -ge 1) { return [int]$parts[-1] }
        }
    }
    return $null
}

function Stop-ProcessTree {
    param([Parameter(Mandatory)][int]$ProcessId)
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $ProcessId" -ErrorAction SilentlyContinue
    foreach ($child in $children) {
        Stop-ProcessTree -ProcessId ([int]$child.ProcessId)
    }
    try {
        Stop-Process -Id $ProcessId -Force -ErrorAction Stop
    }
    catch { }
}

# --------------------------------------------------------------------------- #
# STEP 0 - Welcome / big picture (Deployment Guide - intro + Step 0)
# --------------------------------------------------------------------------- #
function Show-Welcome {
    Write-Header 'Enterprise Knowledge Hub - Guided Deployment'
    Write-Info 'This script performs the manual DEPLOYMENT_GUIDE.md procedure for you,'
    Write-Info 'one step at a time, showing the same commands and output you would see'
    Write-Info 'by hand. Every step runs every time - nothing is silently skipped.'
    Write-Host ''
    Write-Info 'Five local services make up the stack:'
    Write-Info '   SQL Server   - system of record (database)'
    Write-Info '   Qdrant       - vector search engine          http://localhost:6333'
    Write-Info '   Ollama       - local AI model runtime        http://localhost:11434'
    Write-Info '   Backend      - FastAPI chat API              http://localhost:8000'
    Write-Info '   Frontend     - Streamlit chat website        http://localhost:8501'
    Write-Host ''
    Write-Info 'Three AI models do the work:'
    Write-Info '   BAAI/bge-m3  - embeddings (auto-downloads to models\ on first ingest)'
    Write-Info '   qwen2.5      - writes chat answers (Ollama)'
    Write-Info '   qwen2.5vl    - reads attached screenshots (Ollama)'
}

# --------------------------------------------------------------------------- #
# STEP 1 - Prerequisites (Deployment Guide - Step 1)
# --------------------------------------------------------------------------- #
function Invoke-StepPrerequisites {
    Write-Header 'Phase 1 / 13 - Prerequisites (Guide Step 1)'
    Write-Info 'These are machine-level installs the script cannot do for you. It only'
    Write-Info 'detects them and tells you exactly what to install if anything is missing.'

    $results = @()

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

    if (Test-CommandExists 'git') {
        $results += [pscustomobject]@{ Name = 'Git (optional)'; Ok = $true; Critical = $false; Detail = 'git found'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Git (optional)'; Ok = $false; Critical = $false; Detail = 'git not found'; Fix = 'Optional. Install from https://git-scm.com/download/win if you need to pull source updates.' }
    }

    if (Test-OdbcDriver18) {
        $results += [pscustomobject]@{ Name = 'ODBC Driver 18 for SQL Server'; Ok = $true; Critical = $true; Detail = 'driver present'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'ODBC Driver 18 for SQL Server'; Ok = $false; Critical = $true; Detail = 'driver not found'; Fix = 'Install "ODBC Driver 18 for SQL Server" from Microsoft (search the exact name).' }
    }

    if (Test-SqlServerPresent) {
        $results += [pscustomobject]@{ Name = 'SQL Server'; Ok = $true; Critical = $true; Detail = 'engine running / port 1433 open'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'SQL Server'; Ok = $false; Critical = $true; Detail = 'no running MSSQL service or 1433 listener'; Fix = 'Install SQL Server Developer/Express and ensure the service is running. Note your server name (e.g. localhost\SQLEXPRESS).' }
    }

    if (Test-Path $script:Paths.QdrantExe) {
        $results += [pscustomobject]@{ Name = 'Qdrant'; Ok = $true; Critical = $true; Detail = "exe at $($script:Paths.QdrantExe)"; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Qdrant'; Ok = $false; Critical = $true; Detail = "not found at $($script:Paths.QdrantExe)"; Fix = 'Download qdrant-x86_64-pc-windows-msvc.zip from https://github.com/qdrant/qdrant/releases/latest and extract qdrant.exe to C:\qdrant (or set EKH_QDRANT_EXE).' }
    }

    if (Test-CommandExists 'ollama') {
        $results += [pscustomobject]@{ Name = 'Ollama'; Ok = $true; Critical = $true; Detail = 'ollama found'; Fix = '' }
    }
    else {
        $results += [pscustomobject]@{ Name = 'Ollama'; Ok = $false; Critical = $true; Detail = 'ollama not found'; Fix = 'Install Ollama for Windows from https://ollama.com.' }
    }

    Write-Step 'Detected prerequisites'
    $allCriticalOk = $true
    foreach ($r in $results) {
        if ($r.Ok) {
            Write-Ok ("{0,-32} {1}" -f $r.Name, $r.Detail)
        }
        elseif ($r.Critical) {
            Write-Fail ("{0,-32} {1}" -f $r.Name, $r.Detail)
            Write-Info ('       Fix: ' + $r.Fix)
            $allCriticalOk = $false
        }
        else {
            Write-WarnLine ("{0,-32} {1}" -f $r.Name, $r.Detail)
            Write-Info ('       Fix: ' + $r.Fix)
        }
    }

    if (-not $allCriticalOk) {
        throw 'One or more required prerequisites are missing. Install them (see Fix lines above) and run the script again.'
    }
    Write-Ok 'All required prerequisites are present.'
}

# --------------------------------------------------------------------------- #
# STEP 2 - Source code present (Deployment Guide - Step 2)
# --------------------------------------------------------------------------- #
function Invoke-StepSourceCode {
    Write-Header 'Phase 2 / 13 - Source code (Guide Step 2)'
    Write-Info "Repo root: $($script:Paths.RepoRoot)"

    $required = @(
        @{ Name = 'backend\'; Path = $script:Paths.BackendDir },
        @{ Name = 'frontend\'; Path = $script:Paths.FrontendDir },
        @{ Name = 'scripts\'; Path = $script:Paths.ScriptsDir },
        @{ Name = 'knowledge_sources.yaml'; Path = $script:Paths.KnowledgeYaml },
        @{ Name = 'backend\.env.example'; Path = $script:Paths.EnvExample }
    )
    $missing = $false
    foreach ($item in $required) {
        if (Test-Path $item.Path) {
            Write-Ok ("{0,-26} present" -f $item.Name)
        }
        else {
            Write-Fail ("{0,-26} MISSING" -f $item.Name)
            $missing = $true
        }
    }
    if ($missing) {
        throw 'The repository layout looks incomplete. Re-clone or restore the missing items before continuing.'
    }
}

# --------------------------------------------------------------------------- #
# STEP 4.1-4.3 - Backend venv + dependencies (Deployment Guide - Step 4.1-4.3)
# --------------------------------------------------------------------------- #
function Invoke-StepBackendEnv {
    Write-Header 'Phase 3 / 13 - Backend virtual environment & dependencies (Guide Step 4.1-4.3)'

    Write-Step 'Create the Python virtual environment'
    Write-Command 'cd backend'
    Write-Command 'python -m venv .venv'
    Push-Location $script:Paths.BackendDir
    try {
        & python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Creating the virtual environment failed.' }
    }
    finally {
        Pop-Location
    }
    if (-not (Test-Path $script:Paths.VenvPython)) {
        throw "Virtual environment python was not created at $($script:Paths.VenvPython)."
    }
    Write-Ok 'Virtual environment ready at backend\.venv.'
    Write-Info 'Instead of activating, this script calls backend\.venv\Scripts\python.exe directly (equivalent).'

    Write-Step 'Upgrade pip'
    Write-Command 'python -m pip install --upgrade pip'
    $res = Invoke-VenvPython -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip') -WorkingDirectory $script:Paths.BackendDir
    if ($res.ExitCode -ne 0) { throw 'pip upgrade failed.' }

    Write-Step 'Install backend dependencies (this can take several minutes the first time)'
    Write-Command 'python -m pip install -r requirements.txt'
    $res = Invoke-VenvPython -Arguments @('-m', 'pip', 'install', '-r', 'requirements.txt') -WorkingDirectory $script:Paths.BackendDir
    if ($res.ExitCode -ne 0) { throw 'Backend dependency install failed.' }
    Write-Ok 'Backend dependencies installed.'

    Write-Step 'Install the Playwright browser engine (used by the web crawler)'
    Write-Command 'python -m playwright install'
    $res = Invoke-VenvPython -Arguments @('-m', 'playwright', 'install') -WorkingDirectory $script:Paths.BackendDir
    if ($res.ExitCode -ne 0) { throw 'playwright install failed.' }
    Write-Ok 'Playwright browser installed.'
}

# --------------------------------------------------------------------------- #
# STEP 4.4 - Configuration (.env) (Deployment Guide - Step 4.4)
# --------------------------------------------------------------------------- #
function Invoke-StepEnv {
    Write-Header 'Phase 4 / 13 - Backend configuration (.env) (Guide Step 4.4)'

    if (-not (Test-Path $script:Paths.EnvBackend)) {
        Write-Step 'Create backend\.env from the template'
        Write-Command 'Copy-Item .env.example .env   (inside backend\)'
        Copy-Item -Path $script:Paths.EnvExample -Destination $script:Paths.EnvBackend -Force
        Write-Ok 'Created backend\.env.'
    }
    else {
        Write-Ok 'backend\.env already exists (it will be opened for review).'
    }

    $guidance = @(
        'Review backend\.env. For a standard local install the defaults work as-is;',
        'you usually only change SQL_SERVER if your server name is not "localhost".',
        '  - Named instance:        SQL_SERVER=localhost\MSSQLSERVER2022   (no port, no tcp: prefix)',
        '  - Default instance/port: SQL_SERVER=localhost   or   localhost,1433',
        '  - SQL auth instead of Windows auth: SQL_TRUSTED_CONNECTION=no, then SQL_USER + SQL_PASSWORD.',
        '  - Keep SCHEDULER_ENABLED=false (ingestion is run manually).'
    )

    while ($true) {
        Open-AndWait -Path $script:Paths.EnvBackend -Guidance $guidance

        Write-Step 'Keep both .env copies in sync (API reads backend\.env; ingestion reads the root .env)'
        Sync-EnvFiles

        Write-Step 'Validate the SQL Server connection with your settings'
        Write-Command 'python -m scripts.check_sql'
        $check = Invoke-VenvPython -Arguments @('-m', 'scripts.check_sql') -WorkingDirectory $script:Paths.RepoRoot -Capture
        if ($check.ExitCode -eq 0 -and $check.Output -match 'SQL_OK') {
            Write-Ok 'SQL Server is reachable (credentials verified against master).'
            break
        }
        Write-Fail 'Could not connect to SQL Server with the current settings.'
        Write-Info 'Common fixes: correct SQL_SERVER (no tcp: prefix), confirm the SQL Server service is'
        Write-Info 'running, and that ODBC Driver 18 is installed. The EnterpriseKnowledgeHub database does'
        Write-Info 'not need to exist yet - it is created in Phase 6.'
        if (-not (Confirm-Gate -Message 'Re-edit backend\.env and try again?' -DefaultYes)) {
            throw 'SQL Server validation failed; aborting setup.'
        }
    }
}

# --------------------------------------------------------------------------- #
# STEP 4.5 - Data folders (Deployment Guide - Step 4.5)
# --------------------------------------------------------------------------- #
function Invoke-StepDataFolders {
    Write-Header 'Phase 5 / 13 - Data folders (Guide Step 4.5)'
    Write-Command 'New-Item -ItemType Directory -Force -Path .\data\uploads'
    New-Item -ItemType Directory -Force -Path $script:Paths.UploadsDir | Out-Null
    Write-Command 'New-Item -ItemType Directory -Force -Path .\models'
    New-Item -ItemType Directory -Force -Path $script:Paths.ModelsDir | Out-Null
    Write-Ok 'data\uploads and models folders ready.'
}

# --------------------------------------------------------------------------- #
# STEP 3 - Create the database (Deployment Guide - Step 3, automated)
# --------------------------------------------------------------------------- #
function Invoke-StepCreateDatabase {
    Write-Header 'Phase 6 / 13 - Create the database (Guide Step 3, automated)'
    Write-Info 'The guide lists this as Step 3, but it runs here because creating the database'
    Write-Info 'automatically uses the SQL settings from the .env you configured in Phase 4.'

    Write-Command 'python -m scripts.ensure_db'
    $db = Invoke-VenvPython -Arguments @('-m', 'scripts.ensure_db') -WorkingDirectory $script:Paths.RepoRoot -Capture
    if ($db.ExitCode -ne 0) {
        throw 'Could not create or reach the EnterpriseKnowledgeHub database. Check SQL Server and your .env settings.'
    }
    if ($db.Output -match 'DATABASE_CREATED') {
        Write-Ok 'Created the EnterpriseKnowledgeHub database.'
    }
    else {
        Write-Ok 'EnterpriseKnowledgeHub database already present.'
    }
}

# --------------------------------------------------------------------------- #
# STEP 5 - Database tables / migrations (Deployment Guide - Step 5)
# --------------------------------------------------------------------------- #
function Invoke-StepMigrations {
    Write-Header 'Phase 7 / 13 - Database tables / migrations (Guide Step 5)'

    Write-Step 'Apply all Alembic migrations (creates the tables)'
    Write-Command 'python -m alembic upgrade head   (from backend\)'
    $res = Invoke-VenvPython -Arguments @('-m', 'alembic', 'upgrade', 'head') -WorkingDirectory $script:Paths.BackendDir
    if ($res.ExitCode -ne 0) { throw 'Alembic migration failed.' }
    Write-Ok 'Migrations applied (database is at head).'

    Write-Step 'Confirm the current migration revision'
    Write-Command 'python -m alembic current'
    $res = Invoke-VenvPython -Arguments @('-m', 'alembic', 'current') -WorkingDirectory $script:Paths.BackendDir
    if ($res.ExitCode -ne 0) { Write-WarnLine 'alembic current reported a non-zero exit (non-fatal).' }
}

# --------------------------------------------------------------------------- #
# STEP 6 - Vector store / Qdrant collection (Deployment Guide - Step 6)
# --------------------------------------------------------------------------- #
function Start-QdrantIfNeeded {
    if (Test-Port -Port 6333) {
        Write-Ok 'Qdrant is reachable on :6333.'
        return
    }
    Write-WarnLine 'Qdrant is not running.'
    if (-not (Test-Path $script:Paths.QdrantExe)) {
        throw "Qdrant executable not found at $($script:Paths.QdrantExe). Install it (Guide Step 1.5) or set EKH_QDRANT_EXE."
    }
    if (Confirm-Gate -Message 'Start Qdrant now in its own window?' -DefaultYes) {
        $qdrantDir = Split-Path -Parent $script:Paths.QdrantExe
        Write-Command $script:Paths.QdrantExe
        Start-ServiceWindow -Title 'EKH: Qdrant' -WorkingDirectory $qdrantDir -Command ("& '{0}'" -f $script:Paths.QdrantExe) | Out-Null
        if (-not (Wait-Http -Url 'http://localhost:6333/' -TimeoutSec 30)) {
            throw 'Qdrant did not become reachable on :6333.'
        }
        Write-Ok 'Qdrant is now reachable on :6333.'
    }
    else {
        throw 'Qdrant must be running to initialise the collection.'
    }
}

function Invoke-StepVectorStore {
    Write-Header 'Phase 8 / 13 - Vector store / Qdrant collection (Guide Step 6)'

    Write-Step 'Ensure Qdrant is running first'
    Start-QdrantIfNeeded

    Write-Step 'Create the enterprise_chunks collection (idempotent)'
    Write-Command 'python -m scripts.init_qdrant'
    $res = Invoke-VenvPython -Arguments @('-m', 'scripts.init_qdrant') -WorkingDirectory $script:Paths.RepoRoot
    if ($res.ExitCode -ne 0) { throw 'init_qdrant failed.' }
    Write-Ok 'Qdrant collection ready (vector size 1024, cosine).'
}

# --------------------------------------------------------------------------- #
# STEP 7 - AI models (Deployment Guide - Step 7)
# --------------------------------------------------------------------------- #
function Invoke-StepModels {
    Write-Header 'Phase 9 / 13 - AI models (Ollama) (Guide Step 7)'
    if (-not (Test-CommandExists 'ollama')) { throw 'ollama is not on PATH.' }

    foreach ($model in @('qwen2.5', 'qwen2.5vl')) {
        Write-Step "Pull model: $model (several GB; re-running is fast if already present)"
        Write-Command "ollama pull $model"
        & ollama pull $model
        if ($LASTEXITCODE -ne 0) { throw "ollama pull $model failed." }
        Write-Ok "$model ready."
    }
    Write-Info 'Note: the BGE-M3 embedding model (~2 GB) downloads automatically on first ingestion.'
}

# --------------------------------------------------------------------------- #
# STEP 8 - Knowledge sources (Deployment Guide - Step 8)
# --------------------------------------------------------------------------- #
function Invoke-StepKnowledge {
    Write-Header 'Phase 10 / 13 - Knowledge sources (Guide Step 8)'
    if (-not (Test-Path $script:Paths.KnowledgeYaml)) {
        throw "Missing $($script:Paths.KnowledgeYaml)."
    }
    $guidance = @(
        'Edit knowledge_sources.yaml to point at YOUR folders and URLs.',
        '  - Windows paths: use forward slashes (D:/Docs/Policies) OR single quotes OR double backslashes.',
        "  - Each url entry needs a 'url:' and an integer 'depth:' (e.g. depth: 1).",
        '  - Supported files: .pdf .docx .pptx .xlsx .csv .html .htm .png .jpg .jpeg .tiff',
        '  - Tip: start with ONE small folder for a fast first ingest.'
    )
    Open-AndWait -Path $script:Paths.KnowledgeYaml -Guidance $guidance
    Write-Ok 'knowledge_sources.yaml reviewed.'
}

# --------------------------------------------------------------------------- #
# STEP 9 - Ingestion (Deployment Guide - Step 9)
# --------------------------------------------------------------------------- #
function Invoke-StepIngestion {
    param([switch]$Standalone)
    if ($Standalone) {
        Write-Header 'Knowledge base ingestion (Guide Step 9)'
        if (-not (Test-Path $script:Paths.VenvPython)) {
            throw 'Virtual environment not found. Run full setup first (.\deploy.ps1).'
        }
        Write-Step 'Keep both .env copies in sync'
        Sync-EnvFiles
    }
    else {
        Write-Header 'Phase 11 / 13 - Ingestion (Guide Step 9)'
    }

    Write-Step 'Preview first - dry run (writes nothing)'
    Write-Command 'python -m scripts.ingest --dry-run'
    $dry = Invoke-VenvPython -Arguments @('-m', 'scripts.ingest', '--dry-run') -WorkingDirectory $script:Paths.RepoRoot
    if ($dry.ExitCode -ne 0) { throw 'The ingestion dry run failed (fix knowledge_sources.yaml and retry).' }
    Write-Ok 'Dry run succeeded.'

    if ($DryRun) {
        Write-Ok 'Dry-run only (-DryRun): no documents were written. Ingestion path is healthy.'
        return
    }

    if (-not (Confirm-Gate -Message 'Run the real ingestion now (embeds and stores your documents)?' -DefaultYes)) {
        Write-WarnLine 'Skipped the real ingestion. Run it later with: .\deploy.ps1 -Ingest'
        return
    }

    $ingestArgs = @('-m', 'scripts.ingest')
    if ($NoPrune) { $ingestArgs += '--no-prune' }
    Write-Step 'Run ingestion (first run also downloads BGE-M3, ~2 GB)'
    Write-Command ('python ' + ($ingestArgs -join ' '))
    $res = Invoke-VenvPython -Arguments $ingestArgs -WorkingDirectory $script:Paths.RepoRoot
    if ($res.ExitCode -ne 0) { throw 'Ingestion failed.' }
    Write-Ok 'Ingestion complete.'
}

# --------------------------------------------------------------------------- #
# STEP 10 - Start services (Deployment Guide - Step 10)
# --------------------------------------------------------------------------- #
function Start-OneService {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Title,
        [Parameter(Mandatory)][int]$Port,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$DisplayCommand,
        [Parameter(Mandatory)][string]$Command,
        [string]$HealthUrl
    )
    Write-Step "Start $Name"
    if (Test-Port -Port $Port) {
        Write-Ok "$Name already listening on :$Port (left as-is)."
        return
    }
    Write-Command $DisplayCommand
    Start-ServiceWindow -Title $Title -WorkingDirectory $WorkingDirectory -Command $Command | Out-Null
    if ($HealthUrl) {
        if (Wait-Http -Url $HealthUrl -TimeoutSec 45) {
            Write-Ok "$Name is responding."
        }
        else {
            Write-WarnLine "$Name did not respond on $HealthUrl yet; check its window."
        }
    }
}

function Invoke-StepStartServices {
    param([switch]$Standalone)
    if ($Standalone) {
        Write-Header 'Start the chat service (Guide Step 10)'
        if (-not (Test-Path $script:Paths.EnvBackend)) {
            throw 'backend\.env not found. Run full setup first (.\deploy.ps1).'
        }
        if (-not (Test-Path $script:Paths.VenvPython)) {
            throw 'Virtual environment not found. Run full setup first (.\deploy.ps1).'
        }
        Write-Step 'Keep both .env copies in sync'
        Sync-EnvFiles
    }
    else {
        Write-Header 'Phase 12 / 13 - Start the chat service (Guide Step 10)'
    }

    Write-Step 'Confirm SQL Server is running (Windows service)'
    if (Test-SqlServerPresent) {
        Write-Ok 'SQL Server engine is running.'
    }
    else {
        Write-WarnLine 'SQL Server does not appear to be running. Start it from the Services app;'
        Write-WarnLine 'the backend will start but cannot answer questions until SQL Server is up.'
    }

    Start-QdrantIfNeeded

    Start-OneService -Name 'Ollama' -Title 'EKH: Ollama' -Port 11434 `
        -WorkingDirectory $script:Paths.RepoRoot `
        -DisplayCommand 'ollama serve' `
        -Command 'ollama serve' `
        -HealthUrl 'http://localhost:11434/'

    Start-OneService -Name 'Backend (FastAPI)' -Title 'EKH: Backend' -Port 8000 `
        -WorkingDirectory $script:Paths.BackendDir `
        -DisplayCommand 'python -m uvicorn app.main:app --host 0.0.0.0 --port 8000   (from backend\)' `
        -Command ("& '{0}' -m uvicorn app.main:app --host 0.0.0.0 --port 8000" -f $script:Paths.VenvPython) `
        -HealthUrl 'http://localhost:8000/health'

    Write-Step 'Ensure frontend venv exists and install frontend dependencies (streamlit, httpx)'
    Write-Command 'python -m venv .venv   (from frontend\)'
    Push-Location $script:Paths.FrontendDir
    try {
        & python -m venv .venv
    } finally {
        Pop-Location
    }
    Write-Command 'frontend\.venv\Scripts\python.exe -m pip install -r requirements.txt   (from frontend\)'
    # Temporarily lower ErrorActionPreference so pip's stderr progress lines do not
    # get promoted to terminating ErrorRecord objects (same pattern as Invoke-VenvPython).
    $prevEAP2 = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & $script:Paths.FrontendVenvPython -m pip install -r (Join-Path $script:Paths.FrontendDir 'requirements.txt') 2>&1 | ForEach-Object {
        if ($_ -is [System.Management.Automation.ErrorRecord]) { Write-Host $_.ToString() } else { Write-Host $_ }
    }
    $frontendPipExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEAP2
    if ($frontendPipExit -ne 0) { Write-WarnLine 'Frontend dependency install reported an error (check above).' }
    else { Write-Ok 'Frontend dependencies installed into frontend\.venv.' }

    Start-OneService -Name 'Frontend (Streamlit)' -Title 'EKH: Frontend' -Port 8501 `
        -WorkingDirectory $script:Paths.FrontendDir `
        -DisplayCommand 'frontend\.venv\Scripts\python.exe -m streamlit run streamlit_app.py   (from frontend\)' `
        -Command ("& '{0}' -m streamlit run streamlit_app.py" -f $script:Paths.FrontendVenvPython) `
        -HealthUrl 'http://localhost:8501/'
}

# --------------------------------------------------------------------------- #
# STEP 11 - Verify (Deployment Guide - Step 11)
# --------------------------------------------------------------------------- #
function Invoke-StepVerify {
    param([switch]$Standalone)
    if ($Standalone) {
        Write-Header 'Verify everything works (Guide Step 11)'
        if (-not (Test-Path $script:Paths.VenvPython)) {
            throw 'Virtual environment not found. Run full setup first (.\deploy.ps1).'
        }
    }
    else {
        Write-Header 'Phase 13 / 13 - Verify everything works (Guide Step 11)'
    }

    Write-Step 'Stack smoke test (SQL Server, Qdrant, both Ollama models, BGE-M3)'
    Write-Command 'python -m scripts.smoke_test'
    $res = Invoke-VenvPython -Arguments @('-m', 'scripts.smoke_test') -WorkingDirectory $script:Paths.RepoRoot -Capture
    if ($res.ExitCode -eq 0) { Write-Ok 'Smoke test passed.' }
    else { Write-WarnLine 'Smoke test reported failures (see above).' }

    Write-Step 'Backend health check'
    Write-Command 'GET http://localhost:8000/api/v1/health/detail'
    if (Test-Port -Port 8000) {
        try {
            $health = Invoke-WebRequest -Uri 'http://localhost:8000/api/v1/health/detail' -UseBasicParsing -TimeoutSec 5
            Write-Info $health.Content
        }
        catch {
            Write-WarnLine 'Backend port is open but /health/detail did not respond cleanly.'
        }
    }
    else {
        Write-Info 'Backend is not running (start it with .\deploy.ps1 -Start).'
    }
}

# --------------------------------------------------------------------------- #
# Stop services
# --------------------------------------------------------------------------- #
function Invoke-StopServices {
    Write-Header 'Stopping services'
    $targets = @(
        @{ Name = 'Frontend (Streamlit)'; Port = 8501 },
        @{ Name = 'Backend (FastAPI)'; Port = 8000 },
        @{ Name = 'Ollama'; Port = 11434 },
        @{ Name = 'Qdrant'; Port = 6333 }
    )
    $any = $false
    foreach ($t in $targets) {
        $servicePid = Get-PidByPort -Port $t.Port
        if ($servicePid) {
            Write-Step "Stopping $($t.Name) on :$($t.Port) (PID $servicePid)"
            Stop-ProcessTree -ProcessId ([int]$servicePid)
            Write-Ok "$($t.Name) stopped."
            $any = $true
        }
        else {
            Write-Info "$($t.Name) is not listening on :$($t.Port)."
        }
    }
    if (-not $any) {
        Write-Info 'No tracked services were running.'
    }
    Write-Info 'Note: an Ollama background service (if installed) may restart itself.'
}

# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
function Invoke-FullSetup {
    Show-Welcome
    Invoke-StepPrerequisites
    Invoke-StepSourceCode
    Invoke-StepBackendEnv
    Invoke-StepEnv
    Invoke-StepDataFolders
    Invoke-StepCreateDatabase
    Invoke-StepMigrations
    Invoke-StepVectorStore
    Invoke-StepModels
    Invoke-StepKnowledge
    Invoke-StepIngestion
    Invoke-StepStartServices
    Invoke-StepVerify

    Write-Header 'Deployment complete'
    Write-Ok 'Chat website:   http://localhost:8501'
    Write-Ok 'Backend health: http://localhost:8000/api/v1/health/detail'
    Write-Info 'Daily use:  .\deploy.ps1 -Start   (and  .\deploy.ps1 -Stop  to shut down).'
    Write-Info 'Refresh the knowledge base:  .\deploy.ps1 -Ingest'
}

# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #
try {
    if ($Start) {
        Invoke-StepStartServices -Standalone
        Invoke-StepVerify -Standalone
    }
    elseif ($Stop) {
        Invoke-StopServices
    }
    elseif ($Ingest) {
        Invoke-StepIngestion -Standalone
    }
    elseif ($Verify) {
        Invoke-StepVerify -Standalone
    }
    else {
        Invoke-FullSetup
    }
}
catch {
    Write-Host ''
    Write-Fail $_.Exception.Message
    exit 1
}
