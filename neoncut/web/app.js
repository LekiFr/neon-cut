"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
// a JS value inside an onclick='…' attribute: a file name like "Don't.mp3" must not end the attribute
const jsAttr = v => esc(JSON.stringify(v)).replace(/'/g, "&#39;");
const fmt = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
let P = null, PID = null, ES = null, META = null, setupStyle = "dynamic", setupOpts = {}, videoWhich = "output";

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { toast(j.error || "Chyba"); throw new Error(j.error); }
  return j;
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("on"), 2600); }
function show(id) {
  document.querySelectorAll(".screen").forEach(s => s.classList.toggle("on", s.id === "s-" + id));
  if (id === "paper") renderPaper();
  if (id === "review") renderReview();
  if (id === "home") loadHome();
  window.scrollTo(0, 0);
}

/* ---------------- options (shared by setup + review) ---------------- */
const OPTS = [
  ["captions_mode", "Text ve videu", [["off", "Bez textu"], ["punch", "Jen pointy"], ["full", "Celé titulky"]]],
  ["effects", "Zpomalovačky, replaye, freeze, glitch", [[true, "Zapnuto"], [false, "Vypnuto"]]],
  ["web_media", "Memy a fotky z internetu", [[true, "Zapnuto"], [false, "Vypnuto"]]],
  ["cold_open", "Teaser na začátku", [[true, "Ano"], [false, "Ne"]]],
  ["res", "Rozlišení finálu", [[1080, "1080p"], [1440, "1440p (ostřejší na YouTube, render ~1,5× déle)"]]],
  ["bitrate", "Bitrate finálu (H.264)", [["auto", "Automaticky (kvalita)"], ["30000", "30 Mbit/s rychle (skutečně ~25)"],
    ["30000cbr", "30 000 kbit/s přesně (render déle)"]]],
  ["music", "Hudba z asset packu", [[true, "Ano"], [false, "Ne"]]],
  ["safe_music", "Jen bezpečná hudba (zakázky, bez Content ID)", [[false, "Ne"], [true, "Ano"]]],
];
function optVal(k) {
  if (P && P.opts) return P.opts[k];
  return setupOpts[k] ?? META.settings[k];
}
function renderOpts() {
  document.querySelectorAll(".opts").forEach(box => {
    const lang = ["language", "Hlavní jazyk řeči", [["cs", "Čeština"], ["sk", "Slovenčina"], ["en", "English"], ["auto", "Automaticky"]]];
    const lay = ["layout", "Rozložení obrazu (kamera + hra)", [["auto", "Poznat automaticky"], ["full", "Jen hra (bez kamery)"],
      ["cam_left", "Kamera vlevo, hra vpravo"], ["cam_right", "Hra vlevo, kamera vpravo"], ["cam_top", "Kamera nahoře, hra dole"],
      ["cam_bottom", "Hra nahoře, kamera dole"]]];
    const trial = ["trial_minutes", "Zkušební režim (rychlé vyzkoušení nastavení)", [[0, "Celý záznam"], [20, "Jen prvních 20 min"]]];
    const voice = ["voice_isolation", "Oddělit hlas od zvuku hry (přesnější přepis, analýza ~2× delší)", [[false, "Ne"], [true, "Ano"]]];
    const list = box.dataset.scope === "review" ? [["style", "Styl", Object.entries(META.styles).map(([k, v]) => [k, v.label])], lay, ...OPTS]
                                                : [trial, lang, lay, voice, ...OPTS];   // language only before the analysis (it drives the transcript)
    const chans = Object.keys(META.channels || {});
    if (chans.length && box.dataset.scope === "review")      // in the setup the big cards choose it
      list.unshift(["channel", "Styl youtubera (nastaví celý střih jako jeho střihač)", [["", "Žádný"], ...chans.map(c => [c, c])]]);
    box.innerHTML = list.map(([k, label, vals]) => `<div class="opt"><label>${label}</label><div class="seg">${vals.map(([v, t]) =>
      `<button class="${String(optVal(k)) === String(v) ? "on" : ""}" onclick='setOpt(${JSON.stringify(k)}, ${JSON.stringify(v)}, "${box.dataset.scope}")'>${t}</button>`).join("")}</div></div>`).join("")
      + refsBlock(box.dataset.scope) + camBlock(box.dataset.scope);
  });
  camWire();
}

/* ---------------- split screen: where the small camera sits (drag it, drag the corner to resize) ------------- */
function camTake() { return P && P.takes && P.takes.find(t => t.layout && t.layout.cam && t.layout.type !== "corner" && optVal("layout") !== "full"); }
function camBlock(scope) {
  const t = camTake();
  if (!t || scope === "setup") return "";
  const B = v => ({on: "Ano", off: "Ne"})[v];
  return `<div class="opt"><label>Kamera v rohu (táhni ji myší, roh = velikost)</label>
    <div class="camed" id="camed-${scope}"><div class="camgame"></div><div class="cambox ${optVal("cam_border") ? "framed" : ""}"><i></i></div></div>
    <div class="row camrow">${[["↖", 0.0125, 0.022], ["↗", -1, 0.022], ["↙", 0.0125, -1], ["↘", -1, -1]].map(([s, x, y]) =>
      `<button class="btn ghost small" onclick="camCorner(${x},${y})">${s}</button>`).join("")}
      <span class="muted small">Velikost</span><input type="range" min="12" max="60" value="${Math.round((optVal("cam_w") ?? 0.3) * 100)}"
       oninput="camSet({cam_w: this.value / 100}, false)" onchange="camSet({}, true)"></div></div>
    <div class="opt"><label>Rámeček kolem kamery</label><div class="seg">${[[true, B("on")], [false, B("off")]].map(([v, txt]) =>
      `<button class="${!!optVal("cam_border") === v ? "on" : ""}" onclick='setOpt("cam_border", ${v}, "${scope}")'>${txt}</button>`).join("")}</div></div>`;
}
let camLive = {}, camAspect = 16 / 9;
function camVals() { return {x: camLive.cam_x ?? optVal("cam_x") ?? 0.0125, y: camLive.cam_y ?? optVal("cam_y") ?? 0.022, w: camLive.cam_w ?? optVal("cam_w") ?? 0.3}; }
function bgCrop(el, box) {                    // show only `box` (fractions of the recording) of frame.jpg inside el
  const bw = box[2] - box[0], bh = box[3] - box[1];
  el.style.backgroundImage = `url(/files/${PID}/frame.jpg)`;
  el.style.backgroundSize = `${100 / bw}% ${100 / bh}%`;
  el.style.backgroundPosition = `${bw < 1 ? box[0] / (1 - bw) * 100 : 0}% ${bh < 1 ? box[1] / (1 - bh) * 100 : 0}%`;
}
function camDraw() {
  const t = camTake(); if (!t) return;
  const v = camVals(), c = t.layout.cam;
  document.querySelectorAll(".camed").forEach(ed => {
    const box = ed.querySelector(".cambox");
    const h = v.w * (16 / 9) / camAspect;              // camera height as a share of the frame height
    box.style.left = Math.min(v.x, 1 - v.w) * 100 + "%"; box.style.top = Math.min(v.y, Math.max(0, 1 - h)) * 100 + "%";
    box.style.width = v.w * 100 + "%"; box.style.height = h * 100 + "%";
    bgCrop(ed.querySelector(".camgame"), t.layout.game); bgCrop(box, c);
  });
}
function camWire() {
  const t = camTake(); if (!t) return;
  const img = new Image();
  img.onload = () => { const c = t.layout.cam; camAspect = (c[2] - c[0]) * img.naturalWidth / ((c[3] - c[1]) * img.naturalHeight); camDraw(); };
  img.src = `/files/${PID}/frame.jpg`;
  document.querySelectorAll(".camed").forEach(ed => {
    const box = ed.querySelector(".cambox");
    box.onpointerdown = e => {
      e.preventDefault(); box.setPointerCapture(e.pointerId);
      const r = ed.getBoundingClientRect(), v0 = camVals(), x0 = e.clientX, y0 = e.clientY, resize = e.target.tagName === "I";
      box.onpointermove = m => {
        const dx = (m.clientX - x0) / r.width, dy = (m.clientY - y0) / r.height;
        if (resize) camLive.cam_w = Math.min(0.6, Math.max(0.12, v0.w + dx));
        else { camLive.cam_x = Math.min(1 - v0.w, Math.max(0, v0.x + dx)); camLive.cam_y = Math.min(1, Math.max(0, v0.y + dy)); }
        camDraw();
      };
      box.onpointerup = () => { box.onpointermove = null; camSet({}, true); };
    };
  });
  camDraw();
}
function camCorner(x, y) {
  const v = camVals(), h = v.w * (16 / 9) / camAspect, m = 0.0125;
  camSet({cam_x: x < 0 ? 1 - v.w - m : x, cam_y: y < 0 ? Math.max(0, 1 - h - 0.022) : y}, true);
}
async function camSet(ch, save) {
  Object.assign(camLive, ch); camDraw();
  if (!save) return;
  const v = camVals();
  P = await api(`/api/p/${PID}/options`, {cam_x: +v.x.toFixed(4), cam_y: +v.y.toFixed(4), cam_w: +v.w.toFixed(3)});
  camLive = {}; renderOpts(); toast("Kamera uložena – projeví se po „Náhled znovu“");
}

