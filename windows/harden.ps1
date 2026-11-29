#Requires -Version 5.1
<#
.SYNOPSIS
    Debloat, de-clutter and harden Windows 10/11: preinstalled apps, telemetry, ads,
    Start menu, taskbar, Explorer, Copilot/Recall, Edge, and security settings.
.DESCRIPTION
    Run from an elevated PowerShell. Every registry value and service it changes is
    recorded first, so -Restore can put them back; a System Restore point is created
    before anything changes. Removed apps can be reinstalled from the Microsoft Store.
    Safe to rerun: values that are already right are skipped.

    Sections (run in this order; pick with -Only / -Skip):
      apps       remove preinstalled apps and ads (Candy Crush, Clipchamp, News, Teams...)
      privacy    telemetry, advertising ID, activity history, tailored experiences,
                 feedback prompts, error reporting, tracking services and tasks
      ai         Copilot, Recall, Click to Do, AI in Edge
      start      no web/Bing results, ads, recommendations or "suggested" apps in Start
      taskbar    hide search box, Task View, Widgets, Chat, Copilot; add "End task"
      explorer   show extensions and hidden files, open to This PC, classic right-click
                 menu, no recent/frequent files, no OneDrive ads
      ui         dark mode, no lock screen/Settings ads, no welcome or "finish setup"
                 nags, no Sticky Keys prompt, Fast Startup off (dual boot safe)
      power      never sleep or hibernate, the lid does nothing, the screen stays on
                 (aggressive: on battery only, screen off after 15 min, no turbo, CPU
                 max 80%, max efficiency, battery saver always, radios power saving)
      edge       Edge policies: no first run, startup boost, background mode, shopping,
                 sidebar or tracking (Edge itself stays: Windows depends on it)
      onedrive   uninstall OneDrive (skip with -KeepOneDrive; local files are kept)
      xbox       remove Xbox apps and Game Bar, stop Xbox services (skip with -KeepXbox)
      security   Defender PUA + network protection + attack surface reduction rules,
                 SMBv1/PowerShell 2 off, LLMNR/NetBIOS off, NTLMv2 only, no autorun,
                 UAC always notify, LSA protection, firewall on, no Remote Assistance
      updates    no forced restarts while signed in, no peer-to-peer update sharing
      cleanup    temp files, Delivery Optimization cache, component store cleanup

    -Level aggressive adds these (lists in harden.json; -Keep spares device groups):
      storeapps  remove every store/inbox app except harden.json's appxKeep (winget,
                 Windows Security, frameworks, codecs, driver panels). The Store goes too.
                 This can't be undone with -Restore.
      services   set unused services to Manual (start on demand) or Disabled; groups
                 printing, bluetooth, hello, remote are spared with -Keep
      background no background store apps; telemetry task folders off; startup apps
                 not in startupKeep disabled (as Task Manager does it, so reversible)
      pins       Start and taskbar pins from harden.json; installer desktop shortcuts gone
      brave      Brave policies (no Rewards, Wallet, VPN, Leo, News, telemetry...) and
                 Brave as the default browser from the next sign-in
    and extends edge (uninstall Edge, keep WebView2) and updates (no drivers via WU).
.EXAMPLE
    .\windows\harden.ps1 -DryRun              # list what would change; changes nothing
    .\windows\harden.ps1                       # do everything (standard level)
    .\windows\harden.ps1 -Skip onedrive,xbox -TaskbarLeft
    .\windows\harden.ps1 -Only privacy,start,taskbar
    .\windows\harden.ps1 -Level aggressive -Keep bluetooth,hello -DryRun
    .\windows\harden.ps1 -Restore C:\ProgramData\dotfiles\harden-undo-20261030-101500.json
#>
# PSScriptAnalyzer: deliberate style in this script (see .pre-commit-config.yaml).
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingPositionalParameters', '', Justification = 'C, Set-Reg and Remove-Appx are this script''s own terse helpers')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', '', Justification = 'The Keep* and TaskbarLeft switches are read inside the section functions')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = '-DryRun is the preview mechanism, not -WhatIf')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseSingularNouns', '', Justification = 'Section functions are named after their section: apps, updates')]
[CmdletBinding()]
param(
    [switch]$DryRun,
    [ValidateSet('standard', 'aggressive')]
    [string]$Level = 'standard',
    # Aggressive only: device groups whose services stay as they are.
    [ValidateSet('printing', 'bluetooth', 'hello', 'remote')]
    [string[]]$Keep = @(),
    [ValidateSet('apps', 'storeapps', 'privacy', 'services', 'background', 'ai', 'start', 'taskbar', 'pins',
        'explorer', 'ui', 'power', 'edge', 'brave', 'onedrive', 'xbox', 'security', 'updates', 'cleanup')]
    [string[]]$Only = @(),
    [ValidateSet('apps', 'storeapps', 'privacy', 'services', 'background', 'ai', 'start', 'taskbar', 'pins',
        'explorer', 'ui', 'power', 'edge', 'brave', 'onedrive', 'xbox', 'security', 'updates', 'cleanup')]
    [string[]]$Skip = @(),
    # harden.json; found next to this script or downloaded when not given.
    [string]$DataFile,
    [switch]$KeepOneDrive,
    [switch]$KeepXbox,
    # Move the Windows 11 taskbar icons to the left.
    [switch]$TaskbarLeft,
    [switch]$NoRestorePoint,
    # Put back the registry values and services recorded by an earlier run.
    [string]$Restore
)

$ErrorActionPreference = 'Stop'
$RawBase = 'https://raw.githubusercontent.com/devcrypted/dotfiles/main/windows'
$StateDir = [IO.Path]::Combine("$env:ProgramData", 'dotfiles')  # Combine: tests run on Linux, without ProgramData
$script:Undo = New-Object System.Collections.Generic.List[object]
$script:Changes = 0
$script:Notes = New-Object System.Collections.Generic.List[string]
$Build = [Environment]::OSVersion.Version.Build  # 22000+ is Windows 11

function Write-Section([string]$Name) { Write-Host "`n== $Name ==" -ForegroundColor Cyan }
function Write-Change([string]$Text) {
    $script:Changes++
    if ($DryRun) { Write-Host "  ~ $Text" -ForegroundColor Yellow } else { Write-Host "  + $Text" -ForegroundColor Green }
}
function Add-Note([string]$Text) { if (-not $script:Notes.Contains($Text)) { $script:Notes.Add($Text) } }

# --- Registry, services, tasks: each records how to undo itself ---------------------
function Set-Reg {
    param(
        [Parameter(Mandatory)][string]$Path,  # e.g. 'HKCU\Software\...'
        [Parameter(Mandatory)][string]$Name,  # '(Default)' for the key's default value
        [Parameter(Mandatory)][AllowEmptyString()]$Value,
        [ValidateSet('DWord', 'QWord', 'String', 'ExpandString', 'MultiString', 'Binary')]
        [string]$Type = 'DWord'
    )
    $key = "Registry::$Path"
    $existed = $false; $old = $null; $oldKind = $null
    if (Test-Path -LiteralPath $key) {
        $item = Get-Item -LiteralPath $key
        $valueName = if ($Name -eq '(Default)') { '' } else { $Name }
        if ($item.GetValueNames() -contains $valueName) {
            $existed = $true
            $old = $item.GetValue($valueName, $null, 'DoNotExpandEnvironmentNames')
            $oldKind = $item.GetValueKind($valueName).ToString()
            if ("$old" -eq "$Value") { return }
        }
    }
    Write-Change "$Path\$Name = $Value"
    if ($DryRun) { return }
    $script:Undo.Add([pscustomobject]@{ Kind = 'Reg'; Path = $Path; Name = $Name; Existed = $existed; Value = $old; Type = $oldKind })
    if (-not (Test-Path -LiteralPath $key)) { New-Item -Path $key -Force | Out-Null }
    New-ItemProperty -LiteralPath $key -Name $Name -Value $Value -PropertyType $Type -Force | Out-Null
}

function Disable-Svc([string]$Name, [ValidateSet('Disabled', 'Manual')][string]$StartType = 'Disabled') {
    $svc = Get-Service -Name $Name -ErrorAction SilentlyContinue
    if (-not $svc -or $svc.StartType.ToString() -eq $StartType) { return }
    Write-Change "service $Name -> $StartType"
    if ($DryRun) { return }
    $script:Undo.Add([pscustomobject]@{ Kind = 'Service'; Name = $Name; StartType = $svc.StartType.ToString() })
    if ($StartType -eq 'Disabled') { Stop-Service -Name $Name -Force -ErrorAction SilentlyContinue }
    Set-Service -Name $Name -StartupType $StartType -ErrorAction SilentlyContinue
}

