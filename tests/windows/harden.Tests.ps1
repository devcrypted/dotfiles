# Tests for windows/harden.ps1's planning logic. The script is dot-sourced, which defines
# its functions and returns before the admin check, so nothing on the machine changes and
# the tests run on any OS with PowerShell (CI runs them on Linux).
#   Invoke-Pester tests/windows

BeforeAll {
    $script:Harden = Join-Path $PSScriptRoot '..' '..' 'windows' 'harden.ps1'
    . $script:Harden -Level aggressive
    $script:Data = Get-HardenData

    function New-Pkg([string]$Name, [string]$Kind = 'Store', [bool]$NonRemovable = $false, [bool]$Framework = $false) {
        [pscustomobject]@{ Name = $Name; SignatureKind = $Kind; NonRemovable = $NonRemovable; IsFramework = $Framework }
    }
}

Describe 'store app allowlist' {
    It 'removes inbox and preinstalled apps but never kept, framework or non-removable ones' {
        $pkgs = @(
            (New-Pkg 'Microsoft.WindowsCalculator'),
            (New-Pkg 'Microsoft.WindowsStore'),
            (New-Pkg 'Microsoft.Copilot' 'Developer'),
            (New-Pkg 'Microsoft.DesktopAppInstaller' 'Store' $true),
            (New-Pkg 'Microsoft.SecHealthUI'),
            (New-Pkg 'Microsoft.WindowsTerminal'),
            (New-Pkg 'Microsoft.VCLibs.140.00' 'Store' $false $true),
            (New-Pkg 'Microsoft.UI.Xaml.2.8'),
            (New-Pkg 'Microsoft.HEIFImageExtension'),
            (New-Pkg 'NVIDIACorp.NVIDIAControlPanel'),
            (New-Pkg 'Microsoft.Windows.ShellExperienceHost' 'System' $true),
            (New-Pkg 'Microsoft.AAD.BrokerPlugin' 'System')
        )
        $names = @(Select-RemovableAppx -Packages $pkgs -Keep $script:Data.appxKeep.pattern)
        $names | Should -Be @('Microsoft.WindowsCalculator', 'Microsoft.WindowsStore', 'Microsoft.Copilot')
    }

    It 'lists each package once, however many users have it' {
        $pkgs = @((New-Pkg 'Microsoft.Paint'), (New-Pkg 'Microsoft.Paint'))
        @(Select-RemovableAppx -Packages $pkgs -Keep @()) | Should -Be @('Microsoft.Paint')
    }
}

Describe 'service plan' {
    It 'never touches audio, camera, input, networking, firewall, Defender or Windows Update' {
        $never = 'Audiosrv', 'AudioEndpointBuilder', 'FrameServer', 'hidserv', 'TabletInputService', 'WlanSvc',
        'Dhcp', 'Dnscache', 'BFE', 'mpssvc', 'WinDefend', 'WdNisSvc', 'SecurityHealthService', 'wuauserv',
        'UsoSvc', 'wlidsvc', 'TokenBroker', 'WpnService', 'RpcSs', 'nsi'
        $planned = (Get-ServicePlan -Services $script:Data.services -Keep @()).name
        foreach ($name in $never) { $planned | Should -Not -Contain $name }
    }

    It 'leaves out the groups the machine keeps' {
        $all = Get-ServicePlan -Services $script:Data.services -Keep @()
        $kept = Get-ServicePlan -Services $script:Data.services -Keep @('bluetooth')
        $all.name | Should -Contain 'bthserv'
        $kept.name | Should -Not -Contain 'bthserv'
        $kept.name | Should -Contain 'Spooler'
    }

    It 'sets every service to Manual or Disabled and names a known group' {
        foreach ($s in $script:Data.services) {
            $s.start | Should -BeIn @('Manual', 'Disabled')
            $s.group | Should -BeIn @('core', 'printing', 'bluetooth', 'hello', 'remote')
        }
    }
}

