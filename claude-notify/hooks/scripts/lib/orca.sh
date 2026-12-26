#!/bin/bash
# Orca (com.stablyai.orca) helpers.
#
# Orca hosts Claude Code two ways, and each has its own coordinates:
#   chat      no tty; ORCA_AGENT_SESSION_ID is Orca's own chat id
#   terminal  a real pty; ORCA_TERMINAL_HANDLE is what `orca terminal switch` takes
#
# Everything here goes through the public `orca` CLI. Orca's internal
# agentSession.reveal RPC would land on the exact chat in every case, but it
# needs the app's private runtime token, so we do without it.

ORCA_BUNDLE_ID="com.stablyai.orca"

# Both values travel through a world-readable /tmp file before being used as CLI
# arguments, so check their shape rather than trusting them.
orca_valid_session_id() {
    [[ "$1" =~ ^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$ ]]
}
orca_valid_terminal_handle() {
    [[ "$1" =~ ^term_[A-Za-z0-9_-]{1,128}$ ]]
}

# Run the orca CLI, falling back to the copy inside the app bundle.
orca_cli() {
    if command -v orca >/dev/null 2>&1; then
        orca "$@"
    else
        /Applications/Orca.app/Contents/Resources/bin/orca "$@"
    fi
}

# Run an orca command with --json and return 0 only when Orca reports ok:true
# and did not say that no window navigated.
_orca_ok() {
    orca_cli "$@" --json 2>/dev/null | /usr/bin/python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
    r = d.get("result") or {}
    focus = r.get("focus") or {}
    ok = d.get("ok") is True and focus.get("navigated") is not False and r.get("focused") is not False
except Exception:
    ok = False
sys.exit(0 if ok else 1)'
}

orca_ready() { _orca_ok status; }

# Echo the id of the bot that owns a chat, or "" for an ordinary workspace chat.
orca_bot_of_chat() {
    local bot
    while IFS= read -r bot; do
        [ -n "$bot" ] || continue
        if orca_cli bot chats --bot "$bot" --all --json 2>/dev/null | /usr/bin/python3 -c '
import json, sys
try:
    chats = json.load(sys.stdin)["result"]["chats"]
    sys.exit(0 if any(c.get("id") == sys.argv[1] for c in chats) else 1)
except Exception:
    sys.exit(1)' "$1"; then
            echo "$bot"
            return 0
        fi
    done < <(orca_cli bot list --json 2>/dev/null | /usr/bin/python3 -c '
import json, sys
try:
    for b in json.load(sys.stdin)["result"]["bots"]:
        print(b["id"])
except Exception:
    pass')
}

# Echo the workspace id a chat lives in, or "" if Orca no longer shows it.
orca_worktree_of_chat() {
    orca_cli agent show "orca_session_id:$1" --json 2>/dev/null | /usr/bin/python3 -c '
import json, sys
try:
    print(json.load(sys.stdin)["result"]["places"][0]["worktreeId"])
except Exception:
    pass'
}

# Navigate Orca to the session. Echoes how far it got:
#   chat | terminal | workspace | app
# $1: chat id   $2: terminal handle   $3: cwd
orca_reveal() {
    local chat="$1" handle="$2" cwd="$3" bot worktree

    if orca_valid_session_id "$chat"; then
        bot=$(orca_bot_of_chat "$chat")
        if [ -n "$bot" ] && _orca_ok bot chats open "$chat" --bot "$bot" --focus; then
            echo chat; return 0
        fi
        # The workspace id beats the path: several workspaces can share one path.
        worktree=$(orca_worktree_of_chat "$chat")
        if [ -n "$worktree" ] && _orca_ok worktree activate --worktree "id:$worktree"; then
            echo workspace; return 0
        fi
    elif orca_valid_terminal_handle "$handle"; then
        if _orca_ok terminal switch --terminal "$handle"; then
            echo terminal; return 0
        fi
    fi

    if [ -n "$cwd" ] && _orca_ok worktree activate --worktree "path:$cwd"; then
        echo workspace; return 0
    fi
    echo app
}
