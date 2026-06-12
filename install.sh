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
ln -sf "$SRC/panel.py" "$AUTOLAUNCH/panel.py"
ok "panel  → $AUTOLAUNCH/panel.py"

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

# 6) OPT-IN: wire the Claude Code semantic auto-approval hooks into ~/.claude/settings.json.
#    Gated on ITERM_AUTOPILOT_INSTALL_HOOK=1 so we never touch CC config unasked.
if [ "${ITERM_AUTOPILOT_INSTALL_HOOK:-}" = "1" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    warn "python3 not found — cannot install Claude Code hooks; skipping"
  else
    CC_SETTINGS="$HOME/.claude/settings.json"
    mkdir -p "$HOME/.claude"
    # Register with an explicit python3 interpreter — Claude Code runs the hook command
    # via the shell, so a bare (non-executable) path would fail with permission denied.
    chmod +x "$SRC/hooks/"*.py 2>/dev/null || true
    PRE_HOOK="python3 \"$SRC/hooks/cc_autopilot.py\""
    POST_HOOK="python3 \"$SRC/hooks/cc_learn.py\""
    HOOKS_DIR="$SRC/hooks"
    if ITERM_PRE="$PRE_HOOK" ITERM_POST="$POST_HOOK" ITERM_HOOKS_DIR="$HOOKS_DIR" \
       ITERM_CC_SETTINGS="$CC_SETTINGS" python3 - <<'PY'
import json, os, sys

path = os.environ["ITERM_CC_SETTINGS"]
pre = os.environ["ITERM_PRE"]
post = os.environ["ITERM_POST"]
hooks_dir = os.environ["ITERM_HOOKS_DIR"]

# Load existing settings (tolerate missing / empty / invalid-empty file).
obj = {}
if os.path.exists(path):
    try:
        with open(path) as f:
            txt = f.read().strip()
        obj = json.loads(txt) if txt else {}
    except (ValueError, OSError):
        obj = {}
if not isinstance(obj, dict):
    obj = {}

hooks = obj.setdefault("hooks", {})
if not isinstance(hooks, dict):
    hooks = obj["hooks"] = {}


def is_ours(entry):
    # Dedupe by any inner hook command referencing our hooks dir / project name.
    if not isinstance(entry, dict):
        return False
    for h in entry.get("hooks", []):
        if not isinstance(h, dict):
            continue
        cmd = h.get("command", "")
        if isinstance(cmd, str) and (hooks_dir in cmd or "iterm-autopilot" in cmd):
            return True
    return False


def install(event, script):
    lst = hooks.get(event)
    if not isinstance(lst, list):
        lst = []
    # Strip any prior iterm-autopilot entries (idempotent re-run).
    lst = [e for e in lst if not is_ours(e)]
    lst.append({
        "matcher": "*",
        "hooks": [{"type": "command", "command": script}],
    })
    hooks[event] = lst


install("PreToolUse", pre)
install("PostToolUse", post)

with open(path, "w") as f:
    json.dump(obj, f, indent=2)
    f.write("\n")

print("PreToolUse  -> " + pre)
print("PostToolUse -> " + post)
PY
    then
      ok "Claude Code hooks merged into $CC_SETTINGS"
      ok "semantic auto-approval enabled (PreToolUse + PostToolUse)"
    else
      warn "failed to merge Claude Code hooks into $CC_SETTINGS"
    fi
  fi
else
  say ""
  say "  (optional) semantic auto-approval for Claude Code is OFF."
  say "      Re-run with:  ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh   to enable semantic Claude Code auto-approval."
fi

say ""
say "Finish up:"
say "  • Hotkey (arm/disarm): iTerm2 → Settings → Keys → Key Bindings → +"
say "      ⌘⌥A  → Action 'Invoke Script Function', value: autopilot_toggle(session_id: id)"
say "  • Hotkey (answer-all ⚡, optional): bind another shortcut, e.g."
say "      ⌘⌥⇧A → Action 'Invoke Script Function', value: autopilot_toggle_all(session_id: id)"
say "  • Hotkey (toggle dry-run for this tab, optional):"
say "      ⌘⌥D  → Action 'Invoke Script Function', value: autopilot_toggle_dry(session_id: id)"
say "  • Hotkey (jump to next tab needing attention, optional):"
say "      ⌘⌥J  → Action 'Invoke Script Function', value: autopilot_focus_next(session_id: id)"
say "  • Restart iTerm2 (loads the AutoLaunch daemon)."
say "  • Then in any tab:  autopilot on   (or ⌘⌥A)   ·   autopilot all on   (or ⌘⌥⇧A) for ⚡"
