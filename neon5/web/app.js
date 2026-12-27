import { $, h, api, toast, act, ask, time, about, many, tube, seg, check, field, select } from "./core.js";
import { editor } from "./editor.js";

const STEPS = [["zaznam", "Záznam"], ["sceny", "Scény"], ["strih", "Střih"], ["video", "Hotové video"]];
const DOING = { analyze: "Procházím záznam", preview: "Připravuju náhled", final: "Vyrábím video", shorts: "Vyrábím Shorts", thumbs: "Vyrábím náhledovky", premiere: "Připravuju projekt pro Premiere" };
let S = null, page = "", events = null, conf = null, sys = null, logOpen = false, waiting = null, leave = null;
const view = $("#view"), running = () => S?.status === "running";

const ctx = { get S() { return S; }, get conf() { return conf; }, running, send, options, lookPanel, render: makeVideo, pickFiles: kind => api("pick", { kind }).then(r => r.paths) };

// ---------------------------------------------------------------- project and pages
async function send(what, body = {}) {
  const got = await api(`p/${S.id}/${what}`, body);
  if (got.id) S = got;
  frame();
  return got;
}
async function options(o) { return send("options", o); }

async function open(id, to) {
  events?.close();
  S = await api("p/" + id);
  events = new EventSource(`/api/p/${id}/events`);
  events.onmessage = e => onEvent(JSON.parse(e.data), id);
  go(to || (S.output && !S.stale ? "video" : S.timeline ? "strih" : S.scenes ? "sceny" : "zaznam"));
}

function onEvent(ev, id) {
  if (S?.id !== id) return;
  if (ev.kind === "progress") { S.progress = ev; S.status = "running"; jobBar(); }
  else if (ev.kind === "log") { (S.log ||= []).push({ t: Date.now() / 1000, msg: ev.msg, level: ev.level }); jobBar(); }
  else if (ev.kind === "done") finished(ev.status);
  else if (running()) { clearTimeout(waiting); waiting = setTimeout(async () => { if (S?.id === id) { S = await api("p/" + id); frame(); } }, 600); }
}

async function finished(status) {
  const what = S.progress?.what, id = S.id;
  S = await api("p/" + id);
  if (status === "error") toast(S.error || "Něco se nepovedlo.", true);
  const to = status === "idle" ? { analyze: "sceny", preview: "strih", final: "video" }[what] : null;
  if (status === "idle") toast({ analyze: "Záznam je prošlý. Podívej se, co jsem vybral.", preview: "Náhled je hotový.", final: "Video je hotové.", premiere: S.premiere?.endsWith(".prproj") ? "Projekt je připravený v Premiere." : "Projekt pro Premiere je hotový." }[what] || "Hotovo.");
  go(to || page);
}

function go(to) {
  leave?.();
  leave = null;
  page = to;
  location.hash = S ? `${S.id}/${to}` : to;
  frame();
  view.className = to === "strih" ? "full" : "";
  view.replaceChildren(h("div", { class: "page" }));
  const box = view.firstChild;
  if (!S) (to === "uceni" ? learning : to === "kos" ? trash : home)(box);
  else ({ zaznam: footage, sceny: scenes, strih: b => (leave = editor(b, ctx)), video: finishedVideo }[to] || footage)(box);
  view.scrollTop = 0;
}

function frame() {
  const can = { zaznam: true, sceny: !!S?.scenes?.length, strih: !!S?.scenes?.length || !!S?.timeline, video: !!S?.output };
  $("#top").replaceChildren(
    h("button", { class: "logo", title: "Všechny střihy", onclick: () => { events?.close(); S = null; go("domu"); } }, "NEON", h("b", {}, "CUT")),
    ...(S ? [h("input", { class: "name", value: S.name, "aria-label": "Jméno projektu", maxLength: 120, onchange: act(async e => { await send("rename", { name: e.target.value }); }) }),
      h("nav", { class: "tabs" }, STEPS.map(([k, n]) => h("button", { disabled: !can[k], "aria-current": page === k ? "page" : null, onclick: () => go(k) }, n)))]
      : [h("nav", { class: "tabs" }, [["domu", "Střihy"], ["uceni", "Co se učím"], ["kos", "Koš"]].map(([k, n]) => h("button", { "aria-current": page === k ? "page" : null, onclick: () => go(k) }, n)))]));
  jobBar();
}

const timeLeft = () => S?.progress?.until ? `zbývá ${about(Math.max(0, S.progress.until - Date.now() / 1000))}` : "";
setInterval(() => { const el = $("#left"); if (el) el.textContent = timeLeft(); }, 2000);        // the countdown goes on between two reports

