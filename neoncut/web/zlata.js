"use strict";
// Zlatá sada – rating page. Everything from the server (transcripts, names) is shown with textContent.
const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const api = async (path, body) => {
  const r = await fetch(path, body ? {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)} : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ("chyba " + r.status));
  return j;
};
const mmss = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
let S, M, L, rep = false, steps = [], focus = 0, off = 0, anchor = 0, skipped = [], view = "rate", revealed = false;

// ------------------------------------------------------------ steps of one label
function defs() {
  return [
    {key: "deje", title: "Co se v situaci skutečně děje", type: "multi", list: S.DEJE, text: "jine"},
    {key: "emoce", title: "Emoce lidí VE VIDEU (víc najednou, 2× klik = silná)", type: "int", list: S.EMOCE},
    {key: "vyklad", title: "Výklad a kontext (1× = nejpravděpodobnější, 2× = taky možné)", type: "interp", list: S.VYKLAD,
     flags: [["kontext_pred", "divák potřebuje scénu před"], ["odkaz", "odkaz na dřívější vtip / situaci"]]},
    {key: "divak", title: "– ne hráč: co má divák po střihu cítit (2× = silně)", type: "int", list: S.DIVAK, viewer: true},
    {key: "potencial", title: "Potenciál pro střih · role", type: "pot", list: ["0 vyhodit", "1 výplň", "2 dobré", "3 highlight"], roles: S.ROLE},
    {key: "zasah", title: "Zásah: 1× ★ nejlepší · 2× ✓ stejně dobrá alternativa · 3× ~ slabší · 4× ✗ chyba", type: "zasah", list: S.ZASAH},
    {key: "proc", title: "Proč je tenhle zásah vhodný", type: "multi", list: S.PROC, text: "poznamka"},
    {key: "nic", title: "Nedělat nic by tu bylo", type: "single", list: S.NIC},
    {key: "rozsah", title: "Tohle rozhodnutí je… (obecné = udělal by to každý dobrý střihač)", type: "single", list: S.ROZSAH, top: true},
    {key: "skupina_oprava", title: "Skupina momentu – oprav, když nesedí", type: "single", list: S.SKUPINY, top: true},
  ];
}
const ZSTATE = ["", "best", "ok", "slabsi", "bad"], ZMARK = {best: "★", ok: "✓", slabsi: "~", bad: "✗"};
function blank() {
  return {deje: {volby: [], jine: ""}, emoce: {volby: {}}, vyklad: {vyklady: {}, kontext_pred: false, odkaz: false},
          divak: {volby: {}}, potencial: {hodnota: null, role: null}, zasah: {volby: {}}, proc: {volby: [], poznamka: ""},
          nic: {hodnota: null}, rozsah: "nevím", skupina_oprava: null, kontext: {siroky: false}};
}

function chip(text, cls, key, onclick) {
  const c = el("span", "ch " + (cls || ""));
  c.append(text);
  if (key) c.append(" ", el("kbd", "", key));
  c.onclick = onclick;
  return c;
}

