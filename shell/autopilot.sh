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
    pause)  mkdir -p "$_ap_dir"; : >"$_ap_dir/paused"
            echo "⏸  autopilot PAUSED (all tabs)" ;;
    resume) rm -f "$_ap_dir/paused"; echo "▶  autopilot resumed" ;;
    status) _ap_status ;;
    list)   _ap_list ;;
    log)    tail -n "${2:-20}" "$_ap_dir/actions.log" 2>/dev/null \
              || echo "(no actions logged yet)" ;;
    *) cat <<'USAGE'
usage: autopilot <cmd>
  on            arm this tab   (auto-answer idle 2-option prompts)
  off           disarm this tab
  all on|off    this tab also answers DESTRUCTIVE prompts (⚡) — overrides the skip
  pause         freeze ALL tabs without disarming them (panic button)
  resume        unfreeze
  status        show this tab + global state
  list          list every armed tab
  log [N]       show last N actions (default 20)
Tip: ⌘⌥A toggles arming; bind ⌘⌥⇧A to autopilot_toggle_all for ⚡ (see README).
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
armed = state.get("armed", [])
me = next((a for a in armed if a["id"] == uuid), None)
print("global  :", "PAUSED" if state.get("paused") else "active",
      "| rule:", state.get("rule"),
      "| answer-destructive:", "ON" if state.get("answer_destructive") else "off")
if me:
    print("this tab:", "ARMED 🤖" + ("⚡ (answers destructive)" if me.get("all") else ""))
else:
    print("this tab: disarmed")
print("armed   :", len(armed), "tab(s)")
PY
}

_ap_list() {
  local state="$_ap_dir/state.json"
  [ -f "$state" ] || { echo "daemon not running"; return; }
  python3 - "$state" <<'PY'
import json, sys
state = json.load(open(sys.argv[1]))
armed = state.get("armed", [])
for a in armed:
    print(" 🤖" + ("⚡" if a.get("all") else ""), a.get("name") or a["id"][:8])
if not armed:
    print("(no armed tabs)")
PY
}