/* ---------------- reference videos: copy a style (pacing, zooms, memes, captions), never the content ------------- */
let refOpen = false;
function refsBlock(scope) {
  const refs = optVal("refs") || ["", "", ""], mode = optVal("ref_mode") || "niche";
  const n = refs.filter(u => u && u.trim()).length;
  const prof = P && P.ref_profile && P.ref_profile.text;
  return `<div class="refs"><button class="btn ghost small refbtn ${n ? "on" : ""}" onclick="refOpen=!refOpen;renderOpts()">🎬 Reference${n ? ` (${n})` : ""}</button>
  ${refOpen ? `<div class="refpanel">
    <div class="seg">${[["niche", "Stejný typ videí"], ["creator", "Jeden tvůrce"]].map(([v, t]) =>
      `<button class="${mode === v ? "on" : ""}" onclick='setOpt("ref_mode", "${v}", "${scope}")'>${t}</button>`).join("")}</div>
    <p class="muted">${mode === "creator" ? "Vlož odkaz na kanál nebo jeho video – vezmou se jeho poslední 3 videa." : "Vlož až 3 odkazy na videa stejného typu (niche)."}
      Program převezme jen styl střihu: tempo, zoomy, memy, titulky. Obsah videí se nikdy nekopíruje.</p>
    ${[0, 1, 2].map(i => `<input class="refurl" placeholder="https://www.youtube.com/…" value="${esc(refs[i] || "")}"
      onchange='setRef(${i}, this.value, "${scope}")'>`).join("")}
    ${prof ? `<p class="muted">Naměřeno: ${esc(prof)}</p>` : n ? `<p class="muted">Změří se při analýze / dalším střihu (~3–6 min na video).</p>` : ""}
  </div>` : ""}</div>`;
}
function setRef(i, v, scope) {
  const refs = [...(optVal("refs") || ["", "", ""])];
  refs[i] = v.trim();
  setOpt("refs", refs, scope);
}
function pickChannel(name) {
  if (!name) { setupOpts.channel = ""; return renderSetup(); }
  setOpt("channel", name, "setup");
}
async function setOpt(k, v, scope) {
  const ch = k === "channel" && v ? META.channels[v] : null;       // a channel's style sets the whole cut at once
  if (ch) {
    const all = {channel: v, style: ch.style, refs: ch.refs, ref_mode: "niche", ...ch.options};
    if (scope === "setup" && (!P || !P.footage_dir)) { Object.assign(setupOpts, all); setupStyle = ch.style; if (P) P.opts = null; renderSetup(); }
    else { P = await api(`/api/p/${PID}/options`, all); renderOpts(); }
    return toast(`Styl ${v}: ${ch.popis || ""}`.slice(0, 160));
  }
  if (scope === "setup" && (!P || !P.footage_dir)) { setupOpts[k] = v; if (P) P.opts = null; }
  else { P = await api(`/api/p/${PID}/options`, {[k]: v}); }
  renderOpts();
}

/* ---------------- home ---------------- */
async function loadHome() {
  P = null; PID = null; if (ES) ES.close(); $("#crumb").textContent = ""; setStatus("idle");
  const list = await api("/api/projects");
  $("#projects").innerHTML = list.length ? list.map(p => `<div class="card" onclick="openProject('${p.id}')">
    <button class="dots" title="Možnosti" onclick='event.stopPropagation(); askDelete(this, ${jsAttr(p.id)}, ${p.zlata || 0})'>⋯</button>
    <b>${esc(p.name)}</b><div class="muted">${new Date(p.created * 1000).toLocaleString("cs")}</div>
    <div style="margin-top:8px"><span class="tag">${esc(STAGE_NAMES[p.stage] || p.stage)}</span>${p.output ? '<span class="tag act">VIDEO</span>' : ""}${p.status === "error" ? '<span class="tag hook">CHYBA</span>' : ""}</div></div>`).join("")
    : `<div class="empty">Zatím žádný projekt. Začni nahoře.</div>`;
  loadKos();
}
async function loadKos() {
  const kos = await api("/api/kos"), box = $("#kos");
  if (!box) return;
  box.innerHTML = !kos.length ? "" : `<details${box.dataset.open ? " open" : ""} ontoggle="this.parentNode.dataset.open = this.open ? 1 : ''"><summary>Koš (${kos.length}) – smazané projekty jdou 30 dní vrátit</summary>`
    + kos.map(k => `<div class="kos-row"><span><b>${esc(k.title)}</b> <span class="muted">· smazáno ${new Date(k.deleted * 1000).toLocaleString("cs")} · zbývá ${k.days_left} dní</span></span>
      <span><button class="btn" onclick='kosAct("obnovit", ${jsAttr(k.name)})'>Obnovit</button>
      <button class="btn bad" onclick='kosAct("smazat", ${jsAttr(k.name)}, ${jsAttr(k.title)})'>Smazat natrvalo</button></span></div>`).join("")
    + `<div class="row end"><button class="btn bad" onclick='kosAct("vysypat")'>Vysypat koš</button></div></details>`;
}
async function kosAct(act, name, title) {
  if (act === "smazat" && !confirm(`Smazat „${title}“ natrvalo? Tohle už vrátit nepůjde.`)) return;
  if (act === "vysypat" && !confirm("Vysypat celý koš? Všechny projekty v něm se smažou natrvalo.")) return;
  try { await api("/api/kos/" + act, name ? {name} : {}); toast({obnovit: "Projekt obnoven", smazat: "Smazáno natrvalo", vysypat: "Koš vysypán"}[act]); loadHome(); }
  catch (e) {}
}
const STAGE_NAMES = {new: "nový", analyze: "analýza", paper: "příběhy", edit: "střih", review: "hotovo"};
function askDelete(btn, id, zlata) {
  const card = btn.closest(".card");
  if (card.querySelector(".del")) return;
  const box = document.createElement("div");
  box.className = "del";
  box.onclick = e => e.stopPropagation();
  box.innerHTML = `<b>Odstranit projekt?</b><div class="muted">Projekt se přesune do koše – 30 dní ho půjde vrátit. Původní nahrávky zůstanou.</div>`
    + (zlata ? `<div class="warn">Projekt používá zlatá sada (${zlata} momentů) – dokud bude v koši, nepůjde je vyhodnotit.</div>` : "")
    + `<div class="row" style="margin-top:8px"><button class="btn bad">Ano, odstranit</button><button class="btn">Ne</button></div>`;
  const [yes, no] = box.querySelectorAll("button");
  no.onclick = () => { box.remove(); card.classList.remove("asking"); };
  yes.onclick = async () => {
    yes.disabled = no.disabled = true;
    try { await api("/api/projects/delete", {id}); toast("Projekt přesunut do koše"); loadHome(); }
    catch (e) { yes.disabled = no.disabled = false; }
  };
  card.classList.add("asking");
  card.appendChild(box);
}
async function newProject() {
  const r = await api("/api/projects", {name: $("#newName").value.trim() || "Nový střih"});
  await openProject(r.id);
}
function goHome() { location.hash = ""; show("home"); }

