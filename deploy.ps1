<#
.SYNOPSIS
    Guided, idempotent deployment tool for the Enterprise Knowledge Hub (Windows).

.DESCRIPTION
    A single entry point that automates the full local deployment described in
    DEPLOYMENT_GUIDE.md. Run with no arguments for an interactive menu, or pass
    -Mode for automation.

    Modes:
      Setup   First-time (and re-runnable) guided setup: prerequisites, venv,
              dependencies, .env, migrations, vector store, models, knowledge
              sources, ingestion, services, health.
      Start   Start the local services (Qdrant, Ollama, backend, frontend).
      Stop    Stop the services this tool started.
      Ingest  Refresh the knowledge base (dry-run, confirm, real ingest).
      Doctor  Read-only health: prerequisites + smoke test + API health.
      Status  Show what has been done and which services are listening.

.PARAMETER Mode
    One of Setup, Start, Stop, Ingest, Doctor, Status. Omit for a menu.

.PARAMETER NoPrune
    (Ingest/Setup) Pass --no-prune to the ingestion script.

.PARAMETER Yes
    Assume "yes" for non-destructive confirmation gates (still pauses for
    manual .env / knowledge-source editing).

.EXAMPLE
    .\deploy.ps1
    Opens the interactive menu.

.EXAMPLE
    .\deploy.ps1 -Mode Setup
    Runs the full guided first-time setup.

.EXAMPLE
    .\deploy.ps1 -Mode Start
    Starts all services for daily use.
