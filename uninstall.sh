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
done
[ "$removed" = 1 ] || echo "· no AutoLaunch daemon link found"

# Strip the sourced CLI line from ~/.zshrc (and its comment), if present.
if [ -f "$SHELL_RC" ] && grep -q 'iterm-autopilot CLI' "$SHELL_RC" 2>/dev/null; then
  tmp="$(mktemp)"
  grep -v -e '# iterm-autopilot CLI' -e 'shell/autopilot.sh' "$SHELL_RC" >"$tmp"
  mv "$tmp" "$SHELL_RC"
  echo "✓ removed CLI line from $SHELL_RC"
fi

echo "Restart iTerm2 to stop the daemon."
echo "Config kept at ~/.config/iterm-autopilot (rm -rf it to fully remove)."
