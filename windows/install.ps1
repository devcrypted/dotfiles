#Requires -Version 5.1
<#
.SYNOPSIS
    Idempotent Windows setup: winget apps, WSL with an Ubuntu distro, then debloating
    and hardening (windows/harden.ps1).
.DESCRIPTION
    The first run asks a few questions about this machine (how hard to harden it: none,
    standard or aggressive; keep OneDrive? keep Xbox? taskbar on the left? and, for
    aggressive, which device services to keep) and saves the answers to
    %ProgramData%\dotfiles\profile.json, so later runs don't ask. -Setup asks again.
    Aggressive also removes every store app outside an allowlist, Edge, background
    services and startup apps, and sets Start/taskbar pins and Brave (windows\harden.ps1).

    Configs: links the shared nvim, starship, lazygit and git configs from home\ and the
    Windows ones from windows\home\ (PowerShell profile, Windows Terminal font) into place,
    backing up what was there as .bak. -SkipConfigs or "skipConfigs": true turns it off.

    Personas are named toolsets (windows\personas.json: node, python, k8s, ai, azure,
    devops). packages.json is installed everywhere; each selected persona adds its
    packages. The selection is asked once and saved with the other answers; -Persona
    sets it without asking. -Preset NAME (presets.json, generated from presets/) starts from
    a shared preset's personas; -Persona and a saved choice win over it. -ListPackages prints what a machine would get and exits.

    Per-machine overrides (optional) go in %ProgramData%\dotfiles\config.json:
      { "skipApps":   ["Docker.DockerDesktop"],      winget IDs (base or persona) to leave out
        "extraApps":  ["Spotify.Spotify"],           more winget IDs for this machine
        "hardenSkip": ["security", "edge"],          harden.ps1 sections to leave alone
        "skipConfigs": true }                        don't link config files

    Safe to rerun: installed packages are skipped (never upgraded), enabled features
    and existing distros are left alone, and hardening runs again only when
    harden.ps1 or the answers change (or with -RerunHarden).
    Run from an elevated Windows PowerShell.
.EXAMPLE
    .\windows\install.ps1
    .\windows\install.ps1 -Setup               # answer the questions again
    .\windows\install.ps1 -SkipWsl -SkipHarden
    .\windows\install.ps1 -Yes                 # don't ask: harden with the defaults
    .\windows\install.ps1 -Persona node,k8s    # a Node.js and Kubernetes dev machine
    .\windows\install.ps1 -ListPackages        # preview the apps; changes nothing
    .\windows\install.ps1 -ListHarden          # how harden.ps1 would be called; changes nothing
    .\windows\install.ps1 -NoDotsAlias         # no `dots` command in the PowerShell profile
    irm https://dot.kamal.sh | iex             # short URL (web/worker.js)
#>
[CmdletBinding()]
param(
    # winget export/import format; edit it to change the base app list.
    [string]$PackagesFile = $(if ($PSScriptRoot) { Join-Path $PSScriptRoot 'packages.json' } else { '' }),
    [string]$Distro = 'Ubuntu-24.04',
    [switch]$SkipApps,
    [switch]$SkipWsl,
    [switch]$SkipHarden,
    [switch]$RerunHarden,
    # Ask the machine questions again.
    [switch]$Setup,
    # Don't ask: use saved answers, or the defaults on a first run.
    [switch]$Yes,
    # Toolsets from personas.json to install on top of the base list; "none" for the base only.
    [string[]]$Persona,
    # A starting point from presets.json (e.g. fullstack-developer): its personas, unless -Persona
    # or a saved choice says otherwise. "none" clears the saved one.
    [string]$Preset,
    # Print the winget IDs this machine would get, then exit. Changes nothing, needs no admin.
    [switch]$ListPackages,
    # Print the arguments harden.ps1 would get (as JSON), then exit. Changes nothing.
    [switch]$ListHarden,
    [switch]$SkipConfigs,
    # Leave the `dots` command out of the PowerShell profile on this machine (spec 0011).
    [switch]$NoDotsAlias
)

