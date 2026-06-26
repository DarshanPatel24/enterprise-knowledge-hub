<#
.SYNOPSIS
    One-time central-server setup: IIS reverse proxy with Windows Authentication,
    Windows Firewall rule, and an at-startup Scheduled Task that launches the
    Enterprise Knowledge Hub services.

.DESCRIPTION
    Run this ONCE on the central host, in an elevated PowerShell, after the app
    already works locally (deploy.ps1 -Mode Setup succeeded) and after
    frontend\.streamlit\config.toml is present.

    It performs the operator steps that make the app reachable at
    http://<HOSTNAME>:8501 for domain colleagues, with seamless Windows
    single-sign-on:

      1. Installs the required IIS features (Web Server, WebSockets, Windows
         Authentication, Management Console).
      2. Verifies the URL Rewrite + Application Request Routing (ARR) modules are
         installed (these are separate Microsoft downloads) and enables the
         server-level ARR proxy.
      3. Creates an IIS site on the public port (default 8501) whose web.config
         reverse-proxies to the private Streamlit port (default 8502), with
         Anonymous auth OFF and Windows Authentication ON.
      4. Opens inbound TCP <PublicPort> on the Domain firewall profile only.
      5. Registers a Scheduled Task that runs deploy\start-server.ps1 at startup
         (whether or not a user is logged on).

    It does NOT expose the backend (8000), Qdrant (6333) or Ollama (11434):
    those remain loopback-only.

.PARAMETER PublicPort
    The network-facing port the IIS proxy listens on. Default 8501.

.PARAMETER StreamlitPort
    The private loopback port Streamlit listens on. Must match
    frontend\.streamlit\config.toml. Default 8502.

.PARAMETER ServiceAccountName
    Optional. domain\user (or .\user) to run the startup Scheduled Task as. You
    will be prompted for the password. Recommended: a dedicated domain service
    account that has a SQL Server login (for Windows-trusted DB auth) and can
    read this repository. If omitted, the task runs as SYSTEM (works for many
    setups, but SYSTEM has its own SQL identity and PATH).

.PARAMETER SkipFeatures
    Skip the Windows feature installation step (use if already installed).

.PARAMETER SkipTask
    Skip registering the Scheduled Task.

.EXAMPLE
    .\deploy\setup-server.ps1 -ServiceAccountName 'CONTOSO\svc-ekh'
    Full setup, running the startup task as a domain service account.
#>
[CmdletBinding()]
param(
    [int]$PublicPort = 8501,
    [int]$StreamlitPort = 8502,
    [string]$ServiceAccountName,
    [switch]$SkipFeatures,
    [switch]$SkipTask
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

Import-Module (Join-Path $PSScriptRoot 'EKH.Common.psm1') -Force
$paths = Get-EkhPaths

$siteName = 'EnterpriseKnowledgeHub'
$sitePhysicalPath = Join-Path $paths.DeployDir 'iis'
$startScript = Join-Path $paths.DeployDir 'start-server.ps1'
$taskName = 'EnterpriseKnowledgeHub-Startup'

# --------------------------------------------------------------------------- #
# 0. Preconditions
# --------------------------------------------------------------------------- #
Write-Header 'Central-server setup'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Fail 'This script must be run from an ELEVATED PowerShell (Run as administrator).'
    return
}

if (-not (Test-Path (Join-Path $sitePhysicalPath 'web.config'))) {
    Write-Fail "Missing $sitePhysicalPath\web.config (expected in the repo)."
    return
}
if (-not (Test-Path (Join-Path $paths.FrontendDir '.streamlit\config.toml'))) {
    Write-WarnLine 'frontend\.streamlit\config.toml not found; Streamlit may not bind to the private port.'
}

# --------------------------------------------------------------------------- #
# 1. IIS features
# --------------------------------------------------------------------------- #
if (-not $SkipFeatures) {
    Write-Step 'Installing IIS features'
    if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) {
        # Windows Server
        $features = @('Web-Server', 'Web-WebSockets', 'Web-Windows-Auth', 'Web-Mgmt-Console')
        Install-WindowsFeature -Name $features -IncludeManagementTools | Out-Null
    }
    elseif (Get-Command Enable-WindowsOptionalFeature -ErrorAction SilentlyContinue) {
        # Windows client (10/11)
        $features = @(
            'IIS-WebServerRole', 'IIS-WebServer', 'IIS-CommonHttpFeatures',
            'IIS-WindowsAuthentication', 'IIS-WebSockets', 'IIS-ManagementConsole'
        )
        foreach ($f in $features) {
            Enable-WindowsOptionalFeature -Online -FeatureName $f -All -NoRestart -ErrorAction SilentlyContinue | Out-Null
        }
    }
    else {
        Write-WarnLine 'Could not find a feature-install cmdlet; install IIS features manually.'
    }
    Write-Ok 'IIS features ensured.'
}

Import-Module WebAdministration -ErrorAction Stop