function draw() {
  const f = $("#form");
  f.textContent = "";
  if (rep) f.append(el("div", "err", "Opakované hodnocení naslepo – kontrola, jak se shoduješ sám se sebou. Hodnoť znovu, bez vzpomínání."));
  steps.forEach((d, i) => {
    const row = el("div", "st" + (i === focus ? " focus" : "") + (d.viewer ? " viewer" : ""));
    row.onclick = () => { focus = i; draw(); };
    row.append(el("span", "n", String(i + 1)));
    const body = el("div");
    const lb = el("p", "lb");
    if (d.viewer) lb.append(el("em", "", "DIVÁK "));
    lb.append(d.title);
    body.append(lb);
    const v = d.top ? null : L[d.key];
    d.list.forEach((name, j) => {
      const key = i === focus && j < 10 ? String((j + 1) % 10) : "";
      let cls = "", label = name;
      if (d.type === "multi") cls = v.volby.includes(name) ? "s1" : "";
      if (d.type === "int") cls = v.volby[name] ? "s" + v.volby[name] : "", label = name + (v.volby[name] === 2 ? " ●●" : "");
      if (d.type === "interp") cls = v.vyklady[name] || "", label = name + (v.vyklady[name] === "best" ? " ★" : v.vyklady[name] === "ok" ? " (taky)" : "");
      if (d.type === "zasah") cls = v.volby[name] || "", label = name + (ZMARK[v.volby[name]] ? " " + ZMARK[v.volby[name]] : "");
      if (d.type === "pot") cls = v.hodnota === j ? "s1" : "";
      if (d.type === "single") cls = (d.top ? L[d.key] : v.hodnota) === name ? "s1" : "";
      body.append(chip(label, cls, key, e => { e.stopPropagation(); focus = i; pick(d, name, j); }));
    });
    if (d.flags) {
      body.append(el("br"));
      d.flags.forEach(([k, t]) => body.append(chip(t, v[k] ? "s1" : "", "", e => { e.stopPropagation(); v[k] = !v[k]; draw(); })));
    }
    if (d.roles) {
      body.append(el("br"));
      d.roles.forEach(r => body.append(chip("role: " + r, v.role === r ? "s1" : "", "", e => { e.stopPropagation(); v.role = v.role === r ? null : r; draw(); })));
    }
    if (d.text) {
      const t = el("input");
      t.placeholder = d.text === "jine" ? "jiné – krátce (volitelné)" : "poznámka (volitelná)";
      t.value = v[d.text];
      t.setAttribute("data-share-edit", "zlata-" + d.key);
      t.oninput = () => { v[d.text] = t.value; };
      t.onkeydown = e => e.stopPropagation();
      t.style.cssText = "width:100%;margin-top:4px;padding:6px 10px";
      body.append(t);
    }
    row.append(body);
    if (!d.top) {
      const u = el("span", "un" + (v.jistota === "nejisté" ? " nej" : ""), v.jistota === "nejisté" ? "nejisté" : "jisté");
      u.title = "N = přepnout jistotu";
      u.onclick = e => { e.stopPropagation(); v.jistota = v.jistota === "nejisté" ? "jisté" : "nejisté"; draw(); };
      row.append(u);
    } else row.append(el("span"));
    f.append(row);
  });
  const end = el("div", "row end");
  end.append(el("div", "err", ""), el("div", "sp"));
  const sk = el("button", "btn", "Přeskočit (S)"); sk.onclick = skip;
  const sv = el("button", "btn primary", "Uložit a ukázat odpověď programu (Enter)"); sv.onclick = save;
  end.append(sk, sv);
  f.append(end);
  const row = f.querySelectorAll(".st")[focus];
  if (row) row.scrollIntoView({block: "nearest"});
}

function pick(d, name, j) {
  const v = d.top ? null : L[d.key];
  if (d.type === "multi") v.volby = v.volby.includes(name) ? v.volby.filter(x => x !== name) : [...v.volby, name];
  if (d.type === "int") { const n = ((v.volby[name] || 0) + 1) % 3; if (n) v.volby[name] = n; else delete v.volby[name]; }
  if (d.type === "interp") { const n = {undefined: "best", best: "ok", ok: undefined}[v.vyklady[name]]; if (n) v.vyklady[name] = n; else delete v.vyklady[name]; }
  if (d.type === "zasah") { const n = ZSTATE[(ZSTATE.indexOf(v.volby[name] || "") + 1) % ZSTATE.length]; if (n) v.volby[name] = n; else delete v.volby[name]; }
  if (d.type === "pot") v.hodnota = v.hodnota === j ? null : j;
  if (d.type === "single") { if (d.top) L[d.key] = L[d.key] === name ? null : name; else v.hodnota = v.hodnota === name ? null : name; }
  draw();
}

function kroky() {
  const k = JSON.parse(JSON.stringify(L));
  if (!k.skupina_oprava) delete k.skupina_oprava;
  return k;
}

