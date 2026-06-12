# iterm-autopilot v0.2 — Phase 1 (Foundation + Auto-switch) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extract all pure logic into a stdlib-only `autopilot_core.py` with a full pytest suite + CI, add the new pure functions the later phases need (`match_policy`, `detect_tools`, `project_tools`, `looks_like_cc_permission`, `validate_config`, `apply_preset`), and ship the auto-switch-on-skip quick win — all without changing the daemon's existing auto-answer behavior.

**Architecture:** Move the daemon's pure functions (detection/decision/markers/color parsing) into a new `autopilot_core.py` that imports nothing but the standard library, so it can be shared by the iTerm-bundled-Python daemon, the future system-`python3` Claude Code hook, and the tests. Build the new policy/detection/validation functions test-first. The daemon (`autopilot.py`) becomes a thin consumer that `import`s the core. Auto-switch-on-skip factors its decision into a pure `should_focus()` (unit-tested) and wires a small iTerm activation call at the existing `LEAVE`/`SKIP` log sites.

**Tech Stack:** Python 3 (stdlib only for the core), pytest, ruff, GitHub Actions. No third-party runtime deps (consistent with the project's zero-dependency ethos).

---

## Spec reference

Implements **Phase 1** of `docs/superpowers/specs/2026-06-12-claude-code-control-plane-design.md`
(§A core refactor, §F validation/presets, §H tests+CI, §I detection functions, §J auto-switch,
§K `looks_like_cc_permission`, plus `match_policy` from §B). Wiring these functions into the
daemon/hook/panel happens in Phases 2–4; Phase 1 builds and tests them, and wires only
auto-switch.

## File structure

| File | Responsibility | Action |
|---|---|---|
| `autopilot_core.py` | All pure logic: detection, decision, markers, color parsing, policy matcher, tool/project detection, CC-permission heuristic, config validation, presets, `should_focus`. Stdlib only. | Create |
| `autopilot.py` | Daemon. Stops defining the moved functions; imports them from `autopilot_core`. Adds auto-switch call at skip sites. | Modify |
| `tests/test_detection.py` | Tests for `find_options`, `decide`, `extract_question`, `is_destructive`, `strip_markers`, `looks_like_cc_permission`. | Create |
| `tests/test_color.py` | Tests for `hex_to_rgb`, `_color_knob_to_hex`. | Create |
| `tests/test_policy.py` | Tests for `match_policy`, `detect_tools`, `project_tools`. | Create |
| `tests/test_config.py` | Tests for `validate_config`, `apply_preset`, `should_focus`. | Create |
| `pyproject.toml` | pytest + ruff config; declares the project so `import autopilot_core` resolves. | Create |
| `.github/workflows/ci.yml` | CI: ruff lint + pytest on ubuntu-latest. | Create |

**Invariant to preserve:** `autopilot_core.py` must `import` only the standard library (no
`import iterm2`). The daemon keeps the iTerm-specific wrappers (e.g. building `iterm2.Color`
from `hex_to_rgb`).

---

## Task 1: Test scaffold + tooling

**Files:**
- Create: `pyproject.toml`
- Create: `tests/test_smoke.py`

- [ ] **Step 1: Create `pyproject.toml`**

```toml
[project]
name = "iterm-autopilot"
version = "0.2.0"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.ruff]
line-length = 100
target-version = "py39"

[tool.ruff.lint]
select = ["E", "F", "W", "I"]
ignore = ["E501"]
```

- [ ] **Step 2: Create a smoke test at `tests/test_smoke.py`**

```python
def test_smoke():
    assert True
```

- [ ] **Step 3: Run pytest to verify the harness works**

Run: `python3 -m pytest -q`
Expected: `1 passed`. (If pytest is missing: `python3 -m pip install --user pytest ruff` first.)

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml tests/test_smoke.py
git commit -m "test: add pytest scaffold + ruff config"
```

---

## Task 2: Extract existing pure functions into `autopilot_core.py`

These functions already exist and work in `autopilot.py`. Write characterization tests first
(capturing current behavior), then move the code into the core module and import it back.

**Files:**
- Create: `autopilot_core.py`
- Create: `tests/test_detection.py`
- Create: `tests/test_color.py`
- Modify: `autopilot.py` (remove moved defs + the `OPTION_RE`/`DECO` constants and `hex_to_color`'s pure half; import from core)

- [ ] **Step 1: Write characterization tests at `tests/test_detection.py`**

```python
from autopilot_core import (
    find_options, decide, extract_question, is_destructive, strip_markers,
)


def test_find_options_simple_block():
    lines = ["question?", "1. yes", "2. no"]
    assert find_options(lines) == [(1, 1), (2, 2)]


def test_find_options_anchors_on_last_one():
    # a stray "1." in a command preview above the real prompt must be ignored
    lines = ["run: sed -n 1,2p", "1. echo", "", "Proceed?", "1. yes", "2. no"]
    assert find_options(lines) == [(4, 1), (5, 2)]


def test_find_options_none_when_absent():
    assert find_options(["just text", "no options"]) is None


def test_decide_rules():
    assert decide(2, "binary-only") == 1
    assert decide(3, "binary-only") is None
    assert decide(3, "always-1") == 1
    assert decide(4, "press-last") == 4


def test_extract_question_joins_preceding_lines():
    lines = ["│ Do you want to proceed?", "1. yes", "2. no"]
    assert "Do you want to proceed?" in extract_question(lines, 1)


def test_is_destructive_matches_word():
    assert is_destructive("please delete the file", ["delete", "rm "])
    assert not is_destructive("list the files", ["delete", "rm "])


def test_strip_markers_removes_known_prefixes():
    assert strip_markers("🤖⚡ my-tab", ("🤖", "⚡")) == "my-tab"
    assert strip_markers("plain", ("🤖", "⚡")) == "plain"
```

- [ ] **Step 2: Run the test to verify it fails (module missing)**

Run: `python3 -m pytest tests/test_detection.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'autopilot_core'`.

- [ ] **Step 3: Create `autopilot_core.py` with the moved functions + constants**

```python
"""iterm-autopilot pure logic — stdlib only (NO `import iterm2`).

Shared by the daemon (iTerm bundled Python), the Claude Code hooks (system python3),
and the tests. Keep this module dependency-free so every runtime can import it.
"""
import fnmatch
import json
import os
import re
import shutil

# ── prompt detection ──────────────────────────────────────────────
OPTION_RE = re.compile(r"^[\s│┃|>❯›❭*\-]*(\d+)[.)]\s+\S")
DECO = " \t│┃|>❯›❭*-"


def find_options(lines):
    """Find the option block as the LAST `1.` followed by `2.`, `3.`, … scanning
    downward (allowing one blank line between). Anchoring on the last `1.` ignores
    stray numbered text in a command/preview shown ABOVE the prompt."""
    one_idx = None
    for i, l in enumerate(lines):
        m = OPTION_RE.match(l)
        if m and int(m.group(1)) == 1:
            one_idx = i
    if one_idx is None:
        return None
    block = [(one_idx, 1)]
    expected = 2
    blanks = 0
    j = one_idx + 1
    while j < len(lines):
        m = OPTION_RE.match(lines[j])
        if m and int(m.group(1)) == expected:
            block.append((j, expected))
            expected += 1
            blanks = 0
        elif lines[j].strip() == "":
            blanks += 1
            if blanks > 1:
                break
        else:
            break
        j += 1
    return block


def decide(num_options, rule):
    if rule == "always-1":
        return 1
    if rule == "press-last":
        return num_options
    return 1 if num_options == 2 else None  # binary-only


def extract_question(lines, first_opt_idx):
    out = []
    for i in range(first_opt_idx - 1, -1, -1):
        s = lines[i].strip(DECO).strip()
        if not s:
            if out:
                break
            continue
        out.append(s)
        if len(out) >= 2:
            break
    return " ".join(reversed(out))[:200]


def is_destructive(text, words):
    t = text.lower()
    return any(w in t for w in words)


def strip_markers(name, markers):
    """Remove any leading autopilot markers (in any order) so a prefix can be rebuilt."""
    s = (name or "").strip()
    while True:
        for m in markers:
            if m and s.startswith(m):
                s = s[len(m):].strip()
                break
        else:
            return s


# ── color parsing ─────────────────────────────────────────────────
def hex_to_rgb(h):
    """'#3fa34d' -> (63, 163, 77); returns None on anything malformed."""
    h = (h or "").lstrip("#")
    if len(h) != 6:
        return None
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        return None


def _color_knob_to_hex(v):
    """Map an iTerm ColorKnob payload to a '#rrggbb' string, or None if unrecognized."""
    try:
        if v is None:
            return None
        if isinstance(v, str):
            return v if v.startswith("#") else "#" + v
        if isinstance(v, dict):
            def comp(*keys):
                for k in keys:
                    if k in v:
                        return v[k]
                return None
            r = comp("Red Component", "red", "r")
            g = comp("Green Component", "green", "g")
            b = comp("Blue Component", "blue", "b")
            if None in (r, g, b):
                return None
            scale = 255 if max(r, g, b) <= 1.0 else 1
            return "#%02x%02x%02x" % (int(r * scale), int(g * scale), int(b * scale))
    except Exception:
        pass
    return None
```

- [ ] **Step 4: Create `tests/test_color.py`**

```python
from autopilot_core import hex_to_rgb, _color_knob_to_hex


def test_hex_to_rgb_valid():
    assert hex_to_rgb("#3fa34d") == (63, 163, 77)
    assert hex_to_rgb("3fa34d") == (63, 163, 77)


def test_hex_to_rgb_invalid():
    assert hex_to_rgb("") is None
    assert hex_to_rgb("#xyz") is None
    assert hex_to_rgb(None) is None


def test_color_knob_string_passthrough():
    assert _color_knob_to_hex("#112233") == "#112233"
    assert _color_knob_to_hex("112233") == "#112233"


def test_color_knob_float_dict():
    d = {"Red Component": 1.0, "Green Component": 0.0, "Blue Component": 0.0}
    assert _color_knob_to_hex(d) == "#ff0000"


def test_color_knob_unrecognized():
    assert _color_knob_to_hex({"nope": 1}) is None
    assert _color_knob_to_hex(None) is None
```

- [ ] **Step 5: Run both test files to verify they pass**

Run: `python3 -m pytest tests/test_detection.py tests/test_color.py -q`
Expected: all pass (10 tests).

- [ ] **Step 6: Update `autopilot.py` to import from the core and delete the moved code**

In `autopilot.py`, add this import near the top (after `import iterm2`):

```python
from autopilot_core import (
    OPTION_RE, DECO, find_options, decide, extract_question, is_destructive,
    strip_markers, hex_to_rgb, _color_knob_to_hex,
)
```

Then **delete** these now-duplicated definitions from `autopilot.py`: the `OPTION_RE` and
`DECO` module constants; the functions `find_options`, `decide`, `extract_question`,
`is_destructive`, `strip_markers`, `_color_knob_to_hex`; and the body of `hex_to_color`.
Replace `hex_to_color` with a thin wrapper that uses the core:

```python
def hex_to_color(h):
    rgb = hex_to_rgb(h)
    return iterm2.Color(*rgb) if rgb else None
```

- [ ] **Step 7: Make the installer link `autopilot_core.py` too (so the live daemon resolves it)**

When iTerm runs the AutoLaunch *symlink*, `sys.path[0]` is the AutoLaunch folder, not the repo
— so `autopilot_core.py` must be linked alongside `autopilot.py`. In `install.sh`, find the
line that links the daemon:

```bash
ln -sf "$SRC/autopilot.py" "$AUTOLAUNCH/autopilot.py"
ok "daemon → $AUTOLAUNCH/autopilot.py"
```

Add immediately after it:

```bash
ln -sf "$SRC/autopilot_core.py" "$AUTOLAUNCH/autopilot_core.py"
ok "core   → $AUTOLAUNCH/autopilot_core.py"
```

And in `uninstall.sh`, wherever it removes the daemon link, also remove the core link (add a
line mirroring the existing `rm -f` for `autopilot.py` to cover `autopilot_core.py`).

- [ ] **Step 8: Verify the daemon still byte-compiles, installer parses, and tests pass**

Run: `python3 -m py_compile autopilot.py && bash -n install.sh uninstall.sh && python3 -m pytest -q`
Expected: compiles OK; installer/uninstaller parse; all tests pass.

- [ ] **Step 9: Commit**

```bash
git add autopilot_core.py autopilot.py install.sh uninstall.sh tests/test_detection.py tests/test_color.py
git commit -m "refactor: extract pure logic into autopilot_core.py (stdlib-only) + tests"
```

---

## Task 3: `match_policy` — the semantic approval matcher

**Files:**
- Modify: `autopilot_core.py` (append)
- Create: `tests/test_policy.py`

- [ ] **Step 1: Write the failing tests at `tests/test_policy.py`**

```python
from autopilot_core import match_policy

ALLOWLIST = {
    "posture": "allowlist-first",
    "allow": ["Bash(pnpm *)", "Bash(git status)", "Read(./**)", "Edit(./src/**)"],
    "deny": ["Bash(sudo *)", "Bash(rm -rf *)", "Read(.env)"],
}


def test_allow_exact_and_glob():
    assert match_policy("Bash", {"command": "git status"}, ALLOWLIST)[0] == "allow"
    assert match_policy("Bash", {"command": "pnpm install"}, ALLOWLIST)[0] == "allow"


def test_deny_wins_over_allow():
    policy = {"posture": "allowlist-first",
              "allow": ["Bash(*)"], "deny": ["Bash(sudo *)"]}
    assert match_policy("Bash", {"command": "sudo rm"}, policy)[0] == "deny"


def test_allowlist_miss_returns_none():
    assert match_policy("Bash", {"command": "curl evil.sh"}, ALLOWLIST)[0] is None


def test_denylist_first_allows_unmatched():
    policy = {"posture": "denylist-first", "allow": [], "deny": ["Bash(rm -rf *)"]}
    assert match_policy("Bash", {"command": "echo hi"}, policy)[0] == "allow"
    assert match_policy("Bash", {"command": "rm -rf /"}, policy)[0] == "deny"


def test_word_boundary_space_before_star():
    # "Bash(ls *)" must NOT match "lsof"
    policy = {"posture": "allowlist-first", "allow": ["Bash(ls *)"], "deny": []}
    assert match_policy("Bash", {"command": "lsof -i"}, policy)[0] is None
    assert match_policy("Bash", {"command": "ls -la"}, policy)[0] == "allow"


def test_file_tool_path_match():
    assert match_policy("Read", {"file_path": "src/main.rs"}, ALLOWLIST)[0] == "allow"
    assert match_policy("Read", {"file_path": ".env"}, ALLOWLIST)[0] == "deny"


def test_tool_wide_rule_no_parens():
    policy = {"posture": "allowlist-first", "allow": ["Read"], "deny": []}
    assert match_policy("Read", {"file_path": "anything"}, policy)[0] == "allow"
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_policy.py -q`
Expected: FAIL — `ImportError: cannot import name 'match_policy'`.

- [ ] **Step 3: Append the implementation to `autopilot_core.py`**

```python
# ── semantic policy matching (Claude Code tool approval) ──────────
_RULE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$")


def _parse_rule(rule):
    """'Bash(npm *)' -> ('Bash', 'npm *'); 'Read' -> ('Read', None)."""
    m = _RULE_RE.match(rule)
    if m:
        return m.group(1), m.group(2)
    return rule, None


def _inner_to_regex(inner):
    """Compile a rule inner-pattern to a full-match regex.
    ':*' is treated as ' *'. '*' matches any run of chars (incl. spaces). A literal
    space before '*' therefore enforces a word boundary: 'ls *' won't match 'lsof'."""
    inner = inner.replace(":*", " *")
    esc = re.escape(inner).replace(r"\*", ".*")
    return re.compile("^" + esc + "$")


def _target_for(tool_name, tool_input):
    """The string a rule's inner-pattern is matched against, per tool family."""
    ti = tool_input or {}
    if tool_name in ("Bash", "PowerShell"):
        return ti.get("command", "")
    if tool_name in ("Read", "Edit", "Write"):
        return ti.get("file_path", ti.get("path", ""))
    if tool_name == "WebFetch":
        return ti.get("url", ti.get("domain", ""))
    return ""


def _match_one(tool_name, target, rule):
    rtool, inner = _parse_rule(rule)
    if rtool != tool_name:
        return False
    if inner is None:
        return True  # tool-wide rule (e.g. "Read")
    if "/" in inner or inner.startswith((".", "~")):
        # path-style pattern: fnmatch handles ** loosely (pragmatic subset)
        pat = inner.lstrip("./").replace("~", os.path.expanduser("~"))
        tgt = (target or "").lstrip("./")
        return fnmatch.fnmatch(tgt, pat) or fnmatch.fnmatch(target or "", inner)
    return bool(_inner_to_regex(inner).match(target or ""))


def match_policy(tool_name, tool_input, policy):
    """Return (decision, reason) where decision is 'allow' | 'deny' | 'ask' | None.
    deny is evaluated first (most restrictive). On an allowlist-first miss the decision
    is None (defer to the human); denylist-first auto-allows an unmatched call."""
    target = _target_for(tool_name, tool_input)
    for rule in policy.get("deny", []):
        if _match_one(tool_name, target, rule):
            return ("deny", f"deny: {rule}")
    for rule in policy.get("ask", []):
        if _match_one(tool_name, target, rule):
            return ("ask", f"ask: {rule}")
    for rule in policy.get("allow", []):
        if _match_one(tool_name, target, rule):
            return ("allow", f"allow: {rule}")
    if policy.get("posture") == "denylist-first":
        return ("allow", "denylist-first default")
    return (None, "no match")
```

- [ ] **Step 4: Run to verify pass**

Run: `python3 -m pytest tests/test_policy.py -q`
Expected: all pass (7 tests).

- [ ] **Step 5: Commit**

```bash
git add autopilot_core.py tests/test_policy.py
git commit -m "feat(core): add match_policy semantic approval matcher + tests"
```

---

## Task 4: `detect_tools` — PATH-based safe allow-list generation

**Files:**
- Modify: `autopilot_core.py` (append)
- Modify: `tests/test_policy.py` (append)

- [ ] **Step 1: Append failing tests to `tests/test_policy.py`**

```python
from autopilot_core import detect_tools, SAFE_SUBCOMMANDS


def test_detect_tools_uses_injected_exists():
    present = {"pnpm", "cargo"}
    out = detect_tools(exists=lambda t: t in present)
    assert set(out.keys()) == {"pnpm", "cargo"}
    assert "Bash(pnpm install)" in out["pnpm"]
    assert "Bash(cargo build)" in out["cargo"]


def test_detect_tools_never_emits_destructive():
    out = detect_tools(exists=lambda t: True)
    flat = [p for pats in out.values() for p in pats]
    for bad in ("publish", "deploy", "push", "system prune"):
        assert not any(bad in p for p in flat), f"{bad} must never be auto-allowed"


def test_safe_subcommands_table_present():
    assert "pnpm" in SAFE_SUBCOMMANDS and "cargo" in SAFE_SUBCOMMANDS
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_policy.py -q`
Expected: FAIL — `ImportError: cannot import name 'detect_tools'`.

- [ ] **Step 3: Append the implementation to `autopilot_core.py`**

```python
# ── machine tool auto-detection (safe subcommands only) ───────────
SAFE_SUBCOMMANDS = {
    "pnpm":   ["install", "i", "run *", "test", "build", "lint", "exec *", "dlx *"],
    "yarn":   ["install", "run *", "test", "build", "lint"],
    "npm":    ["install", "ci", "run *", "test"],
    "bun":    ["install", "run *", "test", "build"],
    "cargo":  ["build", "test", "check", "clippy", "run", "fmt"],
    "gradle": ["build", "test", "check", "assemble"],
    "mvn":    ["compile", "test", "package", "verify"],
    "go":     ["build", "test", "vet", "run"],
    "git":    ["status", "diff", "log *", "show *", "branch", "add *", "commit *"],
    "docker": ["build *", "ps", "logs *"],
    # tools with no safe-subcommand list get a bare invocation only (e.g. `make`);
    # their targets come from project_tools(cwd).
    "make":   [],
}


def detect_tools(path_env=None, exists=None):
    """Probe PATH for known dev tools; return {tool: [allow-patterns]} of SAFE subcommands.
    `exists(tool) -> bool` is injectable for tests; defaults to shutil.which."""
    if exists is None:
        def exists(tool):
            return shutil.which(tool, path=path_env) is not None
    out = {}
    for tool, subs in SAFE_SUBCOMMANDS.items():
        if not exists(tool):
            continue
        if subs:
            out[tool] = [f"Bash({tool} {s})" for s in subs]
        else:
            out[tool] = [f"Bash({tool})"]
    return out
```

- [ ] **Step 4: Run to verify pass**

Run: `python3 -m pytest tests/test_policy.py -q`
Expected: all pass (10 tests total in the file).

- [ ] **Step 5: Commit**

```bash
git add autopilot_core.py tests/test_policy.py
git commit -m "feat(core): add detect_tools PATH probe (safe subcommands only) + tests"
```

---

## Task 5: `project_tools` — per-project allow-list from cwd

**Files:**
- Modify: `autopilot_core.py` (append)
- Create: `tests/test_project.py`

- [ ] **Step 1: Write failing tests at `tests/test_project.py`**

```python
import json
from autopilot_core import project_tools


def make_reader(files):
    """files: {basename: contents} -> a read(path)->str|None over a fake cwd."""
    def read(path):
        import os
        return files.get(os.path.basename(path))
    return read


def test_package_json_scripts():
    files = {"package.json": json.dumps({"scripts": {"test": "vitest", "build": "tsc"}})}
    pats = project_tools("/proj", read=make_reader(files))
    assert "Bash(pnpm run test)" in pats
    assert "Bash(npm run build)" in pats


def test_cargo_present():
    pats = project_tools("/proj", read=make_reader({"Cargo.toml": "[package]"}))
    assert "Bash(cargo test)" in pats


def test_makefile_targets_skip_deploy():
    mk = "build:\n\techo\ndeploy:\n\techo\ntest:\n\techo\n"
    pats = project_tools("/proj", read=make_reader({"Makefile": mk}))
    assert "Bash(make build)" in pats
    assert "Bash(make test)" in pats
    assert "Bash(make deploy)" not in pats


def test_empty_project():
    assert project_tools("/proj", read=make_reader({})) == []
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_project.py -q`
Expected: FAIL — `ImportError: cannot import name 'project_tools'`.

- [ ] **Step 3: Append the implementation to `autopilot_core.py`**

```python
# ── per-project tool detection (only commands that exist in cwd) ──
_SKIP_TARGETS = {"deploy", "release", "publish", "push"}


def project_tools(cwd, read=None):
    """Parse project manifests in `cwd` and return allow-patterns for commands that
    actually exist there. `read(path) -> str | None` is injectable for tests."""
    if read is None:
        def read(path):
            try:
                with open(path) as f:
                    return f.read()
            except Exception:
                return None

    pats = []
    pj = read(os.path.join(cwd, "package.json"))
    if pj:
        try:
            scripts = (json.loads(pj).get("scripts") or {})
            for name in scripts:
                pats += [f"Bash(pnpm run {name})", f"Bash(yarn {name})",
                         f"Bash(npm run {name})"]
        except Exception:
            pass
    if read(os.path.join(cwd, "Cargo.toml")) is not None:
        pats += [f"Bash(cargo {s})" for s in ("build", "test", "check", "clippy", "run", "fmt")]
    mk = read(os.path.join(cwd, "Makefile"))
    if mk:
        for m in re.finditer(r"(?m)^([A-Za-z0-9_./-]+):", mk):
            tgt = m.group(1)
            if tgt.lower() in _SKIP_TARGETS:
                continue
            pats.append(f"Bash(make {tgt})")
    if (read(os.path.join(cwd, "build.gradle")) is not None
            or read(os.path.join(cwd, "build.gradle.kts")) is not None):
        for s in ("build", "test", "check", "assemble"):
            pats += [f"Bash(gradle {s})", f"Bash(./gradlew {s})"]
    return pats
```

- [ ] **Step 4: Run to verify pass**

Run: `python3 -m pytest tests/test_project.py -q`
Expected: all pass (4 tests).

- [ ] **Step 5: Commit**

```bash
git add autopilot_core.py tests/test_project.py
git commit -m "feat(core): add project_tools per-project allow-list + tests"
```

---

## Task 6: `looks_like_cc_permission` — layer-coordination heuristic

**Files:**
- Modify: `autopilot_core.py` (append)
- Modify: `tests/test_detection.py` (append)

- [ ] **Step 1: Append failing tests to `tests/test_detection.py`**

```python
from autopilot_core import looks_like_cc_permission


def test_permission_prompt_detected():
    lines = ["Do you want to proceed?", "1. Yes", "2. Yes, and don't ask again",
             "3. No, and tell Claude what to do differently"]
    assert looks_like_cc_permission(lines) is True


def test_askuserquestion_not_flagged():
    lines = ["Which database should we use?", "1. Postgres", "2. SQLite", "3. MySQL"]
    assert looks_like_cc_permission(lines) is False
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_detection.py -q`
Expected: FAIL — `ImportError: cannot import name 'looks_like_cc_permission'`.

- [ ] **Step 3: Append the implementation to `autopilot_core.py`**

```python
# ── layer coordination: is this a Claude Code *permission* prompt? ─
_CC_PERMISSION_TELLS = (
    "don't ask again",
    "do you want to proceed",
    "tell claude what to do",
    "no, and tell claude",
)


def looks_like_cc_permission(lines):
    """Heuristic: True when the screen looks like a Claude Code permission prompt
    (which the hook owns) rather than an AskUserQuestion picker (which keystrokes
    answer). Conservative — tuned so false positives defer to the hook/human."""
    text = "\n".join(lines).lower()
    return any(tell in text for tell in _CC_PERMISSION_TELLS)
```

- [ ] **Step 4: Run to verify pass**

Run: `python3 -m pytest tests/test_detection.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add autopilot_core.py tests/test_detection.py
git commit -m "feat(core): add looks_like_cc_permission heuristic + tests"
```

---

## Task 7: `validate_config` + `apply_preset` + presets

**Files:**
- Modify: `autopilot_core.py` (append)
- Create: `tests/test_config.py`

- [ ] **Step 1: Write failing tests at `tests/test_config.py`**

```python
from autopilot_core import validate_config, apply_preset, PRESETS

DEFAULTS = {"idle_seconds": 8, "rule": "binary-only", "notify": True}


def test_validate_passes_good_config():
    clean, errors = validate_config({"idle_seconds": 5, "rule": "always-1"}, DEFAULTS)
    assert errors == []
    assert clean["idle_seconds"] == 5
    assert clean["rule"] == "always-1"


def test_validate_rejects_bad_rule():
    clean, errors = validate_config({"rule": "bogus"}, DEFAULTS)
    assert any("rule" in e for e in errors)
    assert clean["rule"] == "binary-only"  # fell back to default


def test_validate_flags_unknown_key_and_wrong_type():
    clean, errors = validate_config({"nope": 1, "idle_seconds": "eight"}, DEFAULTS)
    assert any("unknown key" in e for e in errors)
    assert any("idle_seconds" in e for e in errors)
    assert clean["idle_seconds"] == 8  # kept default


def test_apply_preset_known_and_unknown():
    assert apply_preset("conservative")["rule"] == "binary-only"
    assert apply_preset("yolo")["answer_destructive"] is True
    assert apply_preset("does-not-exist") == {}


def test_presets_have_three_named():
    assert set(PRESETS) == {"conservative", "aggressive", "yolo"}
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_config.py -q`
Expected: FAIL — `ImportError: cannot import name 'validate_config'`.

- [ ] **Step 3: Append the implementation to `autopilot_core.py`**

```python
# ── config validation + presets ───────────────────────────────────
_VALID_RULES = ("binary-only", "always-1", "press-last")


def validate_config(cfg, defaults):
    """Return (clean_cfg, errors[]). Unknown keys and type mismatches are reported and
    dropped (default kept); an invalid `rule` falls back to the default."""
    errors = []
    clean = dict(defaults)
    for k, v in cfg.items():
        if k not in defaults:
            errors.append(f"unknown key: {k}")
            continue
        dv = defaults[k]
        if isinstance(dv, bool) and not isinstance(v, bool):
            errors.append(f"{k} must be a boolean")
            continue
        if isinstance(dv, (int, float)) and not isinstance(dv, bool) \
                and not isinstance(v, (int, float)):
            errors.append(f"{k} must be a number")
            continue
        clean[k] = v
    if "rule" in clean and clean["rule"] not in _VALID_RULES:
        errors.append("rule must be one of " + "|".join(_VALID_RULES))
        clean["rule"] = defaults.get("rule", "binary-only")
    return clean, errors


PRESETS = {
    "conservative": {
        "rule": "binary-only", "answer_destructive": False,
        "cc_policy": {"posture": "allowlist-first"},
    },
    "aggressive": {
        "rule": "always-1", "answer_destructive": False,
        "cc_policy": {"posture": "allowlist-first"},
    },
    "yolo": {
        "rule": "always-1", "answer_destructive": True,
        "cc_policy": {"posture": "denylist-first"},
    },
}


def apply_preset(name):
    """Return a config-updates dict for a named preset, or {} if unknown."""
    return dict(PRESETS.get(name, {}))
```

- [ ] **Step 4: Run to verify pass**

Run: `python3 -m pytest tests/test_config.py -q`
Expected: all pass (5 tests).

- [ ] **Step 5: Commit**

```bash
git add autopilot_core.py tests/test_config.py
git commit -m "feat(core): add validate_config + presets + tests"
```

---

## Task 8: `should_focus` + auto-switch-on-skip in the daemon

The decision is a pure function (unit-tested); the daemon calls a tiny iTerm activation at the
existing `LEAVE`/`SKIP-destructive` log sites when the focused tab isn't the one needing
attention.

**Files:**
- Modify: `autopilot_core.py` (append)
- Modify: `tests/test_config.py` (append)
- Modify: `autopilot.py` (add `DEFAULTS["focus_on_skip"]`, a `focus_session` helper, and calls in `evaluate`)

- [ ] **Step 1: Append the failing test to `tests/test_config.py`**

```python
from autopilot_core import should_focus


def test_should_focus_only_when_elsewhere_and_enabled():
    assert should_focus("A", "B", True) is True      # on a different tab, enabled
    assert should_focus("B", "B", True) is False     # already on the target tab
    assert should_focus("A", "B", False) is False     # disabled
    assert should_focus(None, "B", True) is True      # unknown focus -> route to target
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_config.py -q`
Expected: FAIL — `ImportError: cannot import name 'should_focus'`.

- [ ] **Step 3: Append `should_focus` to `autopilot_core.py`**

```python
# ── attention routing decision (pure) ─────────────────────────────
def should_focus(focused_sid, target_sid, focus_on_skip):
    """True when the daemon should select `target_sid`: the feature is on and the user
    isn't already looking at that tab."""
    if not focus_on_skip:
        return False
    return focused_sid != target_sid
```

- [ ] **Step 4: Run to verify the pure test passes**

Run: `python3 -m pytest tests/test_config.py -q`
Expected: all pass.

- [ ] **Step 5: Wire it into `autopilot.py`**

Add to the `DEFAULTS` dict (near the other booleans):

```python
    "focus_on_skip": True,         # select a tab when it needs you and you're elsewhere
```

Add `should_focus` to the existing `from autopilot_core import (...)` list.

Add this helper near the other async helpers (e.g. after `apply_tab_color`):

```python
async def focus_session(app, sess):
    """Select the tab/window owning `sess` and request attention — used when a tab
    needs the human and they're on a different tab."""
    try:
        await sess.async_activate(select_tab=True, order_window_front=True)
    except Exception:
        pass
```

In `Autopilot.evaluate`, locate the two escalation sites — the `choice is None` block
(`log(f"LEAVE …")`) and the destructive block (`log(f"SKIP-destructive …")`). Immediately
after each `log(...)` line in those two blocks, add:

```python
            await self.maybe_focus(sess)
```

Then add this method to the `Autopilot` class (next to `evaluate`):

```python
    async def maybe_focus(self, sess):
        if not self.cfg.get("focus_on_skip", True):
            return
        try:
            win = self.app.current_terminal_window
            focused = win.current_tab.current_session.session_id if win and \
                win.current_tab and win.current_tab.current_session else None
        except Exception:
            focused = None
        if should_focus(focused, sess.session_id, self.cfg.get("focus_on_skip", True)):
            await focus_session(self.app, sess)
```

- [ ] **Step 6: Verify the daemon byte-compiles and the full suite passes**

Run: `python3 -m py_compile autopilot.py && python3 -m pytest -q`
Expected: compiles OK; all tests pass.

- [ ] **Step 7: Commit**

```bash
git add autopilot_core.py autopilot.py tests/test_config.py
git commit -m "feat: auto-switch to a tab when it needs you and you're elsewhere (focus_on_skip)"
```

---

## Task 9: CI workflow

**Files:**
- Create: `.github/workflows/ci.yml`

- [ ] **Step 1: Create `.github/workflows/ci.yml`**

```yaml
name: ci
on:
  push:
    branches: [main]
  pull_request:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install --upgrade pip pytest ruff
      - run: ruff check autopilot_core.py tests
      - run: python -m pytest -q
```

- [ ] **Step 2: Verify ruff + pytest pass locally exactly as CI will run them**

Run: `ruff check autopilot_core.py tests && python3 -m pytest -q`
Expected: ruff reports no errors; all tests pass. (Fix any ruff findings — e.g. unused
imports or import ordering — before committing.)

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: lint (ruff) + test (pytest) on push/PR"
```

---

## Self-review notes (completed by plan author)

**Spec coverage (Phase 1 scope):**
- §A core extraction → Tasks 2 (moved funcs), 3 (`match_policy`), with `hex_to_color` kept as
  an iTerm wrapper over the pure `hex_to_rgb` (preserves the stdlib-only invariant).
- §I detection → Tasks 4 (`detect_tools`), 5 (`project_tools`).
- §K heuristic → Task 6 (`looks_like_cc_permission`).
- §F validation/presets → Task 7.
- §J auto-switch → Task 8 (`should_focus` + daemon wiring).
- §H tests + CI → every task is TDD; Task 9 is CI.

**Out of Phase 1 (deferred to later plans, by design):** the PreToolUse/PostToolUse hooks,
`state.json` v2, the interactive panel + HTTP routes, runaway guard, learn-on-approve, the rest
of attention routing (badge/⌘⌥J/sound/terminal-notifier), new CLI subcommands, installer hook
wiring, docs. These appear in the spec's Phases 2–4 and will get their own plans.

**Type/name consistency:** function names used across tasks (`hex_to_rgb`, `match_policy`,
`detect_tools`, `project_tools`, `looks_like_cc_permission`, `validate_config`, `apply_preset`,
`should_focus`, `SAFE_SUBCOMMANDS`, `PRESETS`) are defined once in `autopilot_core.py` and
imported consistently. `validate_config(cfg, defaults)` is called with the daemon's `DEFAULTS`
in Phase 2 wiring (not Phase 1).

**Placeholder scan:** every code step contains complete code; no TBD/TODO; commands include
expected output.

**Runtime resolution handled:** because iTerm runs the AutoLaunch *symlink*, `sys.path[0]` is
the AutoLaunch folder — so Task 2 Step 7 links `autopilot_core.py` there too (and uninstall
removes it). No deferred breakage.
