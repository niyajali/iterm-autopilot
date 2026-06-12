#!/usr/bin/env bash
# Remove iterm-autopilot. Leaves your config + action log in
# ~/.config/iterm-autopilot (delete that folder manually if you want it gone).
set -euo pipefail

DEFAULT_APPSUPPORT="$HOME/Library/Application Support/iTerm2"
SHELL_RC="${ZDOTDIR:-$HOME}/.zshrc"

detect_appsupport() {
  local lpf cf c
  lpf="$(defaults read com.googlecode.iterm2 LoadPrefsFromCustomFolder 2>/dev/null || echo 0)"
  cf="$(defaults read com.googlecode.iterm2 PrefsCustomFolder 2>/dev/null || true)"
  if [ "$lpf" = "1" ] && [ -n "$cf" ] && [ -d "$cf/AppSupport" ]; then
    ( cd "$cf/AppSupport" && pwd -P ); return
  fi
  for c in "$HOME/.config/iterm2/AppSupport" "$DEFAULT_APPSUPPORT"; do
    [ -d "$c/iterm2env" ] && { ( cd "$c" && pwd -P ); return; }
  done
  echo "$DEFAULT_APPSUPPORT"
}

# Remove the daemon link from every place it could have been written.
removed=0
for dir in "$(detect_appsupport)/Scripts/AutoLaunch" \
           "$DEFAULT_APPSUPPORT/Scripts/AutoLaunch" \
           "$HOME/.config/iterm2/AppSupport/Scripts/AutoLaunch"; do
  if [ -e "$dir/autopilot.py" ] || [ -L "$dir/autopilot.py" ]; then
    rm -f "$dir/autopilot.py" && { echo "✓ removed $dir/autopilot.py"; removed=1; }
  fi
  if [ -e "$dir/autopilot_core.py" ] || [ -L "$dir/autopilot_core.py" ]; then
    rm -f "$dir/autopilot_core.py" && { echo "✓ removed $dir/autopilot_core.py"; removed=1; }
  fi
  if [ -e "$dir/panel.py" ] || [ -L "$dir/panel.py" ]; then
    rm -f "$dir/panel.py" && { echo "✓ removed $dir/panel.py"; removed=1; }
  fi
done
[ "$removed" = 1 ] || echo "· no AutoLaunch daemon link found"

# Strip the sourced CLI line from ~/.zshrc (and its comment), if present.
if [ -f "$SHELL_RC" ] && grep -q 'iterm-autopilot CLI' "$SHELL_RC" 2>/dev/null; then
  tmp="$(mktemp)"
  grep -v -e '# iterm-autopilot CLI' -e 'shell/autopilot.sh' "$SHELL_RC" >"$tmp"
  mv "$tmp" "$SHELL_RC"
  echo "✓ removed CLI line from $SHELL_RC"
fi

# Remove the Claude Code semantic auto-approval hooks from ~/.claude/settings.json,
# leaving any other hooks intact. Idempotent and safe if the file/keys are absent.
CC_SETTINGS="$HOME/.claude/settings.json"
if [ -f "$CC_SETTINGS" ]; then
  if command -v python3 >/dev/null 2>&1; then
    if ITERM_CC_SETTINGS="$CC_SETTINGS" python3 - <<'PY'
import json, os

path = os.environ["ITERM_CC_SETTINGS"]
try:
    with open(path) as f:
        txt = f.read().strip()
    obj = json.loads(txt) if txt else {}
except (ValueError, OSError):
    obj = {}
if not isinstance(obj, dict):
    raise SystemExit(1)

hooks = obj.get("hooks")
if not isinstance(hooks, dict):
    raise SystemExit(1)


def is_ours(entry):
    if not isinstance(entry, dict):
        return False
    for h in entry.get("hooks", []):
        if not isinstance(h, dict):
            continue
        cmd = h.get("command", "")
        if isinstance(cmd, str) and ("iterm-autopilot" in cmd or "/hooks/cc_" in cmd):
            return True
    return False


removed = 0
for event in ("PreToolUse", "PostToolUse"):
    lst = hooks.get(event)
    if not isinstance(lst, list):
        continue
    kept = [e for e in lst if not is_ours(e)]
    removed += len(lst) - len(kept)
    if kept:
        hooks[event] = kept
    else:
        del hooks[event]

if not hooks:
    obj.pop("hooks", None)

with open(path, "w") as f:
    json.dump(obj, f, indent=2)
    f.write("\n")

print("removed %d iterm-autopilot hook entr%s" % (removed, "y" if removed == 1 else "ies"))
PY
    then
      echo "✓ cleaned Claude Code hooks in $CC_SETTINGS"
    else
      echo "· no iterm-autopilot hooks to remove from $CC_SETTINGS"
    fi
  else
    echo "· python3 not found — skipping Claude Code hook cleanup"
  fi
fi

echo "Restart iTerm2 to stop the daemon."
echo "Config kept at ~/.config/iterm-autopilot (rm -rf it to fully remove)."