function jobBar() {
  const el = $("#job"), pr = S?.progress || {};
  el.hidden = !S || !(running() || S.status === "error" || S.status === "stopped");
  if (el.hidden) return;
  const old = $(".log", el), down = !old || old.scrollTop + old.clientHeight > old.scrollHeight - 30;
  const log = logOpen && h("div", { class: "log" }, (S.log || []).slice(-200).map(x => h("div", { class: x.level }, h("time", {}, new Date(x.t * 1000).toLocaleTimeString("cs", { hour: "2-digit", minute: "2-digit" })), x.msg)));
  const more = h("button", { class: "quiet", "aria-expanded": String(logOpen), onclick: () => { logOpen = !logOpen; jobBar(); } }, logOpen ? "Skrýt průběh" : "Průběh");
  if (running()) {
    el.replaceChildren(h("div", { class: "row" }, h("b", {}, DOING[pr.what] || "Pracuju"), h("span", { class: "soft grow cut-text" }, pr.msg || ""),
      h("span", { class: "num", id: "left" }, timeLeft()), more, h("button", { onclick: act(async () => { await api(`p/${S.id}/stop`, {}); toast("Zastavuju, hotové kroky zůstanou."); }) }, "Zastavit")),
      h("div", { class: "line", role: "progressbar", "aria-valuenow": Math.round(100 * (pr.frac || 0)) }, h("i", { style: { transform: `scaleX(${pr.frac || 0})` } })), log || "");
  } else {
    el.replaceChildren(h("div", { class: "row" }, h("b", {}, S.status === "error" ? "Nepovedlo se to" : "Zastaveno"), h("span", { class: "soft grow" }, S.status === "error" ? S.error : "Hotové kroky zůstaly uložené, příště se naváže."),
      more, h("button", { class: "main", onclick: act(again) }, "Pokračovat")), log || "");
  }
  if (log && down) log.scrollTop = 1e9;
}

function again() {
  const w = S.progress?.what;
  if (w === "analyze") return send("setup", { footage: S.source_url || S.footage, assets_dir: S.assets_dir });
  if (w === "preview" || w === "final") return send("render", { preview: w === "preview" });
  return send(w);
}

async function makeVideo(preview, recut) {
  if (!recut && S.stale && S.edits) recut = await ask("Nastavení se od střihu změnilo", `Ve střihu máš ${many(S.edits, "vlastní úpravu", "vlastní úpravy", "vlastních úprav")}. Nový střih podle nastavení je smaže. Když ho neuděláš, zůstane střih, jaký je.`, "Sestříhat znovu", "Nechat můj střih");
  await send("render", { preview, recut });
}

// ---------------------------------------------------------------- home
async function home(box) {
  const src = h("input", { placeholder: "C:\\Videa\\záznam.mp4 nebo odkaz (Úschovna, WeTransfer, Google Drive…)", "aria-label": "Záznam", onkeydown: e => e.key === "Enter" && make() });
  const make = act(async () => {
    const f = src.value.trim().replace(/^"|"$/g, "");
    if (!f) throw new Error("Vyber záznam, nebo vlož jeho adresu.");
    const name = /^https?:/i.test(f) ? "Nový střih" : f.split(/[\\/]/).filter(Boolean).pop().replace(/\.\w{2,4}$/, "");
    const { id } = await api("projects", { name });
    await open(id, "zaznam");
    S.footage = f;
    go("zaznam");
  });
  const pick = kind => act(async () => { const { paths } = await api("pick", { kind }); if (paths[0]) { src.value = paths[0]; make(); } });
  const list = h("div", { class: "projects" });
  box.append(h("section", { class: "start" }, h("h1", {}, "Dej mi záznam, vrátím ti video."),
    h("div", { class: "row" }, src, h("button", { class: "big", onclick: pick("file") }, "Soubor"), h("button", { class: "big", onclick: pick("folder") }, "Složka"), h("button", { class: "main big", onclick: make }, "Nový střih"))), list);
  const [ps, old] = await Promise.all([api("projects"), api("old")]);
  list.append(...ps.map(projectRow));
  if (!ps.length) list.append(h("p", { class: "soft" }, "Zatím tu žádný střih není. Začni tím, že nahoře vybereš záznam."));
  if (old.length) box.append(h("details", { open: !ps.length }, h("summary", {}, `Střihy z NEON CUT 4 (${old.length})`), h("div", { class: "stack" },
    h("p", { class: "soft small" }, "Otevře se kopie, původní střih zůstane, jak je."),
    old.map(o => h("div", { class: "row" }, h("span", { class: "grow cut-text" }, o.name), h("span", { class: "soft num" }, o.length ? time(o.length) : "nesestříháno"),
      h("button", { onclick: act(async () => open((await api("projects/import", { id: o.id })).id)) }, "Otevřít kopii"))))));
}

function projectRow(p) {
  const what = { running: "Pracuje se na něm", error: "Zastavil se na chybě", stopped: "Zastavený" }[p.status] || (p.output ? "Hotové video" : p.length ? "Sestříhaný" : p.footage_s ? "Scény vybrané" : "Nový");
  const go = act(() => open(p.id));
  return h("div", { class: "project", onclick: go }, p.first ? h("img", { src: `/frame/${p.id}/${p.first}`, alt: "", loading: "lazy" }) : h("div", { class: "noimg" }),
    h("div", { class: "stack", style: { gap: "7px" } }, h("button", { class: "open cut-text", onclick: e => { e.stopPropagation(); go(); } }, p.name),
      p.strip?.length ? tubeRaw(p.strip) : "", h("div", { class: "soft small num" }, [what, p.length ? `video ${time(p.length)}` : "", p.footage_s ? `záznam ${time(p.footage_s)}` : "", new Date(p.created * 1000).toLocaleDateString("cs")].filter(Boolean).join(" · "))),
    h("button", { class: "quiet", onclick: e => { e.stopPropagation(); act(async () => {
      if (await ask("Smazat střih?", `„${p.name}“ půjde do koše, odkud ho můžeš 30 dní vrátit. Záznamu se to nedotkne.`, "Smazat")) { await api("projects/delete", { id: p.id }); home2(); }
    })(); } }, "Smazat"));
}
const home2 = () => go("domu");
const tubeRaw = parts => h("div", { class: "tube thin" }, parts.map(([a, b]) => h("i", { style: { left: a + "%", width: b + "%" } })));

