# claude-profile.fish
# Switch between several Claude Code logins using CLAUDE_CONFIG_DIR (fish version).
#
# Install (pick one):
#   cp claude-profile.fish ~/.config/fish/conf.d/claude-profile.fish
#   or add to ~/.config/fish/config.fish:   source ~/claude-profile.fish
#
# Usage:
#   cprof              show profiles and which are logged in
#   cprof 2            switch to profile 2 (logs in first if needed)
#   cprof use 2        same as above
#   cprof login 2      force a fresh login for profile 2
#   cprof list         list all profiles
#
# Shares ~/.claude-profiles with the bash/zsh version, so both shells agree.
# Override before sourcing: CLAUDE_PROFILES_HOME, CLAUDE_PROFILE_COUNT

set -q CLAUDE_PROFILES_HOME; or set -g CLAUDE_PROFILES_HOME $HOME/.claude-profiles
set -q CLAUDE_PROFILE_COUNT; or set -g CLAUDE_PROFILE_COUNT 3

function _cprof_dir
    echo $CLAUDE_PROFILES_HOME/profile-$argv[1]
end

function _cprof_valid
    string match -qr '^[0-9]+$' -- "$argv[1]"; or return 1
    test $argv[1] -ge 1 -a $argv[1] -le $CLAUDE_PROFILE_COUNT
end

# Linux/WSL keep the login in <dir>/.credentials.json; macOS uses the Keychain.
function _cprof_logged_in
    set -l dir $argv[1]
    if test (uname -s) = Darwin
        env CLAUDE_CONFIG_DIR=$dir claude auth status >/dev/null 2>&1
    else
        test -s $dir/.credentials.json
    end
end

function _cprof_login
    set -l n $argv[1]
    set -l dir (_cprof_dir $n)
    mkdir -p $dir; or return 1
    echo "Profile $n has no login. Starting Claude login..."
    echo "Open the link it prints in your browser, sign in, and paste the code back here if asked."
    env CLAUDE_CONFIG_DIR=$dir claude auth login; or return 1
    if not _cprof_logged_in $dir
        echo "Login for profile $n did not complete." >&2
        return 1
    end
end

function _cprof_current
    test -f $CLAUDE_PROFILES_HOME/current; and cat $CLAUDE_PROFILES_HOME/current
end

function _cprof_use
    set -l n $argv[1]
    if not _cprof_valid "$n"
        echo "Profile must be a number from 1 to $CLAUDE_PROFILE_COUNT." >&2
        return 1
    end
    set -l dir (_cprof_dir $n)
    mkdir -p $dir; or return 1
    if not _cprof_logged_in $dir
        _cprof_login $n; or return 1
    end
    echo $n >$CLAUDE_PROFILES_HOME/current
    set -gx CLAUDE_CONFIG_DIR $dir
    echo "Active Claude profile: $n ($dir)"
    _cprof_show ">" $n $dir
end

# Prints "<email><TAB><usage bars>". Usage is fetched live; if that fails the
# numbers Claude Code last cached are shown with their age (a window whose reset
# time has passed counts as 0%). Bars go green,
# yellow, red at 60% and 85%. NO_COLOR turns colours off.
function _cprof_info
    # fish has no heredocs and this is single-quoted: no ' or backslash inside.
    python3 -I -c '
import json, os, sys, time, urllib.request
from datetime import datetime

try:
    d = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit()
email = (d.get("oauthAccount") or {}).get("emailAddress") or "?"
cache = d.get("cachedUsageUtilization") or {}
u = cache.get("utilization") or {}
now = time.time()
fetched = cache.get("fetchedAtMs", 0) / 1000
note = ""

# Ask the usage API with the profile own token (read only; nothing is written).
# An expired token or no network keeps the cached numbers.
try:
    cred = json.load(open(os.path.join(os.path.dirname(sys.argv[1]), ".credentials.json")))["claudeAiOauth"]
    if cred["expiresAt"] / 1000 <= now:
        note = "token expired, use this profile once to refresh"
    else:
        req = urllib.request.Request(
            "https://api.anthropic.com/api/oauth/usage",
            headers={"Authorization": "Bearer " + cred["accessToken"], "anthropic-beta": "oauth-2025-04-20"},
        )
        u = json.load(urllib.request.urlopen(req, timeout=4))
        fetched = now