$ErrorActionPreference = 'Stop'
$RepoUrl = 'https://github.com/devcrypted/dotsmith'
$RawBase = 'https://raw.githubusercontent.com/devcrypted/dotsmith/main/windows'
$StateDir = Join-Path $env:ProgramData 'dotfiles'
$ProfileFile = Join-Path $StateDir 'profile.json'
$ConfigFile = Join-Path $StateDir 'config.json'
$StateFile = Join-Path $StateDir 'state.json'

$listOnly = $ListPackages -or $ListHarden
if (-not $listOnly) {
    $principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Run this script from an elevated (Administrator) PowerShell.'
    }
}

# Use the file next to this script, or download it when piped through `iex`.
function Get-RepoFile([string]$Name) {
    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot $Name))) { return Join-Path $PSScriptRoot $Name }
    $path = Join-Path $env:TEMP "dotfiles-$Name"
    Invoke-WebRequest "$RawBase/$Name" -OutFile $path -UseBasicParsing
    return $path
}

function Read-Json([string]$Path) {
    if (Test-Path $Path) { return Get-Content -Raw $Path | ConvertFrom-Json }
    return $null
}

# The base list plus the selected personas' packages, minus skipApps, plus extraApps.
function Resolve-PackageList($List, [string[]]$Selected, $KnownPersonas, [string[]]$Skip, [string[]]$Extra) {
    $winget = $List.Sources | Where-Object { $_.SourceDetails.Name -eq 'winget' } | Select-Object -First 1
    $add = {
        param($Id)
        if (@($winget.Packages.PackageIdentifier) -notcontains $Id) {
            $winget.Packages += [pscustomobject]@{ PackageIdentifier = $Id }
        }
    }
    foreach ($name in $Selected) {
        foreach ($id in $KnownPersonas.$name.packages) { & $add $id }
    }
    foreach ($source in $List.Sources) {
        $source.Packages = @($source.Packages | Where-Object { $Skip -notcontains $_.PackageIdentifier })
    }
    foreach ($id in $Extra) { & $add $id }
    $List.Sources = @($List.Sources | Where-Object { @($_.Packages).Count })
    return $List
}

# A numbered menu: numbers or names, "none" for the base only, Enter keeps the default.
function Read-PersonaChoice($KnownPersonas, [string[]]$Current) {
    $names = @($KnownPersonas.PSObject.Properties.Name)
    Write-Host '  Personas: toolsets for the work this machine does. Pick any number.'
    for ($i = 0; $i -lt $names.Count; $i++) {
        Write-Host ('       {0}  {1,-7}  {2}' -f ($i + 1), $names[$i], $KnownPersonas.($names[$i]).about)
    }
    $shown = if ($Current) { $Current -join ',' } else { 'none' }
    while ($true) {
        $reply = (Read-Host "     Numbers or names (e.g. 1 3), or none [$shown]").Trim().ToLower()
        if ($reply -eq '') { return $Current }
        if ($reply -in 'none', '-', '0') { return @() }
        $picked = @()
        foreach ($token in ($reply -split '[,\s]+' | Where-Object { $_ })) {
            if ($token -match '^\d+$' -and [int]$token -ge 1 -and [int]$token -le $names.Count) { $token = $names[[int]$token - 1] }
            if ($names -notcontains $token) { $picked = $null; break }
            $picked += $token
        }
        if ($null -ne $picked) { return @($picked | Select-Object -Unique) }
        Write-Host '     Please answer with numbers or names from the list, or none.'
    }
}

# --- Per-machine overrides (config.json, optional) ---------------------------------
# Not named $skipApps/$extraApps: PowerShell variables are case-insensitive, so $skipApps
# would overwrite the -SkipApps switch.
$local = Read-Json $ConfigFile
$skipIds = @($local.skipApps | Where-Object { $_ })
$extraIds = @($local.extraApps | Where-Object { $_ })
$hardenSkip = @($local.hardenSkip | Where-Object { $_ })
if ($local) { Write-Host "Using overrides from $ConfigFile" -ForegroundColor DarkCyan }