Describe 'levels' {
    It 'standard runs the original sections plus power' {
        Get-SectionNames -Level standard | Should -Be @('apps', 'privacy', 'ai', 'start', 'taskbar', 'explorer',
            'ui', 'power', 'edge', 'onedrive', 'xbox', 'security', 'updates', 'cleanup')
    }

    It 'aggressive adds store apps, services, background, pins and Brave' {
        $names = Get-SectionNames -Level aggressive
        foreach ($n in 'storeapps', 'services', 'background', 'pins', 'brave') { $names | Should -Contain $n }
        $names[0] | Should -Be 'apps'
        $names[-1] | Should -Be 'cleanup'
    }
}

Describe 'pins' {
    It 'builds the taskbar layout from the data, replacing the default pins' {
        [xml]$xml = New-TaskbarLayoutXml -Pins $script:Data.pins.taskbar
        $xml.LayoutModificationTemplate.CustomTaskbarLayoutCollection.PinListPlacement | Should -Be 'Replace'
        $list = $xml.LayoutModificationTemplate.CustomTaskbarLayoutCollection.TaskbarLayout.TaskbarPinList
        @($list.ChildNodes).Count | Should -Be @($script:Data.pins.taskbar).Count
        $list.DesktopApp[0].DesktopApplicationID | Should -Be 'Microsoft.Windows.Explorer'
    }

    It 'builds the Start pins JSON from the data' {
        $json = ConvertTo-StartPinsJson -Pins $script:Data.pins.start | ConvertFrom-Json
        @($json.pinnedList).Count | Should -Be @($script:Data.pins.start).Count
        $json.pinnedList[0].desktopAppId | Should -Be 'Microsoft.Windows.Explorer'
    }
}

Describe 'power plan' {
    BeforeAll {
        function Get-Entry($Plan, [string]$Name) { $Plan | Where-Object setting -EQ $Name }
    }

    It 'standard never sleeps, hibernates or turns the screen off, ignores the lid, and leaves the CPU alone' {
        $plan = Get-PowerPlan -Power $script:Data.power -Level standard
        foreach ($name in 'VIDEOIDLE', 'STANDBYIDLE', 'HIBERNATEIDLE', 'LIDACTION') {
            (Get-Entry $plan $name).ac | Should -Be 0
            (Get-Entry $plan $name).dc | Should -Be 0
        }
        $plan.setting | Should -Not -Contain 'PROCTHROTTLEMAX'
        $plan.setting | Should -Not -Contain 'PERFBOOSTMODE'
    }

    It 'aggressive saves power on battery and leaves plugged-in speed alone' {
        $plan = Get-PowerPlan -Power $script:Data.power -Level aggressive
        (Get-Entry $plan 'VIDEOIDLE').dc | Should -Be 900
        (Get-Entry $plan 'VIDEOIDLE').ac | Should -Be 0
        (Get-Entry $plan 'STANDBYIDLE').dc | Should -Be 0
        (Get-Entry $plan 'PROCTHROTTLEMAX').dc | Should -Be 80
        (Get-Entry $plan 'PROCTHROTTLEMAX').ac | Should -BeNullOrEmpty
        (Get-Entry $plan 'PERFBOOSTMODE').dc | Should -Be 0
        (Get-Entry $plan 'PERFBOOSTMODE').ac | Should -BeNullOrEmpty
        (Get-Entry $plan 'ESBATTTHRESHOLD').dc | Should -Be 100
    }

    It 'resolves every setting to a powercfg subgroup and setting' {
        foreach ($level in 'standard', 'aggressive') {
            foreach ($e in $script:Data.power.$level) { Resolve-PowerSetting $e.setting | Should -HaveCount 2 }
        }
    }
}

Describe 'Brave default browser' {
    It 'maps web links and pages to Brave' {
        [xml]$xml = New-DefaultAppsXml -Apps $script:Data.defaultApps
        $ids = @($xml.DefaultAssociations.Association.Identifier)
        foreach ($t in 'http', 'https', '.html', '.htm', '.pdf') { $ids | Should -Contain $t }
        $xml.DefaultAssociations.Association[0].ProgId | Should -Be $script:Data.defaultApps.progId
    }
}