function Disable-Task([string]$Path, [string]$Name) {
    $task = Get-ScheduledTask -TaskPath $Path -TaskName $Name -ErrorAction SilentlyContinue
    if (-not $task -or $task.State -eq 'Disabled') { return }
    Write-Change "scheduled task $Path$Name -> disabled"
    if ($DryRun) { return }
    $script:Undo.Add([pscustomobject]@{ Kind = 'Task'; Path = $Path; Name = $Name })
    $task | Disable-ScheduledTask | Out-Null
}

function Remove-Appx([string[]]$Patterns) {
    # Listed once: both lists take seconds, and sections remove dozens of patterns.
    $allInstalled = @(Get-AppxPackage -AllUsers -ErrorAction SilentlyContinue)
    $allProvisioned = @(Get-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue)
    foreach ($pattern in $Patterns) {
        $installed = @($allInstalled | Where-Object Name -Like $pattern)
        $provisioned = @($allProvisioned | Where-Object DisplayName -Like $pattern)
        if (-not $installed -and -not $provisioned) { continue }
        Write-Change "remove app $pattern"
        if ($DryRun) { continue }
        foreach ($pkg in $installed) {
            try { Remove-AppxPackage -Package $pkg.PackageFullName -AllUsers -ErrorAction Stop }
            catch { Write-Host "    could not remove $($pkg.Name): $($_.Exception.Message)" -ForegroundColor DarkYellow }
        }
        # Provisioned packages are what new user accounts get.
        foreach ($pkg in $provisioned) {
            Remove-AppxProvisionedPackage -Online -PackageName $pkg.PackageName -ErrorAction SilentlyContinue | Out-Null
        }
    }
}

function Disable-Feature([string]$Name) {
    $feature = Get-WindowsOptionalFeature -Online -FeatureName $Name -ErrorAction SilentlyContinue
    if (-not $feature -or $feature.State -ne 'Enabled') { return }
    Write-Change "turn off Windows feature $Name"
    if (-not $DryRun) {
        Disable-WindowsOptionalFeature -Online -FeatureName $Name -NoRestart -WarningAction SilentlyContinue | Out-Null
        Add-Note 'Restart Windows to finish turning off Windows features.'
    }
}

# Write a file this script owns (layouts, policies) only when its content differs.
function Write-StateFile([string]$Path, [string]$Content) {
    if ((Test-Path -LiteralPath $Path) -and (Get-Content -Raw -LiteralPath $Path) -eq $Content) { return $false }
    Write-Change "write $Path"
    if ($DryRun) { return $true }
    New-Item -ItemType Directory -Force -Path (Split-Path $Path) | Out-Null
    [IO.File]::WriteAllText($Path, $Content)  # UTF-8, no BOM
    return $true
}

# --- Planning: pure functions over harden.json (tests/windows/harden.Tests.ps1) -------
function Get-HardenData {
    if (-not $script:HardenData) {
        $path = $DataFile
        if (-not $path -and $PSScriptRoot) { $path = Join-Path $PSScriptRoot 'harden.json' }
        if (-not $path -or -not (Test-Path -LiteralPath $path)) {
            $path = Join-Path $env:TEMP 'dotfiles-harden.json'
            Invoke-WebRequest "$RawBase/harden.json" -OutFile $path -UseBasicParsing
        }
        $script:HardenData = Get-Content -Raw -LiteralPath $path | ConvertFrom-Json
    }
    return $script:HardenData
}

function Test-AnyLike([string]$Name, [string[]]$Patterns) {
    foreach ($p in $Patterns) { if ($Name -like $p) { return $true } }
    return $false
}

# Names of the packages the allowlist removes: store or sideloaded ("Developer") apps that
# Windows lets go of, are not frameworks, and match no keep pattern.
function Select-RemovableAppx($Packages, [string[]]$Keep) {
    $Packages | Where-Object {
        $_.SignatureKind -in 'Store', 'Developer' -and -not $_.NonRemovable -and -not $_.IsFramework -and
        -not (Test-AnyLike $_.Name $Keep)
    } | ForEach-Object Name | Select-Object -Unique
}

function Get-ServicePlan($Services, [string[]]$Keep) {
    @($Services | Where-Object { $Keep -notcontains $_.group })
}

# harden.json power setting names -> powercfg subgroup and setting (aliases where powercfg
# has one, Windows' fixed IDs where it doesn't).
$PowerSettingIds = @{
    VIDEOIDLE       = 'SUB_VIDEO', 'VIDEOIDLE'
    ADAPTBRIGHT     = 'SUB_VIDEO', 'ADAPTBRIGHT'
    STANDBYIDLE     = 'SUB_SLEEP', 'STANDBYIDLE'
    HIBERNATEIDLE   = 'SUB_SLEEP', 'HIBERNATEIDLE'
    PROCTHROTTLEMAX = 'SUB_PROCESSOR', 'PROCTHROTTLEMAX'
    ASPM            = 'SUB_PCIEXPRESS', 'ASPM'
    PERFBOOSTMODE   = 'SUB_PROCESSOR', 'be337238-0d82-4146-a960-4f3749d470c7' # gitleaks:allow (turbo boost mode)
    PERFEPP         = 'SUB_PROCESSOR', '36687f9e-e3a5-4dbf-b1dc-15eb381c6863' # gitleaks:allow (energy performance preference)
    LIDACTION       = 'SUB_BUTTONS', '5ca83367-6e45-459f-a27b-476b1d01c936' # gitleaks:allow (lid close action)
    ESBATTTHRESHOLD = 'de830923-a562-41af-a086-e3a2c6bad2da', 'e69653ca-cf7f-4f05-aa73-cb833fa90ad4' # gitleaks:allow (battery saver level)
    WIFIPOWER       = '19cbb8fa-5279-450e-9fac-8a3d5fedd0c1', '12bbebe6-58d6-4636-95bb-3217ef867c1a' # gitleaks:allow (Wi-Fi power saving)
    USBSUSPEND      = '2a737441-1930-4402-8d77-b2bebba308a3', '48e6b7a6-50f5-4782-a5d4-53bb8f07e226' # gitleaks:allow (USB selective suspend)
}
function Resolve-PowerSetting([string]$Name) { $PowerSettingIds[$Name] }

# The power settings for a level: standard's, with aggressive's laid over them per
# power source (ac = plugged in, dc = on battery; $null = leave alone).
function Get-PowerPlan($Power, [string]$Level) {
    $plan = [ordered]@{}
    $levels = if ($Level -eq 'aggressive') { 'standard', 'aggressive' } else { , 'standard' }
    foreach ($l in $levels) {
        foreach ($e in $Power.$l) {
            if (-not $plan.Contains($e.setting)) { $plan[$e.setting] = [pscustomobject]@{ setting = $e.setting; ac = $null; dc = $null } }
            if ($null -ne $e.ac) { $plan[$e.setting].ac = $e.ac }
            if ($null -ne $e.dc) { $plan[$e.setting].dc = $e.dc }
        }
    }
    $plan.Values
}

function Get-SectionNames([string]$Level) {
    $standard = 'apps', 'privacy', 'ai', 'start', 'taskbar', 'explorer', 'ui', 'power', 'edge', 'onedrive', 'xbox',
    'security', 'updates', 'cleanup'
    if ($Level -ne 'aggressive') { return $standard }
    # Each aggressive section runs right after the standard one it builds on.
    $after = @{ apps = 'storeapps'; privacy = 'services', 'background'; taskbar = 'pins'; edge = 'brave' }
    foreach ($name in $standard) { $name; if ($after[$name]) { $after[$name] } }
}

function ConvertTo-XmlText([string]$Text) { [Security.SecurityElement]::Escape($Text) }