/* ---------------- project ---------------- */
async function openProject(id) {
  PID = id; location.hash = id;
  P = await api(`/api/p/${id}`);
  $("#crumb").textContent = "/ " + P.name;
  connect();
  if (P.busy) { show("work"); if (P.progress) onProgress(P.progress); return; }
  if (P.stage === "new" || !P.stories) { setupStyle = P.opts.style; P.opts = null; renderSetup(); return show("setup"); }
  if (P.stage === "review" && (P.output || P.preview)) return show("review");
  show("paper");
}
function connect() {
  if (ES) ES.close();
  ES = new EventSource(`/api/p/${PID}/events`);
  ES.onmessage = m => {
    const e = JSON.parse(m.data);
    if (e.kind === "log") addLog(e.msg, e.level);
    if (e.kind === "progress") { onProgress(e); document.title = `${Math.round((e.frac || 0) * 100)} % · ${e.msg || ""} – NEON CUT`.slice(0, 80); }
    if (e.kind === "done") finished();
  };
}
function setStatus(s) {
  const el = $("#status");
  el.textContent = {idle: "připraveno", running: "pracuji", error: "chyba", stopped: "zastaveno"}[s] || s;
  el.className = "pill " + (s === "running" ? "run" : s === "error" ? "err" : "");
}

/* ---------------- setup ---------------- */
function renderSetup() {
  $("#footage").value = P.footage_dir || ""; $("#assets").value = P.assets_dir || localStorage.assets || "";
  $("#target").value = (P.options || {}).target_minutes || 0;
  const chNow = setupOpts.channel || "";
  $("#channels").innerHTML = [["", {popis: "Jen zvolený styl nahoře, bez napodobování konkrétního youtubera."}], ...Object.entries(META.channels || {})]
    .map(([k, v]) => `<div class="card ${k === chNow ? "on" : ""}" onclick='pickChannel(${JSON.stringify(k)})'>
    <b>${k ? esc(k) : "Bez stylu youtubera"}</b><div class="muted small">${esc((v.popis || "").split(" (")[0])}</div></div>`).join("");
  $("#styles").innerHTML = Object.entries(META.styles).map(([k, v]) => `<div class="card ${k === setupStyle ? "on" : ""}" onclick="setupStyle='${k}';renderSetup()">
    <b>${v.label}</b><div class="muted">${{calm: "Delší záběry, méně efektů. Na příběhy a pokec.", dynamic: "Standard YouTube gaming: rychle, vtipně, s efekty.", hyper: "Maximum: krátké záběry, hodně zoomů, zvuků a efektů."}[k]}</div></div>`).join("");
  renderOpts();
}
async function pickInto(id, kind) {
  toast("Otevírám výběr…");
  const r = await api(`/api/pick?kind=${kind}`);
  if (r.path) $("#" + id).value = r.path;
}
async function startAnalysis() {
  localStorage.assets = $("#assets").value.trim();
  const options = {...setupOpts, style: setupStyle, target_minutes: +$("#target").value || 0};
  $("#log").innerHTML = "";
  askNotify();
  P = await api(`/api/p/${PID}/setup`, {footage_dir: $("#footage").value.trim(), assets_dir: $("#assets").value.trim(), options});
  show("work");
}

/* ---------------- work ---------------- */
/* 4.0: the user's flow – the technical stages fall into its phases */
const PHASES = [["1 Sledování", ["download", "asr", "sound", "ai", "screen"]], ["2 O čem video bude", ["dej"]], ["3 Výběr", ["kritik"]],
  ["4 Střih + 5 Vizuál", ["edit"]], ["6 Náhled + kontrola", ["mix", "render"]], ["Extra", ["shorts", "thumbs", "davinci"]]];
