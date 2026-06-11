#!/usr/bin/env bash
# Copy the daemon into an iTerm-scaffolded FULL-ENVIRONMENT script folder, so you
# can Export it as a distributable .its. Run this AFTER creating the full-env
# script in iTerm (see plugin/README.md). Uses the repo's single autopilot.py —
# no duplicate code.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$HOME/Library/Application Support/iTerm2/Scripts"
NAME="${1:-autopilot}"
DEST="$SCRIPTS/$NAME"

if [ ! -d "$DEST/iterm2env" ]; then
  echo "✗ '$DEST' is not a full-environment script (no iterm2env/)."
  echo
  echo "  Create it first in iTerm:"
  echo "    Scripts → Manage → New Python Script"
  echo "      → Full Environment → Long-Running Daemon"
  echo "      → name it: $NAME"
  echo "  Then re-run: $0 $NAME"
  exit 1
fi

cp "$REPO/autopilot.py" "$DEST/$NAME.py"
echo "✓ synced autopilot.py → $DEST/$NAME.py"
echo
echo "Export the .its:"
echo "  Scripts → Manage → select '$NAME' → Export…  → $NAME.its"
echo
echo "To also auto-start it, move the '$NAME' folder into:"
echo "  $SCRIPTS/AutoLaunch/"