except (OSError, ValueError, KeyError):
    note = note or "offline, showing cached"
esc = chr(27) + "["
use_color = "NO_COLOR" not in os.environ

def paint(code, text):
    return esc + code + "m" + text + esc + "0m" if use_color else text

def span(minutes):
    if minutes >= 1440:
        return "%dd%dh" % (minutes // 1440, minutes % 1440 // 60)
    return "%dh%02dm" % (minutes // 60, minutes % 60)

def window(name, key):
    w = u.get(key)
    if not w:
        return paint("2", name + " " + "?" * 10 + "   ?")
    reset = datetime.fromisoformat(w["resets_at"]).timestamp()
    pct = 0 if reset <= now else min(100, max(0, round(w["utilization"])))
    color = "32" if pct < 60 else "33" if pct < 85 else "31"
    filled = round(pct / 10)
    bar = paint(color, chr(0x2588) * filled) + paint("2", chr(0x2591) * (10 - filled))
    reset_txt = "reset" if reset <= now else "resets " + span(int((reset - now) // 60))
    return "%s %s %s %s" % (paint("1", name), bar, paint("1;" + color, "%3d%%" % pct), paint("2", reset_txt))

usage = ""
if u:
    age = int((now - fetched) // 60)
    if age < 1:
        ago = ""
    elif age >= 1440:
        ago = "%dd" % (age // 1440)
    elif age >= 60:
        ago = "%dh" % (age // 60)
    else:
        ago = "%dm" % age
    stamp = note or ("live" if not ago else "cached " + ago + " ago")
    usage = window("5h", "five_hour") + "   " + window("7d", "seven_day") + "   " + paint("2", stamp)
print(email + chr(9) + usage)
' $argv[1]/.claude.json 2>/dev/null
end

# One profile: header line (email, login state) and an indented usage line.
function _cprof_show
    set -l mark $argv[1]
    set -l n $argv[2]
    set -l dir $argv[3]
    set -l bold (set_color --bold)
    set -l dim (set_color brblack)
    set -l off (set_color normal)
    if not _cprof_logged_in $dir
        printf '%s %s  %snot logged in%s  %s%s%s\n' $mark $n $dim $off $dim $dir $off
        return
    end
    set -l parts (string split \t -- (_cprof_info $dir))
    set -l head $bold$parts[1]$off
    test "$mark" = "*"; and set head (set_color --bold green)$parts[1]$off
    printf '%s %s  %s\n' $mark $n $head
    test -n "$parts[2]"; and printf '      %s\n' $parts[2]
end

function _cprof_status
    set -l cur (_cprof_current)
    for i in (seq 1 $CLAUDE_PROFILE_COUNT)
        set -l mark " "
        test "$i" = "$cur"; and set mark "*"
        _cprof_show $mark $i (_cprof_dir $i)
    end
    if set -q CLAUDE_CONFIG_DIR
        echo "(* = active in new shells; this shell uses: $CLAUDE_CONFIG_DIR)"
    else
        echo "(* = active in new shells; this shell uses: default ~/.claude)"
    end
end

function cprof
    if not command -sq claude
        echo "claude CLI not found on PATH." >&2
        return 1
    end
    mkdir -p $CLAUDE_PROFILES_HOME; or return 1

    set -l cmd status
    set -q argv[1]; and set cmd $argv[1]

    if string match -qr '^[0-9]+$' -- "$cmd"
        _cprof_use $cmd
        return
    end

    switch $cmd
        case status list ls
            _cprof_status
        case use
            _cprof_use "$argv[2]"
        case login
            if not _cprof_valid "$argv[2]"
                echo "Usage: cprof login <1-$CLAUDE_PROFILE_COUNT>" >&2
                return 1
            end
            rm -f (_cprof_dir $argv[2])/.credentials.json
            _cprof_login $argv[2]
        case '*'
            echo "Usage: cprof [N | use N | login N | list]" >&2
            return 1
    end
end

# New shells restore the last chosen profile (never prompts for login).
function _cprof_restore
    set -l n (_cprof_current)
    if _cprof_valid "$n"
        set -gx CLAUDE_CONFIG_DIR (_cprof_dir $n)
    end
end
_cprof_restore
