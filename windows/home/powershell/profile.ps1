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
