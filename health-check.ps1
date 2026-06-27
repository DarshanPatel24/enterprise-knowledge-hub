<#
.SYNOPSIS
    Health check and testing for the Enterprise Knowledge Hub stack.

.DESCRIPTION
    Runs the built-in stack smoke test (SQL Server, Qdrant, both Ollama models, and
    the BGE-M3 embeddings) and queries the backend health endpoint - exactly like
    DEPLOYMENT_GUIDE.md Step 11. A thin wrapper around deploy.ps1 -Verify so there
    is a single source of truth.

    Exit code is 0 when the smoke test passes, non-zero otherwise, so it can be
    used in monitoring or CI-style checks.

.EXAMPLE
    .\health-check.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Deploy = Join-Path $PSScriptRoot 'deploy.ps1'
if (-not (Test-Path $Deploy)) { throw "deploy.ps1 not found next to this script ($Deploy)." }

& $Deploy -Verify
exit $LASTEXITCODE