function check(k) {          // same rules as the server (zlata.zkontroluj) – the server decides, this only saves a round trip
  if (!k.deje.volby.length && !k.deje.jine) return [0, "1. Co se děje: vyber aspoň jednu možnost"];
  if (!Object.values(k.zasah.volby).includes("best")) return [5, "6. Zásah: označ nejlepší zásah (klidně „nic“)"];
  if (k.potencial.hodnota == null) return [4, "5. Potenciál: vyber 0–3"];
  if (!k.nic.hodnota) return [7, "8. Kdy nic: vyber jednu možnost"];
  return null;
}

// ------------------------------------------------------------ the moment
async function load() {
  revealed = false;
  $("#reveal").classList.add("hidden");
  const j = await api("/api/zlata/dalsi?vynech=" + encodeURIComponent(skipped.join(",")));
  await status();
  if (j.hotovo) {
    $("#mInfo").textContent = "Všechny momenty jsou ohodnocené. Díky!";
    $("#form").textContent = "";
    return;
  }
  M = j.moment; rep = j.opakovani; L = blank(); focus = 0;
  $("#mInfo").textContent = `${M.nazev} · ${mmss(M.t)} · skupina: ${M.skupina} (${M.zdroj})`;
  $("#mPart").textContent = M.cast === "test" ? "🔒 testovací · naslepo" : "vývojový (smí se z něj učit)";
  const v = $("#vid");
  if (M.klip) { v.src = M.klip; off = M.klip_od; } else if (M.zdroj_url) { v.src = M.zdroj_url; off = 0; } else { v.removeAttribute("src"); }
  anchor = M.t;
  v.onloadedmetadata = () => { v.currentTime = Math.max(0, anchor - 10 - off); bar(); v.play().catch(() => {}); };
  text();
  draw();
}

function bar() {
  const v = $("#vid"), dur = v.duration || 60;
  $("#barMark").style.left = (100 * (anchor - off) / dur) + "%";
  const sc = M.scena;
  if (sc) {
    const a = Math.max(0, sc.s - off), b = Math.min(dur, sc.e - off);
    $("#barScene").style.left = (100 * a / dur) + "%";
    $("#barScene").style.width = Math.max(0, 100 * (b - a) / dur) + "%";
    $("#barScene").title = "scéna podle programu";
  }
}

function text() {
  const put = (box, rows, hi) => {
    box.textContent = "";
    rows.forEach(([t, s]) => {
      const line = el("div");
      line.append(el("span", "mute", mmss(t) + "  "));
      line.append(el("span", hi && Math.abs(t - anchor) <= 4 ? "now" : "", s));
      box.append(line);
    });
  };
  put($("#txBefore"), M.prepis_pred || [], false);
  put($("#tx"), M.prepis || [], true);
}

const seekSrc = t => { const v = $("#vid"); v.currentTime = Math.max(0, t - off); v.play().catch(() => {}); };
function wide() {
  if (!M.zdroj_url) return;
  const v = $("#vid"), start = Math.max(0, Math.min(M.scena ? M.scena.s - 30 : M.t - 120, M.t - 90));
  L.kontext.siroky = true;
  if (off !== 0 || !v.src.includes("/zdroj/")) { v.src = M.zdroj_url; off = 0; v.onloadedmetadata = () => { bar(); seekSrc(start); }; }
  else seekSrc(start);
}
async function addMoment() {
  const t = off + $("#vid").currentTime;
  const g = prompt("Přidat moment v " + mmss(t) + ". Skupina (číslo):\n" + S.SKUPINY.map((x, i) => (i + 1) + " " + x).join("\n"), "1");
  if (g === null) return;
  const proc = prompt("Proč (krátce, volitelné):", "") || "";
  try {
    const r = await api("/api/zlata/moment", {projekt: M.projekt, take: M.take, t, skupina: S.SKUPINY[(+g || 1) - 1], proc});
    alert("Přidáno: " + r.moment.id + (r.pozn ? "\n" + r.pozn : ""));
  } catch (e) { alert(e.message); }
}