async function trash(box) {
  const xs = await api("trash");
  box.append(h("h1", {}, "Koš"), xs.length ? h("div", { class: "stack" }, xs.map(x => h("div", { class: "row" }, h("span", { class: "grow cut-text" }, x.title), h("span", { class: "soft small" }, `zmizí za ${many(x.days_left, "den", "dny", "dní")}`),
    h("button", { onclick: act(async () => { await api("trash/restore", { name: x.name }); toast("Vráceno mezi střihy."); go("kos"); }) }, "Vrátit"),
    h("button", { class: "quiet", onclick: act(async () => { if (await ask("Smazat natrvalo?", `„${x.title}“ už nepůjde vrátit.`, "Smazat natrvalo")) { await api("trash/purge", { name: x.name }); go("kos"); } }) }, "Smazat natrvalo"))))
    : h("p", { class: "soft" }, "Koš je prázdný. Smazané střihy tu zůstávají 30 dní."));
}

const LESSON = { lively: "Silné momenty podle smíchu a křiku", meme_bad: "Vyhozené meme", sfx_bad: "Vyhozený zvuk", music_bad: "Vyhozená hudba", tune: "Ladění stylu", meme_len: "Jak dlouho nechat meme", meme_shift: "Kdy meme ukázat", vmeme_cut: "Výřez z video memu" };
const TUNE = { punch_per_min: "přiblížení", shake_per_min: "otřesy", trans_per_min: "přechody", sfx_per_min: "zvuky", pace: "délka záběrů a pauz", meme_gate: "přísnost na memy" };
async function learning(box) {
  const s = await api("learning"), rows = s.changes.map(([path, a, b]) => {
    const [k, ...rest] = path.split("/"), much = v => rest[0] === "meme_gate" ? val(v ?? 0) : `${Math.round((v ?? 1) * 100)} %`;
    const no = h("button", { class: "linky", onclick: act(async () => { await api("learning", { op: "drop", path }); go("uceni"); }) }, "Neučit se to");
    if (k === "tune" && TUNE[rest[0]]) return h("li", {}, h("b", {}, LESSON.tune), ` ${TUNE[rest[0]]}`, h("span", { class: "soft" }, ` ${much(a)} → ${much(b)} `), no);
    return h("li", {}, h("b", {}, LESSON[k] || k), rest.length ? ` ${rest.join("/").split(/[\\/]/).pop()}` : "", h("span", { class: "soft" }, k === "lively" ? " u akce a vtipných her: na streamech, které jsem při učení neviděl, se výběr shoduje s člověkem na 49 % místo 45 %. U klidných her a příběhů se nic nemění, tam by to vyhazovalo děj." : k.endsWith("_bad") ? ` ${b || 0}×${b >= 2 ? ", přestanu to používat" : ", po druhém vyhození to přestanu používat"}` : ` ${val(a)} → ${val(b)}`), " ", no);
  });
  const run = op => act(async () => { if (op === "test") toast("Zkouším to, potrvá to několik minut."); await api("learning", { op }); go("uceni"); });
  box.append(h("h1", {}, "Co se od tebe učím"), h("p", { class: "soft" }, "Sleduju, co ze střihu vyhazuješ, posouváš a co mi napíšeš. Nic z toho ale nezmění tvoje střihy, dokud to nevyzkouším a ty to neschválíš."),
    h("div", { class: "panel" }, h("h2", {}, rows.length ? `Čeká na schválení: ${many(rows.length, "poznatek", "poznatky", "poznatků")}` : "Nic nového nečeká"), rows.length ? h("ul", { class: "plain" }, rows) : "",
      s.test && !s.test.ok ? h("p", { class: "note warn" }, `Zkouška neprošla: ${s.test.result}`) : "", rows.length ? h("div", { class: "row" }, h("button", { class: s.ready ? "" : "main", onclick: run("test") }, "Vyzkoušet"), h("button", { class: s.ready ? "main" : "", disabled: !s.ready, onclick: run("approve") }, "Schválit a používat")) : ""),
    h("div", { class: "stack" }, h("h2", {}, "Schválené verze"), s.versions.slice().reverse().map(v => h("div", { class: "row" }, h("span", { class: "grow" }, `Verze ${v.version}, ${v.about}`, h("span", { class: "soft" }, ` ${new Date(v.time * 1000).toLocaleDateString("cs")}`)),
      v.version === s.version ? h("span", { class: "soft" }, "používá se") : h("button", { onclick: act(async () => { await api("learning", { op: "back", version: v.version }); go("uceni"); }) }, "Vrátit se k ní")))));
}
const val = v => v == null ? "nic" : typeof v === "object" ? JSON.stringify(v) : String(v).replace(".", ",");

