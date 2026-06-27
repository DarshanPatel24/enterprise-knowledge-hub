<#
.SYNOPSIS
    Unattended knowledge-base ingestion for the Enterprise Knowledge Hub, suitable
    for Windows Task Scheduler.

.DESCRIPTION
    Runs the offline ingestion (DEPLOYMENT_GUIDE.md Step 9) without any prompts and
    writes a timestamped log file under logs\ingestion\. It is a thin, single-
    source-of-truth wrapper around deploy.ps1 (-Ingest -Yes), so it follows the
    exact same procedure as a manual run.

    Modes:
      (default)     Run a real ingestion now, unattended, and log it.
      -Test         Run a dry-run only (writes nothing) to prove the pipeline works.
      -Register     Create a daily Scheduled Task that runs this script.
      -Unregister   Remove that Scheduled Task.

    Exit code is 0 on success, non-zero on failure, so Task Scheduler can detect
    and report problems.

.PARAMETER Test
    Validate the ingestion pipeline with a dry-run (no writes) and exit.

.PARAMETER Register
    Register a daily Windows Scheduled Task that runs this script unattended.

.PARAMETER Unregister
    Remove the Scheduled Task created by -Register.

.PARAMETER At
    Time of day for the daily task (24h 'HH:mm'). Default '02:00'.

.PARAMETER TaskName
    Name of the Scheduled Task. Default 'EnterpriseKnowledgeHub-Ingestion'.

.PARAMETER NoPrune
    Keep documents whose source files were removed (passes --no-prune).

.EXAMPLE
    .\run-ingestion.ps1
    Run ingestion now, unattended, and log it.

.EXAMPLE
    .\run-ingestion.ps1 -Test
    Prove the pipeline works without writing anything.

.EXAMPLE
    .\run-ingestion.ps1 -Register -At 02:30
    Schedule a daily 02:30 ingestion.
#>
[CmdletBinding(DefaultParameterSetName = 'Run')]
param(
    [Parameter(ParameterSetName = 'Test')][switch]$Test,
    [Parameter(ParameterSetName = 'Register')][switch]$Register,
    [Parameter(ParameterSetName = 'Unregister')][switch]$Unregister,
    [Parameter(ParameterSetName = 'Register')][string]$At = '02:00',
    [Parameter(ParameterSetName = 'Register')][Parameter(ParameterSetName = 'Unregister')][string]$TaskName = 'EnterpriseKnowledgeHub-Ingestion',
    [switch]$NoPrune
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot = $PSScriptRoot
$Deploy = Join-Path $RepoRoot 'deploy.ps1'
if (-not (Test-Path $Deploy)) { throw "deploy.ps1 not found next to this script ($Deploy)." }

# --------------------------------------------------------------------------- #
# Register / Unregister the Scheduled Task
# --------------------------------------------------------------------------- #
if ($Register) {
    if (-not (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)) {
        throw 'The ScheduledTasks module is not available on this system.'
    }
    $psExe = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $scriptPath = Join-Path $RepoRoot 'run-ingestion.ps1'
    $argLine = "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`""
    if ($NoPrune) { $argLine += ' -NoPrune' }

    $action = New-ScheduledTaskAction -Execute $psExe -Argument $argLine -WorkingDirectory $RepoRoot
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd `
        -ExecutionTimeLimit (New-TimeSpan -Hours 6)

    # Prefer "run whether the user is logged on or not" without storing a password (S4U).
    # Falls back to "only when logged on" if S4U registration is not permitted.
    try {
        $principal = New-ScheduledTaskPrincipal -UserId ("{0}\{1}" -f $env:USERDOMAIN, $env:USERNAME) `
            -LogonType S4U -RunLevel Limited
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
            -Settings $settings -Principal $principal -Force | Out-Null
        Write-Host "[OK] Scheduled Task '$TaskName' registered (daily at $At, runs whether you are logged on or not)." -ForegroundColor Green
    }
    catch {
        Write-Host "[WARN] S4U registration failed ($($_.Exception.Message))." -ForegroundColor Yellow
        Write-Host "       Falling back to 'run only when logged on'." -ForegroundColor Yellow
        $principal = New-ScheduledTaskPrincipal -UserId ("{0}\{1}" -f $env:USERDOMAIN, $env:USERNAME) `
            -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
            -Settings $settings -Principal $principal -Force | Out-Null
        Write-Host "[OK] Scheduled Task '$TaskName' registered (daily at $At, runs only when you are logged on)." -ForegroundColor Green
    }
    Write-Host "     Test it now with:  Start-ScheduledTask -TaskName '$TaskName'" -ForegroundColor Gray
    Write-Host "     Remove it with:    .\run-ingestion.ps1 -Unregister" -ForegroundColor Gray
    exit 0
}

if ($Unregister) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "[OK] Scheduled Task '$TaskName' removed." -ForegroundColor Green
    }
    else {
        Write-Host "[INFO] No Scheduled Task named '$TaskName' was found." -ForegroundColor Gray
    }
    exit 0
}

# --------------------------------------------------------------------------- #
# Run (or test) ingestion, with logging
# --------------------------------------------------------------------------- #
$logDir = Join-Path $RepoRoot 'logs\ingestion'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$mode = if ($Test) { 'test' } else { 'run' }
$logFile = Join-Path $logDir ("ingestion-{0}-{1}.log" -f $mode, $stamp)

$deployArgs = @{ Ingest = $true; Yes = $true }
if ($Test) { $deployArgs.DryRun = $true }
if ($NoPrune) { $deployArgs.NoPrune = $true }

Write-Host ("[INFO] {0} ingestion starting; logging to {1}" -f $mode, $logFile) -ForegroundColor Gray

$exitCode = 0
Start-Transcript -Path $logFile -Append | Out-Null
try {
    & $Deploy @deployArgs
    $exitCode = $LASTEXITCODE
    if ($null -eq $exitCode) { $exitCode = 0 }
}
catch {
    Write-Host "[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
}
finally {
    Stop-Transcript | Out-Null
}

if ($exitCode -eq 0) {
    Write-Host ("[OK] {0} ingestion completed. Log: {1}" -f $mode, $logFile) -ForegroundColor Green
}
else {
    Write-Host ("[FAIL] {0} ingestion failed (exit {1}). Log: {2}" -f $mode, $exitCode, $logFile) -ForegroundColor Red
}
exit $exitCode