# --- Machine profile: asked once, saved -------------------------------------------
$levels = 'none', 'standard', 'aggressive'
$defaults = [ordered]@{
    hardenLevel = 'standard'; keepOneDrive = $false; keepXbox = $false; taskbarLeft = $false
    # Aggressive only: device services to leave alone (harden.ps1 -Keep).
    keepPrinting = $true; keepBluetooth = $true; keepHello = $true; keepRemote = $true
}
$keepGroups = [ordered]@{ printing = 'keepPrinting'; bluetooth = 'keepBluetooth'; hello = 'keepHello'; remote = 'keepRemote' }
$saved = Read-Json $ProfileFile
# Profiles from before the levels saved `harden: true/false`.
if ($saved -and $null -eq $saved.hardenLevel -and $null -ne $saved.harden) {
    $saved | Add-Member -NotePropertyName hardenLevel -NotePropertyValue $(if ($saved.harden) { 'standard' } else { 'none' })
}
$answers = [ordered]@{}
foreach ($key in $defaults.Keys) {
    $value = $defaults[$key]
    if ($saved -and $null -ne $saved.$key) { $value = if ($value -is [bool]) { [bool]$saved.$key } else { [string]$saved.$key } }
    $answers[$key] = $value
}
if ($levels -notcontains $answers.hardenLevel) {
    throw "hardenLevel in $ProfileFile must be one of: $($levels -join ', ')"
}
# The keep answers are asked (and missed) only on the aggressive level.
$missing = @($defaults.Keys | Where-Object {
        ($keepGroups.Values -notcontains $_ -or $answers.hardenLevel -eq 'aggressive') -and (-not $saved -or $null -eq $saved.$_)
    })
$interactive = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected -and -not $Yes

# Personas. Precedence: -Persona, then the saved answer, then (asked below) nothing. They
# are kept apart from $answers: hardening's fingerprint must not change with them.
$knownPersonas = Get-Content -Raw (Get-RepoFile 'personas.json') | ConvertFrom-Json
$personaNames = @($knownPersonas.PSObject.Properties.Name)
$personasGiven = $PSBoundParameters.ContainsKey('Persona')
$personasSaved = $saved -and ($saved.PSObject.Properties.Name -contains 'personas')
# Presets: -Preset, else the saved one. Its personas are the default; a saved choice that
# differs from it is kept in profile.json, so a later change to the preset still arrives.
$knownPresets = Get-Content -Raw (Get-RepoFile 'presets.json') | ConvertFrom-Json
$presetNames = @($knownPresets.PSObject.Properties.Name)
$presetGiven = $PSBoundParameters.ContainsKey('Preset')
$presetName = ''
if ($presetGiven) { if ($Preset -ne 'none') { $presetName = $Preset } }
elseif ($saved -and $saved.preset) { $presetName = [string]$saved.preset }
if ($presetName -and $presetNames -notcontains $presetName) {
    throw "No such preset for Windows: $presetName (available: $($presetNames -join ', '))"
}
$presetPersonas = if ($presetName) { @($knownPresets.$presetName.personas | Where-Object { $_ }) } else { @() }
if ($personasGiven) {
    $personas = @($Persona | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -ne 'none' })
} elseif ($personasSaved) {
    $personas = @($saved.personas | Where-Object { $_ })
} else {
    $personas = $presetPersonas
}
$unknown = @($personas | Where-Object { $personaNames -notcontains $_ })
if ($unknown) {
    throw "No such persona: $($unknown -join ', ') (available: $($personaNames -join ', '))"
}
$personasKnown = $personasGiven -or $personasSaved -or [bool]$presetName

function Ask([string]$Question, [bool]$Default) {
    $hint = if ($Default) { '[Y/n]' } else { '[y/N]' }
    while ($true) {
        $reply = (Read-Host "  $Question $hint").Trim().ToLower()
        if ($reply -eq '') { return $Default }
        if ($reply -in 'y', 'yes') { return $true }
        if ($reply -in 'n', 'no') { return $false }
        Write-Host '     Please answer y or n.'
    }
}