async function save() {
  if (revealed) return load();
  const k = kroky(), bad = check(k), err = $("#form .err");
  if (bad) { focus = bad[0]; draw(); $("#form .err").textContent = bad[1]; return; }
  try {
    const r = await api("/api/zlata/stitek", {moment: M.id, kroky: k, opakovani: rep});
    reveal(k, r);
    status();
  } catch (e) { (err || $("#form .err")).textContent = e.message; }
}

function skip() { skipped.push(M.id); load(); }

function reveal(k, r) {
  revealed = true;
  const p = r.program, box = $("#reveal");
  box.classList.remove("hidden");
  box.textContent = "";
  box.append(el("h3", "", "Odpověď programu (uložená až po tvém hodnocení)"));
  const tb = el("table");
  const fmt = x => x == null ? "neumí (zatím)" : Array.isArray(x) ? (x.length ? x.join(", ") : "—") : typeof x === "boolean" ? (x ? "ano" : "ne") : String(x);
  const mine = {deje: [...k.deje.volby, k.deje.jine].filter(Boolean).join(", "), emoce: Object.keys(k.emoce.volby).join(", "),
                vyklad: Object.entries(k.vyklad.vyklady).map(([a, s]) => a + (s === "best" ? " ★" : "")).join(", "),
                divak: Object.keys(k.divak.volby).join(", "), potencial: k.potencial.hodnota,
                zasah: Object.entries(k.zasah.volby).map(([a, s]) => a + " " + ZMARK[s]).join(", "), nic: k.nic.hodnota};
  [["Co se děje", "deje"], ["Emoce ve videu", "emoce"], ["Výklad", "vyklad"], ["Potřebuje kontext", "kontext_pred"],
   ["Divák má cítit", "divak"], ["Potenciál", "potencial"], ["Zásah", "zasah"], ["Nic", "nic"]].forEach(([t, key]) => {
    const tr = el("tr");
    tr.append(el("td", "", t), el("td", "", key === "kontext_pred" ? (k.vyklad.kontext_pred ? "ano" : "ne") : (mine[key] === "" ? "—" : String(mine[key] ?? "—"))),
              el("td", p[key] == null ? "mute" : "", "program: " + (key === "deje" && p.deje == null ? "žádnou událost nepoznal" : fmt(key === "nic" && p.nic != null ? (p.nic ? "nic" : "něco udělal") : p[key]))));
    tb.append(tr);
  });
  box.append(tb);
  if (r.neoznacene.length) {
    box.append(el("p", "lb", "Program zvolil něco, co jsi neoznačil. Je to… (ukládá se zvlášť jako „doplněno po odhalení“)"));
    const vol = {};
    r.neoznacene.forEach(a => {
      const row = el("div", "row");
      row.append(el("b", "", a + ": "));
      [["ok", "✓ legitimní alternativa"], ["slabsi", "~ slabší"], ["bad", "✗ chyba"]].forEach(([s, t]) =>
        row.append(chip(t, "", "", async ev => {
          vol[a] = s;
          [...row.querySelectorAll(".ch")].forEach(c => c.className = "ch");
          ev.currentTarget.className = "ch " + s;
          await api("/api/zlata/po_odhaleni", {moment: M.id, volby: vol}).catch(e => alert(e.message));
        })));
      box.append(row);
    });
  }
  const nx = el("button", "btn primary", "Další moment (Enter)"); nx.onclick = load;
  const ed = el("button", "btn", "Opravit hodnocení"); ed.onclick = () => { revealed = false; box.classList.add("hidden"); };
  const row = el("div", "row end"); row.append(ed, nx); box.append(row);
  box.scrollIntoView({block: "nearest"});
}

