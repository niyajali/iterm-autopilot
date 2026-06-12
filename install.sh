#!/usr/bin/env bash
# iterm-autopilot installer.
# Works two ways:
#   • from a clone:     ./install.sh
#   • one-liner:        curl -fsSL <raw-url>/install.sh | bash
# Idempotent. Links the daemon into iTerm's AutoLaunch folder (auto-starts on
# iTerm launch), seeds config, and wires the shell CLI.
set -euo pipefail

REPO_URL="${ITERM_AUTOPILOT_REPO:-https://github.com/niyajali/iterm-autopilot}"
DATA_DIR="$HOME/.local/share/iterm-autopilot"
DEFAULT_APPSUPPORT="$HOME/Library/Application Support/iTerm2"
CFG="$HOME/.config/iterm-autopilot"
SHELL_RC="${ZDOTDIR:-$HOME}/.zshrc"

say()  { printf '%s\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m⚠\033[0m %s\n' "$*"; }

# Resolve iTerm2's *active* Application Support dir. Handles a relocated custom-prefs
# folder AND a symlinked AppSupport (e.g. ~/.config/iterm2/AppSupport → Library), by
# preferring whichever candidate actually holds the runtime and canonicalizing with -P.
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
APPSUPPORT="$(detect_appsupport)"
AUTOLAUNCH="$APPSUPPORT/Scripts/AutoLaunch"
ok "iTerm AppSupport: $APPSUPPORT"
[ -d "$APPSUPPORT/iterm2env" ] || \
  warn "no iterm2env yet — download the runtime (Scripts → Manage → New Python Script)"

# 1) Resolve source dir: run-in-place if next to autopilot.py, else clone.
SRC=""
_self="${BASH_SOURCE:-}"
if [ -n "$_self" ] && [ -f "$(cd "$(dirname "$_self")" 2>/dev/null && pwd)/autopilot.py" ]; then
  SRC="$(cd "$(dirname "$_self")" && pwd)"
  ok "using local clone: $SRC"
else
  say "Fetching $REPO_URL → $DATA_DIR"
  if [ -d "$DATA_DIR/.git" ]; then
    git -C "$DATA_DIR" pull --ff-only -q || true
  else
    git clone -q "$REPO_URL" "$DATA_DIR" || {
      warn "clone failed — set the repo first:  ITERM_AUTOPILOT_REPO=<url> curl … | bash"
      exit 1
    }
  fi
  SRC="$DATA_DIR"
fi

# 2) Link daemon into AutoLaunch (the official auto-start mechanism).
mkdir -p "$AUTOLAUNCH" "$CFG"
ln -sf "$SRC/autopilot.py" "$AUTOLAUNCH/autopilot.py"
ok "daemon → $AUTOLAUNCH/autopilot.py"
ln -sf "$SRC/autopilot_core.py" "$AUTOLAUNCH/autopilot_core.py"
ok "core   → $AUTOLAUNCH/autopilot_core.py"

# 3) Seed config (never clobber an existing one).
[ -f "$CFG/config.json" ] || cp "$SRC/config.example.json" "$CFG/config.json"
ok "config → $CFG/config.json"

# 4) Wire the shell CLI into ~/.zshrc.
SRC_LINE="source \"$SRC/shell/autopilot.sh\""
if ! grep -qF "$SRC_LINE" "$SHELL_RC" 2>/dev/null; then
  printf '\n# iterm-autopilot CLI\n%s\n' "$SRC_LINE" >> "$SHELL_RC"
  ok "CLI sourced in $SHELL_RC (restart your shell)"
else
  ok "CLI already in $SHELL_RC"
fi

# 5) Check the Python API toggle (can't be enabled programmatically — security gate).
if [ "$(defaults read com.googlecode.iterm2 EnableAPIServer 2>/dev/null || echo 0)" = "1" ]; then
  ok "iTerm Python API enabled"
else
  warn "iTerm Python API NOT enabled (required)"
  say  "      → iTerm2 → Settings → General → Magic → ✅ Enable Python API"
fi

say ""
say "Finish up:"
say "  • Hotkey (arm/disarm): iTerm2 → Settings → Keys → Key Bindings → +"
say "      ⌘⌥A  → Action 'Invoke Script Function', value: autopilot_toggle(session_id: id)"
say "  • Hotkey (answer-all ⚡, optional): bind another shortcut, e.g."
say "      ⌘⌥⇧A → Action 'Invoke Script Function', value: autopilot_toggle_all(session_id: id)"
say "  • Restart iTerm2 (loads the AutoLaunch daemon)."
say "  • Then in any tab:  autopilot on   (or ⌘⌥A)   ·   autopilot all on   (or ⌘⌥⇧A) for ⚡"
