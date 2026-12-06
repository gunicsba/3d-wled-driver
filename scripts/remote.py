"""A phone remote for gui.py: a small web server that shows a touch page on any phone on the same WiFi.

gui.py starts it; open the address it shows (http://<laptop IP>:8080) on the phone.
Requests only queue commands; the window runs them on its own thread, as tkinter wants.
"""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import common


def local_ip():
    """The laptop's address on the network it reaches the outside through (no packet is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def state(app):
    eng = app.engine
    decks = {}
    for ident, deck in eng.decks.items():
        eff = app.effects[deck.effect]
        params = []
        for spec in eff.specs:
            params.append({"dest": spec["dest"], "kind": spec["kind"], "label": spec["label"], "help": spec["help"],
                           "choices": spec["choices"], "value": deck.cur().get(spec["dest"], spec["default"])})
        decks[ident] = {"effect": deck.effect, "version": deck.version, "params": params}
    st = app.module.status or {}
    return {"effects": [[e.name, e.label] for e in app.effects.values() if not e.error],
            "decks": decks, "fader": eng.fader, "mix": eng.mix(), "live": eng.live, "blackout": eng.blackout,
            "bri": st.get("bri"), "modules": sum(1 for s in app.module.statuses if s), "module_count": len(app.module.statuses),
            "fps": eng.sent_fps, "power": round(eng.power_share * 100), "unmapped_modes": list(common.UNMAPPED_MODES),
            "g": {k: app.g.get(k) for k in app.REMOTE_GLOBALS}}


def handle(app, cmd):
    """Turns one request into a command for the window's thread."""
    c = cmd.get("cmd")
    if c == "effect":
        return lambda: app.remote_effect(cmd["deck"], cmd["effect"])
    if c == "param":
        return lambda: app.remote_param(cmd["deck"], cmd["dest"], cmd["value"])
    if c == "fader":
        return lambda: app.remote_fader(cmd["value"])
    if c == "take":
        return app.take_live
    if c == "blackout":
        return lambda: app.remote_blackout(cmd["on"])
    if c == "bri":
        return lambda: app.remote_bri(cmd["value"])
    if c == "global":
        return lambda: app.remote_global(cmd["key"], cmd["value"])
    raise ValueError(f"unknown command {c!r}")


def start(app, port=8080):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass                                            # keep the log quiet

        def send(self, code, body, kind="application/json"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self.send(200, PAGE, "text/html")
            elif self.path == "/api/state":
                self.send(200, json.dumps(state(app)))
            else:
                self.send(404, "{}")

        def do_POST(self):
            if self.path != "/api/cmd":
                return self.send(404, "{}")
            try:
                n = int(self.headers.get("Content-Length", 0))
                app.remote_queue.put(handle(app, json.loads(self.rfile.read(n) or b"{}")))
                self.send(200, '{"ok": true}')
            except Exception as e:
                self.send(400, json.dumps({"error": str(e)}))

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="remote", daemon=True).start()
    return f"http://{local_ip()}:{port}"


PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>XMasTractor remote</title>
<style>
 :root { --bg:#1b1d22; --panel:#24272e; --fg:#e8e8e8; --dim:#8a8f98; --acc:#3b82f6; --live:#e5484d; --btn:#3a3f4a; }
 * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
 body { margin:0; background:var(--bg); color:var(--fg); font:16px system-ui, sans-serif; padding:10px; padding-bottom:40px; }
 .card { background:var(--panel); border-radius:12px; padding:12px; margin-bottom:10px; }
 h2 { font-size:15px; margin:0 0 8px; color:var(--dim); text-transform:uppercase; letter-spacing:.05em; }
 button { background:var(--btn); color:var(--fg); border:0; border-radius:10px; font-size:17px; font-weight:600;
          padding:14px 8px; min-height:52px; touch-action:manipulation; }
 button:active { background:var(--acc); }
 .row { display:flex; gap:6px; align-items:center; }
 .row > * { flex:1; }
 .big { font-size:20px; min-height:64px; }
 .black { background:#111; border:2px solid #555; }
 .black.on { background:var(--live); border-color:var(--live); }
 input[type=range] { width:100%; height:44px; accent-color:var(--acc); }
 select, input[type=text], input[type=number] { width:100%; font-size:17px; padding:12px; border-radius:10px;
          border:0; background:#30343d; color:var(--fg); }
 .tabs { display:flex; gap:6px; margin-bottom:10px; }
 .tabs button { flex:1; }
 .tabs button.sel { background:var(--acc); }
 .tag { font-size:12px; color:var(--live); font-weight:700; margin-left:6px; }
 .grid { display:grid; grid-template-columns:1fr 1fr; gap:6px; }
 .grid button.sel { background:var(--acc); }
 .p { margin:12px 0 0; }
 .p label { display:block; font-size:14px; margin-bottom:4px; }
 .p .help { font-size:12px; color:var(--dim); margin-top:3px; }
 .num { display:grid; grid-template-columns:1fr 1fr 1.3fr 1fr 1fr; gap:4px; }
 .num input { text-align:center; padding:12px 2px; }
 .num button { padding:10px 2px; font-size:15px; }
 .status { font-size:13px; color:var(--dim); }
 .toggle.on { background:var(--acc); }
</style></head><body>
<div class="card">
 <div class="status" id="status">connecting...</div>
 <div class="row" style="margin-top:8px">
  <button class="big black" id="black" onclick="send({cmd:'blackout', on:!S.blackout})">Blackout</button>
  <button class="big" id="take" onclick="send({cmd:'take'})">Take</button>
 </div>
 <h2 style="margin-top:12px">Crossfader <span id="mixv"></span></h2>
 <div class="row"><b style="flex:0">A</b><input type="range" id="fader" min="0" max="100" step="1"
   oninput="send({cmd:'fader', value:+this.value})"><b style="flex:0">B</b></div>
 <div class="row" style="margin-top:4px">
  <button onclick="setFader(0)">only A</button><button onclick="setFader(50)">50 / 50</button><button onclick="setFader(100)">only B</button>
 </div>
 <h2 style="margin-top:12px">Module brightness <span id="briv"></span></h2>
 <input type="range" id="bri" min="1" max="255" step="1" onchange="send({cmd:'bri', value:+this.value})"
   oninput="document.getElementById('briv').textContent=Math.round(this.value/2.55)+'%'">
</div>

<div class="tabs"><button id="tabA" onclick="tab='A';render(true)">Deck A</button><button id="tabB" onclick="tab='B';render(true)">Deck B</button></div>
<div class="card"><h2>Effect</h2><div class="grid" id="effects"></div></div>
<div class="card"><h2>Settings</h2><div id="params"></div></div>

<div class="card"><h2>Unmapped LEDs and power</h2>
 <div class="p"><label>Pattern</label><select id="unmapped" onchange="send({cmd:'global', key:'unmapped', value:this.value})"></select></div>
 <div class="p"><button class="toggle" id="behind" style="width:100%" onclick="send({cmd:'global', key:'unmapped_behind', value:!S.g.unmapped_behind})">Behind the effects</button></div>
 <div class="p" id="ubri"></div>
 <div class="p" id="plimit"></div>
</div>

<script>
let S = null, tab = 'A', shown = '', busyUntil = 0;
function send(c) { busyUntil = Date.now() + 1500;
  return fetch('/api/cmd', {method:'POST', body:JSON.stringify(c)}).then(() => setTimeout(poll, 250)); }
function setFader(v) { document.getElementById('fader').value = v; send({cmd:'fader', value:v}); }
function el(tag, attrs, kids) { const e = document.createElement(tag); Object.assign(e, attrs || {});
  (kids || []).forEach(k => e.append(k)); return e; }

function numberRow(value, kind, onSet) {
  const small = kind === 'int' ? 1 : 0.1, big = kind === 'int' ? 10 : 1;
  const inp = el('input', {type:'number', value: value ?? '', step:'any', inputMode:'decimal'});
  const fix = v => kind === 'int' ? Math.round(v) : Math.round(v * 10000) / 10000;
  const bump = d => { const v = fix((parseFloat(inp.value) || 0) + d); inp.value = v; onSet(v); };
  inp.onchange = () => { const v = parseFloat(inp.value); if (!isNaN(v)) onSet(fix(v)); };
  const b = (t, d) => el('button', {textContent:t, onclick:() => bump(d)});
  return el('div', {className:'num'}, [b('-' + big, -big), b('-' + small, -small), inp, b('+' + small, small), b('+' + big, big)]);
}

function param(p) {
  const set = v => send({cmd:'param', deck:tab, dest:p.dest, value:v});
  const box = el('div', {className:'p'});
  if (p.kind === 'bool') {
    box.append(el('button', {className:'toggle' + (p.value ? ' on' : ''), style:'width:100%',
      textContent:p.label + (p.value ? ': on' : ': off'), onclick:() => set(!p.value)}));
  } else {
    box.append(el('label', {textContent:p.label}));
    if (p.kind === 'choice') {
      const s = el('select', {onchange:() => set(s.value)});
      p.choices.forEach(c => s.append(el('option', {value:c, textContent:c, selected:String(c) === String(p.value)})));
      box.append(s);
    } else if (p.kind === 'int' || p.kind === 'float') {
      box.append(numberRow(p.value, p.kind, set));
    } else {
      const t = el('input', {type:'text', value:p.value ?? ''});
      t.onchange = () => set(t.value);
      box.append(t);
    }
  }
  if (p.help) box.append(el('div', {className:'help', textContent:p.help}));
  return box;
}

function render(force) {
  if (!S) return;
  const d = S.decks[tab];
  const live = S.mix <= 0 ? 'A' : S.mix >= 1 ? 'B' : 'AB';
  ['A', 'B'].forEach(i => { const t = document.getElementById('tab' + i);
    t.className = i === tab ? 'sel' : ''; t.innerHTML = 'Deck ' + i + (live.includes(i) ? '<span class="tag">LIVE</span>' : ''); });
  const key = tab + d.effect + ':' + d.version;
  const editing = document.activeElement && ['INPUT', 'SELECT'].includes(document.activeElement.tagName);
  if (force || (key !== shown && !editing)) {
    shown = key;
    const g = document.getElementById('effects'); g.innerHTML = '';
    S.effects.forEach(([name, label]) => g.append(el('button', {textContent:label, className:name === d.effect ? 'sel' : '',
      onclick:() => send({cmd:'effect', deck:tab, effect:name})})));
    const ps = document.getElementById('params'); ps.innerHTML = '';
    d.params.forEach(p => ps.append(param(p)));
    if (!d.params.length) ps.append(el('div', {className:'status', textContent:'no settings'}));
  }
}

function renderGlobals(first) {
  document.getElementById('status').textContent =
    S.modules + ' of ' + S.module_count + ' modules answering | sending ' + S.fps + ' fps' + (S.g.power_limit > 0 ? ' | power ' + S.power + '%' : '');
  const bl = document.getElementById('black');
  bl.className = 'big black' + (S.blackout ? ' on' : ''); bl.textContent = S.blackout ? 'BLACKOUT (tap to resume)' : 'Blackout';
  document.getElementById('take').textContent = 'Take ' + (S.fader < 50 ? 'B' : 'A') + ' live';
  document.getElementById('mixv').textContent = Math.round(S.mix * 100) + '% B';
  if (Date.now() > busyUntil) {
    document.getElementById('fader').value = S.fader;
    if (S.bri != null) { document.getElementById('bri').value = S.bri; document.getElementById('briv').textContent = Math.round(S.bri / 2.55) + '%'; }
  }
  const u = document.getElementById('unmapped');
  if (first) S.unmapped_modes.forEach(m => u.append(el('option', {value:m, textContent:m})));
  if (document.activeElement !== u) u.value = S.g.unmapped;
  const b = document.getElementById('behind');
  b.className = 'toggle' + (S.g.unmapped_behind ? ' on' : ''); b.textContent = 'Behind the effects: ' + (S.g.unmapped_behind ? 'on' : 'off');
  if (first) {
    document.getElementById('ubri').append(el('label', {textContent:'Pattern brightness (0-1)'}),
      numberRow(S.g.unmapped_brightness, 'float', v => send({cmd:'global', key:'unmapped_brightness', value:Math.max(0, Math.min(1, v))})));
    document.getElementById('plimit').append(el('label', {textContent:'Power limit (% of all white, 0 = off)'}),
      numberRow(S.g.power_limit, 'float', v => send({cmd:'global', key:'power_limit', value:Math.max(0, v)})));
  }
}

let first = true;
function poll() {
  fetch('/api/state').then(r => r.json()).then(s => { S = s; renderGlobals(first); first = false; render(false); })
    .catch(() => { document.getElementById('status').textContent = 'no connection to the laptop'; });
}
poll(); setInterval(poll, 1500);
</script></body></html>
"""