// ------------------------------------------------------------ layer D
let D, DL;
async function loadD() {
  const j = await api("/api/zlata/d_dalsi");
  $("#dVer").textContent = "verze programu " + (j.verze || "");
  if (j.hotovo) { $("#dInfo").textContent = "Žádný testovací moment k hodnocení ve vyrenderovaném videu (nebo vše hotové)."; $("#dform").textContent = ""; return; }
  D = j; DL = {kvalita: null, prirozenost: null, divak: [], chyby: []};
  $("#dInfo").textContent = `${j.moment.nazev} · ve videu ${mmss(j.bod)} (${j.soubor})`;
  const v = $("#dvid");
  v.src = j.video;
  v.onloadedmetadata = () => { v.currentTime = j.od; v.play().catch(() => {}); };
  v.ontimeupdate = () => { if (v.currentTime > j.do) v.pause(); };
  const tx = $("#dtx"); tx.textContent = "";
  (j.moment.prepis || []).forEach(([t, s]) => tx.append(el("div", Math.abs(t - j.moment.t) <= 4 ? "now" : "", mmss(t) + "  " + s)));
  drawD();
}
function drawD() {
  const f = $("#dform"); f.textContent = "";
  [["D1 Kvalita střihu", "kvalita", S.KVALITA, false], ["D2 Přirozenost", "prirozenost", S.PRIROZENOST, false],
   ["D3 Co divák skutečně cítí (ne hráč)", "divak", S.DIVAK, true], ["D4 Technické chyby (volitelné)", "chyby", S.CHYBY_D, true]].forEach(([t, k, list, multi]) => {
    const row = el("div", "st"); row.append(el("span", "n", ""));
    const b = el("div"); b.append(el("p", "lb", t));
    list.forEach(n => b.append(chip(n, (multi ? DL[k].includes(n) : DL[k] === n) ? "s1" : "", "", () => {
      if (multi) DL[k] = DL[k].includes(n) ? DL[k].filter(x => x !== n) : [...DL[k], n]; else DL[k] = DL[k] === n ? null : n;
      drawD();
    })));
    row.append(b, el("span")); f.append(row);
  });
}
async function saveD() {
  if (!D || D.hotovo) return;
  if (!DL.kvalita || !DL.prirozenost) { $("#derr").textContent = "Vyber kvalitu (D1) a přirozenost (D2)."; return; }
  try { await api("/api/zlata/d", {moment: D.moment.id, ...DL}); $("#derr").textContent = ""; loadD(); }
  catch (e) { $("#derr").textContent = e.message; }
}

// ------------------------------------------------------------ learning and versions
async function status() {
  const s = await api("/api/zlata/stav");
  $("#prog").textContent = `${s.ohodnoceno} / ${s.momentu} ohodnoceno`;
  return s;
}
async function loadLearn() {
  const s = await status();
  const st = $("#lStats"); st.textContent = "";
  [["momentů", s.momentu], ["ohodnoceno", s.ohodnoceno], ["testovacích", s.test], ["vývojových", s.vyvoj], ["klipy hotové", s.klipy_hotove],
   ["sady", s.sady.map(x => x + (s.sady_ok[x] ? " ✓" : " ✗ změněna")).join(", ") || "—"]].forEach(([a, b]) => {
    const c = el("div", "mc"); c.append(el("b", "", String(b)), el("span", "", a)); st.append(c);
  });
  const q = $("#lQuota"); q.textContent = "";
  q.append(el("p", "lb", "Ohodnoceno podle skupin (po tvých opravách) / kvóta"));
  Object.entries(s.kvoty).forEach(([g, n]) => q.append(chip(`${g}: ${s.skupiny_ohodnocene[g] || 0} / ${n}`, "", "", null)));
  const u = s.uceni, box = $("#lState"); box.textContent = "";
  box.append(el("p", "", `Aktivní verze učení: ${u.aktivni_verze} (verze: ${u.verze.join(", ")})`));
  box.append(el("p", u.cekajicich_zmen ? "" : "mute", u.cekajicich_zmen ? `Čeká ${u.cekajicich_zmen} změn – do střihu se dostanou až po testu a schválení:` : "Žádné čekající změny – střih používá přesně aktivní verzi."));
  const ul = el("ul", "tx"); u.zmeny.slice(0, 30).forEach(([p, a, b]) => ul.append(el("li", "", `${p}: ${JSON.stringify(a)} → ${JSON.stringify(b)}`))); box.append(ul);
  box.append(el("p", "", s.test_bezi ? "Test právě běží…" : u.test ? `Poslední test: ${u.test.regrese} – ${u.test.prosly ? "prošel" : "NEPROŠEL"}${u.test_plati ? " (platí pro současného kandidáta)" : " (neplatí – kandidát se změnil nebo je starý)"}` : "Kandidát zatím nebyl testovaný."));
  if (u.test && u.test.selhaly && u.test.selhaly.length) box.append(el("p", "err", "Selhalo: " + u.test.selhaly.join("; ")));
  $("#lApprove").disabled = false;
  if (s.test_bezi) setTimeout(loadLearn, 5000);
}
$("#lTest").onclick = async () => { try { await api("/api/zlata/uceni/otestuj", {}); loadLearn(); } catch (e) { $("#lerr").textContent = e.message; } };
$("#lApprove").onclick = async () => {
  if (!confirm("Schválit kandidáta jako novou aktivní verzi? Od příštího střihu ji použije kreativní mozek (vrátit jde kdykoli).")) return;
  try { const r = await api("/api/zlata/uceni/schval", {popis: "schváleno na stránce zlaté sady"}); $("#lerr").textContent = "Aktivní verze " + r.verze; loadLearn(); }
  catch (e) { $("#lerr").textContent = e.message; }
};