# Windows 11 taskbar pins: a Start layout file whose pin list replaces the default one.
function New-TaskbarLayoutXml($Pins) {
    $items = foreach ($pin in $Pins) {
        if ($pin.packagedAppId) { '        <taskbar:UWA AppUserModelID="{0}" />' -f (ConvertTo-XmlText $pin.packagedAppId) }
        elseif ($pin.desktopAppId) { '        <taskbar:DesktopApp DesktopApplicationID="{0}" />' -f (ConvertTo-XmlText $pin.desktopAppId) }
        else { '        <taskbar:DesktopApp DesktopApplicationLinkPath="{0}" />' -f (ConvertTo-XmlText $pin.desktopAppLink) }
    }
    $head = @(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<LayoutModificationTemplate xmlns="http://schemas.microsoft.com/Start/2014/LayoutModification"'
        '  xmlns:defaultlayout="http://schemas.microsoft.com/Start/2014/FullDefaultLayout"'
        '  xmlns:start="http://schemas.microsoft.com/Start/2014/StartLayout"'
        '  xmlns:taskbar="http://schemas.microsoft.com/Start/2014/TaskbarLayout" Version="1">'
        '  <CustomTaskbarLayoutCollection PinListPlacement="Replace">'
        '    <defaultlayout:TaskbarLayout>'
        '      <taskbar:TaskbarPinList>'
    )
    $foot = @(
        '      </taskbar:TaskbarPinList>'
        '    </defaultlayout:TaskbarLayout>'
        '  </CustomTaskbarLayoutCollection>'
        '</LayoutModificationTemplate>'
    )
    ($head + @($items) + $foot) -join "`r`n"
}

# Windows 11 Start pins: the ConfigureStartPins policy's JSON.
function ConvertTo-StartPinsJson($Pins) {
    @{ pinnedList = @($Pins) } | ConvertTo-Json -Depth 4 -Compress
}

# Default apps policy file: each listed link type and file type opens with one app.
function New-DefaultAppsXml($Apps, [string]$ProgId) {
    if (-not $ProgId) { $ProgId = $Apps.progId }
    $lines = foreach ($type in $Apps.types) {
        '  <Association Identifier="{0}" ProgId="{1}" ApplicationName="{2}" />' -f (ConvertTo-XmlText $type),
        (ConvertTo-XmlText $ProgId), (ConvertTo-XmlText $Apps.appName)
    }
    (@('<?xml version="1.0" encoding="UTF-8"?>', '<DefaultAssociations>') + @($lines) + '</DefaultAssociations>') -join "`r`n"
}

# Dot-sourced (by the tests): stop here, with the functions defined and nothing changed.
if ($MyInvocation.InvocationName -eq '.') { return }

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script from an elevated (Administrator) PowerShell.'
}

# --- Restore -----------------------------------------------------------------------
if ($Restore) {
    $records = Get-Content -Raw -LiteralPath $Restore | ConvertFrom-Json
    [array]::Reverse($records)
    foreach ($r in $records) {
        switch ($r.Kind) {
            'Reg' {
                $key = "Registry::$($r.Path)"
                if ($r.Existed) {
                    if (-not (Test-Path -LiteralPath $key)) { New-Item -Path $key -Force | Out-Null }
                    New-ItemProperty -LiteralPath $key -Name $r.Name -Value $r.Value -PropertyType $r.Type -Force | Out-Null
                } else {
                    Remove-ItemProperty -LiteralPath $key -Name $r.Name -ErrorAction SilentlyContinue
                }
            }
            'Service' { Set-Service -Name $r.Name -StartupType $r.StartType -ErrorAction SilentlyContinue }
            'Task' { Enable-ScheduledTask -TaskPath $r.Path -TaskName $r.Name -ErrorAction SilentlyContinue | Out-Null }
            'Power' { powercfg "/set$($r.Side)valueindex" SCHEME_CURRENT $r.Sub $r.Setting $r.Value }
        }
    }
    powercfg /setactive SCHEME_CURRENT
    Write-Host "Restored $($records.Count) setting(s) from $Restore. Sign out and back in (or restart) to see them." -ForegroundColor Green
    return
}

# --- Sections ------------------------------------------------------------------------
$CDM = 'HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager'
$Adv = 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'

function Invoke-Apps {
    Remove-Appx @(
        # Microsoft extras
        'Microsoft.3DBuilder', 'Microsoft.BingFinance', 'Microsoft.BingFoodAndDrink', 'Microsoft.BingHealthAndFitness',
        'Microsoft.BingNews', 'Microsoft.BingSports', 'Microsoft.BingTranslator', 'Microsoft.BingTravel',
        'Microsoft.BingWeather', 'Microsoft.BingSearch', 'Microsoft.Messaging', 'Microsoft.Microsoft3DViewer',
        'Microsoft.MicrosoftOfficeHub', 'Microsoft.MicrosoftSolitaireCollection', 'Microsoft.MixedReality.Portal',
        'Microsoft.NetworkSpeedTest', 'Microsoft.News', 'Microsoft.Office.OneNote', 'Microsoft.Office.Sway',
        'Microsoft.OneConnect', 'Microsoft.People', 'Microsoft.Print3D', 'Microsoft.SkypeApp', 'Microsoft.Todos',
        'Microsoft.WindowsFeedbackHub', 'Microsoft.WindowsMaps', 'Microsoft.GetHelp', 'Microsoft.Getstarted',
        'Microsoft.ZuneMusic', 'Microsoft.ZuneVideo', 'Microsoft.YourPhone', 'Microsoft.PowerAutomateDesktop',
        'Microsoft.549981C3F5F10', # Cortana
        'Microsoft.OutlookForWindows', 'microsoft.windowscommunicationsapps', # new and old Mail/Calendar
        'Microsoft.Windows.DevHome', 'Microsoft.MicrosoftJournal', 'Microsoft.MicrosoftStickyNotes',
        'Microsoft.WindowsSoundRecorder', 'Microsoft.Wallet',
        'Clipchamp.Clipchamp', 'MicrosoftTeams', 'MSTeams', 'MicrosoftCorporationII.MicrosoftFamily',
        'MicrosoftCorporationII.QuickAssist', 'Microsoft.Windows.Ai.Copilot.Provider', 'Microsoft.Copilot',
        'Microsoft.MicrosoftPCManager', 'Microsoft.StartExperiencesApp', # Start menu "Phone Link" pane
        # Preinstalled third-party apps and games
        '*CandyCrush*', '*BubbleWitch*', '*king.com*', '*Disney*', '*Spotify*', '*Facebook*', '*Instagram*',
        '*TikTok*', '*Twitter*', '*Netflix*', '*LinkedIn*', '*AmazonVideo*', '*PrimeVideo*', '*Hulu*',
        '*Duolingo*', '*EclipseManager*', '*ActiproSoftware*', '*AdobePhotoshopExpress*', '*PandoraMedia*',
        '*Flipboard*', '*Shazam*', '*Wunderlist*', '*Royal Revolt*', '*Sway*', '*Dolby*', '*McAfee*',
        '*Norton*', '*ExpressVPN*', '*WinZip*', '*Booking*', '*Picsart*', '*CyberLink*', '*Asphalt*',
        '*MarchofEmpires*', '*HiddenCity*', '*FarmVille*', '*Minecraft*'
    )
    # Stop Windows from silently reinstalling sponsored apps.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\CloudContent' 'DisableWindowsConsumerFeatures' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\CloudContent' 'DisableConsumerAccountStateContent' 1
    foreach ($name in 'ContentDeliveryAllowed', 'FeatureManagementEnabled', 'OemPreInstalledAppsEnabled',
        'PreInstalledAppsEnabled', 'PreInstalledAppsEverEnabled', 'SilentInstalledAppsEnabled',
        'SoftLandingEnabled', 'SystemPaneSuggestionsEnabled') {
        Set-Reg $CDM $name 0
    }
    # Outlook and Dev Home come back through Windows Update unless these markers exist.
    Set-Reg 'HKLM\SOFTWARE\Microsoft\WindowsUpdate\Orchestrator\UScheduler_Oobe\OutlookUpdate' 'workCompleted' 1
    Set-Reg 'HKLM\SOFTWARE\Microsoft\WindowsUpdate\Orchestrator\UScheduler_Oobe\DevHomeUpdate' 'workCompleted' 1
    Add-Note 'Removed apps can be reinstalled from the Microsoft Store (or winget) if you miss one.'
}