function Read-Choice([string]$Question, [string[]]$Choices, [string]$Default) {
    while ($true) {
        $reply = (Read-Host "  $Question ($($Choices -join ' / ')) [$Default]").Trim().ToLower()
        if ($reply -eq '') { return $Default }
        if ($Choices -contains $reply) { return $reply }
        Write-Host "     Please answer $($Choices -join ', ')."
    }
}

if (-not $listOnly -and $interactive -and ($Setup -or $missing -or -not $personasKnown)) {
    Write-Host "`nA few questions about this machine (saved to $ProfileFile; Enter keeps the [default]):" -ForegroundColor Cyan
    if (-not $personasGiven) {
        $personas = @(Read-PersonaChoice $knownPersonas $personas)
        $personasKnown = $true
    }
    Write-Host '  Hardening: none leaves Windows alone; standard removes preinstalled apps, telemetry, ads,'
    Write-Host '  Copilot/Recall and clutter and tightens security; aggressive also removes every store app'
    Write-Host '  outside an allowlist and Edge, cuts background services and startup apps, and sets'
    Write-Host '  Start/taskbar pins and Brave as the default browser, and saves battery hard when unplugged.'
    $answers.hardenLevel = Read-Choice -Question 'How hard should Windows be debloated and hardened?' -Choices $levels -Default $answers.hardenLevel
    if ($answers.hardenLevel -ne 'none') {
        $answers.keepOneDrive = Ask 'Keep OneDrive?' $answers.keepOneDrive
        $answers.keepXbox = Ask 'Keep the Xbox app and Game Bar?' $answers.keepXbox
        $answers.taskbarLeft = Ask 'Move the taskbar icons to the left?' $answers.taskbarLeft
    }
    if ($answers.hardenLevel -eq 'aggressive') {
        $answers.keepPrinting = Ask 'Keep printing and scanning?' $answers.keepPrinting
        $answers.keepBluetooth = Ask 'Keep Bluetooth?' $answers.keepBluetooth
        $answers.keepHello = Ask 'Keep Windows Hello (face/fingerprint sign-in)?' $answers.keepHello
        $answers.keepRemote = Ask 'Keep Remote Desktop, file sharing and mobile hotspot?' $answers.keepRemote
    }
    Write-Host ''
}
if (-not $listOnly -and ($Setup -or $missing -or $personasGiven -or $presetGiven -or ($interactive -and $personasKnown -and -not $personasSaved))) {
    New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
    # Without a personas answer the file omits it, so a later run with a terminal asks.
    $toSave = [ordered]@{} + $answers
    if ($presetName) { $toSave.preset = $presetName }
    $samePersonas = $presetName -and -not (Compare-Object @($personas) @($presetPersonas))
    if ($personasKnown -and -not $samePersonas) { $toSave.personas = @($personas) }
    $toSave | ConvertTo-Json | Set-Content -Encoding UTF8 $ProfileFile
    if (-not $interactive) { Write-Host "Saved default answers to $ProfileFile (rerun with -Setup to change them)." -ForegroundColor DarkCyan }
}

