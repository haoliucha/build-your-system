#!/bin/bash
# orca_reveal routing, against a stubbed CLI (never touches the real app).
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")/../hooks/scripts" && pwd)"
source "$SCRIPT_DIR/lib/orca.sh"

BOT_CHAT=11111111-1111-1111-1111-111111111111
WORK_CHAT=22222222-2222-2222-2222-222222222222
GONE_CHAT=33333333-3333-3333-3333-333333333333
CALLS=$(mktemp)
trap 'rm -f "$CALLS"' EXIT

assert_eq() { [ "$1" = "$2" ] || { echo "FAIL: expected '$2', got '$1'"; exit 1; }; }
last_call() { tail -1 "$CALLS"; }

orca_cli() {
    echo "$*" >> "$CALLS"
    case "$*" in
        "bot list --json") echo '{"ok":true,"result":{"bots":[{"id":"b1"},{"id":"b2"}]}}' ;;
        "bot chats --bot b2 --all --json") echo "{\"ok\":true,\"result\":{\"chats\":[{\"id\":\"$BOT_CHAT\"}]}}" ;;
        "bot chats --bot "*) echo '{"ok":true,"result":{"chats":[]}}' ;;
        "bot chats open $BOT_CHAT --bot b2 --focus --json") echo '{"ok":true,"result":{"focused":true}}' ;;
        "agent show orca_session_id:$WORK_CHAT --json") echo '{"ok":true,"result":{"places":[{"worktreeId":"r1::/w a"}]}}' ;;
        "agent show "*) echo '{"ok":true,"result":{"places":[]}}' ;;
        "worktree activate --worktree id:r1::/w a --json") echo '{"ok":true,"result":{}}' ;;
        "worktree activate --worktree path:/known --json") echo '{"ok":true,"result":{}}' ;;
        "terminal switch --terminal term_live --json") echo '{"ok":true,"result":{"focus":{"navigated":true}}}' ;;
        "terminal switch --terminal term_hidden --json") echo '{"ok":true,"result":{"focus":{"navigated":false}}}' ;;
        *) echo '{"ok":false}'; return 1 ;;
    esac
}

assert_eq "$(orca_reveal $BOT_CHAT "" /x)" chat
echo "PASS: bot chat opens in the bot that owns it"
assert_eq "$(orca_reveal $WORK_CHAT "" /x)" workspace
assert_eq "$(last_call)" "worktree activate --worktree id:r1::/w a --json"
echo "PASS: workspace chat activates its workspace by id"
assert_eq "$(orca_reveal $GONE_CHAT "" /known)" workspace
echo "PASS: closed chat falls back to the cwd's workspace"
assert_eq "$(orca_reveal $GONE_CHAT "" /unknown)" app
echo "PASS: nothing resolvable reports app level"
assert_eq "$(orca_reveal "" term_live /x)" terminal
echo "PASS: terminal handle"
assert_eq "$(orca_reveal "" term_hidden /unknown)" app
echo "PASS: navigated:false is not success"

: > "$CALLS"
assert_eq "$(orca_reveal '--help' 'term_x;rm' '')" app
assert_eq "$(wc -c < "$CALLS" | tr -d ' ')" 0
echo "PASS: malformed ids never reach the CLI"

echo "ALL TESTS PASS"