// ---------------------------------------------------------------- 1. the recording and how to cut it
function footage(box) {
  const o = { ...S.opts }, set = k => v => { o[k] = v; }, file = h("input", { value: S.source_url || S.footage || "", "aria-label": "Záznam", placeholder: "Soubor, složka s videi, nebo odkaz" });
  const pack = h("input", { value: S.assets_dir || sys?.pack || "", placeholder: "Složka se zvuky, hudbou, memy, fonty a presety pro Premiere", "aria-label": "Asset pack" });
  const into = (el, kind) => act(async () => { const { paths } = await api("pick", { kind }); if (paths[0]) el.value = paths[0]; });
  const looks = h("div"), cam = h("div");
  const words = h("textarea", { rows: 5, "aria-label": "Slovníček", placeholder: "wrench = vreňč*, vrench", oninput: e => { o.glossary = e.target.value; } });
  const drawLooks = () => { words.value = o.glossary || ""; cam.replaceChildren(whereCam(o)); looks.replaceChildren(styles(o, () => drawLooks())); };
  drawLooks();
  const start = act(async () => {
    if (S.scenes?.length && !await ask("Projít záznam znovu?", "Výběr scén i střih se udělají znovu. Přepis a další hotové kroky se použijí, pokud se záznam nezměnil.", "Projít znovu")) return;
    await send("setup", { footage: file.value, assets_dir: pack.value, options: o, name: S.name });
  });
  box.append(h("h1", {}, "Co a jak sestříhat"), h("div", { class: "two" },
    h("div", { class: "stack", style: { gap: "22px" } },
      h("div", { class: "panel" }, field("Záznam", h("div", { class: "row" }, file, h("button", { onclick: into(file, "file") }, "Soubor"), h("button", { onclick: into(file, "folder") }, "Složka"))),
        cam,
        field("Asset pack (nepovinné)", h("div", { class: "row" }, pack, h("button", { onclick: into(pack, "folder") }, "Složka"))),
        h("div", { class: "row wrap", style: { gap: "22px" } }, field("Řeč", seg([["cs", "Čeština"], ["sk", "Slovenština"], ["en", "Angličtina"], ["auto", "Poznat"]], o.language, set("language"), "Řeč v záznamu")),
          field("Délka videa", seg([[0, "Podle záznamu"], [10, "10 min"], [20, "20 min"], [30, "30 min"]], o.target_minutes, set("target_minutes"), "Délka videa"))),
        h("p", { class: "soft small" }, "Délku můžeš kdykoli změnit posuvníkem u scén, záznam se kvůli tomu znovu neprochází.")),
      h("div", { class: "panel" }, h("h2", {}, "Další nastavení"), check("Vyzkoušet jen na začátku záznamu", "Projde prvních 20 minut, ať rychle vidíš, jak střih vypadá.", !!o.trial_minutes, v => (o.trial_minutes = v ? 20 : 0)),
        check("Použít místní AI", sys && !sys.ai ? "Model AI v počítači není, vybírá se jen podle zvuku a slov." : "Chápe děj a vtipy. Běží v tvém počítači, nic neposílá ven.", o.local_ai, set("local_ai")),
        sys?.isolation ? check("Oddělit hlas od hry před přepisem", "Pomůže u hlasité hry, ale trvá to mnohem déle.", o.voice_isolation, set("voice_isolation")) : "",
        h("details", {}, h("summary", {}, "Slovníček jmen, hlášek a herních slov"), h("div", { class: "stack" }, h("p", { class: "soft small" }, "Na každý řádek jedno slovo: správně = jak ho přepis komolí, víc tvarů odděl čárkou. Hvězdička znamená libovolnou koncovku. Opraví se až po přepisu."), words)),
        h("details", {}, h("summary", {}, "Převzít tempo z cizích videí"), h("div", { class: "stack" }, h("p", { class: "soft small" }, "Vlož až tři odkazy na YouTube. Změřím, jak často stříhají a přibližují, obsah nekopíruju."),
          [0, 1, 2].map(i => h("input", { value: o.refs[i] || "", placeholder: "https://www.youtube.com/…", "aria-label": `Vzorové video ${i + 1}`, onchange: e => { o.refs = o.refs.map((x, k) => k === i ? e.target.value.trim() : x); } })),
          seg([["niche", "Jednotlivá videa"], ["creator", "Celý kanál"]], o.ref_mode, set("ref_mode"), "Co je v odkazu"))))),
    h("div", { class: "panel" }, h("h2", {}, "Styl střihu"), looks)),
    h("div", { class: "row" }, h("button", { class: "main big", disabled: running(), onclick: start }, S.scenes?.length ? "Projít záznam znovu" : "Projít záznam"), h("span", { class: "soft small" }, "Můžeš mezitím odejít. Počítač neusne, dokud neskončím.")));
}