# --- Apps --------------------------------------------------------------------------
if ($ListPackages) {
    if (-not $PackagesFile) { $PackagesFile = Get-RepoFile 'packages.json' }
    $list = Resolve-PackageList -List (Get-Content -Raw $PackagesFile | ConvertFrom-Json) -Selected $personas `
        -KnownPersonas $knownPersonas -Skip $skipIds -Extra $extraIds
    $list.Sources.Packages.PackageIdentifier | Select-Object -Unique
    return
}

# What harden.ps1 is called with, from the answers and config.json.
function Get-HardenParameter {
    $a = [ordered]@{ Level = $answers.hardenLevel; KeepOneDrive = $answers.keepOneDrive; KeepXbox = $answers.keepXbox; TaskbarLeft = $answers.taskbarLeft }
    if ($answers.hardenLevel -eq 'aggressive') { $a.Keep = [string[]]@($keepGroups.Keys | Where-Object { $answers[$keepGroups[$_]] }) }
    if ($hardenSkip) { $a.Skip = [string[]]$hardenSkip }
    return $a
}
if ($ListHarden) {
    Get-HardenParameter | ConvertTo-Json
    return
}
if (-not $SkipApps -and -not (Get-Command winget -ErrorAction SilentlyContinue)) {
    # Fresh VMs and Windows Server images can lack winget; the rest still runs.
    Write-Warning 'winget was not found, so apps are skipped. Install "App Installer" from the Microsoft Store (or update Windows), then run this again.'
    $SkipApps = $true
}
if (-not $SkipApps) {
    if (-not $PackagesFile) { $PackagesFile = Get-RepoFile 'packages.json' }
    if ($personas -or $skipIds -or $extraIds) {
        # Resolve the base list, personas and config.json into a copy for winget.
        $list = Resolve-PackageList -List (Get-Content -Raw $PackagesFile | ConvertFrom-Json) -Selected $personas `
            -KnownPersonas $knownPersonas -Skip $skipIds -Extra $extraIds
        $PackagesFile = Join-Path $env:TEMP 'dotfiles-packages.local.json'
        [IO.File]::WriteAllText($PackagesFile, ($list | ConvertTo-Json -Depth 6))  # UTF-8, no BOM
    }
    Write-Host 'Installing winget packages (installed ones are skipped)...' -ForegroundColor Cyan
    winget import --import-file $PackagesFile --no-upgrade --ignore-unavailable `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "winget import reported problems (exit code $LASTEXITCODE); see the output above."
    }
}

# --- Configs: the same files as on Linux, linked from the repo -------------------------
# A link to a repo file, so `git pull` updates it. Whatever was there is kept as .bak.
function Install-ConfigLink([string]$Source, [string]$Target) {
    if (-not (Test-Path -LiteralPath $Source)) { Write-Warning "missing in the repo: $Source"; return }
    $item = Get-Item -LiteralPath $Target -Force -ErrorAction SilentlyContinue
    if ($item -and $item.LinkType -eq 'SymbolicLink' -and $item.Target -eq $Source) { return }
    if ($item) {
        # Delete only the link: Remove-Item on a directory link would walk into its target.
        if ($item.LinkType -and $item.PSIsContainer) { [IO.Directory]::Delete($Target) }
        elseif ($item.LinkType) { [IO.File]::Delete($Target) }
        else { Move-Item -LiteralPath $Target -Destination "$Target.bak" -Force }
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $Target) | Out-Null
    New-Item -ItemType SymbolicLink -Path $Target -Target $Source | Out-Null
    Write-Host "  linked $Target" -ForegroundColor Green
}

# The repo on disk: this script's checkout, or a clone when it was piped through iex.
function Get-RepoRoot {
    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot '..\home'))) { return (Resolve-Path (Join-Path $PSScriptRoot '..')).Path }
    $root = Join-Path $env:USERPROFILE 'dotfiles'
    if (Test-Path (Join-Path $root 'home')) { return $root }
    # winget just installed git; this session's PATH predates it.
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return $null }
    git clone --quiet $RepoUrl $root
    if ($LASTEXITCODE -ne 0) { return $null }
    return $root
}

if ($NoDotsAlias) {
    # The profile reads this; a user variable, so every new PowerShell window sees it.
    [Environment]::SetEnvironmentVariable('DOTFILES_DOTS_ALIAS', '0', 'User')
    Write-Host '  dots: left out of the PowerShell profile (DOTFILES_DOTS_ALIAS=0)' -ForegroundColor Green
}

if (-not $SkipConfigs -and -not $local.skipConfigs) {
    Write-Host 'Linking config files...' -ForegroundColor Cyan
    $repo = Get-RepoRoot
    if (-not $repo) {
        Write-Warning 'Config files skipped: git is not installed yet. Run this again after the apps install.'
    } else {
        $docs = [Environment]::GetFolderPath('MyDocuments')
        # repo path -> where the Windows build of the tool reads it
        $links = @(
            @('home\nvim\.config\nvim', (Join-Path $env:LOCALAPPDATA 'nvim'))
            @('home\starship\.config\starship.toml', (Join-Path $HOME '.config\starship.toml'))
            @('home\lazygit\.config\lazygit\config.yml', (Join-Path $env:LOCALAPPDATA 'lazygit\config.yml'))
            @('home\git\.config\git\config', (Join-Path $HOME '.config\git\config'))
            @('home\git\.config\git\ignore', (Join-Path $HOME '.config\git\ignore'))
            @('windows\home\terminal\dotfiles.json', (Join-Path $env:LOCALAPPDATA 'Microsoft\Windows Terminal\Fragments\dotfiles\dotfiles.json'))
            @('windows\home\powershell\profile.ps1', (Join-Path $docs 'PowerShell\Microsoft.PowerShell_profile.ps1'))
            @('windows\home\powershell\profile.ps1', (Join-Path $docs 'WindowsPowerShell\Microsoft.PowerShell_profile.ps1'))
        )
        foreach ($link in $links) { Install-ConfigLink (Join-Path $repo $link[0]) $link[1] }
    }
}

# --- WSL ---------------------------------------------------------------------------
$restartNeeded = $false
if (-not $SkipWsl) {
    foreach ($feature in 'Microsoft-Windows-Subsystem-Linux', 'VirtualMachinePlatform', 'HypervisorPlatform') {
        if ((Get-WindowsOptionalFeature -Online -FeatureName $feature).State -ne 'Enabled') {
            Write-Host "Enabling $feature..." -ForegroundColor Yellow
            $result = Enable-WindowsOptionalFeature -Online -FeatureName $feature -All -NoRestart
            $restartNeeded = $restartNeeded -or $result.RestartNeeded
        }
    }
    # `wsl --list` prints UTF-16; strip the NULs before comparing names.
    $distros = (wsl.exe --list --quiet 2>$null) -replace "`0", '' | Where-Object { $_ }
    if ($distros -notcontains $Distro) {
        Write-Host "Installing WSL distro $Distro..." -ForegroundColor Yellow
        wsl.exe --install --distribution $Distro --no-launch
    }
}

