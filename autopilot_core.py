"""iterm-autopilot pure logic — stdlib only (NO `import iterm2`).

Shared by the daemon (iTerm bundled Python), the Claude Code hooks (system python3),
and the tests. Keep this module dependency-free so every runtime can import it.
"""
import copy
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
    for i, line in enumerate(lines):
        m = OPTION_RE.match(line)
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
        # path-style pattern: fnmatch handles ** loosely (pragmatic subset).
        # removeprefix (not lstrip) so we strip only a literal "./" — lstrip treats
        # its arg as a char SET and would eat leading "/" of absolute paths and the
        # "." of dotfiles like .env (widening allow / weakening deny).
        pat = inner.removeprefix("./").replace("~", os.path.expanduser("~"))
        tgt = (target or "").removeprefix("./")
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
                if name.lower() in _SKIP_TARGETS:
                    continue  # never auto-allow deploy/release/publish/push scripts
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


# Curated cc_policy lists shared across presets (mirror the daemon DEFAULTS).
_PRESET_ALLOW = [
    "Bash(git status)", "Bash(git diff)", "Bash(git log *)",
    "Bash(git add *)", "Bash(git commit *)", "Bash(ls *)",
    "Bash(cat *)", "Read(./**)", "Edit(./src/**)",
]
_PRESET_DENY = [
    "Bash(sudo *)", "Bash(rm -rf *)", "Bash(git push *)",
    "Bash(curl *)", "Bash(wget *)", "Read(.env)",
    "Read(~/.ssh/**)", "Edit(.env)",
]

PRESETS = {
    "conservative": {
        "rule": "binary-only", "answer_destructive": False,
        "cc_policy": {
            "posture": "allowlist-first",
            "allow": list(_PRESET_ALLOW),
            "deny": list(_PRESET_DENY),
            "ask": [],
        },
    },
    "aggressive": {
        "rule": "always-1", "answer_destructive": False,
        "cc_policy": {
            "posture": "allowlist-first",
            "allow": list(_PRESET_ALLOW) + ["Bash(*)"],
            "deny": list(_PRESET_DENY),
            "ask": [],
        },
    },
    "yolo": {
        "rule": "always-1", "answer_destructive": True,
        "cc_policy": {
            "posture": "denylist-first",
            "allow": [],
            "deny": list(_PRESET_DENY),
            "ask": [],
        },
    },
}


def apply_preset(name):
    """Return a config-updates dict for a named preset, or {} if unknown.

    The result is a deep copy so callers that mutate nested lists (e.g.
    ``cc_policy['allow']``) cannot corrupt the module-level PRESETS.
    """
    if name not in PRESETS:
        return {}
    return copy.deepcopy(PRESETS[name])


# ── attention routing decision (pure) ─────────────────────────────
def should_focus(focused_sid, target_sid, focus_on_skip):
    """True when the daemon should select `target_sid`: the feature is on and the user
    isn't already looking at that tab."""
    if not focus_on_skip:
        return False
    return focused_sid != target_sid


# ── Claude Code policy merge + learning + runaway throttle (pure) ──
def effective_cc_policy(cc_policy, detected_tools, project_pats=None):
    """Merge the configured cc_policy allow-list with auto-detected tool patterns and
    per-project patterns. posture/deny/ask pass through unchanged; allow is the
    concatenation (cc_policy.allow + detected_tools.values() + project_pats),
    de-duplicated preserving first-seen order."""
    merged = list(cc_policy.get("allow", []))
    for pats in detected_tools.values():
        merged += list(pats)
    merged += list(project_pats or [])
    seen = set()
    allow = []
    for pat in merged:
        if pat not in seen:
            seen.add(pat)
            allow.append(pat)
    return {
        "posture": cc_policy.get("posture", "allowlist-first"),
        "deny": list(cc_policy.get("deny", [])),
        "ask": list(cc_policy.get("ask", [])),
        "allow": allow,
    }


def learn_key(tool_name, tool_input):
    """Collapse a tool call into a stable candidate-rule key for the learn log."""
    ti = tool_input or {}
    if tool_name in ("Bash", "PowerShell"):
        cmd = (ti.get("command", "") or "").strip()
        first = cmd.split()[0] if cmd else ""
        return f"{tool_name}({first} *)" if first else tool_name
    if tool_name in ("Read", "Edit", "Write"):
        path = ti.get("file_path") or ti.get("path") or ""
        return f"{tool_name}({path})"
    return tool_name


def prune_recent(timestamps, now, window=60.0):
    """Keep only timestamps within `window` seconds of `now`."""
    return [t for t in timestamps if now - t < window]


def is_runaway(timestamps, now, max_per_min=30, window=60.0):
    """True when the number of recent timestamps meets/exceeds the per-minute cap."""
    return len(prune_recent(timestamps, now, window)) >= max_per_min