#>
[CmdletBinding()]
param(
    [ValidateSet('Setup', 'Start', 'Stop', 'Ingest', 'Doctor', 'Status')]
    [string]$Mode,
    [switch]$NoPrune,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

Import-Module (Join-Path $PSScriptRoot 'deploy\EKH.Common.psm1') -Force

$paths = Get-EkhPaths

# --------------------------------------------------------------------------- #
# Phase helpers
# --------------------------------------------------------------------------- #
function Confirm-Gate {
    param([Parameter(Mandatory)][string]$Message, [switch]$DefaultYes)
    if ($Yes) { return $true }
    return (Confirm-Continue -Message $Message -DefaultYes:$DefaultYes)
}

# --------------------------------------------------------------------------- #
# Setup phases
# --------------------------------------------------------------------------- #
function Invoke-PhasePreflight {
    Write-Header 'Phase 1 / 9 - Prerequisites'
    Write-Step 'Checking machine-level prerequisites (detect & guide only)'
    $results = Test-Prereqs
    $ok = Show-PrereqTable -Results $results
    if (-not $ok) {
        Write-Fail 'One or more critical prerequisites are missing. Install them (see "Fix" above) and re-run Setup.'
        throw 'Preflight failed.'
    }
    Write-Ok 'All critical prerequisites satisfied.'
    Set-StateValue -Key 'preflight_ok' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseBootstrap {
    Write-Header 'Phase 2 / 9 - Backend environment & dependencies'

    Write-Step 'Virtual environment'
    if (Test-Path $paths.VenvPython) {
        Write-Ok 'Virtual environment already exists.'
    }
    else {
        Write-Info 'Creating virtual environment...'
        Push-Location $paths.BackendDir
        try { & python -m venv .venv }
        finally { Pop-Location }
        if (-not (Test-Path $paths.VenvPython)) { throw 'Failed to create virtual environment.' }
        Write-Ok 'Virtual environment created.'
    }

    Write-Step 'Backend dependencies'
    $reqPath = Join-Path $paths.BackendDir 'requirements.txt'
    $reqHash = (Get-FileHash -Path $reqPath -Algorithm SHA256).Hash
    $storedHash = Get-StateValue -Key 'deps_requirements_hash'
    if ($storedHash -eq $reqHash) {
        Write-Ok 'Dependencies already installed (requirements.txt unchanged).'
    }
    else {
        Write-Info 'Installing backend dependencies (this can take a while)...'
        & $paths.VenvPython -m pip install --upgrade pip
        & $paths.VenvPython -m pip install -r $reqPath
        if ($LASTEXITCODE -ne 0) { throw 'pip install failed.' }
        Set-StateValue -Key 'deps_requirements_hash' -Value $reqHash
        Write-Ok 'Backend dependencies installed.'
    }

    Write-Step 'Playwright browser engine'
    if (Get-StateValue -Key 'playwright_installed') {
        Write-Ok 'Playwright browser already installed.'
    }
    else {
        Write-Info 'Installing Playwright browser (for the web crawler)...'
        & $paths.VenvPython -m playwright install
        if ($LASTEXITCODE -ne 0) { throw 'playwright install failed.' }
        Set-StateValue -Key 'playwright_installed' -Value (Get-Date -Format 'o')
        Write-Ok 'Playwright browser installed.'
    }

    Write-Step 'Data folders'
    New-Item -ItemType Directory -Force -Path $paths.UploadsDir | Out-Null
    New-Item -ItemType Directory -Force -Path $paths.ModelsDir | Out-Null
    Write-Ok 'data\uploads and models folders ready.'
}

function Invoke-PhaseEnv {
    Write-Header 'Phase 3 / 9 - Configuration (.env)'

    if (-not (Test-Path $paths.EnvBackend)) {
        if (-not (Test-Path $paths.EnvExample)) { throw "Missing $($paths.EnvExample)." }
        Copy-Item -Path $paths.EnvExample -Destination $paths.EnvBackend -Force
        Write-Ok 'Created backend\.env from .env.example.'
    }
    else {
        Write-Ok 'backend\.env already exists.'
    }

    $guidance = @(
        'Review backend\.env. For a standard local install you usually change nothing.',
        '  - SQL_SERVER: change ONLY if your server is not "localhost"',
        '      (e.g. localhost\SQLEXPRESS or localhost,1433 - never a tcp: prefix).',
        '  - For SQL auth instead of Windows auth: set SQL_TRUSTED_CONNECTION=no',
        '      and fill SQL_USER and SQL_PASSWORD.',
        '  - Keep SCHEDULER_ENABLED=false (ingestion is run manually).'
    )

    while ($true) {
        Open-AndWait -Path $paths.EnvBackend -Guidance $guidance
        Sync-EnvFiles | Out-Null

        Write-Step 'Validating SQL Server connection using your settings'
        $check = Test-SqlConnection
        if ($check.Ok) {
            Write-Ok $check.Message
            break
        }
        Write-Fail 'Could not connect to SQL Server with the current settings.'
        Write-Info $check.Message
        Write-Info 'Common fixes: correct SQL_SERVER, confirm the SQL Server service is running,'
        Write-Info 'verify the database "EnterpriseKnowledgeHub" exists, check ODBC Driver 18 is installed.'
        if (-not (Confirm-Gate -Message 'Re-edit backend\.env and try again?' -DefaultYes)) {
            throw 'SQL Server validation failed; aborting Setup.'
        }
    }
    Set-StateValue -Key 'env_validated' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseMigrations {
    Write-Header 'Phase 4 / 9 - Database tables (migrations)'
    Write-Step 'Applying Alembic migrations (upgrade head)'
    $res = Invoke-EkhPython -Arguments @('-m', 'alembic', 'upgrade', 'head') -WorkingDirectory $paths.BackendDir
    Write-Info $res.Output.Trim()
    if ($res.ExitCode -ne 0) { throw 'Alembic migration failed.' }
    Write-Ok 'Database is at the latest migration (head).'
    Set-StateValue -Key 'migrations_applied' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseVectorStore {
    Write-Header 'Phase 5 / 9 - Vector store (Qdrant collection)'

    Write-Step 'Ensuring Qdrant is running'
    if (Wait-Http -Url 'http://localhost:6333/' -TimeoutSec 2) {
        Write-Ok 'Qdrant is reachable on :6333.'
    }
    else {
        Write-WarnLine 'Qdrant is not running.'
        if (Confirm-Gate -Message 'Start Qdrant now in a new window?' -DefaultYes) {
            $qdrantDir = Split-Path -Parent $paths.QdrantExe
            Start-ServiceWindow -Title 'EKH: Qdrant' -WorkingDirectory $qdrantDir -Command "& '$($paths.QdrantExe)'" | Out-Null
            if (-not (Wait-Http -Url 'http://localhost:6333/' -TimeoutSec 30)) {
                throw 'Qdrant did not become reachable on :6333.'
            }
            Write-Ok 'Qdrant is now reachable.'
        }
        else {
            throw 'Qdrant must be running to initialise the collection.'
        }
    }

    Write-Step 'Creating the enterprise_chunks collection'
    $res = Invoke-EkhPython -Arguments @('-m', 'scripts.init_qdrant') -WorkingDirectory $paths.RepoRoot
    Write-Info $res.Output.Trim()
    if ($res.ExitCode -ne 0) { throw 'init_qdrant failed.' }
    Write-Ok 'Qdrant collection ready.'
    Set-StateValue -Key 'qdrant_initialised' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseModels {
    Write-Header 'Phase 6 / 9 - AI models (Ollama)'
    if (-not (Test-CommandExists 'ollama')) { throw 'ollama is not on PATH.' }

    $installed = ''
    try { $installed = (& ollama list) 2>&1 | Out-String } catch { $installed = '' }

    foreach ($model in @('qwen2.5', 'qwen2.5vl')) {
        Write-Step "Model: $model"
        if ($installed -match [regex]::Escape($model)) {
            Write-Ok "$model already present."
            continue
        }
        Write-WarnLine "$model is not downloaded yet (this is several GB)."
        if (Confirm-Gate -Message "Download $model now?" -DefaultYes) {
            & ollama pull $model
            if ($LASTEXITCODE -ne 0) { throw "ollama pull $model failed." }
            Write-Ok "$model downloaded."
        }
        else {
            Write-WarnLine "Skipped $model. The chatbot will not work fully until it is pulled."
        }
    }
    Write-Info 'Note: the BGE-M3 embedding model (~2 GB) downloads automatically on first ingestion.'
    Set-StateValue -Key 'models_checked' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseKnowledge {
    Write-Header 'Phase 7 / 9 - Knowledge sources'
    if (-not (Test-Path $paths.KnowledgeYaml)) {
        throw "Missing $($paths.KnowledgeYaml)."
    }

    $guidance = @(
        'Edit knowledge_sources.yaml to point at YOUR folders and URLs.',
        '  - Windows paths: use forward slashes (D:/Docs/Policies) OR quote them.',
        "  - Each url entry needs a 'url:' and an integer 'depth:' (e.g. depth: 1).",
        '  - Supported files: .pdf .docx .pptx .xlsx .csv .html .htm .png .jpg .jpeg .tiff',
        '  - Tip: start with ONE small folder for a fast first ingest.'
    )

    if (Confirm-Gate -Message 'Open knowledge_sources.yaml to review/edit it now?' -DefaultYes) {
        Open-AndWait -Path $paths.KnowledgeYaml -Guidance $guidance
    }

    Write-Step 'Validating the manifest with a dry run'
    while ($true) {
        $res = Invoke-EkhPython -Arguments @('-m', 'scripts.ingest', '--dry-run') -WorkingDirectory $paths.RepoRoot
        Write-Info $res.Output.Trim()
        if ($res.ExitCode -eq 0) {
            Write-Ok 'Manifest is valid (dry run succeeded).'
            break
        }
        Write-Fail 'The dry run failed (see message above).'
        if (-not (Confirm-Gate -Message 'Re-edit knowledge_sources.yaml and try again?' -DefaultYes)) {
            throw 'Knowledge source validation failed; aborting Setup.'
        }
        Open-AndWait -Path $paths.KnowledgeYaml -Guidance $guidance
    }
    Set-StateValue -Key 'knowledge_validated' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseIngest {
    param([switch]$SkipConfirm)
    Write-Header 'Phase 8 / 9 - Ingestion'
    if (-not $SkipConfirm) {
        if (-not (Confirm-Gate -Message 'Run the real ingestion now (embeds and stores your documents)?' -DefaultYes)) {
            Write-WarnLine 'Skipped ingestion. You can run it later with: .\deploy.ps1 -Mode Ingest'
            return
        }
    }
    $args = @('-m', 'scripts.ingest')
    if ($NoPrune) { $args += '--no-prune' }
    Write-Step 'Ingesting (first run also downloads BGE-M3, ~2 GB)'
    $res = Invoke-EkhPython -Arguments $args -WorkingDirectory $paths.RepoRoot -PassThruOutput
    if ($res.ExitCode -ne 0) { throw 'Ingestion failed.' }
    Write-Ok 'Ingestion complete.'
    Set-StateValue -Key 'last_ingest' -Value (Get-Date -Format 'o')
}

function Invoke-PhaseStartAndHealth {
    Write-Header 'Phase 9 / 9 - Start services & health check'
    if (Confirm-Gate -Message 'Start all services now?' -DefaultYes) {
        Invoke-Start
        Write-Step 'Running the stack smoke test'
        $res = Invoke-EkhPython -Arguments @('-m', 'scripts.smoke_test') -WorkingDirectory $paths.RepoRoot
        Write-Info $res.Output.Trim()
        if ($res.ExitCode -eq 0) { Write-Ok 'Smoke test passed.' }
        else { Write-WarnLine 'Smoke test reported failures (see above).' }
    }
    else {
        Write-Info 'You can start services later with: .\deploy.ps1 -Mode Start'
    }
}

# --------------------------------------------------------------------------- #
# Modes
# --------------------------------------------------------------------------- #
function Invoke-Setup {
    Write-Header 'Enterprise Knowledge Hub - Guided Setup'
    Invoke-PhasePreflight
    Invoke-PhaseBootstrap
    Invoke-PhaseEnv
    Invoke-PhaseMigrations
    Invoke-PhaseVectorStore
    Invoke-PhaseModels
    Invoke-PhaseKnowledge
    Invoke-PhaseIngest
    Invoke-PhaseStartAndHealth

    Write-Header 'Setup complete'
    Write-Ok 'Chat UI:        http://localhost:8501'
    Write-Ok 'Backend health: http://localhost:8000/api/v1/health/detail'
    Write-Info 'Daily use: .\deploy.ps1 -Mode Start  (and -Mode Stop to shut down).'
    Write-Info 'Refresh knowledge: .\deploy.ps1 -Mode Ingest'
}

function Start-OneService {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Title,
        [Parameter(Mandatory)][int]$Port,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$Command,
        [string]$StateKey,
        [string]$HealthUrl
    )
    Write-Step $Name
    if (Test-Port -Port $Port) {
        Write-Ok "$Name already listening on :$Port (left as-is)."
        return
    }
    $proc = Start-ServiceWindow -Title $Title -WorkingDirectory $WorkingDirectory -Command $Command
    if ($StateKey) { Set-StateValue -Key $StateKey -Value $proc.Id }
    if ($HealthUrl) {
        if (Wait-Http -Url $HealthUrl -TimeoutSec 45) {
            Write-Ok "$Name is responding."
        }
        else {
            Write-WarnLine "$Name did not respond on $HealthUrl yet; check its window."
        }
    }
}

function Invoke-Start {
    Write-Header 'Starting services'

    if (-not (Test-Path $paths.EnvBackend)) {
        Write-Fail 'backend\.env not found. Run: .\deploy.ps1 -Mode Setup'
        return
    }
    if (-not (Test-Path $paths.VenvPython)) {
        Write-Fail 'Virtual environment not found. Run: .\deploy.ps1 -Mode Setup'
        return
    }
    Sync-EnvFiles | Out-Null

    # Qdrant
    Start-OneService -Name 'Qdrant' -Title 'EKH: Qdrant' -Port 6333 `
        -WorkingDirectory (Split-Path -Parent $paths.QdrantExe) `
        -Command "& '$($paths.QdrantExe)'" -StateKey 'qdrant_pid' `
        -HealthUrl 'http://localhost:6333/'

    # Ollama
    Start-OneService -Name 'Ollama' -Title 'EKH: Ollama' -Port 11434 `
        -WorkingDirectory $paths.RepoRoot `
        -Command 'ollama serve' -StateKey 'ollama_pid' `
        -HealthUrl 'http://localhost:11434/'

    # Backend (FastAPI)
    Start-OneService -Name 'Backend (FastAPI)' -Title 'EKH: Backend' -Port 8000 `
        -WorkingDirectory $paths.BackendDir `
        -Command "& '$($paths.VenvPython)' -m uvicorn app.main:app --host 0.0.0.0 --port 8000" `
        -StateKey 'backend_pid' -HealthUrl 'http://localhost:8000/health'

    # Frontend (Streamlit) - first run installs its dependencies.
    Write-Step 'Frontend dependencies'
    if (-not (Get-StateValue -Key 'frontend_deps_installed')) {
        Write-Info 'Installing frontend dependencies...'
        Push-Location $paths.FrontendDir
        try {
            & python -m pip install -r (Join-Path $paths.FrontendDir 'requirements.txt')
            if ($LASTEXITCODE -eq 0) {
                Set-StateValue -Key 'frontend_deps_installed' -Value (Get-Date -Format 'o')
                Write-Ok 'Frontend dependencies installed.'
            }
            else {
                Write-WarnLine 'Frontend dependency install reported an error.'
            }
        }
        finally { Pop-Location }
    }
    else {
        Write-Ok 'Frontend dependencies already installed.'
    }

    Start-OneService -Name 'Frontend (Streamlit)' -Title 'EKH: Frontend' -Port 8501 `
        -WorkingDirectory $paths.FrontendDir `
        -Command 'python -m streamlit run streamlit_app.py' `
        -StateKey 'frontend_pid' -HealthUrl 'http://localhost:8501/'

    Write-Header 'Services started'
    Write-Ok 'Chat UI:        http://localhost:8501'
    Write-Ok 'Backend health: http://localhost:8000/api/v1/health/detail'
}

function Invoke-Stop {
    Write-Header 'Stopping services'
    $keys = @(
        @{ Key = 'frontend_pid'; Name = 'Frontend (Streamlit)' },
        @{ Key = 'backend_pid'; Name = 'Backend (FastAPI)' },
        @{ Key = 'ollama_pid'; Name = 'Ollama' },
        @{ Key = 'qdrant_pid'; Name = 'Qdrant' }
    )
    $any = $false
    foreach ($entry in $keys) {
        $pidValue = Get-StateValue -Key $entry.Key
        if ($pidValue) {
            $proc = Get-Process -Id ([int]$pidValue) -ErrorAction SilentlyContinue
            if ($proc) {
                Write-Step "Stopping $($entry.Name) (PID $pidValue)"
                Stop-ProcessTree -ProcessId ([int]$pidValue)
                Write-Ok "$($entry.Name) stopped."
                $any = $true
            }
            else {
                Write-Info "$($entry.Name) was not running."
            }
            Set-StateValue -Key $entry.Key -Value $null
        }
    }
    if (-not $any) {
        Write-Info 'No tracked services were running.'
    }
    Write-Info 'Note: an Ollama background service (if installed) is left untouched.'
}

function Invoke-Ingest {
    Write-Header 'Knowledge base refresh'
    if (-not (Test-Path $paths.VenvPython)) {
        Write-Fail 'Virtual environment not found. Run: .\deploy.ps1 -Mode Setup'
        return
    }
    Sync-EnvFiles | Out-Null

    Write-Step 'Dry run (preview only, no changes)'
    $dry = Invoke-EkhPython -Arguments @('-m', 'scripts.ingest', '--dry-run') -WorkingDirectory $paths.RepoRoot
    Write-Info $dry.Output.Trim()
    if ($dry.ExitCode -ne 0) {
        Write-Fail 'Dry run failed; fix knowledge_sources.yaml and retry.'
        return
    }
    if (-not (Confirm-Gate -Message 'Proceed with the real ingestion?' -DefaultYes)) {
        Write-Info 'Cancelled. No changes made.'
        return
    }
    Invoke-PhaseIngest -SkipConfirm
}

function Invoke-Doctor {
    Write-Header 'Doctor - read-only health report'

    Write-Step 'Prerequisites'
    $results = Test-Prereqs
    Show-PrereqTable -Results $results | Out-Null

    if (Test-Path $paths.VenvPython) {
        Write-Step 'Stack smoke test'
        $res = Invoke-EkhPython -Arguments @('-m', 'scripts.smoke_test') -WorkingDirectory $paths.RepoRoot
        Write-Info $res.Output.Trim()
    }
    else {
        Write-WarnLine 'Virtual environment not present; run Setup before the smoke test.'
    }

    Write-Step 'Backend health endpoint'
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
        Write-Info 'Backend is not running (start it with -Mode Start).'
    }
}

function Invoke-Status {
    Write-Header 'Status'

    Write-Step 'Completed phases'
    $state = Get-State
    $phaseKeys = @(
        'preflight_ok', 'env_validated', 'migrations_applied', 'qdrant_initialised',
        'models_checked', 'knowledge_validated', 'last_ingest'
    )
    foreach ($key in $phaseKeys) {
        $val = $null
        $prop = $state.PSObject.Properties[$key]
        if ($prop) { $val = $prop.Value }
        if ($val) { Write-Ok ("{0,-22} {1}" -f $key, $val) }
        else { Write-Info ("{0,-22} (not done)" -f $key) }
    }

    Write-Step 'Listening services'
    $ports = @(
        @{ Name = 'Qdrant'; Port = 6333 },
        @{ Name = 'Ollama'; Port = 11434 },
        @{ Name = 'Backend'; Port = 8000 },
        @{ Name = 'Frontend'; Port = 8501 }
    )
    foreach ($p in $ports) {
        if (Test-Port -Port $p.Port) { Write-Ok ("{0,-10} :{1} listening" -f $p.Name, $p.Port) }
        else { Write-Info ("{0,-10} :{1} not listening" -f $p.Name, $p.Port) }
    }
}

# --------------------------------------------------------------------------- #
# Menu
# --------------------------------------------------------------------------- #
function Show-Menu {
    while ($true) {
        Write-Header 'Enterprise Knowledge Hub - Deployment'
        Write-Host '  1) Setup    - first-time / re-run guided setup'
        Write-Host '  2) Start    - start the services'
        Write-Host '  3) Stop     - stop the services'
        Write-Host '  4) Ingest   - refresh the knowledge base'
        Write-Host '  5) Doctor   - health check'
        Write-Host '  6) Status   - what is done / running'
        Write-Host '  Q) Quit'
        $choice = Read-Host -Prompt 'Choose an option'
        switch ($choice.Trim().ToLowerInvariant()) {
            '1' { Invoke-Setup }
            '2' { Invoke-Start }
            '3' { Invoke-Stop }
            '4' { Invoke-Ingest }
            '5' { Invoke-Doctor }
            '6' { Invoke-Status }
            'q' { return }
            default { Write-WarnLine 'Invalid choice.' }
        }
    }
}

# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #
try {
    switch ($Mode) {
        'Setup'  { Invoke-Setup }
        'Start'  { Invoke-Start }
        'Stop'   { Invoke-Stop }
        'Ingest' { Invoke-Ingest }
        'Doctor' { Invoke-Doctor }
        'Status' { Invoke-Status }
        default  { Show-Menu }
    }
}
catch {
    Write-Host ''
    Write-Fail $_.Exception.Message
    exit 1
}