function Invoke-StoreApps {
    $keep = @((Get-HardenData).appxKeep.pattern)
    if ($KeepXbox) { $keep += 'Microsoft.Xbox*', 'Microsoft.GamingApp' }
    if ($KeepOneDrive) { $keep += 'Microsoft.OneDriveSync' }
    $installed = @(Get-AppxPackage -AllUsers -ErrorAction SilentlyContinue)
    # Provisioned packages (what new accounts get) carry no flags; frameworks aren't provisioned.
    $provisioned = @(Get-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue |
            ForEach-Object { [pscustomobject]@{ Name = $_.DisplayName; SignatureKind = 'Store'; NonRemovable = $false; IsFramework = $false } })
    $names = @(Select-RemovableAppx -Packages ($installed + $provisioned) -Keep $keep)
    if ($names) {
        Remove-Appx $names
        Add-Note 'Store apps removed by the allowlist cannot be restored with -Restore; reinstall them with winget (or reset Windows).'
    }
    # Nothing comes back by itself, and winget searches only its own catalogue.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\WindowsStore' 'AutoDownload' 2
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\WindowsStore' 'RemoveWindowsStore' 1
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $sources = (winget source list 2>$null) -join "`n"
        if ($sources -match '(?m)^msstore\s') {
            Write-Change 'winget: remove the msstore source'
            if (-not $DryRun) { winget source remove --name msstore 2>$null | Out-Null }
        }
    }
}

