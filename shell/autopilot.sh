# iterm-autopilot shell CLI — add to ~/.zshrc:
#     source "/Users/skniyajali/Projects/iterm-autopilot/shell/autopilot.sh"
#
# Arms/disarms the CURRENT tab by setting the iTerm session user-variable
# `autopilot`, which the daemon reads as its single source of truth. Works
# locally; over SSH/tmux you'll need escape-passthrough (see README).

_ap_dir="$HOME/.config/iterm-autopilot"

# Set an iTerm session user var via the OSC 1337 escape code:  _ap_setvar <name> <value>
_ap_setvar() {
  printf '\033]1337;SetUserVar=%s=%s\a' \
    "$1" "$(printf '%s' "$2" | base64 | tr -d '\n')"
}

_ap_uuid() { printf '%s' "${ITERM_SESSION_ID##*:}"; }

autopilot() {
  case "$1" in
    on)     _ap_setvar autopilot on;  echo "🤖 autopilot ON  (this tab)" ;;
    off)    _ap_setvar autopilot off; echo "   autopilot OFF (this tab)" ;;
    all)    case "$2" in
              on)  _ap_setvar autopilot_all on
                   echo "⚡ answer-all ON  (this tab — destructive prompts too)" ;;
              off) _ap_setvar autopilot_all off
                   echo "   answer-all OFF (this tab — destructive prompts skipped)" ;;
              *)   echo "usage: autopilot all on|off" ;;
            esac ;;
    dry)    case "$2" in
              on)  _ap_setvar autopilot_dryrun on
                   echo "⚪ dry-run ON  (this tab — decides but won't press keys)" ;;
              off) _ap_setvar autopilot_dryrun off
                   echo "   dry-run OFF (this tab — answers for real)" ;;
              *)   echo "usage: autopilot dry on|off" ;;
            esac ;;
    rule)   case "$2" in
              binary-only|always-1|press-last)
                   _ap_setvar autopilot_rule "$2"
                   echo "   rule = $2 (this tab)" ;;
              ""|inherit)
                   _ap_setvar autopilot_rule ""
                   echo "   rule cleared (this tab — inherits global)" ;;
              *)   echo "usage: autopilot rule <binary-only|always-1|press-last|''>"
                   echo "valid: binary-only | always-1 | press-last | '' (inherit)" ;;
            esac ;;
    pause)  mkdir -p "$_ap_dir"; : >"$_ap_dir/paused"
            echo "⏸  autopilot PAUSED (all tabs)" ;;
    resume) rm -f "$_ap_dir/paused"; echo "▶  autopilot resumed" ;;
    rescan) mkdir -p "$_ap_dir"; : >"$_ap_dir/rescan"
            echo "requested tool rescan" ;;
    status) _ap_status ;;
    list)   _ap_list ;;
    cc)     _ap_cc ;;
    log)    tail -n "${2:-20}" "$_ap_dir/actions.log" 2>/dev/null \
              || echo "(no actions logged yet)" ;;
    *) cat <<'USAGE'
usage: autopilot <cmd>
  on            arm this tab   (auto-answer idle 2-option prompts)
  off           disarm this tab
  all on|off    this tab also answers DESTRUCTIVE prompts (⚡) — overrides the skip
  dry on|off    this tab decides but won't press keys (⚪ dry-run)
  rule <v>      per-tab rule override: binary-only|always-1|press-last|'' (inherit)
  pause         freeze ALL tabs without disarming them (panic button)
  resume        unfreeze
  rescan        ask the daemon to re-detect project tools on its next tick
  status        show this tab + global state
  list          list every armed tab
  cc            show Claude Code hook integration status
  log [N]       show last N actions (default 20)
Tip: ⌘⌥A toggles arming; bind ⌘⌥⇧A → autopilot_toggle_all (⚡),
     ⌘⌥D → autopilot_toggle_dry (dry-run), ⌘⌥J → autopilot_focus_next (see README).
USAGE
       ;;
  esac
}

_ap_status() {
  local state="$_ap_dir/state.json"
  [ -f "$state" ] || { echo "daemon not running (no state file)"; return; }
  python3 - "$state" "$(_ap_uuid)" <<'PY'
import json, sys
state = json.load(open(sys.argv[1])); uuid = sys.argv[2]
glob = state.get("global", {})
tabs = state.get("tabs", {})
me = tabs.get(uuid)
print("global  :", "PAUSED" if state.get("paused") else "active",
      "| rule:", glob.get("rule"),
      "| answer-destructive:", "ON" if glob.get("answer_destructive") else "off")
if me:
    print("this tab:", "ARMED 🤖" + ("⚡ (answers destructive)" if me.get("all") else ""))
else:
    print("this tab: disarmed")
print("armed   :", len(tabs), "tab(s)")
PY
}

_ap_cc() {
  local state="$_ap_dir/state.json"
  local settings="$HOME/.claude/settings.json"
  if grep -q -e 'iterm-autopilot' -e 'cc_autopilot.py' -e 'cc_learn.py' "$settings" 2>/dev/null; then
    echo "hooks   : ✅ referenced in ~/.claude/settings.json"
  else
    echo "hooks   : ⚠️  not found in ~/.claude/settings.json (see README to install)"
  fi
  if [ -f "$state" ]; then
    python3 - "$state" <<'PY'
import json, sys
state = json.load(open(sys.argv[1]))
posture = (state.get("cc_policy") or {}).get("posture", "?")
hook = (state.get("global") or {}).get("cc_hook_enabled")
print("posture :", posture)
print("hook    :", "ENABLED" if hook else "disabled")
PY
  else
    echo "posture : (daemon not running — no state file)"
  fi
  echo "recent CC actions:"
  local cc_lines
  cc_lines="$(grep '  CC-' "$_ap_dir/actions.log" 2>/dev/null | tail -n 8)"
  if [ -n "$cc_lines" ]; then
    printf '%s\n' "$cc_lines"
  else
    echo "(no CC actions logged yet)"
  fi
}

_ap_list() {
  local state="$_ap_dir/state.json"
  [ -f "$state" ] || { echo "daemon not running"; return; }
  python3 - "$state" <<'PY'
import json, sys
state = json.load(open(sys.argv[1]))
tabs = state.get("tabs", {})
for sid, t in tabs.items():
    print(" 🤖" + ("⚡" if t.get("all") else ""), t.get("name") or sid[:8])
if not tabs:
    print("(no armed tabs)")
PY
}
