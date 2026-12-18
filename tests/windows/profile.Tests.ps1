# The `dots` front end in the PowerShell profile (spec 0011): plan/apply/upgrade/status/setup
# run windows/install.ps1; everything else runs inside WSL. A fake install.ps1 records what
# it was called with, so nothing is installed.
#   Invoke-Pester tests/windows

BeforeAll {
    $script:Profile = Join-Path $PSScriptRoot '..' '..' 'windows' 'home' 'powershell' 'profile.ps1'
    $env:USERPROFILE = Join-Path $TestDrive 'user'
    $installer = Join-Path $env:USERPROFILE 'dotfiles' 'windows' 'install.ps1'
    New-Item -ItemType Directory -Force -Path (Split-Path $installer) | Out-Null
    $script:Calls = Join-Path $TestDrive 'calls.txt'
    Set-Content $installer "param([Parameter(ValueFromRemainingArguments)]`$Rest) Add-Content '$script:Calls' ('install.ps1 ' + (`$Rest -join ' '))"
    Remove-Item Env:DOTFILES_DOTS_ALIAS -ErrorAction SilentlyContinue
    . $script:Profile
}

Describe 'dots on Windows' {
    BeforeEach { Remove-Item $script:Calls -ErrorAction SilentlyContinue }

    It 'previews with plan and status' {
        dots plan
        dots status
        Get-Content $script:Calls | Should -Be @('install.ps1 -ListPackages', 'install.ps1 -ListPackages')
    }

    It 'applies by default and passes options through' {
        dots
        dots apply -SkipWsl
        Get-Content $script:Calls | Should -Be @('install.ps1 ', 'install.ps1 -SkipWsl')
    }

    It 'asks the questions again with setup' {
        dots setup
        Get-Content $script:Calls | Should -Be 'install.ps1 -Setup'
    }

    It 'points everything else to WSL' {
        $out = dots which ~/.vimrc 6>&1 | Out-String
        $out | Should -Match 'wsl dots which'
        Test-Path $script:Calls | Should -BeFalse
    }

    It 'tab-completes its commands' {
        $done = TabExpansion2 -inputScript 'dots pl' -cursorColumn 7
        $done.CompletionMatches.CompletionText | Should -Contain 'plan'
    }

    It 'can be switched off per machine' {
        # A fresh PowerShell: this test's own session already has the function.
        $pwsh = (Get-Process -Id $PID).Path
        $check = ". '$script:Profile'; [bool](Get-Command dots -CommandType Function -ErrorAction SilentlyContinue)"
        $env:DOTFILES_DOTS_ALIAS = '0'
        try { & $pwsh -NoProfile -Command $check | Should -Be 'False' }
        finally { Remove-Item Env:DOTFILES_DOTS_ALIAS }
        & $pwsh -NoProfile -Command $check | Should -Be 'True'
    }
}