function styles(o, redraw) {
  const pick = (k, name, note, on, set) => h("button", { type: "button", "aria-pressed": String(on), onclick: () => { set(); redraw(); } }, h("b", {}, name), h("span", { class: "soft small" }, note));
  const g = S?.genre, found = g && conf.genres[g.id], own = (o.genre || "auto") !== "auto";
  return h("div", { class: "stack", style: { gap: "18px" } },
    field("Druh hry", select([["auto", found ? `Poznat sám: ${found}` : "Poznat sám"], ...Object.entries(conf.genres)], o.genre || "auto", v => { o.genre = v; redraw(); })),
    h("p", { class: "soft small" }, !own && g ? (g.game ? `Hra: ${g.game} (${g.why}). ` : g.sure ? `Název hry nevím, druh jsem poznal ${g.why}. ` : "Hru jsem nepoznal, stříhám opatrněji. Když vybereš druh hry, nálada sedne líp. ") : "",
      own || g ? conf.moods[own ? o.genre : g.id] : "Podle hry se řídí nálada celého videa: tempo, ticho, hudba i počet efektů."),
    field("Kolik lidí hraje", seg([["more", "Víc hráčů"], ["one", "Jeden hráč"]], o.players || "more", v => { o.players = v; redraw(); }, "Kolik lidí hraje")),
    h("p", { class: "soft small" }, o.players === "one" ? "Nový výběr pro jednoho hráče: jemněji podle toho, kdy je co poslouchat. Porovnej ho na stránce Scény, zpátky přepneš jedním kliknutím."
      : "Výběr jako dosud: místa, kde to nejvíc žije. Když v záznamu hraje jen jeden člověk, zkus přepnout na „Jeden hráč“ a porovnej scény."),
    h("div", { class: "pick" }, Object.entries(conf.styles).map(([k, s]) => pick(k, s.label, s.about, !o.channel && o.style === k, () => Object.assign(o, { style: k, channel: "" })))),
    h("details", { open: !!o.channel }, h("summary", {}, "Stříhat jako konkrétní kanál"), h("div", { class: "pick" }, Object.entries(conf.channels).map(([k, c]) => pick(k, k, c.popis, o.channel === k, () => Object.assign(o, { style: c.style }, c.options, { channel: k }))))));
}

// what can be changed after the recording was gone through; used in the editor too
function lookPanel(changed) {
  const o = { ...S.opts }, save = async part => { Object.assign(o, part); await options(part); changed?.(); }, put = k => v => act(() => save({ [k]: v }))();
  const box = h("div", { class: "stack", style: { gap: "16px" } });
  const draw = () => box.replaceChildren(styles(o, () => { act(() => save({ ...o }))(); draw(); }),
    field("Text ve videu", seg([["off", "Žádný"], ["punch", "Pointy"], ["full", "Titulky"]], o.captions_mode, put("captions_mode"), "Text ve videu")),
    check("Memy a obrázky", "", o.web_media, put("web_media")), check("Zoomy, vtipy a zvukové efekty", "", o.effects, put("effects")),
    field("Hudba", seg([["off", "Žádná"], ["ends", "Začátek a konec"], ["all", "Celou dobu"]], o.music ? o.music_where : "off", v => { act(() => save(v === "off" ? { music: false } : { music: true, music_where: v }))(); draw(); }, "Hudba")),
    o.music ? check("Jen hudba bez rizika nároku", "", o.safe_music, put("safe_music")) : "", check("Ukázka na začátku", "Nejsilnější věta z pozdější části videa.", o.cold_open, put("cold_open")),
    S.takes?.some(ownCam) ? field("Kamera ve videu (posuň, roh mění velikost)", camera(o, save)) : "",
    h("div", { class: "row wrap" }, field("Rozlišení", seg([[1080, "1080p"], [1440, "1440p"]], o.res, put("res"), "Rozlišení")),
      field("Kvalita", select([["30000cbr", "Přesně 30 Mbit/s"], ["30000", "Kolem 30 Mbit/s, rychlejší"], ["auto", "Automatická, menší soubor"]], o.bitrate, put("bitrate")))));
  draw();
  return box;
}

// where his camera is: found by itself, or one word from the user; which half it is on is asked only when it is on one
const SIDES = [["half", "Poznat"], ["cam_left", "Vlevo"], ["cam_right", "Vpravo"], ["cam_top", "Nahoře"], ["cam_bottom", "Dole"]];
const CAMERA = { auto: "Program sám pozná, jestli tam kamera je a kde.", full: "V záznamu je jen hra. Webka ve vlastním souboru se nepoužije.", corner: "Kamera a hra jsou v jednom záznamu ve Full HD, kamera je rovnou v obraze.",
  half: "Jeden záznam dvakrát širší než Full HD: na jedné půlce kamera, na druhé hra.", own: "Kamera je jeden záznam a hra druhý. Vyber složku, kde jsou, klidně každý ve své podsložce. Srovnají se samy podle zvuku." };
function whereCam(o) {
  const box = h("div", { class: "stack", style: { gap: "8px" } }), kind = () => SIDES.some(([k]) => k === o.layout) ? "half" : o.layout;
  const pick = v => { o.layout = v; draw(); };
  const draw = () => box.replaceChildren(field("Kamera", seg([["auto", "Poznat sám"], ["full", "Bez kamery"], ["corner", "V rohu"], ["half", "Vedle hry"], ["own", "Zvlášť"]], kind(), pick, "Kde je v záznamu kamera")),
    kind() === "half" ? field("Na které půlce", seg(SIDES, o.layout, pick, "Na které půlce je kamera")) : "", h("p", { class: "soft small" }, CAMERA[kind()]));
  draw();
  return box;
}