# --- Debloat and harden: once, then again when harden.ps1 or the answers change ----
if (-not $SkipHarden -and $answers.hardenLevel -ne 'none') {
    $script = Get-RepoFile 'harden.ps1'
    $data = Get-RepoFile 'harden.json'
    $sha = [Security.Cryptography.SHA256]::Create()
    $settings = @{ answers = $answers; skip = $hardenSkip } | ConvertTo-Json -Compress -Depth 4
    $bytes = [IO.File]::ReadAllBytes($script) + [IO.File]::ReadAllBytes($data) + [Text.Encoding]::UTF8.GetBytes($settings)
    $fingerprint = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').Substring(0, 16)
    $state = Read-Json $StateFile
    if ($state -and $state.harden -eq $fingerprint -and -not $RerunHarden) {
        Write-Host 'Debloat and hardening: done earlier (rerun with -RerunHarden).' -ForegroundColor DarkGray
    } else {
        Write-Host 'Debloating and hardening Windows...' -ForegroundColor Cyan
        $hardenArgs = Get-HardenParameter
        $hardenArgs.DataFile = $data
        & $script @hardenArgs
        New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
        @{ harden = $fingerprint; at = (Get-Date).ToString('s') } | ConvertTo-Json | Set-Content -Encoding UTF8 $StateFile
        $restartNeeded = $true
    }
}

if ($restartNeeded) {
    Write-Warning 'Restart Windows to finish (WSL features and hardening take effect after a restart).'
}
Write-Host 'Done. Next: open Ubuntu and follow the Linux steps in the README.' -ForegroundColor Green