# --------------------------------------------------------------------------- #
# 2. URL Rewrite + ARR prerequisites and proxy enable
# --------------------------------------------------------------------------- #
Write-Step 'Checking URL Rewrite + ARR modules'
$modules = (Get-WebGlobalModule | Select-Object -ExpandProperty Name)
$hasRewrite = $modules -contains 'RewriteModule'
$hasArr = ($modules | Where-Object { $_ -like 'ApplicationRequestRouting*' }).Count -gt 0

if (-not $hasRewrite -or -not $hasArr) {
    Write-Fail 'Missing required IIS modules. Install these (separate Microsoft downloads), then re-run:'
    if (-not $hasRewrite) { Write-Info '  URL Rewrite 2.1:   https://www.iis.net/downloads/microsoft/url-rewrite' }
    if (-not $hasArr) { Write-Info '  ARR 3.0:           https://www.iis.net/downloads/microsoft/application-request-routing' }
    return
}
Write-Ok 'URL Rewrite + ARR present.'

Write-Step 'Enabling ARR server proxy'
Set-WebConfigurationProperty -PSPath 'MACHINE/WEBROOT/APPHOST' `
    -Filter 'system.webServer/proxy' -Name 'enabled' -Value 'True'
Write-Ok 'ARR proxy enabled.'

# --------------------------------------------------------------------------- #
# 3. Create / update the reverse-proxy site on the public port
# --------------------------------------------------------------------------- #
Write-Step "Configuring IIS site '$siteName' on port $PublicPort"

# Grant the IIS app-pool identity read access to the site folder.
& icacls $sitePhysicalPath /grant 'IIS_IUSRS:(OI)(CI)RX' /T | Out-Null

if (Get-Website -Name $siteName -ErrorAction SilentlyContinue) {
    Write-Info "Site '$siteName' already exists; updating binding/path."
    Set-ItemProperty "IIS:\Sites\$siteName" -Name physicalPath -Value $sitePhysicalPath
}
else {
    New-Website -Name $siteName -Port $PublicPort -PhysicalPath $sitePhysicalPath -Force | Out-Null
    Write-Ok "Created site '$siteName'."
}

# Make sure no OTHER site (e.g. Default Web Site on :80) collides; we only manage ours.
Write-Step 'Applying Windows Authentication (Anonymous OFF / Windows ON)'
Set-WebConfigurationProperty -PSPath 'IIS:\' -Location $siteName `
    -Filter 'system.webServer/security/authentication/anonymousAuthentication' `
    -Name 'enabled' -Value 'False'
Set-WebConfigurationProperty -PSPath 'IIS:\' -Location $siteName `
    -Filter 'system.webServer/security/authentication/windowsAuthentication' `
    -Name 'enabled' -Value 'True'
Write-Ok 'Windows Authentication enabled for the site.'

Restart-WebItem "IIS:\Sites\$siteName" -ErrorAction SilentlyContinue

# --------------------------------------------------------------------------- #
# 4. Firewall: inbound public port, Domain profile only
# --------------------------------------------------------------------------- #
Write-Step "Configuring firewall for TCP $PublicPort (Domain profile only)"
$ruleName = "EKH Web ($PublicPort)"
Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow `
    -Protocol TCP -LocalPort $PublicPort -Profile Domain | Out-Null
Write-Ok "Firewall rule '$ruleName' added (Domain profile)."

# --------------------------------------------------------------------------- #
# 5. Scheduled Task: run the startup script at boot
# --------------------------------------------------------------------------- #
if (-not $SkipTask) {
    Write-Step "Registering startup Scheduled Task '$taskName'"
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$startScript`""
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)

    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    }

    if ($ServiceAccountName) {
        $cred = Get-Credential -UserName $ServiceAccountName `
            -Message "Password for the EKH startup task account ($ServiceAccountName)"
        Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
            -Settings $settings -RunLevel Highest `
            -User $cred.UserName -Password $cred.GetNetworkCredential().Password | Out-Null
        Write-Ok "Task registered to run as $($cred.UserName)."
    }
    else {
        $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' `
            -LogonType ServiceAccount -RunLevel Highest
        Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
            -Settings $settings -Principal $principal | Out-Null
        Write-WarnLine 'Task registered to run as SYSTEM. If the app uses Windows-trusted SQL auth,'
        Write-WarnLine 'prefer a dedicated service account: re-run with -ServiceAccountName.'
    }
}

# --------------------------------------------------------------------------- #
# Done
# --------------------------------------------------------------------------- #
Write-Header 'Central-server setup complete'
Write-Ok  "Public URL:  http://$env:COMPUTERNAME`:$PublicPort"
Write-Info 'Next steps:'
Write-Info "  1. Start the app now:  .\deploy\start-server.ps1   (or reboot to test the task)"
Write-Info "  2. From a colleague's domain laptop, open the Public URL above."
Write-Info '  3. Confirm 8000/6333/11434 are NOT reachable from other machines.'