const ownCam = t => t.layout?.cam && t.layout.type !== "corner";     // a camera of its own, not a part of the game's picture

function camera(o, save) {
  const t = S.takes.find(ownCam), c = t.layout.cam, [x0, y0, x1, y1] = t.layout.game, src = `/frame/${S.id}/${t.id}/${Math.round(t.duration * .4)}?big=1`, pic = new Image(), win = h("div", {}, h("i")),
    box = h("div", { class: "cam", style: { backgroundImage: `url(${src})`, backgroundSize: `${100 / (x1 - x0)}% ${100 / (y1 - y0)}%`, backgroundPosition: `${x1 - x0 < 1 ? x0 / (1 - x1 + x0) * 100 : 0}% ${y1 - y0 < 1 ? y0 / (1 - y1 + y0) * 100 : 0}%` } }, win);
  let ratio = (c[3] - c[1]) / (c[2] - c[0]) * (t.cams ? t.cams[0].h / t.cams[0].w * 16 / 9 : 1);
  pic.onload = () => { if (!t.cams) ratio *= pic.naturalHeight / pic.naturalWidth * 16 / 9; draw(); };      // the camera and the game may stand side by side in one wide picture
  pic.src = src;
  // the window is a little narrower than the camera (conf.cam_sides on both sides), at the edge of the picture it stays there: the same as director.window
  const off = () => 2 * conf.cam_sides * o.cam_w;
  const draw = () => Object.assign(win.style, { left: (o.cam_x + off() * o.cam_x / Math.max(1e-6, 1 - o.cam_w)) * 100 + "%", top: o.cam_y * 100 + "%", width: (o.cam_w - off()) * 100 + "%", height: o.cam_w * ratio * 100 + "%" });
  win.onpointerdown = e => {
    const r = box.getBoundingClientRect(), size = e.target.tagName === "I", a = { x: e.clientX, y: e.clientY, cx: o.cam_x, cy: o.cam_y, cw: o.cam_w };
    win.setPointerCapture(e.pointerId);
    win.onpointermove = m => {
      const dx = (m.clientX - a.x) / r.width, dy = (m.clientY - a.y) / r.height, lim = (v, hi) => Math.max(0, Math.min(hi, v));
      if (size) o.cam_w = Math.max(.1, Math.min(1 - o.cam_x, (1 - o.cam_y) / ratio, a.cw + dx));
      else { o.cam_x = lim(a.cx + dx, 1 - o.cam_w); o.cam_y = lim(a.cy + dy, 1 - o.cam_w * ratio); }
      draw();
    };
    win.onpointerup = () => { win.onpointermove = win.onpointerup = null; act(() => save({ cam_x: o.cam_x, cam_y: o.cam_y, cam_w: o.cam_w }))(); };
  };
  draw();
  return box;
}

