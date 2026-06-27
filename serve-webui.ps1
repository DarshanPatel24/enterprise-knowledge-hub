<#
.SYNOPSIS
    Publish the Enterprise Knowledge Hub chat web UI so colleagues on your network
    can open it in their browser (for lessons-learned Q&A and general use).

.DESCRIPTION
    The chatbot is anonymous - there is no login - so "publishing" it means
    starting the full stack via deploy.ps1 -Start. Streamlit binds to all
    interfaces; the backend/Qdrant/Ollama stay on localhost, so only the web UI
    is reachable from other machines.

    SECURITY: This script never changes your firewall. It only *checks* whether
    inbound TCP for the web UI port is already allowed and, if not, prints the
    exact steps for you (or your administrator) to apply manually. Creating
    firewall rules is a deliberate, audited action that must be done by a human.

    After it starts, the script prints the shareable URL(s) - http://<HOST>:8501 -
    that colleagues can open.

.PARAMETER Stop
    Stop the stack.

.PARAMETER Port
    The Streamlit web UI port to check and publish. Default 8501.

.EXAMPLE
    .\serve-webui.ps1
    Check the firewall, start the stack, and print the shareable URLs.

.EXAMPLE
    .\serve-webui.ps1 -Stop
    Stop the stack.
#>
[CmdletBinding()]
param(
    [switch]$Stop,
    [int]$Port = 8501,
    [string]$RuleName = 'EnterpriseKnowledgeHub-WebUI'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Deploy = Join-Path $PSScriptRoot 'deploy.ps1'
if (-not (Test-Path $Deploy)) { throw "deploy.ps1 not found next to this script ($Deploy)." }

function Write-Ok { param([string]$T) Write-Host "    [OK]   $T" -ForegroundColor Green }
function Write-WarnLine { param([string]$T) Write-Host "    [WARN] $T" -ForegroundColor Yellow }
function Write-Info { param([string]$T) Write-Host "    $T" -ForegroundColor Gray }

function Test-PortInRuleSpec {
    # Returns $true if $Port falls within a firewall LocalPort spec
    # (handles 'Any', single ports, comma lists, and ranges like '8000-8100').
    param([string]$Spec, [int]$Port)
    if ([string]::IsNullOrWhiteSpace($Spec)) { return $false }
    if ($Spec -eq 'Any') { return $true }
    foreach ($tok in ($Spec -split ',')) {
        $t = $tok.Trim()
        if ($t -match '^\d+$') {
            if ([int]$t -eq $Port) { return $true }
        }
        elseif ($t -match '^(\d+)\s*-\s*(\d+)$') {
            if ($Port -ge [int]$Matches[1] -and $Port -le [int]$Matches[2]) { return $true }
        }
    }
    return $false
}

function Test-FirewallPortOpen {
    # READ-ONLY: returns $true if an enabled inbound Allow rule covers TCP $Port,
    # $false if none was found, or $null if firewall state could not be read.
    param([int]$Port)
    if (-not (Get-Command Get-NetFirewallRule -ErrorAction SilentlyContinue)) { return $null }
    try {
        $rules = Get-NetFirewallRule -Direction Inbound -Action Allow -Enabled True -ErrorAction Stop
    }
    catch {
        return $null
    }
    foreach ($rule in $rules) {
        $filters = $rule | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue
        foreach ($f in $filters) {
            if (($f.Protocol -eq 'TCP' -or $f.Protocol -eq 'Any') -and (Test-PortInRuleSpec $f.LocalPort $Port)) {
                return $true
            }
        }
    }
    return $false
}

# --------------------------------------------------------------------------- #
# Stop
# --------------------------------------------------------------------------- #
if ($Stop) {
    & $Deploy -Stop
    exit $LASTEXITCODE
}

# --------------------------------------------------------------------------- #
# Check (read-only) whether the web UI port is allowed through the firewall.
# This script never creates, modifies, or removes firewall rules.
# --------------------------------------------------------------------------- #
Write-Host ''
Write-Host '==> Checking firewall for the web UI port (read-only)' -ForegroundColor White
$portOpen = Test-FirewallPortOpen -Port $Port
if ($portOpen -eq $true) {
    Write-Ok "Inbound TCP $Port is already allowed - colleagues on the network can reach the web UI."
}
else {
    if ($null -eq $portOpen) {
        Write-WarnLine "Could not read the Windows Firewall state, so the port status is unknown."
    }
    else {
        Write-WarnLine "Inbound TCP $Port does not appear to be allowed - only this machine can reach the web UI."
    }
    Write-Host ''
    Write-Info 'This script will NOT change your firewall. To let colleagues connect, ask an'
    Write-Info 'administrator to add an inbound rule using EITHER of these steps:'
    Write-Host ''
    Write-Info 'Option A - elevated PowerShell (Run as administrator), one command:'
    Write-Host ("      New-NetFirewallRule -DisplayName '{0}' -Direction Inbound -Action Allow -Protocol TCP -LocalPort {1} -Profile Domain,Private" -f $RuleName, $Port) -ForegroundColor Cyan
    Write-Host ''
    Write-Info 'Option B - Windows Defender Firewall GUI:'
    Write-Info '      1. Run  wf.msc  (Windows Defender Firewall with Advanced Security).'
    Write-Info '      2. Inbound Rules -> New Rule... -> Port -> Next.'
    Write-Info ("      3. TCP, Specific local ports: {0} -> Next." -f $Port)
    Write-Info '      4. Allow the connection -> Next.'
    Write-Info '      5. Tick Domain and Private (leave Public unticked) -> Next.'
    Write-Info ("      6. Name it '{0}' -> Finish." -f $RuleName)
    Write-Host ''
    Write-Info 'After the rule is added, re-run this script to confirm the port shows as allowed.'
}

# --------------------------------------------------------------------------- #
# Start the stack
# --------------------------------------------------------------------------- #
& $Deploy -Start
$startCode = $LASTEXITCODE

# --------------------------------------------------------------------------- #
# Print the shareable URLs
# --------------------------------------------------------------------------- #
Write-Host ''
Write-Host '==> Share these with your colleagues' -ForegroundColor White
Write-Ok ("By name:  http://{0}:{1}" -f $env:COMPUTERNAME, $Port)
try {
    $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -ExpandProperty IPAddress -Unique
    foreach ($ip in $ips) {
        Write-Ok ("By IP:    http://{0}:{1}" -f $ip, $Port)
    }
}
catch {
    Write-Info 'Could not enumerate local IPv4 addresses (use the machine name URL above).'
}
Write-Info 'There is no login - anyone who can reach the URL can ask the chatbot questions.'
Write-Info 'Stop sharing with:  .\serve-webui.ps1 -Stop'

exit $startCode