// ------------------------------------------------------------ keys, tabs, start
document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
  if (view === "d") { if (e.key === "Enter") { e.preventDefault(); saveD(); } return; }
  if (view !== "rate" || !M) return;
  const v = $("#vid"), d = steps[focus];
  if (e.key === " ") { e.preventDefault(); v.paused ? v.play() : v.pause(); }
  else if (e.key === "ArrowLeft") v.currentTime = Math.max(0, v.currentTime - 5);
  else if (e.key === "ArrowRight") v.currentTime += 5;
  else if (e.key === "Tab") { e.preventDefault(); focus = (focus + (e.shiftKey ? steps.length - 1 : 1)) % steps.length; draw(); }
  else if (e.key === "Enter") { e.preventDefault(); save(); }
  else if (e.key.toLowerCase() === "r") seekSrc(anchor - 10);
  else if (e.key.toLowerCase() === "z") seekSrc(off);
  else if (e.key.toLowerCase() === "w") wide();
  else if (e.key.toLowerCase() === "m") addMoment();
  else if (e.key.toLowerCase() === "s" && !revealed) skip();
  else if (e.key.toLowerCase() === "n" && d && !d.top) { const x = L[d.key]; x.jistota = x.jistota === "nejisté" ? "jisté" : "nejisté"; draw(); }
  else if (/^[0-9]$/.test(e.key) && d && !revealed) { const j = (+e.key + 9) % 10; if (j < d.list.length) pick(d, d.list[j], j); }
});
$("#bCore").onclick = () => seekSrc(anchor - 10);
$("#bClip").onclick = () => seekSrc(off);
$("#bWide").onclick = wide;
$("#bAdd").onclick = addMoment;
$("#dSave").onclick = saveD;
$("#bar").onclick = e => { const v = $("#vid"), r = e.currentTarget.getBoundingClientRect(); v.currentTime = (e.clientX - r.left) / r.width * (v.duration || 60); };
document.querySelectorAll(".tab").forEach(t => t.onclick = () => {
  view = t.dataset.v;
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("on", x === t));
  ["rate", "d", "learn"].forEach(k => $("#v-" + k).classList.toggle("hidden", k !== view));
  if (view === "d") loadD(); else if (view === "learn") loadLearn();
});
(async () => {
  try { S = await api("/api/zlata/schema"); steps = defs(); await load(); }
  catch (e) { $("#mInfo").textContent = "Chyba: " + e.message; }
})();