// ---------------------------------------------------------------- 2. the scenes
function scenes(box) {
  let show = "in";
  const list = h("div", { class: "scenes" }), head = h("div", { class: "stack", style: { gap: "14px" } }), bar = h("div", { class: "bar" });
  const mark = () => S.scenes.map(s => ({ ...s, mine: S.by_hand && s.id in S.by_hand }));
  const jump = s => { if (!s.selected && show === "in") { show = "all"; drawAll(); } const el = document.getElementById(s.id); el?.scrollIntoView({ block: "center" }); el?.classList.add("at"); setTimeout(() => el?.classList.remove("at"), 1500); };
  const change = act(async (id, on) => { const y = view.scrollTop; await send("select", { scenes: { [id]: on } }); drawAll(); view.scrollTop = y; });
  const story = Object.values(S.plots || {}).filter(p => p.about || p.game);
  function drawHead() {
    const seen = (S.viewer || []).filter(x => S.scenes.some(s => s.id === x.scene));
    const auto = !S.opts.target_minutes, now = S.paper?.seconds || 0, out = h("b", { class: "num" }, auto ? "podle záznamu" : `${S.opts.target_minutes} min`);
    const max = Math.max(10, Math.min(120, Math.round(S.takes.reduce((a, t) => a + t.duration, 0) / 60 * .8)));
    head.replaceChildren(h("div", { class: "row wrap" }, h("h1", { class: "grow" }, story[0]?.about || "Co z toho bude"), h("div", { class: "num", style: { font: "600 24px var(--head)" } }, `asi ${time(now)}`)),
      tube(S.takes, mark(), "big", jump), h("div", { class: "row wrap" }, h("label", { class: "row grow" }, "Délka videa", h("input", { type: "range", min: 0, max, value: S.opts.target_minutes, class: "grow", disabled: running(),
        oninput: e => (out.textContent = +e.target.value ? `${e.target.value} min` : "podle záznamu"), onchange: act(async e => { await options({ target_minutes: +e.target.value }); drawAll(); }) }), out),
        Object.keys(S.by_hand || {}).length ? h("button", { class: "quiet", onclick: act(async () => { await send("select", { again: true }); drawAll(); }) }, "Zrušit ruční výběr") : ""),
      h("div", { class: "row wrap" }, h("span", {}, "Kolik lidí hraje"), seg([["more", "Víc hráčů"], ["one", "Jeden hráč"]], S.opts.players || "more", act(async v => { await options({ players: v }); drawAll(); }), "Kolik lidí hraje"),
        h("span", { class: "soft small" }, S.opts.players === "one" ? "Nový výběr pro jednoho hráče, zpátky přepneš jedním kliknutím." : "Výběr jako dosud. Hraje jen jeden člověk? Přepni a porovnej.")),
      h("div", { class: "row wrap" }, seg([["in", `Ve videu (${S.paper?.scenes || 0})`], ["out", "Vynechané"], ["all", "Všechny"]], show, v => { show = v; drawList(); }, "Které scény ukázat"),
        h("span", { class: "soft small" }, "Zaškrtnutím scénu přidáš, odškrtnutím vyhodíš.")),
      seen.length ? h("details", { class: "panel" }, h("summary", {}, `Kontrola očima diváka: ${many(seen.length, "nález", "nálezy", "nálezů")}, opraveno ${seen.filter(x => x.fix).length}`),
        h("ul", { class: "plain" }, seen.map(x => h("li", {}, h("button", { class: "linky", onclick: () => jump(mark().find(s => s.id === x.scene)) }, `${time(x.s)} ${x.kind}`), ` ${x.what} `, h("span", { class: "soft" }, x.fix || "Nechal jsem to na tobě."))))) : "");
  }
  const noteOf = s => (S.plots?.[s.take]?.diary || []).filter(x => x.title && x.a <= s.s).at(-1);        // the AI's note about this part of the recording
  const own = s => !noteOf(s) && s.title || s.note;                    // a name of its own; else the scene is known by what is said in it
  function drawList() {
    const xs = mark().filter(s => show === "all" || s.selected === (show === "in"));
    let last = null;
    const part = s => { const n = noteOf(s), out = n && n !== last ? [h("div", { class: "part" }, h("h2", {}, n.title), h("p", { class: "soft small" }, n.what))] : []; last = n || last; return out; };
    list.replaceChildren(...xs.flatMap(s => [...part(s), h("article", { class: "scene" + (s.selected ? "" : " off") + (s.mine ? " mine" : ""), id: s.id },
      h("input", { type: "checkbox", checked: s.selected, disabled: running(), "aria-label": `Ve videu: ${(s.text || s.note || time(s.s)).slice(0, 60)}`, onchange: e => change(s.id, e.target.checked) }),
      h("img", { src: `/frame/${S.id}/${s.take}/${(s.s + Math.min(2, (s.e - s.s) / 2)).toFixed(1)}`, loading: "lazy", alt: "" }),
      h("div", {}, own(s) ? h("h3", {}, own(s)) : "",
        s.units.length ? h("details", { ontoggle: e => { const d = $(".lines", e.target); if (e.target.open && !d.firstChild) d.append(...s.units.map(i => S.units[i]).map(u => h("div", { class: u.selected ? "" : "out", title: u.cut_why || "" }, u.text))); } },
          h("summary", { class: "said cut-text" }, s.text), h("div", { class: "lines" })) : "",
        h("div", { class: "why" }, h("span", { class: "soft num" }, `${time(s.s)}, ${Math.round(s.e - s.s)} s  `), s.why || "")))]));
    if (!xs.length) list.append(h("p", { class: "soft" }, "Tady nic není."));
  }
  function drawAll() {
    drawHead();
    drawList();
    bar.replaceChildren(h("span", { class: "grow soft" }, running() ? "Počkej, až doběhne, co se právě dělá." : "Náhled je rychlejší a v menším rozlišení. Finální video můžeš udělat i rovnou."),
      h("button", { disabled: running(), onclick: act(() => makeVideo(false)) }, "Rovnou finální video"), h("button", { class: "main", disabled: running(), onclick: act(() => makeVideo(true)) }, "Udělat náhled"));
  }
  drawAll();
  box.append(head, list, bar);
}

