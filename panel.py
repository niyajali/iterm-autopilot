"""iterm-autopilot interactive settings panel — stdlib only (NO `import iterm2`).

This module renders a self-contained HTML control plane (vanilla JS, no build
step, no external CDN) and provides tolerant HTTP request parsing + response
helpers used by the daemon's embedded HTTP server. The daemon imports this
module; the tests import it too. Keep it dependency-free.

Public API:
    render_page(nonce) -> str
    parse_http_request(raw: bytes) -> dict
    check_token(headers, query, nonce) -> bool
    json_response(obj, status=200) -> bytes
    html_response(html, status=200) -> bytes
"""
import json
from urllib.parse import parse_qsl, urlsplit

_STATUS_TEXT = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    500: "Internal Server Error",
}


# ── HTTP request parsing ──────────────────────────────────────────
def parse_http_request(raw):
    """Parse a raw HTTP request into a dict.

    Returns keys: method (str), path (str, no query), query (dict[str,str]),
    headers (dict with LOWERCASED keys), body (str). Tolerant of a missing
    body and of bytes/str input.
    """
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", "replace")
    else:
        text = raw or ""

    # Split headers from body on the first blank line (CRLF or LF).
    if "\r\n\r\n" in text:
        head, body = text.split("\r\n\r\n", 1)
    elif "\n\n" in text:
        head, body = text.split("\n\n", 1)
    else:
        head, body = text, ""

    lines = head.replace("\r\n", "\n").split("\n")
    request_line = lines[0] if lines else ""
    parts = request_line.split()
    method = parts[0] if len(parts) >= 1 else ""
    raw_target = parts[1] if len(parts) >= 2 else ""

    split = urlsplit(raw_target)
    path = split.path
    query = dict(parse_qsl(split.query, keep_blank_values=True))

    headers = {}
    for line in lines[1:]:
        if not line.strip() or ":" not in line:
            continue
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()

    return {
        "method": method,
        "path": path,
        "query": query,
        "headers": headers,
        "body": body,
    }


def check_token(headers, query, nonce):
    """True iff the request carries the correct nonce in the header or query."""
    headers = headers or {}
    query = query or {}
    return headers.get("x-autopilot-token") == nonce or query.get("token") == nonce


# ── HTTP responses ────────────────────────────────────────────────
def _response(body_bytes, status, content_type):
    reason = _STATUS_TEXT.get(status, "OK")
    head = (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body_bytes)}\r\n"
        "Connection: close\r\n"
        "\r\n"
    )
    return head.encode("utf-8") + body_bytes


def json_response(obj, status=200):
    """Full HTTP/1.1 response with a JSON body (utf-8, Content-Length, close)."""
    body = json.dumps(obj).encode("utf-8")
    return _response(body, status, "application/json; charset=utf-8")


def html_response(html, status=200):
    """Full HTTP/1.1 response with an HTML body (utf-8, Content-Length, close)."""
    body = (html or "").encode("utf-8")
    return _response(body, status, "text/html; charset=utf-8")


# ── HTML page ─────────────────────────────────────────────────────
def render_page(nonce):
    """Return the complete self-contained settings panel HTML document.

    The page embeds `const TOKEN = "<nonce>";`, polls GET /state every 1500ms,
    and re-renders all sections. Every POST sends the X-Autopilot-Token header
    and a JSON body. State text is inserted via textContent (never innerHTML).
    """
    token_js = json.dumps(nonce)  # safely embed the nonce as a JS string literal
    return _PAGE_TEMPLATE.replace("__TOKEN_JS__", token_js)


_PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>iterm-autopilot — settings</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; font: 14px/1.45 -apple-system, system-ui, sans-serif;
         background: #14171c; color: #d7dde5; }
  header { padding: 12px 18px; background: #1b2027; border-bottom: 1px solid #2a313b;
           display: flex; align-items: center; gap: 12px; }
  header h1 { font-size: 16px; margin: 0; }
  .status { font-size: 12px; color: #8a93a0; }
  main { max-width: 920px; margin: 0 auto; padding: 16px; }
  section { background: #1b2027; border: 1px solid #2a313b; border-radius: 8px;
            padding: 14px 16px; margin-bottom: 16px; }
  section h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .06em;
               color: #9aa4b1; margin: 0 0 10px; }
  label { display: inline-flex; align-items: center; gap: 6px; margin: 4px 12px 4px 0; }
  input[type=number] { width: 80px; }
  input, select, textarea, button { font: inherit; background: #242b34; color: #e6ebf1;
            border: 1px solid #38414d; border-radius: 5px; padding: 5px 7px; }
  textarea { width: 100%; min-height: 80px; box-sizing: border-box; font-family: ui-monospace, monospace; }
  button { cursor: pointer; }
  button:hover { background: #2e3742; }
  button.primary { background: #2f6feb; border-color: #2f6feb; color: #fff; }
  button.danger { background: #b8412f; border-color: #b8412f; color: #fff; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #2a313b; font-size: 13px; }
  th { color: #9aa4b1; font-weight: 600; }
  ul { margin: 6px 0; padding-left: 18px; }
  pre#log { background: #11141a; border: 1px solid #2a313b; border-radius: 6px;
            padding: 10px; max-height: 220px; overflow: auto; white-space: pre-wrap;
            font-family: ui-monospace, monospace; font-size: 12px; }
  .muted { color: #8a93a0; }
  .pill { padding: 2px 8px; border-radius: 999px; font-size: 12px; }
  .pill.on { background: #1f3d27; color: #9fe6ab; }
  .pill.off { background: #3d1f1f; color: #e69f9f; }
</style>
</head>
<body>
<header>
  <h1>iterm-autopilot</h1>
  <span id="topstatus" class="status">connecting…</span>
</header>
<main>

  <section id="sec-global">
    <h2>Global settings</h2>
    <div class="row">
      <label>Rule
        <select id="g-rule">
          <option value="always-1">always-1</option>
          <option value="binary-only">binary-only</option>
          <option value="safe-default">safe-default</option>
          <option value="never">never</option>
        </select>
      </label>
      <label>Idle seconds <input type="number" id="g-idle" min="0" step="1"></label>
      <label>Cooldown seconds <input type="number" id="g-cooldown" min="0" step="1"></label>
    </div>
    <div class="row">
      <label><input type="checkbox" id="g-notify"> notify</label>
      <label><input type="checkbox" id="g-answer_destructive"> answer_destructive</label>
      <label><input type="checkbox" id="g-dry_run"> dry_run</label>
      <label><input type="checkbox" id="g-focus_on_skip"> focus_on_skip</label>
    </div>
    <div class="row" style="margin-top:8px">
      <button class="primary" id="g-save">Save</button>
    </div>
  </section>

  <section id="sec-presets">
    <h2>Presets</h2>
    <div class="row">
      <button data-preset="conservative">conservative</button>
      <button data-preset="aggressive">aggressive</button>
      <button data-preset="yolo">yolo</button>
    </div>
  </section>

  <section id="sec-tabs">
    <h2>Tabs</h2>
    <table>
      <thead><tr><th>Name</th><th>armed</th><th>all</th><th>dry_run</th><th>rule</th><th></th></tr></thead>
      <tbody id="tabs-body"></tbody>
    </table>
    <p id="tabs-empty" class="muted">No tabs.</p>
  </section>

  <section id="sec-tools">
    <h2>Detected tools</h2>
    <ul id="tools-list"></ul>
    <button id="rescan-btn">Rescan</button>
  </section>

  <section id="sec-approvals">
    <h2>Pending approvals</h2>
    <table>
      <thead><tr><th>Pattern</th><th>Count</th><th></th></tr></thead>
      <tbody id="approvals-body"></tbody>
    </table>
    <p id="approvals-empty" class="muted">No pending approvals.</p>
  </section>

  <section id="sec-cc">
    <h2>CC rules</h2>
    <div class="row" style="align-items:flex-start; gap:16px">
      <div style="flex:1; min-width:240px">
        <div class="muted">allow (one pattern per line)</div>
        <textarea id="cc-allow"></textarea>
      </div>
      <div style="flex:1; min-width:240px">
        <div class="muted">deny (one pattern per line)</div>
        <textarea id="cc-deny"></textarea>
      </div>
    </div>
    <div class="row" style="margin-top:8px">
      <button class="primary" id="cc-save">Save CC rules</button>
    </div>
  </section>

  <section id="sec-power">
    <h2>Daemon</h2>
    <div class="row">
      <span id="pause-state" class="pill off">unknown</span>
      <button id="pause-btn" class="danger">Pause</button>
      <button id="resume-btn" class="primary">Resume</button>
    </div>
  </section>

  <section id="sec-log">
    <h2>Log</h2>
    <pre id="log"></pre>
  </section>

</main>

<script>
const TOKEN = __TOKEN_JS__;

// ── fetch helpers ───────────────────────────────────────────────
function postJSON(path, obj) {
  return fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Autopilot-Token": TOKEN },
    body: JSON.stringify(obj || {}),
  });
}
function getText(path) {
  return fetch(path, { headers: { "X-Autopilot-Token": TOKEN } });
}

// ── DOM helpers (textContent only; never innerHTML for state) ───
function el(tag, props) {
  const n = document.createElement(tag);
  if (props) for (const k in props) {
    if (k === "text") n.textContent = props[k];
    else if (k === "class") n.className = props[k];
    else n.setAttribute(k, props[k]);
  }
  return n;
}
function checkbox(checked, onchange) {
  const c = el("input"); c.type = "checkbox"; c.checked = !!checked;
  c.addEventListener("change", () => onchange(c.checked));
  return c;
}
const RULES = ["always-1", "binary-only", "safe-default", "never"];
function ruleSelect(value, onchange) {
  const s = el("select");
  for (const r of RULES) {
    const o = el("option", { value: r, text: r });
    if (r === value) o.selected = true;
    s.appendChild(o);
  }
  s.addEventListener("change", () => onchange(s.value));
  return s;
}

// ── render ──────────────────────────────────────────────────────
let dirtyGlobal = false, dirtyCC = false;
document.querySelectorAll("#sec-global input, #sec-global select")
  .forEach(n => n.addEventListener("input", () => { dirtyGlobal = true; }));
document.getElementById("cc-allow").addEventListener("input", () => { dirtyCC = true; });
document.getElementById("cc-deny").addEventListener("input", () => { dirtyCC = true; });

function setChecked(id, v) { document.getElementById(id).checked = !!v; }
function setVal(id, v) { document.getElementById(id).value = (v == null ? "" : v); }

function renderGlobal(g) {
  if (dirtyGlobal) return;
  setVal("g-rule", g.rule);
  setVal("g-idle", g.idle_seconds);
  setVal("g-cooldown", g.cooldown_seconds);
  setChecked("g-notify", g.notify);
  setChecked("g-answer_destructive", g.answer_destructive);
  setChecked("g-dry_run", g.dry_run);
  setChecked("g-focus_on_skip", g.focus_on_skip);
}

function renderTabs(tabs) {
  const body = document.getElementById("tabs-body");
  body.textContent = "";
  const sids = Object.keys(tabs || {});
  document.getElementById("tabs-empty").style.display = sids.length ? "none" : "";
  for (const sid of sids) {
    const t = tabs[sid] || {};
    const tr = el("tr");
    tr.appendChild(el("td", { text: t.name || sid }));
    const post = (key, value) => postJSON("/tab", { sid: sid, key: key, value: value });
    const tdA = el("td"); tdA.appendChild(checkbox(t.armed, v => post("armed", v))); tr.appendChild(tdA);
    const tdAll = el("td"); tdAll.appendChild(checkbox(t.all, v => post("all", v))); tr.appendChild(tdAll);
    const tdD = el("td"); tdD.appendChild(checkbox(t.dry_run, v => post("dry_run", v))); tr.appendChild(tdD);
    const tdR = el("td"); tdR.appendChild(ruleSelect(t.rule, v => post("rule", v))); tr.appendChild(tdR);
    const tdF = el("td");
    const f = el("button", { text: "Focus" });
    f.addEventListener("click", () => postJSON("/activate", { sid: sid }));
    tdF.appendChild(f); tr.appendChild(tdF);
    body.appendChild(tr);
  }
}

function renderTools(tools) {
  const list = document.getElementById("tools-list");
  list.textContent = "";
  const keys = Object.keys(tools || {});
  if (!keys.length) { list.appendChild(el("li", { class: "muted", text: "none detected" })); return; }
  for (const k of keys) list.appendChild(el("li", { text: k }));
}

function renderApprovals(cands) {
  const body = document.getElementById("approvals-body");
  body.textContent = "";
  cands = cands || [];
  document.getElementById("approvals-empty").style.display = cands.length ? "none" : "";
  for (const c of cands) {
    const tr = el("tr");
    tr.appendChild(el("td", { text: c.pattern }));
    tr.appendChild(el("td", { text: String(c.count == null ? "" : c.count) }));
    const td = el("td", { class: "row" });
    const add = el("button", { class: "primary", text: "Add" });
    add.addEventListener("click", () => postJSON("/learn", { pattern: c.pattern, action: "add" }));
    const dis = el("button", { text: "Dismiss" });
    dis.addEventListener("click", () => postJSON("/learn", { pattern: c.pattern, action: "dismiss" }));
    td.appendChild(add); td.appendChild(dis);
    tr.appendChild(td);
    body.appendChild(tr);
  }
}

function renderCC(policy) {
  if (dirtyCC) return;
  policy = policy || {};
  document.getElementById("cc-allow").value = (policy.allow || []).join("\n");
  document.getElementById("cc-deny").value = (policy.deny || []).join("\n");
}

function renderPause(paused) {
  const pill = document.getElementById("pause-state");
  pill.textContent = paused ? "paused" : "running";
  pill.className = "pill " + (paused ? "off" : "on");
}

function linesOf(id) {
  return document.getElementById(id).value.split("\n").map(s => s.trim()).filter(Boolean);
}

// ── wiring ──────────────────────────────────────────────────────
document.getElementById("g-save").addEventListener("click", () => {
  const body = {
    rule: document.getElementById("g-rule").value,
    idle_seconds: Number(document.getElementById("g-idle").value),
    cooldown_seconds: Number(document.getElementById("g-cooldown").value),
    notify: document.getElementById("g-notify").checked,
    answer_destructive: document.getElementById("g-answer_destructive").checked,
    dry_run: document.getElementById("g-dry_run").checked,
    focus_on_skip: document.getElementById("g-focus_on_skip").checked,
  };
  postJSON("/config", body).then(() => { dirtyGlobal = false; refresh(); });
});

document.querySelectorAll("#sec-presets button[data-preset]").forEach(b => {
  b.addEventListener("click", () => postJSON("/preset", { name: b.getAttribute("data-preset") }).then(refresh));
});

document.getElementById("rescan-btn").addEventListener("click", () => postJSON("/rescan", {}).then(refresh));

document.getElementById("cc-save").addEventListener("click", () => {
  postJSON("/config", { cc_policy: { allow: linesOf("cc-allow"), deny: linesOf("cc-deny") } })
    .then(() => { dirtyCC = false; refresh(); });
});

document.getElementById("pause-btn").addEventListener("click", () => postJSON("/pause", {}).then(refresh));
document.getElementById("resume-btn").addEventListener("click", () => postJSON("/resume", {}).then(refresh));

// ── polling ─────────────────────────────────────────────────────
function refresh() {
  getText("/state").then(r => r.json()).then(state => {
    document.getElementById("topstatus").textContent = "connected";
    const g = state.global || {};
    renderGlobal(g);
    renderTabs(state.tabs || {});
    renderTools(state.detected_tools || {});
    renderApprovals(state.learn_candidates || []);
    renderCC(state.cc_policy || {});
    renderPause(state.paused);
  }).catch(() => { document.getElementById("topstatus").textContent = "disconnected"; });

  getText("/log").then(r => r.text()).then(t => {
    const pre = document.getElementById("log");
    pre.textContent = t;
  }).catch(() => {});
}

refresh();
setInterval(refresh, 1500);
</script>
</body>
</html>
"""
