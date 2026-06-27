<#
.SYNOPSIS
    Start (or stop) every service the chatbot needs: Qdrant, Ollama, the FastAPI
    backend, and the Streamlit frontend.

.DESCRIPTION
    Thin wrapper around deploy.ps1 so there is one source of truth. Starting brings
    up all services (each in its own window), waits for them to respond, and runs a
    quick health check - exactly like DEPLOYMENT_GUIDE.md Step 10-11. SQL Server is
    a Windows service and is expected to already be running; the script checks it.

.PARAMETER Stop
    Stop the services instead of starting them.

.EXAMPLE
    .\start-stack.ps1
    Start the whole stack for daily use.

.EXAMPLE
    .\start-stack.ps1 -Stop
    Stop the stack.
#>
[CmdletBinding()]
param(
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Deploy = Join-Path $PSScriptRoot 'deploy.ps1'
if (-not (Test-Path $Deploy)) { throw "deploy.ps1 not found next to this script ($Deploy)." }

if ($Stop) {
    & $Deploy -Stop
}
else {
    & $Deploy -Start
}
exit $LASTEXITCODE