// ---------------------------------------------------------------- 4. the finished video
function finishedVideo(box) {
  const old = S.output_edits !== undefined && (S.output_edits !== (S.edits || 0)) || S.stale, rep = S.report, text = h("textarea", { rows: 4, placeholder: "10:50 náhodný zvuk\n30:50 meme moc pozdě\nméně zoomů\ntempo v první půlce pomalé", "aria-label": "Co zlepšit" });
  const video = h("video", { src: `/p/${S.id}/${S.output}?${S.output_at || ""}`, controls: true, preload: "metadata" }), said = h("div", { class: "soft small" });
  const rate = v => act(async () => { const r = await send("feedback", { verdict: v, text: text.value }); if (r.done) S = await api("p/" + S.id); said.replaceChildren(...[
      r.learned.length && `Rozuměl jsem: ${r.learned.join(", ")}. V dalších videích to použiju, až to schválíš na stránce Co se učím.`,
      r.done && "V tomhle střihu jsem to rovnou upravil. Vrátit to jde na stránce Střih. Aby to bylo i ve videu, nech ho vyrobit znovu.",
      r.missed.length && `Zapsal jsem si, ale nevím, co změnit podle: ${r.missed.map(x => `„${x}“`).join(", ")}. Rozumím slovům zoom, otřes, přechod, efekt, zvuk, meme, hudba a tempo, třeba „méně zoomů“ nebo „10:50 divný zvuk“.`,
    ].filter(Boolean).map(x => h("p", {}, x)), r.done ? h("button", { onclick: act(() => makeVideo(false)) }, "Vyrobit video znovu") : ""); if (!said.textContent) said.textContent = "Díky, zapsáno."; text.value = ""; });
  const jobs = running();
  box.append(old ? h("div", { class: "note warn" }, h("span", { class: "grow" }, "Od téhle verze videa se střih změnil."), h("button", { disabled: jobs, onclick: act(() => makeVideo(false)) }, "Vyrobit video znovu")) : "",
    h("div", { class: "done" }, h("div", { class: "stack", style: { gap: "20px" } }, video,
      h("div", { class: "row wrap" }, h("button", { class: "main big", disabled: jobs, onclick: act(async () => { const r = await send("export", {}); if (r.path) toast("Uloženo. Otevřel jsem ti složku."); }) }, "Uložit video do složky"), h("button", { onclick: act(() => send("show")) }, "Ukázat soubor"),
        h("button", { disabled: jobs, title: "Celý střih po stopách, všechno v něm jde dál upravit", onclick: act(() => send("premiere")) }, "Otevřít v Premiere")),
      S.premiere ? h("div", { class: "note" }, h("span", { class: "grow" }, S.premiere_edits === (S.edits || 0) ? (S.premiere.endsWith(".prproj") ? "Projekt je otevřený v Premiere a uložený na disku." : "Projekt pro Premiere je hotový. V Premiere dej File → Import a vyber ho.") + " Záznam, memy a zvuky nech na svém místě, projekt na ně jen ukazuje."
        : "Projekt pro Premiere je ze staršího střihu. Od té doby jsi střih změnil, nech ho udělat znovu."), h("button", { onclick: act(() => send("show", { what: "premiere" })) }, "Ukázat projekt")) : "",
      h("section", { class: "stack" }, h("div", { class: "row" }, h("h2", { class: "grow" }, "Náhledovky"), h("button", { disabled: jobs, onclick: act(() => send("thumbs")) }, S.thumbs?.length ? "Udělat jiné" : "Udělat náhledovky")),
        S.thumbs?.length ? h("div", { class: "thumbs" }, S.thumbs.map(t => h("img", { src: `/p/${S.id}/${t.file}?${t.made || S.output_at || ""}`, alt: t.words }))) : h("p", { class: "soft small" }, "Tři návrhy z nejsilnějších momentů.")),
      h("section", { class: "stack" }, h("div", { class: "row" }, h("h2", { class: "grow" }, "Shorts a TikTok"), h("button", { disabled: jobs, onclick: act(() => send("shorts")) }, S.shorts?.length ? "Udělat znovu" : "Udělat 4 Shorts")),
        S.shorts?.length ? h("div", { class: "shorts" }, S.shorts.map(s => h("div", { class: "stack" }, h("video", { src: `/p/${S.id}/${s.file}?${s.made || ""}`, controls: true, preload: "metadata" }), h("div", { class: "small" }, s.caption)))) : h("p", { class: "soft small" }, "Nejlepší momenty na výšku, s titulky."))),
    h("div", { class: "stack", style: { gap: "20px" } },
      h("div", { class: "panel" }, h("h2", {}, "Jak se to povedlo?"), h("p", { class: "soft small" }, "Napiš čas a co ti vadilo, každou věc na nový řádek."), text,
        h("div", { class: "row" }, h("button", { onclick: rate("bezva") }, "Bezva"), h("button", { onclick: rate("ok") }, "Ujde to"), h("button", { onclick: rate("trash") }, "Předělat")), said),
      rep ? h("div", { class: "panel" }, h("h2", {}, rep.problems.length ? `Kontrola našla ${many(rep.problems.length, "problém", "problémy", "problémů")}` : "Kontrola v pořádku"),
        h("p", { class: "soft small num" }, `${rep.w}×${rep.h}, ${time(rep.duration)}${rep.lufs != null ? `, hlasitost ${String(rep.lufs).replace(".", ",")} LUFS` : ""}`),
        rep.problems.length ? h("ul", { class: "plain" }, rep.problems.map(x => h("li", {}, h("button", { class: "linky", onclick: () => { video.currentTime = x.t; video.play(); } }, x.what)))) : "") : "",
      S.youtube ? h("div", { class: "panel" }, h("div", { class: "row" }, h("h2", { class: "grow" }, "Popis na YouTube"), h("button", { onclick: act(async () => { await navigator.clipboard.writeText(S.youtube); toast("Zkopírováno."); }) }, "Kopírovat")), h("pre", {}, S.youtube)) : "")));
}

// ---------------------------------------------------------------- start
(async () => {
  try {
    [conf, sys] = await Promise.all([api("settings"), api("system")]);
    const [id, to] = location.hash.slice(1).split("/");
    if (/^\d{8}-/.test(id)) await open(id, to).catch(() => { S = null; go("domu"); }); else go(["uceni", "kos"].includes(id) ? id : "domu");
  } catch (e) { view.replaceChildren(h("div", { class: "page" }, h("h1", {}, "Program se nespustil"), h("p", { class: "soft" }, e.message))); }
})();