function Invoke-Privacy {
    $dc = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\DataCollection'
    Set-Reg $dc 'AllowTelemetry' 0  # Enterprise/Education honour 0; Home/Pro clamp to "required"
    Set-Reg $dc 'MaxTelemetryAllowed' 1
    Set-Reg $dc 'DoNotShowFeedbackNotifications' 1
    Set-Reg $dc 'AllowDeviceNameInTelemetry' 0
    Set-Reg $dc 'LimitDiagnosticLogCollection' 1
    Set-Reg $dc 'LimitDumpCollection' 1
    Set-Reg $dc 'DisableOneSettingsDownloads' 1
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection' 'AllowTelemetry' 0
    Set-Reg 'HKCU\Software\Microsoft\Siuf\Rules' 'NumberOfSIUFInPeriod' 0
    Set-Reg 'HKCU\Software\Microsoft\Siuf\Rules' 'PeriodInNanoSeconds' 0
    # Advertising ID, tailored experiences, language list for websites, app launch tracking.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\AdvertisingInfo' 'DisabledByGroupPolicy' 1
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo' 'Enabled' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Privacy' 'TailoredExperiencesWithDiagnosticDataEnabled' 0
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\CloudContent' 'DisableTailoredExperiencesWithDiagnosticData' 1
    Set-Reg 'HKCU\Control Panel\International\User Profile' 'HttpAcceptLanguageOptOut' 1
    Set-Reg $Adv 'Start_TrackProgs' 0
    # Activity history / Timeline, cloud clipboard, inking and typing personalisation.
    $sys = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\System'
    Set-Reg $sys 'EnableActivityFeed' 0
    Set-Reg $sys 'PublishUserActivities' 0
    Set-Reg $sys 'UploadUserActivities' 0
    Set-Reg $sys 'AllowCrossDeviceClipboard' 0
    Set-Reg 'HKCU\Software\Microsoft\InputPersonalization' 'RestrictImplicitInkCollection' 1
    Set-Reg 'HKCU\Software\Microsoft\InputPersonalization' 'RestrictImplicitTextCollection' 1
    Set-Reg 'HKCU\Software\Microsoft\InputPersonalization\TrainedDataStore' 'HarvestContacts' 0
    Set-Reg 'HKCU\Software\Microsoft\Personalization\Settings' 'AcceptedPrivacyPolicy' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\TabletPC' 'PreventHandwritingDataSharing' 1
    Set-Reg 'HKCU\Software\Microsoft\Input\TIPC' 'Enabled' 0
    # Error reporting, Customer Experience Improvement Program, app compatibility telemetry.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Windows Error Reporting' 'Disabled' 1
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\Windows Error Reporting' 'Disabled' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\SQMClient\Windows' 'CEIPEnable' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\AppCompat' 'AITEnable' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\AppCompat' 'DisableInventory' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\AppCompat' 'DisableUAR' 1
    # Find My Device pings, cloud-optimised content, search history in the cloud.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\FindMyDevice' 'AllowFindMyDevice' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\SearchSettings' 'IsDeviceSearchHistoryEnabled' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\SearchSettings' 'IsMSACloudSearchEnabled' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\SearchSettings' 'IsAADCloudSearchEnabled' 0

    Disable-Svc 'DiagTrack'           # Connected User Experiences and Telemetry
    Disable-Svc 'dmwappushservice'    # WAP push routing, used by telemetry
    Disable-Svc 'diagsvc' 'Manual'
    Disable-Svc 'WerSvc' 'Manual'
    Disable-Svc 'RetailDemo'
    Disable-Svc 'MapsBroker' 'Manual'
    Disable-Svc 'WMPNetworkSvc'
    Disable-Svc 'RemoteRegistry'
    Disable-Svc 'lfsvc' 'Manual'      # geolocation: only starts when an app asks

    $tasks = @(
        @('\Microsoft\Windows\Application Experience\', 'Microsoft Compatibility Appraiser'),
        @('\Microsoft\Windows\Application Experience\', 'Microsoft Compatibility Appraiser Exp'),
        @('\Microsoft\Windows\Application Experience\', 'ProgramDataUpdater'),
        @('\Microsoft\Windows\Application Experience\', 'StartupAppTask'),
        @('\Microsoft\Windows\Application Experience\', 'MareBackup'),
        @('\Microsoft\Windows\Application Experience\', 'PcaPatchDbTask'),
        @('\Microsoft\Windows\Autochk\', 'Proxy'),
        @('\Microsoft\Windows\Customer Experience Improvement Program\', 'Consolidator'),
        @('\Microsoft\Windows\Customer Experience Improvement Program\', 'UsbCeip'),
        @('\Microsoft\Windows\DiskDiagnostic\', 'Microsoft-Windows-DiskDiagnosticDataCollector'),
        @('\Microsoft\Windows\Feedback\Siuf\', 'DmClient'),
        @('\Microsoft\Windows\Feedback\Siuf\', 'DmClientOnScenarioDownload'),
        @('\Microsoft\Windows\Windows Error Reporting\', 'QueueReporting'),
        @('\Microsoft\Windows\Maps\', 'MapsUpdateTask'),
        @('\Microsoft\Windows\Maps\', 'MapsToastTask'),
        @('\Microsoft\Windows\CloudExperienceHost\', 'CreateObjectTask'),
        @('\Microsoft\Windows\Flighting\FeatureConfig\', 'UsageDataReporting')
    )
    foreach ($t in $tasks) { Disable-Task $t[0] $t[1] }
}

function Invoke-Services {
    foreach ($s in Get-ServicePlan -Services (Get-HardenData).services -Keep $Keep) {
        if (Get-Service -Name $s.name -ErrorAction SilentlyContinue) {
            Disable-Svc $s.name $s.start
        } elseif (Test-Path -LiteralPath "Registry::HKLM\SYSTEM\CurrentControlSet\Services\$($s.name)") {
            # Per-user service templates (BluetoothUserService, OneSyncSvc...) aren't listed
            # by Get-Service; their start type is a registry value.
            Set-Reg "HKLM\SYSTEM\CurrentControlSet\Services\$($s.name)" 'Start' $(if ($s.start -eq 'Disabled') { 4 } else { 3 })
        }
    }
    if ($Keep) { Write-Host "  kept: $($Keep -join ', ')" -ForegroundColor DarkGray }
}

function Invoke-Background {
    $data = Get-HardenData
    # Store apps may not run in the background; Win32 apps are covered by startup below.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\AppPrivacy' 'LetAppsRunInBackground' 2
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications' 'GlobalUserDisabled' 1
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Search' 'BackgroundAppGlobalToggle' 0
    foreach ($t in $data.tasks) {
        Get-ScheduledTask -TaskPath "$($t.path)*" -ErrorAction SilentlyContinue |
            ForEach-Object { Disable-Task $_.TaskPath $_.TaskName }
    }
    # Startup apps: disabled the way Task Manager does it (a StartupApproved value whose
    # first byte is 3), so the Startup tab can turn one back on.
    $keep = @($data.startupKeep.pattern)
    $approved = 'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved'
    $sources = @(
        @{ Hive = 'HKCU'; Names = { (Get-Item 'Registry::HKCU\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).GetValueNames() }; Key = 'Run' }
        @{ Hive = 'HKLM'; Names = { (Get-Item 'Registry::HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).GetValueNames() }; Key = 'Run' }
        @{ Hive = 'HKLM'; Names = { (Get-Item 'Registry::HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).GetValueNames() }; Key = 'Run32' }
        @{ Hive = 'HKCU'; Names = { (Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup" -File -ErrorAction SilentlyContinue).Name }; Key = 'StartupFolder' }
        @{ Hive = 'HKLM'; Names = { (Get-ChildItem "$env:ProgramData\Microsoft\Windows\Start Menu\Programs\StartUp" -File -ErrorAction SilentlyContinue).Name }; Key = 'StartupFolder' }
    )
    foreach ($src in $sources) {
        foreach ($name in @(& $src.Names | Where-Object { $_ -and $_ -ne 'desktop.ini' })) {
            if (Test-AnyLike $name $keep) { continue }
            $key = "Registry::$($src.Hive)\$approved\$($src.Key)"
            $current = (Get-ItemProperty -LiteralPath $key -Name $name -ErrorAction SilentlyContinue).$name
            if ($current -and ($current[0] % 2) -eq 1) { continue }  # already disabled
            Set-Reg "$($src.Hive)\$approved\$($src.Key)" $name ([byte[]](3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)) 'Binary'
        }
    }
}

function Invoke-AI {
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsCopilot' 'TurnOffWindowsCopilot' 1
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\WindowsCopilot' 'TurnOffWindowsCopilot' 1
    $ai = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsAI'
    Set-Reg $ai 'DisableAIDataAnalysis' 1    # Recall snapshots
    Set-Reg $ai 'AllowRecallEnablement' 0
    Set-Reg $ai 'TurnOffSavingSnapshots' 1
    Set-Reg $ai 'DisableClickToDo' 1
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\WindowsAI' 'DisableAIDataAnalysis' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Edge' 'CopilotPageContext' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Edge' 'CopilotCDPPageContext' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Edge' 'Microsoft365CopilotChatIconEnabled' 0
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint' 'DisableCocreator' 1
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint' 'DisableGenerativeFill' 1
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint' 'DisableImageCreator' 1
    Remove-Appx @('Microsoft.Copilot', 'Microsoft.Windows.Ai.Copilot.Provider', 'Microsoft.MicrosoftOfficeHub')
    Disable-Feature 'Recall'
}

function Invoke-Start {
    # Search: local results only, no Bing, no "search highlights".
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Search' 'BingSearchEnabled' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Search' 'CortanaConsent' 0
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\Explorer' 'DisableSearchBoxSuggestions' 1
    $search = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Windows Search'
    Set-Reg $search 'DisableWebSearch' 1
    Set-Reg $search 'ConnectedSearchUseWeb' 0
    Set-Reg $search 'AllowCortana' 0
    Set-Reg $search 'AllowCloudSearch' 0
    Set-Reg $search 'EnableDynamicContentInWSB' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Feeds\DSB' 'ShowDynamicContent' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\SearchSettings' 'IsDynamicSearchBoxEnabled' 0
    # Start: no recommendations, recent files, ads or account nags; more room for pins.
    Set-Reg $Adv 'Start_IrisRecommendations' 0
    Set-Reg $Adv 'Start_TrackDocs' 0
    Set-Reg $Adv 'Start_AccountNotifications' 0
    Set-Reg $Adv 'Start_RecoPersonalizedSites' 0
    Set-Reg $Adv 'Start_Layout' 1
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Start' 'ShowRecentList' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Start' 'ShowAllPinsList' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Explorer' 'HideRecommendedPersonalizedSites' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Explorer' 'HideRecommendedSection' 1
    Set-Reg 'HKLM\SOFTWARE\Microsoft\PolicyManager\current\device\Start' 'HideRecommendedSection' 1
    # HideRecommendedSection only takes effect in an "education environment" on Home/Pro.
    Set-Reg 'HKLM\SOFTWARE\Microsoft\PolicyManager\current\device\Education' 'IsEducationEnvironment' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Explorer' 'NoStartMenuMFUprogramsList' 1
    # "Suggested" apps and tips in Start / Settings / notifications.
    foreach ($id in '310093', '314563', '338387', '338388', '338389', '338393', '353694', '353696', '353698', '88000326') {
        Set-Reg $CDM "SubscribedContent-$($id)Enabled" 0
    }
}

function Invoke-Taskbar {
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Search' 'SearchboxTaskbarMode' 0
    Set-Reg $Adv 'ShowTaskViewButton' 0
    Set-Reg $Adv 'TaskbarMn' 0           # Chat / Teams
    Set-Reg $Adv 'ShowCopilotButton' 0
    Set-Reg $Adv 'TaskbarBadges' 1
    Set-Reg $Adv 'TaskbarSn' 0           # "Share any window" in Teams calls
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\TaskbarDeveloperSettings' 'TaskbarEndTask' 1
    # Widgets / News and Interests (the TaskbarDa value is locked on new builds; policy works).
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Dsh' 'AllowNewsAndInterests' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Windows Feeds' 'EnableFeeds' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Feeds' 'ShellFeedsTaskbarViewMode' 2
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer' 'HideSCAMeetNow' 1
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\Explorer' 'HidePeopleBar' 1
    Remove-Appx @('MicrosoftWindows.Client.WebExperience')  # the Widgets board itself
    if ($TaskbarLeft) { Set-Reg $Adv 'TaskbarAl' 0 }
}

function Invoke-Pins {
    $pins = (Get-HardenData).pins
    $explorerPolicy = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Explorer'
    # Taskbar: a layout file whose pin list replaces Windows' own, applied at sign-in.
    $layout = Join-Path $StateDir 'taskbar-layout.xml'
    $layoutChanged = Write-StateFile $layout (New-TaskbarLayoutXml $pins.taskbar)
    Set-Reg $explorerPolicy 'StartLayoutFile' $layout 'ExpandString'
    Set-Reg $explorerPolicy 'LockedStartLayout' 1
    if ($layoutChanged -and -not $DryRun) {
        # Drop the current pins so the layout's list is the whole taskbar.
        Remove-Item -LiteralPath 'Registry::HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Taskband' -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item "$env:APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\*.lnk" -Force -ErrorAction SilentlyContinue
    }
    # Start: the ConfigureStartPins policy, as MDM would set it.
    $provider = 'B5292708-1619-419B-9923-E5D9F3925E71' # gitleaks:allow (Windows' built-in policy provider ID)
    $json = ConvertTo-StartPinsJson $pins.start
    $before = $script:Changes
    $pm = 'HKLM\SOFTWARE\Microsoft\PolicyManager\current\device\Start'
    Set-Reg $pm 'ConfigureStartPins' $json 'String'
    Set-Reg $pm 'ConfigureStartPins_ProviderSet' 1
    Set-Reg $pm 'ConfigureStartPins_WinningProvider' $provider 'String'
    Set-Reg "HKLM\SOFTWARE\Microsoft\PolicyManager\providers\$provider\default\Device\Start" 'ConfigureStartPins' $json 'String'
    Set-Reg "HKLM\SOFTWARE\Microsoft\PolicyManager\providers\$provider\default\Device\Start" 'ConfigureStartPins_LastWrite' 1
    if ($script:Changes -ne $before -and -not $DryRun) {
        # Start keeps its pins in start2.bin; without it, the policy's pins are used.
        Remove-Item "$env:LOCALAPPDATA\Packages\Microsoft.Windows.StartMenuExperienceHost_cw5n1h2txyewy\LocalState\start*.bin" -Force -ErrorAction SilentlyContinue
    }
    # Shortcuts installers drop on the shared desktop (Brave, VLC...). Yours are left alone.
    $public = @(Get-ChildItem "$env:PUBLIC\Desktop\*.lnk" -ErrorAction SilentlyContinue)
    if ($public) {
        Write-Change "remove $($public.Count) installer shortcut(s) from the shared desktop"
        if (-not $DryRun) { $public | Remove-Item -Force -ErrorAction SilentlyContinue }
    }
    Add-Note 'Start and taskbar pins apply after you sign out and back in.'
}

function Invoke-Explorer {
    Set-Reg $Adv 'HideFileExt' 0
    Set-Reg $Adv 'Hidden' 1
    Set-Reg $Adv 'LaunchTo' 1            # This PC instead of Home
    Set-Reg $Adv 'ShowSyncProviderNotifications' 0
    Set-Reg $Adv 'NavPaneExpandToCurrentFolder' 1
    Set-Reg $Adv 'UseCompactMode' 1
    Set-Reg $Adv 'ShowInfoTip' 1
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer' 'ShowRecent' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer' 'ShowFrequent' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer' 'ShowCloudFilesInQuickAccess' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\CabinetState' 'FullPath' 1
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\OperationStatusManager' 'EnthusiastMode' 1
    if ($Build -ge 22000) {
        # Windows 10 style right-click menu (no "Show more options").
        Set-Reg 'HKCU\Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32' '(Default)' '' 'String' # gitleaks:allow
        # Hide Gallery and Home from the navigation pane.
        Set-Reg 'HKCU\Software\Classes\CLSID\{e88865ea-0e1c-4e20-9aa6-edcd0212c87c}' 'System.IsPinnedToNameSpaceTree' 0 # gitleaks:allow
        Set-Reg 'HKCU\Software\Classes\CLSID\{f874310e-b6b7-47dc-bc84-b9e6b38f5903}' 'System.IsPinnedToNameSpaceTree' 0 # gitleaks:allow
    }
    # No "- Shortcut" suffix on new shortcuts.
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\NamingTemplates' 'ShortcutNameTemplate' '%s.lnk' 'String'
}

function Invoke-UI {
    $theme = 'HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
    Set-Reg $theme 'AppsUseLightTheme' 0
    Set-Reg $theme 'SystemUsesLightTheme' 0
    # Lock screen and Settings: no tips, fun facts or ads.
    Set-Reg $CDM 'RotatingLockScreenOverlayEnabled' 0
    Set-Reg $CDM 'RotatingLockScreenEnabled' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement' 'ScoobeSystemSettingEnabled' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\SystemSettings\AccountNotifications' 'EnableAccountNotifications' 0
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Mobility' 'OptedIn' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\CloudContent' 'DisableSoftLanding' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\CloudContent' 'DisableCloudOptimizedContent' 1
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\CloudContent' 'DisableWindowsSpotlightFeatures' 1
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\CloudContent' 'DisableSpotlightCollectionOnDesktop' 1
    Set-Reg 'HKCU\Software\Policies\Microsoft\Windows\CloudContent' 'DisableThirdPartySuggestions' 1
    # Sticky/Filter/Toggle Keys pop-ups from pressing Shift five times.
    Set-Reg 'HKCU\Control Panel\Accessibility\StickyKeys' 'Flags' '506' 'String'
    Set-Reg 'HKCU\Control Panel\Accessibility\Keyboard Response' 'Flags' '122' 'String'
    Set-Reg 'HKCU\Control Panel\Accessibility\ToggleKeys' 'Flags' '58' 'String'
    # Snappier menus and startup apps.
    Set-Reg 'HKCU\Control Panel\Desktop' 'MenuShowDelay' '100' 'String'
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Serialize' 'StartupDelayInMSec' 0
    # Fast Startup half-hibernates Windows, which locks the disk for Linux and skips updates.
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power' 'HiberbootEnabled' 0
    # Game DVR background recording costs FPS even when unused.
    Set-Reg 'HKCU\System\GameConfigStore' 'GameDVR_Enabled' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\GameDVR' 'AllowGameDVR' 0
}

# Current plugged-in and on-battery values of a setting in the active power plan, or
# $null when this machine has no such setting (no battery, no Wi-Fi...).
function Get-PowerValue([string]$Sub, [string]$Setting) {
    $out = powercfg /qh SCHEME_CURRENT $Sub $Setting 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }
    # The last two hex values are the current AC and DC indexes (works in any language).
    $idx = @($out | Select-String ':\s+0x([0-9a-fA-F]+)\s*$' | ForEach-Object { [Convert]::ToInt32($_.Matches[0].Groups[1].Value, 16) })
    if ($idx.Count -lt 2) { return $null }
    return @{ ac = $idx[-2]; dc = $idx[-1] }
}

function Invoke-Power {
    $changed = $false
    foreach ($e in Get-PowerPlan -Power (Get-HardenData).power -Level $Level) {
        $sub, $setting = Resolve-PowerSetting $e.setting
        $current = Get-PowerValue $sub $setting
        if (-not $current) { continue }
        foreach ($side in 'ac', 'dc') {
            if ($null -eq $e.$side -or $current[$side] -eq [int]$e.$side) { continue }
            $where = if ($side -eq 'ac') { 'plugged in' } else { 'on battery' }
            Write-Change "power: $($e.setting) = $($e.$side) ($where)"
            if ($DryRun) { continue }
            $script:Undo.Add([pscustomobject]@{ Kind = 'Power'; Sub = $sub; Setting = $setting; Side = $side; Value = $current[$side] })
            powercfg "/set$($side)valueindex" SCHEME_CURRENT $sub $setting ([int]$e.$side)
            $changed = $true
        }
    }
    if ($changed) { powercfg /setactive SCHEME_CURRENT }  # re-apply the plan now
}

function Invoke-Edge {
    $edge = 'HKLM\SOFTWARE\Policies\Microsoft\Edge'
    $off = @('StartupBoostEnabled', 'BackgroundModeEnabled', 'EdgeShoppingAssistantEnabled', 'HubsSidebarEnabled',
        'PersonalizationReportingEnabled', 'ShowRecommendationsEnabled', 'SpotlightExperiencesAndRecommendationsEnabled',
        'UserFeedbackAllowed', 'NewTabPageContentEnabled', 'AlternateErrorPagesEnabled',
        'ShowMicrosoftRewards', 'EdgeFollowEnabled', 'EdgeCollectionsEnabled', 'DiagnosticData', 'SearchSuggestEnabled',
        'ResolveNavigationErrorsUseWebService', 'PromotionalTabsEnabled', 'WalletDonationEnabled', 'EdgeWalletCheckoutEnabled',
        'ShowAcrobatSubscriptionButton', 'TabServicesEnabled', 'QuickSearchShowMiniMenu', 'TextPredictionEnabled')
    foreach ($name in $off) { Set-Reg $edge $name 0 }
    Set-Reg $edge 'NewTabPageHideDefaultTopSites' 1
    Set-Reg $edge 'HideFirstRunExperience' 1
    Set-Reg $edge 'ConfigureDoNotTrack' 1
    Set-Reg $edge 'TrackingPrevention' 2      # balanced; strict (3) breaks some sites
    Set-Reg $edge 'DefaultBrowserSettingEnabled' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\EdgeUpdate' 'CreateDesktopShortcutDefault' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\EdgeUI' 'DisableMFUTracking' 1
    if ($Level -eq 'aggressive') { Remove-Edge }
}

# Uninstall Edge, keep the WebView2 runtime (apps embed it). Best effort: setup.exe only
# agrees with AllowUninstall set and a stub of the old Edge app present, and a Windows
# feature update can bring Edge back; a rerun removes it again.
function Remove-Edge {
    # Edge Stable's update app ID: never (re)install it. WebView2 keeps updating.
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\EdgeUpdate' 'Install{56EB18F8-B008-4CBD-B6D2-8C97FE7E9062}' 0 # gitleaks:allow
    Set-Reg 'HKLM\SOFTWARE\Microsoft\EdgeUpdate' 'DoNotUpdateToEdgeWithChromium' 1
    $exe = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
    $setup = Get-ChildItem "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\*\Installer\setup.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if (-not (Test-Path $exe) -or -not $setup) { return }
    Set-Reg 'HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdateDev' 'AllowUninstall' 1
    Write-Change 'uninstall Microsoft Edge (the WebView2 runtime stays)'
    if ($DryRun) { return }
    Get-Process msedge -ErrorAction SilentlyContinue | Stop-Process -Force
    $stubDir = "$env:SystemRoot\SystemApps\Microsoft.MicrosoftEdge_8wekyb3d8bbwe"
    $stub = Join-Path $stubDir 'MicrosoftEdge.exe'
    $madeStub = -not (Test-Path $stub)
    if ($madeStub) { New-Item -ItemType Directory -Force -Path $stubDir | Out-Null; New-Item -ItemType File -Path $stub | Out-Null }
    try {
        Start-Process $setup.FullName '--uninstall --system-level --force-uninstall' -Wait -WindowStyle Hidden
    } finally {
        if ($madeStub) { Remove-Item $stub -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path $exe) { Add-Note 'Edge could not be uninstalled on this Windows build; its policies keep it quiet.' }
}

function Invoke-Brave {
    $data = Get-HardenData
    foreach ($p in $data.brave.PSObject.Properties) {
        $type = if ($p.Value -is [string]) { 'String' } else { 'DWord' }
        Set-Reg 'HKLM\SOFTWARE\Policies\BraveSoftware\Brave' $p.Name $p.Value $type
    }
    # Brave as the default browser: Windows protects the user's choice from scripts, but
    # applies a default associations file from policy at the next sign-in.
    $progId = Get-BraveProgId
    if (-not $progId) {
        Add-Note 'Brave is not installed, so it was not made the default browser (winget install Brave.Brave, then rerun).'
        return
    }
    $file = Join-Path $StateDir 'default-apps.xml'
    Write-StateFile $file (New-DefaultAppsXml -Apps $data.defaultApps -ProgId $progId) | Out-Null
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\System' 'DefaultAssociationsConfiguration' $file 'String'
    Add-Note 'Brave becomes the default browser at your next sign-in. If it does not, Settings > Apps > Default apps > Brave > Set default.'
}

# The ProgId Brave registered for https links (machine installs: BraveHTML; per-user
# installs add a suffix).
function Get-BraveProgId {
    foreach ($hive in 'HKLM', 'HKCU') {
        $clients = Get-ChildItem "Registry::$hive\SOFTWARE\Clients\StartMenuInternet" -ErrorAction SilentlyContinue |
            Where-Object PSChildName -Like 'Brave*'
        foreach ($c in $clients) {
            $id = (Get-ItemProperty -LiteralPath "Registry::$($c.Name)\Capabilities\URLAssociations" -ErrorAction SilentlyContinue).https
            if ($id) { return $id }
        }
    }
    return $null
}

function Invoke-OneDrive {
    if ($KeepOneDrive) { Write-Host '  kept (-KeepOneDrive)'; return }
    $setup = @("$env:SystemRoot\System32\OneDriveSetup.exe", "$env:SystemRoot\SysWOW64\OneDriveSetup.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    $installed = (Test-Path "$env:LOCALAPPDATA\Microsoft\OneDrive\OneDrive.exe") -or
        (Get-AppxPackage -Name 'Microsoft.OneDriveSync' -ErrorAction SilentlyContinue)
    if ($installed) {
        Write-Change 'uninstall OneDrive (files in your OneDrive folder stay on disk)'
        if (-not $DryRun) {
            Get-Process OneDrive -ErrorAction SilentlyContinue | Stop-Process -Force
            if ($setup) { Start-Process $setup '/uninstall' -Wait -NoNewWindow }
            winget uninstall --id Microsoft.OneDrive --silent --accept-source-agreements 2>$null | Out-Null
        }
    }
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\OneDrive' 'DisableFileSyncNGSC' 1
    Set-Reg 'HKCU\Software\Classes\CLSID\{018D5C66-4533-4307-9B53-224DE2ED1FE6}' 'System.IsPinnedToNameSpaceTree' 0 # gitleaks:allow
    $run = 'Registry::HKCU\Software\Microsoft\Windows\CurrentVersion\Run'
    if ((Get-Item $run).GetValueNames() -contains 'OneDrive' -and -not $DryRun) {
        Remove-ItemProperty $run -Name 'OneDrive' -ErrorAction SilentlyContinue
    }
}

function Invoke-Xbox {
    if ($KeepXbox) { Write-Host '  kept (-KeepXbox)'; return }
    Remove-Appx @('Microsoft.XboxApp', 'Microsoft.GamingApp', 'Microsoft.XboxGamingOverlay', 'Microsoft.XboxGameOverlay',
        'Microsoft.XboxSpeechToTextOverlay', 'Microsoft.Xbox.TCUI', 'Microsoft.XboxIdentityProvider')
    foreach ($svc in 'XblAuthManager', 'XblGameSave', 'XboxNetApiSvc', 'XboxGipSvc') { Disable-Svc $svc 'Manual' }
    Set-Reg 'HKCU\Software\Microsoft\GameBar' 'UseNexusForGameBarEnabled' 0
    Set-Reg 'HKCU\Software\Microsoft\GameBar' 'AutoGameModeEnabled' 1
    # Without the Game Bar, Win+G and controller Xbox buttons would show "ms-gamingoverlay" errors.
    Set-Reg 'HKCU\Software\Classes\ms-gamingoverlay' 'NoOpenWith' '' 'String'
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\GameDVR' 'AppCaptureEnabled' 0
}

function Invoke-Security {
    # Microsoft Defender (skipped when another antivirus has taken over).
    $mp = Get-MpComputerStatus -ErrorAction SilentlyContinue
    if ($mp -and $mp.AntivirusEnabled) {
        $pref = Get-MpPreference
        if ($pref.PUAProtection -ne 1) { Write-Change 'Defender: block potentially unwanted apps'; if (-not $DryRun) { Set-MpPreference -PUAProtection Enabled } }
        if ($pref.EnableNetworkProtection -ne 1) { Write-Change 'Defender: network protection on'; if (-not $DryRun) { Set-MpPreference -EnableNetworkProtection Enabled } }
        if ($pref.MAPSReporting -eq 0) { Write-Change 'Defender: cloud protection on'; if (-not $DryRun) { Set-MpPreference -MAPSReporting Advanced } }
        # Attack surface reduction rules in block mode: the low-false-positive set.
        $asr = @{
            '56a863a9-875e-4185-98a7-b882c64b5ce5' = 'abuse of vulnerable signed drivers' # gitleaks:allow
            '9e6c4e1f-7d60-472f-ba1a-a39ef669e4b2' = 'credential stealing from LSASS' # gitleaks:allow
            'e6db77e5-3df2-4cf1-b95a-636979351e5b' = 'persistence through WMI event subscriptions' # gitleaks:allow
            'be9ba2d9-53ea-4cdc-84e5-9b1eeee46550' = 'executables from email' # gitleaks:allow
            'd3e037e1-3eb8-44c8-a917-57927947596d' = 'scripts launching downloaded executables' # gitleaks:allow
            'd4f940ab-401b-4efc-aadc-ad5f3c50688a' = 'Office apps creating child processes' # gitleaks:allow
            '75668c1f-73b5-4cf0-bb93-3ecf5cb7cc84' = 'Office apps injecting into other processes' # gitleaks:allow
            '3b576869-a4ec-4529-8536-b80a7769e899' = 'Office apps creating executables' # gitleaks:allow
            '92e97fa1-2edf-4476-bdd6-9dd0b4dddc7b' = 'Win32 API calls from Office macros' # gitleaks:allow
            '26190899-1602-49e8-8b27-eb1d0a1ce869' = 'Office communication apps creating child processes' # gitleaks:allow
            '7674ba52-37eb-4a4f-a9a1-f0f9a1619a2c' = 'Adobe Reader creating child processes' # gitleaks:allow
            'b2b3f03d-6a65-4f7b-a9c7-1c7ef74a9ba4' = 'untrusted unsigned programs from USB' # gitleaks:allow
        }
        $current = @{}
        $ids = @($pref.AttackSurfaceReductionRules_Ids); $actions = @($pref.AttackSurfaceReductionRules_Actions)
        for ($i = 0; $i -lt $ids.Count; $i++) { if ($ids[$i]) { $current[$ids[$i].ToLower()] = $actions[$i] } }
        foreach ($id in $asr.Keys) {
            if ($current[$id] -ne 1) {
                Write-Change "Defender ASR: block $($asr[$id])"
                if (-not $DryRun) { Add-MpPreference -AttackSurfaceReductionRules_Ids $id -AttackSurfaceReductionRules_Actions Enabled }
            }
        }
    } else {
        Add-Note 'Defender is not the active antivirus; its settings were skipped.'
    }

    # Old protocols and name resolution that leak credentials on hostile networks.
    Disable-Feature 'SMB1Protocol'
    Disable-Feature 'MicrosoftWindowsPowerShellV2Root'
    Disable-Feature 'MicrosoftWindowsPowerShellV2'
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Services\LanmanServer\Parameters' 'SMB1' 0
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows NT\DNSClient' 'EnableMulticast' 0  # LLMNR
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Services\NetBT\Parameters' 'NodeType' 2      # no NetBIOS broadcasts
    Get-ChildItem 'Registry::HKLM\SYSTEM\CurrentControlSet\Services\NetBT\Parameters\Interfaces' -ErrorAction SilentlyContinue |
        ForEach-Object { Set-Reg ($_.Name) 'NetbiosOptions' 2 }
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Services\LanmanWorkstation\Parameters' 'RequireSecuritySignature' 1
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Services\LanmanServer\Parameters' 'RequireSecuritySignature' 1
    $lsa = 'HKLM\SYSTEM\CurrentControlSet\Control\Lsa'
    Set-Reg $lsa 'LmCompatibilityLevel' 5   # NTLMv2 only
    Set-Reg $lsa 'NoLMHash' 1
    Set-Reg $lsa 'RestrictAnonymous' 1
    Set-Reg $lsa 'RestrictAnonymousSAM' 1
    Set-Reg $lsa 'EveryoneIncludesAnonymous' 0
    Set-Reg $lsa 'RunAsPPL' 1               # LSA protection against credential dumping
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Control\SecurityProviders\WDigest' 'UseLogonCredential' 0
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' 'LocalAccountTokenFilterPolicy' 0
    # UAC: always ask, on the secure desktop.
    $uac = 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
    Set-Reg $uac 'EnableLUA' 1
    Set-Reg $uac 'ConsentPromptBehaviorAdmin' 2
    Set-Reg $uac 'PromptOnSecureDesktop' 1
    # No AutoRun/AutoPlay from USB sticks and discs.
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer' 'NoDriveTypeAutoRun' 255
    Set-Reg 'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer' 'NoAutorun' 1
    Set-Reg 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\AutoplayHandlers' 'DisableAutoplay' 1
    # Remote Assistance off; RDP (if someone turns it on) needs Network Level Authentication.
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Control\Remote Assistance' 'fAllowToGetHelp' 0
    Set-Reg 'HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' 'UserAuthentication' 1
    # .hta/.vbs/.js double-clicks open Notepad instead of running (a classic phishing payload).
    foreach ($ext in 'hta', 'js', 'jse', 'vbs', 'vbe', 'wsf', 'wsh') {
        Set-Reg "HKCU\Software\Classes\.$ext" '(Default)' 'txtfile' 'String'
    }
    Disable-Svc 'SSDPSRV' 'Manual'   # UPnP device discovery
    Disable-Svc 'upnphost' 'Manual'
    Disable-Svc 'SharedAccess'       # Internet Connection Sharing
    $profiles = Get-NetFirewallProfile | Where-Object { -not $_.Enabled }
    if ($profiles) {
        Write-Change "firewall on for $($profiles.Name -join ', ')"
        if (-not $DryRun) { Set-NetFirewallProfile -All -Enabled True }
    }
    $bitlocker = Get-BitLockerVolume -MountPoint $env:SystemDrive -ErrorAction SilentlyContinue
    if ($bitlocker -and $bitlocker.ProtectionStatus -ne 'On') {
        Add-Note "BitLocker is off on $($env:SystemDrive). Turn it on in Settings > Privacy & security > Device encryption (save the recovery key)."
    }
    Add-Note 'Memory integrity (Core isolation) is worth turning on in Windows Security if your drivers and games allow it.'
}

function Invoke-Updates {
    $au = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
    Set-Reg $au 'NoAutoRebootWithLoggedOnUsers' 1
    Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization' 'DODownloadMode' 0  # no P2P sharing
    Set-Reg 'HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' 'RestartNotificationsAllowed2' 1
    # Updates for other Microsoft products (Office, .NET) through Windows Update.
    Set-Reg 'HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' 'AllowMUUpdateService' 1
    if ($Level -eq 'aggressive') {
        # Drivers come from the vendor (or Device Manager), not with monthly updates.
        Set-Reg 'HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate' 'ExcludeWUDriversInQualityUpdate' 1
    }
}

function Invoke-Cleanup {
    $targets = @($env:TEMP, "$env:SystemRoot\Temp", "$env:SystemRoot\SoftwareDistribution\Download") | Where-Object { Test-Path $_ }
    foreach ($dir in $targets) {
        $old = @(Get-ChildItem $dir -Force -ErrorAction SilentlyContinue | Where-Object LastWriteTime -LT (Get-Date).AddDays(-1))
        if ($old) {
            Write-Change "delete $($old.Count) old item(s) in $dir"
            if (-not $DryRun) { $old | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue }
        }
    }
    Write-Change 'clear the Delivery Optimization cache'
    if (-not $DryRun) { Delete-DeliveryOptimizationCache -Force -ErrorAction SilentlyContinue }
    Write-Change 'clean up superseded Windows components (DISM, takes a few minutes)'
    if (-not $DryRun) { Dism.exe /Online /Cleanup-Image /StartComponentCleanup /Quiet | Out-Null }
}

# --- Run -----------------------------------------------------------------------------
$sections = @{
    apps = 'Invoke-Apps'; storeapps = 'Invoke-StoreApps'; privacy = 'Invoke-Privacy'; services = 'Invoke-Services'
    background = 'Invoke-Background'; ai = 'Invoke-AI'; start = 'Invoke-Start'; taskbar = 'Invoke-Taskbar'
    pins = 'Invoke-Pins'; explorer = 'Invoke-Explorer'; ui = 'Invoke-UI'; power = 'Invoke-Power'
    edge = 'Invoke-Edge'; brave = 'Invoke-Brave'
    onedrive = 'Invoke-OneDrive'; xbox = 'Invoke-Xbox'; security = 'Invoke-Security'
    updates = 'Invoke-Updates'; cleanup = 'Invoke-Cleanup'
}
$selected = Get-SectionNames -Level $Level | Where-Object { (-not $Only -or $Only -contains $_) -and $Skip -notcontains $_ }
$missing = @($Only | Where-Object { $selected -notcontains $_ -and $Skip -notcontains $_ })
if ($missing) { throw "Section(s) $($missing -join ', ') need -Level aggressive." }

$mode = if ($DryRun) { 'dry run: nothing changes' } else { 'applying' }
Write-Host "Windows hardening, $Level level ($mode) - $((Get-CimInstance Win32_OperatingSystem).Caption) build $Build" -ForegroundColor Cyan
if ($selected -contains 'storeapps') {
    Write-Host 'The storeapps section removes apps for good: -Restore cannot bring them back.' -ForegroundColor Yellow
}

if (-not $DryRun -and -not $NoRestorePoint) {
    Write-Host 'Creating a System Restore point...' -ForegroundColor Cyan
    try {
        Enable-ComputerRestore -Drive "$env:SystemDrive\" -ErrorAction SilentlyContinue
        # Windows allows one restore point per 24 h unless this is 0.
        New-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\SystemRestore' -Name 'SystemRestorePointCreationFrequency' -Value 0 -PropertyType DWord -Force | Out-Null
        Checkpoint-Computer -Description 'Before dotfiles harden.ps1' -RestorePointType MODIFY_SETTINGS
    } catch {
        Write-Warning "No restore point ($($_.Exception.Message)). Stop now (Ctrl+C) if you want one; continuing in 10 s."
        Start-Sleep -Seconds 10
    }
}

try {
    foreach ($name in $selected) {
        Write-Section $name
        $before = $script:Changes
        & $sections[$name]
        if ($script:Changes -eq $before) { Write-Host '  nothing to change' -ForegroundColor DarkGray }
    }
} finally {
    if (-not $DryRun -and $script:Undo.Count) {
        New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
        $undoFile = Join-Path $StateDir ("harden-undo-{0:yyyyMMdd-HHmmss}.json" -f (Get-Date))
        $script:Undo | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $undoFile
        Write-Host "`nUndo file: $undoFile (.\windows\harden.ps1 -Restore <file>)" -ForegroundColor Cyan
    }
}

if (-not $DryRun -and ($selected | Where-Object { $_ -in 'taskbar', 'explorer', 'start', 'pins' })) {
    Get-Process explorer -ErrorAction SilentlyContinue | Stop-Process -Force  # restarts by itself
}
foreach ($note in $script:Notes) { Write-Host "note: $note" -ForegroundColor DarkCyan }
if ($DryRun) {
    Write-Host "`n$($script:Changes) change(s) listed. Run without -DryRun to apply them." -ForegroundColor Green
} else {
    Write-Host "`nDone: $($script:Changes) change(s). Restart Windows to apply everything." -ForegroundColor Green
}