function onProgress(e) {
  if (!$("#s-work").classList.contains("on")) show("work");
  setStatus("running");
  const i = PHASES.findIndex(p => p[1].includes(e.stage));
  $("#steps").innerHTML = PHASES.slice(0, 5).map(([n], j) => `<div class="${j === i ? "on" : j < i ? "done" : ""}">${n}</div>`).join("");
  $("#bar").style.width = (e.frac * 100).toFixed(1) + "%";
  $("#barMsg").textContent = e.msg || "";
  $("#workTitle").textContent = (PHASES[i] || ["Pracuji"])[0].replace(/^\d \+? ?/, "") + " " + Math.round(e.frac * 100) + " %";
  etaEnd = e.eta == null ? null : Date.now() + e.eta * 1000;
  tickEta();
}
/* countdown: the server's estimate (eta.py), counted down every second between its updates */
let etaEnd = null;
function tickEta() {
  const el = $("#eta");
  if (etaEnd == null) { el.textContent = "Odhaduji, jak dlouho to potrvá…"; return; }
  const s = Math.round((etaEnd - Date.now()) / 1000);
  if (s <= 0) { el.textContent = "Ještě chvilku – skoro hotovo…"; return; }
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), ss = String(s % 60).padStart(2, "0");
  el.textContent = "Zbývá " + (h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`)
    + " · hotovo kolem " + new Date(etaEnd).toLocaleTimeString("cs", {hour: "2-digit", minute: "2-digit"});
}
setInterval(() => { if ($("#s-work").classList.contains("on")) tickEta(); }, 1000);
function addLog(msg, level) {
  const l = $("#log"); const d = document.createElement("div");
  d.className = level; d.textContent = new Date().toLocaleTimeString("cs") + "  " + msg; l.appendChild(d); l.scrollTop = 1e9;
}
/* long jobs: tell the user when it's over, even from another window */
function askNotify() { if ("Notification" in window && Notification.permission === "default") Notification.requestPermission(); }
function notifyDone(ok, text) {
  document.title = (ok ? "✓ " : "✗ ") + text + " – NEON CUT";
  try {
    const a = new AudioContext(), o = a.createOscillator(), g = a.createGain();
    o.connect(g); g.connect(a.destination); o.type = "sine";
    (ok ? [660, 880, 1320] : [440, 330]).forEach((f, i) => o.frequency.setValueAtTime(f, a.currentTime + i * 0.13));
    g.gain.setValueAtTime(0.15, a.currentTime); g.gain.exponentialRampToValueAtTime(0.001, a.currentTime + 0.6);
    o.start(); o.stop(a.currentTime + 0.6);
  } catch (e) {}
  if ("Notification" in window && Notification.permission === "granted" && document.hidden)
    new Notification("NEON CUT", {body: text});
}
async function finished() {
  P = await api(`/api/p/${PID}`);
  setStatus(P.status);
  if (P.status !== "stopped") notifyDone(P.status !== "error", P.status === "error" ? "Chyba" : P.stage === "review" ? "Video je hotové" : "Scénář je hotový – mrkni, o čem video bude");
  if (P.status === "error") { toast("Chyba: " + P.error); return; }
  if (P.status === "stopped") return show(P.stories ? "paper" : "setup");
  show(P.stage === "review" ? "review" : "paper");
}
async function stopJob() { await api(`/api/p/${PID}/stop`, {}); toast("Zastavuji…"); }

/* ---------------- paper edit ---------------- */
function renderScenar() {
  const sc = P.scenar || {sceny: [], vyhozeno: [], o_cem: {}};
  const o = sc.o_cem || {}, dej = P.dej || {};
  const den = Object.values(dej)[0] || {}, kus = k => ((den.denik || [])[k] || {}).a;
  $("#about").innerHTML = o.hra ? `<div class="kicker">Creative brain prošel celý záznam</div>
    <div class="big">${esc(o.video || o.cil || "")}</div>
    <div class="facts"><div><b>Hra</b>${esc(o.hra || "?")}</div><div><b>Hrají</b>${esc(o.hraci || "?")}</div><div><b>Cíl</b>${esc(o.cil || "?")}</div></div>
    <h3>Zlomy děje</h3><div class="beats">${(o.zlomy || []).map(z => `<div class="beat"><span class="tm">${kus(z.kus) != null ? fmt(kus(z.kus)) : ""}</span><span>${esc(z.co)}</span></div>`).join("")}</div>`
    : `<span class="muted">Děj záznamu zatím není – vznikne při analýze (krok „O čem video bude“).</span>`;
  const RC = {"úvod": "úvod", zlom: "zlom", vrchol: "vrchol", konec: "konec", moment: "moment", spojka: "spojka"};
  $("#scenes").innerHTML = (sc.sceny || []).map(x => `<div class="sc" onclick="document.getElementById('st_${x.id}')?.scrollIntoView({behavior:'smooth',block:'center'})">
      <span class="tm">${fmt(x.s)}</span><span class="role ${RC[x.role] || "moment"}">${esc(x.role)}</span>
      <div>${esc(x.text)}<div class="why">${esc(x.proc || "")}</div>
        ${x.zadani ? `<div class="brief">🧠 <b>Zadání:</b> ${esc(x.zadani)}</div>` : ""}
        ${x.odpoved ? `<div class="answer">✂ <b>NEON CUT:</b> ${x.odpoved.chybi ? esc(x.odpoved.chybi) :
          `${fmt(x.odpoved.ve_videu)} ve videu · ${x.odpoved.delka} s · ${x.odpoved.zaberu} záběrů · ${x.odpoved.zoomu} zoomů`
          + (x.odpoved.udelal.length ? " · " + esc(x.odpoved.udelal.join(", ")) : "")
          + (x.odpoved.neslo.length ? `<div class="no">nešlo: ${esc(x.odpoved.neslo.join(" · "))}</div>` : "")}</div>` : ""}</div></div>`).join("") || '<span class="muted">Zatím nic.</span>';
  $("#scCount").textContent = `${(sc.sceny || []).length} scén · ~${sc.minut || 0} min hrubě`;
  $("#thrown").innerHTML = (sc.vyhozeno || []).map(x => `<div class="thr"><span class="tm">${fmt(x.s)}</span> <b>${esc(x.proc)}</b><div class="muted">${esc(x.text)}</div></div>`).join("") || '<span class="muted small">Nic.</span>';
  $("#thCount").textContent = (sc.vyhozeno || []).length ? `(${sc.vyhozeno.length})` : "";
}
function renderPaper() {
  if (!P || !P.stories) return;
  renderScenar();
  const f = $("#filter").value, units = {};
  P.units.forEach(u => (units[u.story] = units[u.story] || []).push(u));
  const list = P.stories.filter(s => f === "all" || (f === "sel" && s.selected) || s.kind === f);
  $("#stories").innerHTML = list.map(s => {
    const us = units[s.id] || [];
    const tags = (s.id === P.hook ? '<span class="tag hook">TEASER</span>' : "") + (s.kind === "action" ? '<span class="tag act">AKCE</span>' : "") +
      us.filter(u => u.meme).map(u => `<span class="tag">meme: ${esc(u.meme)}</span>`).join("") + us.filter(u => u.mention).map(u => `<span class="tag">foto: ${esc(u.mention)}</span>`).join("");
    return `<div class="story ${s.selected ? "sel" : ""}" id="st_${s.id}">
      <div class="chk" onclick="toggleStory('${s.id}')"></div>
      ${s.thumb ? `<img loading="lazy" src="/files/${PID}/th_${s.id}.jpg" onclick="toggleStory('${s.id}')">` : `<div class="noimg" onclick="toggleStory('${s.id}')"></div>`}
      <div onclick="this.parentNode.classList.toggle('open')" style="cursor:pointer">
        <div class="t">${tags}${esc(s.title || (s.kind === "action" ? "Přestřelka" : "Příběh"))} <span class="muted">· ${fmt(s.s)} · ${Math.round(s.e - s.s)} s</span></div>
        <div class="tx">${esc(s.text || s.why)}</div><div class="why">${esc(s.why || "")}${s.brain ? ` <b>🧠 ${esc(s.brain)}</b>` : ""}</div></div>
      <div><div class="score"><i style="width:${Math.max(4, Math.min(100, s.score * 100))}%"></i></div><div class="muted small">skóre ${Math.round(s.score * 100)}</div></div>
      <div class="units">${us.map(u => `<div class="unit ${u.selected ? "" : "off"}" onclick="toggleUnit('${u.id}')"><span class="tm">${fmt(u.s)}</span>${u.hook ? "⭐ " : ""}${u.strong ? "<b>" : ""}${esc(u.text)}${u.strong ? "</b>" : ""}</div>`).join("")}</div>
    </div>`;
  }).join("") || `<div class="empty">Nic tu není.</div>`;
  const sel = P.stories.filter(s => s.selected);
  $("#sum").textContent = `${sel.length} / ${P.stories.length} příběhů · ~${fmt(sel.reduce((a, s) => a + s.e - s.s, 0) * 0.8)} min výsledek`;
}
async function toggleStory(id) {
  const s = P.stories.find(x => x.id === id);
  P = await api(`/api/p/${PID}/select`, {stories: {[id]: !s.selected}});
  renderPaper();
}
async function toggleUnit(id) {
  const u = P.units.find(x => x.id === id);
  P = await api(`/api/p/${PID}/select`, {units: {[id]: !u.selected}});
  const open = [...document.querySelectorAll(".story.open")].map(e => e.id);
  renderPaper(); open.forEach(i => $("#" + i)?.classList.add("open"));
}
async function autoSelect() { P = await api(`/api/p/${PID}/reselect`, {}); renderPaper(); toast("Vybráno automaticky"); }
async function cut(preview) {
  askNotify();
  $("#log").innerHTML = "";
  videoWhich = preview ? "preview" : "output";   // show what was just rendered
  P = await api(`/api/p/${PID}/edit`, {preview});
  show("work");
}

/* ---------------- review ---------------- */
const COLORS = {talk: "#8b5cff", hook: "#ffc23d", action: "#20e3ff", slowmo: "#2ee59d", replay: "#ff8a3d", freeze: "#ffffff"};
function renderReview() {
  renderOpts();
  $("#revTitle").textContent = P.name;
  const has = {output: !!P.output, preview: !!P.preview};
  if (!has[videoWhich]) videoWhich = has.output ? "output" : "preview";
  $("#which").innerHTML = ["output", "preview"].filter(k => has[k]).map(k => `<button class="${k === videoWhich ? "on" : ""}" onclick="videoWhich='${k}';renderReview()">${k === "output" ? `Finál ${(P.qc && P.qc.h) || 1080}p` : "Náhled"}</button>`).join("");
  const file = P[videoWhich];
  const v = $("#video");
  const src = file ? `/files/${PID}/${file}?v=${Math.round(P.rendered || 0)}` : "";
  if (v.dataset.src !== src) { v.src = src; v.dataset.src = src; }
  $("#exportBtn").disabled = !P.output;
  const q = P.qc;
  $("#qc").innerHTML = q && videoWhich === "output" ? `<div class="qc">
    <div><span>Rozlišení</span><b>${q.w}×${q.h} · ${q.fps} fps</b></div><div><span>Délka</span><b>${fmt(q.duration)}</b></div>
    <div><span>Hlasitost</span><b>${q.lufs} LUFS</b></div>
    ${q.issues.length ? q.issues.map(i => `<div class="bad">⚠ ${esc(i)}</div>`).join("") : '<div class="ok">✓ Připraveno pro YouTube</div>'}</div>`
    : `<p class="muted">Náhled je jen pro kontrolu střihu. Pro YouTube dej „Stříhat znovu“.</p>`;
  $("#yt").textContent = P.youtube || "—";
  const rv = Math.round(P.rendered || 0);
  $("#thumbs").innerHTML = (P.thumbs || []).map(t => `<a href="/files/${PID}/${t.file}?v=${rv}" target="_blank" title="Otevřít v plné velikosti">
    <img src="/files/${PID}/${t.file}?v=${rv}"><span>${esc(t.words)}</span></a>`).join("")
    || '<span class="muted small">Vytvoří se samy s finálem – nebo dej „↻ Nové“.</span>';
  $("#shorts").innerHTML = (P.shorts || []).map((c, i) => `<div class="short"><video src="/files/${PID}/${c.file}?v=${rv}" controls preload="metadata"></video>
    <b>${esc(c.title || "Klip " + (i + 1))}</b><span class="muted small">${Math.round(c.dur)} s · ze záznamu ${fmt(c.a)}</span>
    <button class="btn ghost small" onclick='navigator.clipboard.writeText(${JSON.stringify(c.caption)});toast("Popisek zkopírován")'>Kopírovat popisek</button></div>`).join("");
  const VERD = {bezva: ["ok", "★ Bezva"], ok: ["ok", "✓ OK"], trash: ["bad", "✗ Trash"], learn: ["bad", "✗ Trash"]};
  $("#fbList").innerHTML = (P.feedback || []).slice().reverse().map(f => `<div class="fb"><b class="${(VERD[f.verdict] || VERD.ok)[0]}">${(VERD[f.verdict] || VERD.ok)[1]}</b>
    <span class="muted small">${new Date(f.at * 1000).toLocaleString("cs")} · ${f.video === "preview" ? "náhled" : "finál"}</span>${f.text ? `<div>${esc(f.text).replace(/\n/g, "<br>")}</div>` : ""}${f.learned ? `<div class="muted small">Naučeno: ${f.learned.length ? esc(f.learned.join(" · ")) : "nic – napiš čas (10:50) a co: mem / zvuk / hudba / tempo"}</div>` : ""}</div>`).join("");
  drawTimeline();
  renderTalk();
}
let talkFor = null;
async function renderTalk() {
  const s = P.dialog;
  if (!s) { $("#talkSum").innerHTML = '<span class="muted small">Zatím žádná spolupráce – vznikne při dalším „Náhled / Stříhat znovu“.</span>'; $("#talkList").innerHTML = ""; return; }
  $("#talkSum").innerHTML = `<div class="small">${s.proposals} rozhodnutí · ${s.ok} schváleno hned · ${s.revised} upraveno · ${s.dropped} vypuštěno · `
    + `<b class="${s.unresolved ? "bad" : "ok"}">${s.unresolved} nevyřešeno</b></div>`;
  const key = PID + ":" + (P.rendered || 0) + ":" + s.proposals;
  if (talkFor === key) return;
  talkFor = key;
  let d;
  try { d = await (await fetch(`/files/${PID}/dialog.json?v=${Math.round(P.rendered || 0)}`)).json(); } catch (e) { return; }
  renderApprove(d);
  const who = {"producent": "PRODUCENT", "střihač": "STŘIHAČ"};
  const xs = d.items.filter(x => x.revisions || x.status !== "done")
    .sort((a, b) => (b.status === "unresolved") - (a.status === "unresolved") || a.t - b.t).slice(0, 200);
  $("#talkList").innerHTML = xs.length ? xs.map(x => `<div class="tk ${x.status}" onclick="$('#video').currentTime=${x.t}">
    <b>${fmt(x.t)}</b> <span class="muted small">${{done: "upraveno", dropped: "vypuštěno", unresolved: "NEVYŘEŠENO"}[x.status]}</span>
    ${x.talk.map(([w, m]) => `<div><i>${who[w] || w}:</i> ${esc(m)}</div>`).join("")}</div>`).join("")
    : '<span class="muted small">Všechno prošlo napoprvé.</span>';
}
let apItems = [];
function renderApprove(d) {
  if (d) apItems = d.items.filter(x => x.status === "done" && x.final && (["meme", "vmeme", "person", "fxmeme", "mdrop"].includes(x.final.op)
    || x.final.op === "sfx" && /^(ev:|rule)/.test(x.final.kind || ""))).sort((a, b) => a.final.t0 - b.final.t0);
  const ap = P.approvals || {}, n = v => apItems.filter(x => ap[x.id] === v).length, wait = apItems.length - n(true) - n(false);
  const what = {meme: "Mem", vmeme: "Video mem", person: "Obrázek", fxmeme: "Efekt", mdrop: "Stopka hudby", sfx: "Zvuk"};
  $("#apSum").innerHTML = apItems.length ? `<div class="small"><b class="ok">${n(true)} ✓</b> · <b class="bad">${n(false)} ✗</b> · ${wait} čeká</div>` : "";
  $("#apList").innerHTML = apItems.map(x => `<div class="tk ap ${ap[x.id] === true ? "yes" : ap[x.id] === false ? "no" : ""}">
    <b onclick="$('#video').currentTime=${x.final.t0}">${fmt(x.final.t0)}</b> ${what[x.final.op] || x.final.op}: <b>${esc(x.final.asset || "")}</b>
    <div class="muted small">${esc(x.final.why || "")}</div>
    <span class="apb"><button class="btn small" onclick="approveIt('${x.id}', true)">✓</button><button class="btn small" onclick="approveIt('${x.id}', false)">✗</button></span></div>`).join("")
    || '<span class="muted small">Zatím nic ke schválení – vznikne při dalším „Náhled znovu“.</span>';
}
async function approveIt(id, ok) {
  try { P = await api(`/api/p/${PID}/approve`, {id, ok}); } catch (e) { return; }
  renderApprove(); drawTimeline(); if (!ok) toast("Vyhozeno ze střihu – program si to pamatuje");
}
async function finalApproved() {
  const ap = P.approvals || {}, wait = apItems.filter(x => !(x.id in ap)).length;
  if (wait && !confirm(`${wait} položek jsi ještě neprošel. Vyrenderovat finál i tak (nechají se, jak jsou)?`)) return;
  askNotify(); $("#log").innerHTML = ""; videoWhich = "output";
  P = await api(`/api/p/${PID}/edit`, {preview: false, manual: true}); show("work");
}
async function sendFeedback(verdict) {
  const text = $("#fbText").value.trim();
  if (verdict === "trash" && !text && !confirm("Trash bez poznámky? Program se pak nemá z čeho učit – napiš čas + co bylo špatně.")) return;
  try { P = await api(`/api/p/${PID}/feedback`, {verdict, text, video: videoWhich}); } catch (e) { return; }
  $("#fbText").value = ""; renderReview(); const l = (P.feedback.at(-1) || {}).learned; toast(l && l.length ? "Naučeno: " + l.join(" · ") : "Uloženo");
}
function drawTimeline() {
  const tl = P.timeline, cv = $("#tl");
  if (!tl) return;
  const dpr = devicePixelRatio || 1, Wd = cv.clientWidth, Hd = 150;
  cv.width = Wd * dpr; cv.height = Hd * dpr;
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, Wd, Hd);
  const T = tl.frames / 30, x = t => 8 + (Wd - 16) * t / T;
  const rows = {clips: 12, fx: 46, text: 72, pics: 92, sfx: 112, music: 132};
  g.font = "10px Consolas"; g.fillStyle = "#8d8daa";
  for (const c of tl.clips) {
    const a = c.start / 30, b = a + c.frames / 30;
    g.fillStyle = COLORS[c.kind] || "#8b5cff"; g.globalAlpha = c.jump ? .55 : .85;
    g.fillRect(x(a), rows.clips, Math.max(1, x(b) - x(a) - 1), 26);
    g.globalAlpha = 1;
    for (const p of c.motion.punch || []) { g.fillStyle = "#ff2d8b"; g.fillRect(x(a + p.t), rows.fx, 2, 18); }
    for (const s of c.motion.shake || []) { g.fillStyle = "#ffc23d"; g.fillRect(x(a + s.t), rows.fx + 4, 2, 10); }
    if (c.motion.trans) { g.fillStyle = "#fff"; g.fillRect(x(a), rows.fx, 3, 18); }
  }
  for (const t of tl.text) { g.fillStyle = "#e8f1ff"; g.globalAlpha = .7; g.fillRect(x(t.s), rows.text, Math.max(2, x(t.e) - x(t.s)), 12); }
  g.globalAlpha = 1;
  for (const o of tl.overlays) { g.fillStyle = o.kind === "meme" ? "#ff8a3d" : "#2ee59d"; g.fillRect(x(o.t0), rows.pics, Math.max(3, x(o.t1) - x(o.t0)), 12); }
  for (const s of tl.sfx) { g.fillStyle = "#20e3ff"; g.fillRect(x(s.t), rows.sfx, 2, 12); }
  for (const m of tl.music) { g.fillStyle = "#8b5cff"; g.globalAlpha = .35; g.fillRect(x(m.start), rows.music, x(m.end) - x(m.start) - 2, 12); g.globalAlpha = 1; g.fillStyle = "#cbb8ff"; g.fillText(m.mood, x(m.start) + 4, rows.music + 10); }
  const v = $("#video");
  if (v.duration && videoWhich === "output") { g.fillStyle = "#fff"; g.fillRect(x(v.currentTime), 0, 2, Hd); }
  $("#legend").innerHTML = [["#8b5cff", "řeč"], ["#20e3ff", "akce"], ["#2ee59d", "zpomalení"], ["#ff8a3d", "replay / meme"], ["#ffc23d", "teaser / otřes"], ["#ff2d8b", "punch zoom"], ["#e8f1ff", "text"]]
    .map(([c, n]) => `<span><i style="background:${c}"></i>${n}</span>`).join("") +
    `<span>· ${tl.clips.length} záběrů · ${tl.sfx.length} zvuků · ${tl.overlays.length} obrázků · ${fmt(T)}</span>`;
}
$("#tl").addEventListener("click", e => {
  if (!P || !P.timeline) return;
  const r = e.target.getBoundingClientRect(), T = P.timeline.frames / 30;
  const t = Math.max(0, (e.clientX - r.left - 8) / (r.width - 16) * T);
  const v = $("#video"); v.currentTime = t; v.play();
});
$("#video").addEventListener("timeupdate", () => P && P.timeline && drawTimeline());
async function makeShorts() {
  if (P.shorts && P.shorts.length && !confirm("Klipy už existují. Udělat je znovu?")) return;
  askNotify(); $("#log").innerHTML = "";
  P = await api(`/api/p/${PID}/shorts`, {}); show("work");
}
async function toDavinci() {
  if (!P.timeline) return toast("Nejdřív nech video sestříhat.");
  if (!confirm("Vyrenderuje se čisté video (bez memů, zvuků a hudby, asi jako finál) a projekt pro DaVinci Resolve. Pokračovat?")) return;
  askNotify(); $("#log").innerHTML = ""; P = await api(`/api/p/${PID}/davinci`, {}); show("work");
}
async function makeThumbs() { askNotify(); $("#log").innerHTML = ""; P = await api(`/api/p/${PID}/thumbs`, {}); show("work"); }
async function exportVideo() {
  toast("Vyber složku pro export…");
  const r = await api(`/api/p/${PID}/export`, {});
  if (r.ok) toast("Uloženo: " + r.path);
}
function copyYT() { navigator.clipboard.writeText(P.youtube || ""); toast("Zkopírováno"); }

/* ---------------- boot ---------------- */
(async () => {
  META = await api("/api/settings");
  setupStyle = META.settings.style;
  if (location.hash.length > 1) openProject(location.hash.slice(1)).catch(() => show("home"));
  else show("home");
})();
window.addEventListener("hashchange", () => { const h = location.hash.slice(1); if (h && h !== PID) openProject(h); else if (!h) show("home"); });

/* ---------------- STŘIŽNA: the user's own edit ---------------- */
let sv0 = 0, sIn = null, sOut = null, sSel = null, sHits = [], sDrag = null;
const TRACKS = [["clips", "Záběry"], ["overlays", "Memy / foto"], ["fx", "Efekty / text"], ["sfx", "Zvuky"], ["music", "Hudba"]];
function studioItems() {
  const tl = P.timeline || {clips: [], overlays: [], sfx: [], music: [], text: [], looks: []}, F = 30;
  return {
    clips: tl.clips.map((c, i) => ({i, t0: c.start / F, t1: (c.start + c.frames) / F, label: (c.shot ? {cam: "kamera", pip: "hra+kamera", game: "hra"}[c.shot] + " · " : "") + c.kind, color: COLORS[c.kind] || "#888"})),
    overlays: tl.overlays.map((o, i) => ({i, track: "overlays", t0: o.t0, t1: o.t1, label: o.title, color: o.kind === "person" ? "#20e3ff" : "#ff2d8b"})),
    fx: [...(tl.looks || []).map((o, i) => ({i, track: "looks", t0: o.t0, t1: o.t1, label: {gray: "WASTED (šedá)", boom: "BOOM zoom"}[o.type] || o.type, color: "#ffc23d"})),
         ...tl.text.map((x, i) => ({i, track: "text", t0: x.s, t1: x.e, label: "Text: " + x.text, color: "#2ee59d"}))],
    sfx: tl.sfx.map((e, i) => ({i, track: "sfx", t0: e.t, t1: e.t + Math.min(e.dur || 0.7, 3), label: e.name + " (" + (e.why || e.kind) + ")", color: "#8b5cff"})),
    music: tl.music.map((m, i) => ({i, track: "music", t0: m.start, t1: m.end, label: m.name + " · " + m.mood, color: "#3d7bff"})),
  };
}
function openStudio() {
  if (!P.timeline) return toast("Nejdřív nech video sestříhat.");
  show("studio");
  const v = $("#svideo"), file = P.output || P.preview;
  const src = file ? `/files/${PID}/${file}?v=${Math.round(P.rendered || 0)}` : "";
  if (v.dataset.src !== src) { v.src = src; v.dataset.src = src; }
  v.ontimeupdate = () => { const vl = +$("#zoom").value; if (v.currentTime < sv0 || v.currentTime > sv0 + vl) sv0 = Math.max(0, v.currentTime - vl * 0.2); drawStudio(); };
  sSel = null; renderStudio(); renderBin();
}
function renderStudio() {
  $("#resetBtn").disabled = !P.has_auto;
  $("#dirty").textContent = P.manual ? `${P.manual} ručních úprav – přehrávač ukazuje video před nimi, dokud nedáš render.` : "";
  $("#range").textContent = sIn != null || sOut != null ? `výřez ${sIn != null ? fmt(sIn) : "?"} – ${sOut != null ? fmt(sOut) : "?"}` : "";
  $("#cutBtn").disabled = !(sIn != null && sOut != null && sOut > sIn);
  const it = sSel;
  $("#sel").innerHTML = !it ? '<span class="muted">Nic není vybráno – klikni na položku na časové ose.</span>'
    : `<b>${esc(it.label)}</b><span class="muted">${fmt(it.t0)} – ${fmt(it.t1)}</span><div class="sp"></div>` +
      (it.track ? `<button class="btn" onclick="delSel()">✕ Smazat</button>` : `<button class="btn" onclick="sIn=${it.t0};sOut=${it.t1};cutRange()">✂ Vystřihnout tento záběr</button>`)
      + trimPanel(it);
  drawStudio();
}
function drawStudio() {
  const cv = $("#stl"); if (!cv || !$("#s-studio").classList.contains("on")) return;
  const W = cv.width = cv.clientWidth * devicePixelRatio, H = cv.height = 190 * devicePixelRatio, k = devicePixelRatio;
  const g = cv.getContext("2d"), L = 110 * k, vl = +$("#zoom").value, X = t => L + (t - sv0) / vl * (W - L), rh = 34 * k;
  g.clearRect(0, 0, W, H); g.font = `${11 * k}px Segoe UI`; sHits = [];
  const items = studioItems();
  TRACKS.forEach(([key, name], r) => {
    const y = r * rh + 8 * k;
    g.fillStyle = "#8d8daa"; g.fillText(name, 8 * k, y + rh / 2);
    items[key].forEach(it => {
      if (it.t1 < sv0 || it.t0 > sv0 + vl) return;
      const x0 = Math.max(L, X(it.t0)), x1 = Math.max(x0 + 3 * k, X(it.t1));
      g.fillStyle = it.color; g.globalAlpha = sSel && sSel.track === it.track && sSel.i === it.i && sSel.t0 === it.t0 ? 1 : 0.55;
      g.fillRect(x0, y + 3 * k, x1 - x0 - k, rh - 10 * k); g.globalAlpha = 1;
      if (x1 - x0 > 50 * k) { g.fillStyle = "#07070c"; g.fillText(it.label.slice(0, Math.floor((x1 - x0) / (6.5 * k))), x0 + 4 * k, y + rh / 2 + 2 * k); }
      it.row = r; sHits.push([x0, y, x1, y + rh, it]);
      const sel = sSel && sSel.track === it.track && sSel.i === it.i && Math.abs(sSel.t0 - it.t0) < 1e-6;
      if (sel || x1 - x0 > 24 * k) {                 // trim handles (bright on the selected item)
        g.fillStyle = sel ? "#fff" : "rgba(255,255,255,.35)";
        g.fillRect(x0, y + 3 * k, 3 * k, rh - 10 * k); g.fillRect(x1 - 4 * k, y + 3 * k, 3 * k, rh - 10 * k);
      }
    });
  });
  if (sDrag) {                                  // the item being dragged, at its new place
    const y = sDrag.row * rh + 8 * k; g.strokeStyle = "#fff"; g.lineWidth = 2 * k;
    g.fillStyle = "#fff"; g.fillText(`${fmt(sDrag.t0)} – ${fmt(sDrag.t1)} (${(sDrag.t1 - sDrag.t0).toFixed(1)} s)`, X(sDrag.t0), y);
    g.strokeRect(X(sDrag.t0), y + 3 * k, Math.max(3 * k, X(sDrag.t1) - X(sDrag.t0)), rh - 10 * k);
  }
  if (sIn != null) { g.fillStyle = "rgba(255,77,94,.25)"; g.fillRect(X(sIn), 0, (sOut != null ? X(sOut) : X(sIn) + 2 * k) - X(sIn), H); }
  const t = $("#svideo").currentTime || 0;
  g.fillStyle = "#fff"; g.fillRect(X(t), 0, 2 * k, H);
  g.fillStyle = "#8d8daa"; g.fillText(fmt(sv0), L, H - 4 * k); g.fillText(fmt(sv0 + vl), W - 40 * k, H - 4 * k);
}
function studioWheel(e) { e.preventDefault(); const vl = +$("#zoom").value; sv0 = Math.max(0, sv0 + Math.sign(e.deltaY || e.deltaX) * vl * 0.15); drawStudio(); }
function markIn() { sIn = $("#svideo").currentTime; if (sOut != null && sOut <= sIn) sOut = null; renderStudio(); }
function markOut() { sOut = $("#svideo").currentTime; if (sIn != null && sOut <= sIn) sIn = null; renderStudio(); }
async function studioOp(op) {
  try { P = await api(`/api/p/${PID}/manual`, op); } catch (e) { return; }
  sSel = null; renderStudio(); toast({reset: "Vrácen automatický střih", undo: "Vráceno o krok zpět", add: "Vloženo – projeví se po renderu", move: "Posunuto",
         media_add: "Přidáno do Médií", media_del: "Odebráno z Médií"}[op.op] || "Upraveno – projeví se po renderu");
  if (op.op && op.op.startsWith("media")) renderBin();
}
async function delSel() { if (sSel && sSel.track) await studioOp({op: "del", track: sSel.track, i: sSel.i}); }
async function cutRange() {
  if (!(sIn != null && sOut != null && sOut > sIn)) return;
  const a = sIn, b = sOut; sIn = sOut = null;
  await studioOp({op: "cut", a, b});
}
async function studioRender(preview) {
  askNotify(); $("#log").innerHTML = "";
  videoWhich = preview ? "preview" : "output";
  P = await api(`/api/p/${PID}/edit`, {preview, manual: true});
  show("work");
}
document.addEventListener("keydown", e => {
  if (!$("#s-studio") || !$("#s-studio").classList.contains("on") || /INPUT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z")) { e.preventDefault(); studioOp({op: "undo"}); return; }
  if (e.key === "Delete") delSel();
  if (e.key === "i" || e.key === "I") markIn();
  if (e.key === "o" || e.key === "O") markOut();
});
window.addEventListener("load", () => {
  const cv = $("#stl"); if (!cv) return;
  cv.addEventListener("wheel", studioWheel, {passive: false});
  cv.onpointerdown = studioDown;
  cv.addEventListener("pointermove", studioHover);
  cv.ondragover = e => { e.preventDefault(); cv.classList.add("drop"); };
  cv.ondragleave = () => cv.classList.remove("drop");
  cv.ondrop = studioDrop;
});
window.addEventListener("resize", drawStudio);


/* ---- mouse on the timeline: click = select + seek, drag an item = move it ---- */
function studioPos(e) {
  const cv = $("#stl"), r = cv.getBoundingClientRect(), k = devicePixelRatio;
  const x = (e.clientX - r.left) * k, y = (e.clientY - r.top) * k, L = 110 * k, vl = +$("#zoom").value;
  return {x, y, k, t: sv0 + (x - L) / (cv.width - L) * vl, row: Math.floor((y - 8 * k) / (34 * k)), L};
}
function studioHit(p) { return sHits.find(([a, b, c, d]) => p.x >= a && p.x <= c && p.y >= b && p.y <= d); }
function studioEdge(h, p) {                         // "L" / "R" when the pointer is on a trim handle
  if (!h) return null;
  const w = Math.min(9 * p.k, (h[2] - h[0]) / 3);
  return p.x <= h[0] + w ? "L" : p.x >= h[2] - w ? "R" : null;
}
function studioHover(e) {
  const cv = $("#stl"); if (cv.onpointerup) return;
  const p = studioPos(e), h = studioHit(p), edge = studioEdge(h, p);
  cv.style.cursor = edge ? "ew-resize" : h && h[4].track ? "grab" : "pointer";
}
function studioDown(e) {
  const p0 = studioPos(e), cv = $("#stl"), h = studioHit(p0);
  if (!h) { if (p0.x > p0.L) { sSel = null; $("#svideo").currentTime = Math.max(0, p0.t); renderStudio(); } return; }
  const it = h[4], edge = studioEdge(h, p0), o0 = it.t0, o1 = it.t1;
  let moved = false;
  cv.setPointerCapture(e.pointerId);
  cv.onpointermove = m => {
    const p = studioPos(m), dt = p.t - p0.t;
    if (!moved && Math.abs(p.x - p0.x) < 5 * p.k) return;
    moved = true;
    if (edge === "L") it.t0 = Math.max(0, Math.min(o1 - 0.3, o0 + dt));
    else if (edge === "R") it.t1 = Math.max(o0 + 0.3, o1 + dt);
    else if (it.track) { it.t0 = Math.max(0, o0 + dt); it.t1 = it.t0 + (o1 - o0); }
    else return;                                    // shots are not moved, only trimmed
    sDrag = it; drawStudio();
  };
  cv.onpointerup = async () => {
    cv.onpointermove = cv.onpointerup = null; sDrag = null;
    if (!moved) { sSel = it; $("#svideo").currentTime = it.t0; renderStudio(); return; }
    if (!it.track) {                                // a shot: trimming = cutting out what is no longer in it
      if (edge === "L" && it.t0 > o0) await studioOp({op: "cut", a: o0, b: it.t0});
      else if (edge === "R" && it.t1 < o1) await studioOp({op: "cut", a: it.t1, b: o1});
      else { toast("Záběr jde jen zkrátit"); drawStudio(); }
      return;
    }
    if (edge) await studioOp({op: "span", track: it.track, i: it.i, t0: +it.t0.toFixed(3), t1: +it.t1.toFixed(3)});
    else await studioOp({op: "move", track: it.track, i: it.i, t: +it.t0.toFixed(3)});
    const n = studioItems()[{looks: "fx", text: "fx"}[it.track] || it.track].find(x => x.track === it.track && x.i === it.i);
    if (n) { sSel = n; renderStudio(); }
  };
}
/* ---- media bin: the user's own files (and anything from the asset pack) ---- */
let binTab = "mine";
function binItems() {
  if (binTab === "mine") return (P.media || []).map((m, i) => ({...m, i, mine: true}));
  const a = P.assets || {};
  return [...(a.images || []).map(x => ({...x, type: "image"})), ...(a.videos || []).map(x => ({...x, type: "video"})),
          ...(a.sfx || []).map(x => ({...x, type: "audio"})), ...(a.music || []).map(x => ({...x, type: "audio", music: true}))];
}
function renderBin() {
  if (!$("#binList")) return;
  $("#binTab").innerHTML = [["mine", `Moje (${(P.media || []).length})`], ["pack", "Asset pack"]].map(([k, t]) =>
    `<button class="${k === binTab ? "on" : ""}" onclick="binTab='${k}';renderBin()">${t}</button>`).join("");
  const q = ($("#binQ").value || "").toLowerCase();
  const xs = binItems().filter(x => !q || x.name.toLowerCase().includes(q)).slice(0, 150);
  $("#binList").innerHTML = xs.map(x => {
    const th = x.mine && x.type === "image" ? `style="background-image:url(/media/${PID}/${x.i})"` : x.thumb ? `style="background-image:url(/files/${PID}/${x.thumb})"` : "";
    const icon = x.type === "audio" ? (x.music ? "🎵" : "🔊") : x.type === "video" && !x.thumb ? "🎬" : x.type === "image" && !x.mine ? "🖼" : "";
    return `<div class="mi" draggable="true" title="${esc(x.path)}" ondragstart='binDrag(event, ${jsAttr(x.path)}, "${x.type}")'
      ondblclick='binPlace(${jsAttr(x.path)}, "${x.type}", null)'>
      <div class="th" ${th}>${icon}</div><div class="nm">${esc(x.name)}${x.dur ? ` · ${x.dur.toFixed(1)} s` : ""}</div>
      ${x.mine ? `<span class="x" onclick="event.stopPropagation();studioOp({op:'media_del', i:${x.i}})">✕</span>`
               : `<span class="x" title="Přidat do Moje" onclick='event.stopPropagation();studioOp({op:"media_add", paths:[${jsAttr(x.path)}]})'>＋</span>`}</div>`;
  }).join("") || `<span class="muted small">${binTab === "mine" ? "Zatím nic – dej „+ Importovat…“ nebo vezmi něco z Asset packu." : "Nic nenalezeno."}</span>`;
}
async function importMedia() {
  toast("Otevírám výběr…");
  const r = await api("/api/pick?kind=media");
  if (r.paths && r.paths.length) { binTab = "mine"; await studioOp({op: "media_add", paths: r.paths}); }
}
function binDrag(e, path, type) { e.dataTransfer.setData("text/plain", JSON.stringify({path, type})); }
async function studioDrop(e) {
  e.preventDefault(); $("#stl").classList.remove("drop");
  let d; try { d = JSON.parse(e.dataTransfer.getData("text/plain")); } catch (x) { return; }
  const p = studioPos(e);
  await binPlace(d.path, d.type, Math.max(0, p.t), (TRACKS[p.row] || [])[0]);
}
async function binPlace(path, type, t, row) {
  // where it goes: the row it was dropped on decides (music / sounds); pictures and videos are memes
  const kind = type === "audio" ? (row === "music" || (row !== "sfx" && /hudba|music|song/i.test(path)) ? "music" : "sfx") : "meme";
  await studioOp({op: "add", kind, path, t: t ?? ($("#svideo").currentTime || 0)});
}

/* ---- which part of a meme video / sound / song is used, and how long a picture stays ---- */
function rawSel(it) { return it && it.track && (P.timeline[it.track] || [])[it.i]; }
function trimPanel(it) {
  const x = rawSel(it); if (!x) return "";
  const dur = (it.t1 - it.t0).toFixed(2);
  const media = it.track === "sfx" || it.track === "music" || x.kind === "vmeme";
  const off = it.track === "music" ? x.offset || 0 : x.off || 0;
  if (!media) return `<div class="trim"><label>Délka (s)</label><input id="trDur" type="number" step="0.1" min="0.3" value="${dur}" style="width:90px">
    <button class="btn" onclick="applyTrim()">Použít</button></div>`;
  const tag = x.kind === "vmeme" ? "video" : "audio";
  return `<div class="trim">
    <${tag} id="trPlay" src="/src/${PID}?p=${encodeURIComponent(x.path)}" controls preload="metadata"></${tag}>
    <div class="row"><button class="btn small" onclick="trFrom()">Od tady</button><button class="btn small" onclick="trTo()">Do tady</button>
      <button class="btn small" onclick="trPreview()">▶ Přehrát výběr</button></div>
    <div class="row"><label>Od (s v souboru)</label><input id="trOff" type="number" step="0.1" min="0" value="${(+off).toFixed(2)}" style="width:80px">
      <label>Délka (s)</label><input id="trDur" type="number" step="0.1" min="0.3" value="${it.track === "sfx" ? (x.dur || dur) : dur}" style="width:80px">
      <button class="btn primary" onclick="applyTrim()">Použít</button></div></div>`;
}
function trFrom() { const v = $("#trPlay"); $("#trOff").value = v.currentTime.toFixed(2); }
function trTo() { const v = $("#trPlay"), o = +$("#trOff").value || 0; if (v.currentTime > o) $("#trDur").value = (v.currentTime - o).toFixed(2); }
function trPreview() {
  const v = $("#trPlay"), o = +$("#trOff").value || 0, d = +$("#trDur").value || 1;
  v.currentTime = o; v.play(); clearTimeout(v._t); v._t = setTimeout(() => v.pause(), d * 1000);
}
async function applyTrim() {
  const it = sSel; if (!it) return;
  const op = {op: "trim", track: it.track, i: it.i, dur: +$("#trDur").value};
  if ($("#trOff")) op.off = +$("#trOff").value;
  const keep = {track: it.track, i: it.i};
  await studioOp(op);
  const n = studioItems()[{looks: "fx", text: "fx"}[keep.track] || keep.track].find(x => x.track === keep.track && x.i === keep.i);
  if (n) { sSel = n; renderStudio(); }
}
