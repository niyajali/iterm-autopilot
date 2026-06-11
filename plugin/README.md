# Full-Environment `.its` plugin kit

This mints a distributable **`.its`** (iTerm2 Script Archive) — a double-click
installable plugin that bundles its own Python environment.

> **Why these steps are manual:** a full-environment script's `iterm2env/` venv and
> the `.its` archive are generated **by iTerm itself** (it owns the environment +
> archive format). They can't be reliably hand-fabricated, so the flow is: let iTerm
> scaffold the env → drop our code in → use iTerm's own Export. We have **zero pip
> dependencies** (only the bundled `iterm2` module), so there's nothing extra to install.

## Steps

1. **Enable the Python API** (one-time): iTerm2 → Settings → General → Magic →
   ✅ *Enable Python API*. Accept the runtime download if prompted.

2. **Scaffold a full-environment daemon** in iTerm:
   Scripts → Manage → **New Python Script** → **Full Environment** →
   **Long-Running Daemon** → name it `autopilot`.
   This creates `~/Library/Application Support/iTerm2/Scripts/autopilot/` with an
   `iterm2env/` venv and a stub `autopilot.py`.

3. **Drop our daemon in** (run from the repo root):
   ```bash
   ./plugin/sync-to-iterm.sh autopilot
   ```
   This overwrites the stub with our `autopilot.py`.

4. **Test it:** Scripts → Manage → **Console** → select `autopilot` → it should log
   `daemon started …`. Arm a tab (`autopilot on` / ⌘⌥A) and try an idle 2-option prompt.

5. **Export the plugin:** Scripts → Manage → select `autopilot` → **Export…** →
   saves `autopilot.its`. That file is your shareable plugin.

## Installing the `.its` on another Mac

Double-click `autopilot.its` (or iTerm2 → Scripts → Manage → **Import…**). iTerm
recreates the environment on import. Then on that Mac:

- bind the ⌘⌥A hotkey (Settings → Keys → Key Bindings → *Invoke Script Function* →
  `autopilot_toggle(session_id: id)`), and
- to use the `autopilot` CLI, also `source` this repo's `shell/autopilot.sh`.

## Adding pip dependencies (not needed for autopilot)

If you ever fork this to need a third-party package, install it into the script's
private venv:
```bash
~/Library/Application\ Support/iTerm2/Scripts/autopilot/iterm2env/versions/*/bin/pip install <pkg>
```
Re-export afterward so the `.its` carries the dependency.

## Auto-start

A full-environment script auto-starts only if its **folder** lives under
`…/iTerm2/Scripts/AutoLaunch/`. Move (or symlink) the `autopilot` folder there, or
just use the basic-script installer (`../install.sh`) which already wires AutoLaunch.
