# PowerShell profile for pwsh 7 and Windows PowerShell 5.1, linked by windows/install.ps1.
# Mirrors home/shell/.config/shell/common.sh; the aliases match `aliases` in config.yaml
# (tests/test_windows.py checks that).
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingCmdletAliases', '', Justification = 'Aliases are the point of a shell profile')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingInvokeExpression', '', Justification = 'starship and zoxide document init through Invoke-Expression')]
param()

$env:EDITOR = 'nvim'
$env:VISUAL = 'nvim'

function Test-Command([string]$Name) { [bool](Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue) }

# --- Aliases (config.yaml `aliases`) ------------------------------------------------
Set-Alias g git
Set-Alias v nvim
Set-Alias vim nvim
function projects { Set-Location (Join-Path $HOME 'projects') }

# `dots` (spec 0011): the dotfiles command. On Windows the machine is set up by install.ps1
# (winget, WSL, hardening); the full dotsmith command runs inside WSL.
# `install.ps1 -NoDotsAlias` sets DOTFILES_DOTS_ALIAS=0 to leave it out.
function dots {
    param([Parameter(Position = 0)][string]$Command = 'apply', [Parameter(ValueFromRemainingArguments)]$Rest)
    $installer = Join-Path $env:USERPROFILE 'dotfiles\windows\install.ps1'
    if ($Command -in 'apply', 'plan', 'status', 'setup', 'upgrade' -and -not (Test-Path $installer)) {
        Write-Warning "dots: $installer not found; run the installer once (see dot.kamal.sh)"
        return
    }
    $rest = @($Rest | Where-Object { $null -ne $_ })
    switch ($Command) {
        'apply' { & $installer @rest }
        { $_ -in 'plan', 'status' } { & $installer -ListPackages @rest }
        'setup' { & $installer -Setup @rest }
        'upgrade' {
            winget upgrade --all --accept-package-agreements --accept-source-agreements
            & $installer @rest
        }
        default { Write-Host "dots $Command runs inside WSL: wsl dots $Command $($rest -join ' ')".TrimEnd() }
    }
}
Register-ArgumentCompleter -CommandName dots -ParameterName Command -ScriptBlock {
    param($commandName, $parameterName, $wordToComplete)
    $null = $commandName, $parameterName  # PowerShell passes them by position; only the word is used
    'apply', 'plan', 'status', 'setup', 'upgrade' | Where-Object { $_ -like "$wordToComplete*" } |
        ForEach-Object { [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_) }
}
if ($env:DOTFILES_DOTS_ALIAS -eq '0') { Remove-Item Function:dots }

# --- Modern replacements, when installed -------------------------------------------
if (Test-Command eza) {
    Remove-Item Alias:ls -Force -ErrorAction SilentlyContinue
    function ls { eza --group-directories-first @args }
    function ll { eza -l --git --group-directories-first @args }
    function la { eza -la --git --group-directories-first @args }
    function lt { eza --tree --level=2 --group-directories-first @args }
}
if (Test-Command bat) {
    Remove-Item Alias:cat -Force -ErrorAction SilentlyContinue
    function cat { bat --paging=never --style=plain @args }
}

# --- Line editing: Up/Down search history by prefix, menu completion ----------------
if (Get-Module -ListAvailable PSReadLine) {
    Set-PSReadLineKeyHandler -Key UpArrow -Function HistorySearchBackward
    Set-PSReadLineKeyHandler -Key DownArrow -Function HistorySearchForward
    Set-PSReadLineKeyHandler -Key Tab -Function MenuComplete
}

# --- Prompt, smarter cd, fuzzy finder ----------------------------------------------
if (Test-Command starship) { Invoke-Expression (& starship init powershell | Out-String) }
if (Test-Command zoxide) { Invoke-Expression (& zoxide init powershell | Out-String) }
if (Get-Command z -ErrorAction SilentlyContinue) {
Set-Alias cd z -Option AllScope -Force
}
if (Test-Command fzf) { $env:FZF_DEFAULT_OPTS = '--height 40% --layout=reverse --border' }
