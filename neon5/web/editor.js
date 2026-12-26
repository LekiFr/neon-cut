// The finished cut: the video, its tracks and what is selected. Every change goes to the program, which keeps the cut whole.
import { $, h, toast, act, ask, time, many, seg } from "./core.js";

const TRACKS = [["clip", "Záběry"], ["pic", "Memy"], ["joke", "Vtipy, text"], ["sfx", "Zvuky"], ["music", "Hudba"]];
const ROW = { meme: "pic", vmeme: "pic", photo: "pic", look: "joke", text: "joke", sfx: "sfx", music: "music" };
const KIND = { meme: "Meme", vmeme: "Video meme", photo: "Obrázek", look: "Vtip", text: "Text", sfx: "Zvuk", music: "Hudba" };
const SHOT = { talk: "Řeč", hook: "Ukázka na začátku", action: "Akce", slowmo: "Zpomalení", freeze: "Zmrazený obraz", lapse: "Zrychlení", card: "Časová karta", film: "Cutscéna" };
const VIEW = [["pip", "Hra i kamera"], ["game", "Jen hra"], ["cam", "Kamera"], ["face", "Obličej"]], PLACE = [["top", "Nahoře"], ["middle", "Uprostřed"], ["bottom", "Dole"]];
const name = x => x.text || x.title?.replace(/\.\w{3,4}$/, "") || { gray: "Zešednutí", boom: "Úder" }[x.style] || KIND[x.type];

export function editor(box, ctx) {
  const S = () => ctx.S, tl = () => S().timeline, T = () => tl() ? tl().frames / 30 : 0;
  let zoom = 8, chosen = null, range = null, tab = "sel", now = 0, raf = 0, place = "middle";
  const video = h("video", { controls: true, preload: "metadata" }), screen = h("div", { class: "screen" }), side = h("div", { class: "side" });
  const inner = h("div", { class: "inner" }), tracks = h("div", { class: "tracks" }, inner), head = h("div", { class: "head" }), tools = h("div", { class: "tools" }), clock = h("b", { class: "num" }, "0:00.0");
  box.className = "page";
  box.append(h("div", { class: "editor" }, h("div", { class: "stage" }, screen, side), h("div", {}, h("div", { class: "track-area" }, h("div", { class: "track-names" }, TRACKS.map(([, n]) => h("span", {}, n))), tracks), tools)));
  const item = id => tl()?.items.find(x => x.id === id), clip = id => tl()?.clips.find(c => c.id === id);
  const px = t => t * zoom + "px";

  async function edit(op, keep) {
    await ctx.send("edit", op);
    if (chosen && !item(chosen) && !clip(chosen)) chosen = null;
    if (!keep) range = null;
    draw();
  }

  // -- the video
  function drawScreen() {
    const s = S(), preview = s.preview, file = preview || s.output, at = preview ? s.preview_at : s.output_at, edits = preview ? s.preview_edits : s.output_edits, busy = ctx.running();
    const note = !tl() ? "" : s.stale ? h("div", { class: "note warn" }, h("span", { class: "grow" }, "Nastavení nebo výběr scén se změnil. Tenhle střih je ještě podle starého."), h("button", { class: "main", disabled: busy, onclick: act(() => ctx.render(true, !s.edits)) }, "Sestříhat znovu"))
      : file && edits !== (s.edits || 0) ? h("div", { class: "note" }, h("span", { class: "grow" }, "Video ještě neukazuje tvoje poslední úpravy."), h("button", { disabled: busy, onclick: act(() => ctx.render(true)) }, "Obnovit náhled")) : "";
    const src = file ? `/p/${s.id}/${file}?${at || ""}` : "";
    if (src && video.dataset.src !== src) { video.dataset.src = src; video.src = src; video.currentTime = now; }
    screen.replaceChildren(file ? video : h("div", { class: "empty" }, h("h2", {}, tl() ? "Střih je připravený" : "Scény jsou vybrané"), h("p", { class: "soft" }, tl() ? "Aby šel přehrát, potřebuje náhled." : "Teď je sestříhám, přidám zoomy, memy, zvuky a hudbu."), h("button", { class: "main big", disabled: busy, onclick: act(() => ctx.render(true)) }, "Udělat náhled")), note || h("div"));
  }

  // -- the tracks
  function drawTracks() {
    inner.replaceChildren();
    if (!tl()) return;
    inner.style.width = px(T() + 4);
    const step = [1, 2, 5, 10, 30, 60, 120, 300].find(s => s * zoom >= 62) || 600, ruler = h("div", { class: "ruler" });
    for (let t = 0; t <= T(); t += step) ruler.append(h("span", { style: { left: px(t) } }, time(t)));
    ruler.onpointerdown = rulerDown;
    const rows = Object.fromEntries(TRACKS.map(([k]) => [k, h("div", { class: "track", "data-row": k })]));
    let odd = false, scene = null;
    const title = Object.fromEntries((S().scenes || []).map(s => [s.id, s.title]));
    for (const c of tl().clips) {
      if (c.scene !== scene) { odd = !odd; scene = c.scene; }
      rows.clip.append(bar(c.id, c.start / 30, (c.start + c.frames) / 30, "clip" + (odd ? " odd" : ""), c.kind === "talk" ? title[c.scene] || "" : SHOT[c.kind]));
    }
    for (const x of tl().items) {
      const row = ROW[x.type];
      if (!row || x.type === "look" && x.style === "none" || x.kind === "meme_sound") continue;
      rows[row].append(bar(x.id, x.t0, x.t1, (x.user ? "user " : "") + row, name(x), true));
    }
    inner.append(ruler, ...Object.values(rows), range ? h("div", { class: "range", style: { left: px(range[0]), width: px(range[1] - range[0]) } }) : "", head);
    drawHead();
  }

  function bar(id, a, b, cls, text, moves) {
    const el = h("button", { type: "button", class: `x ${cls}${chosen === id ? " sel" : ""}`, title: text, "data-id": id, style: { left: px(a), width: Math.max(4, (b - a) * zoom) + "px", border: 0, fontWeight: 400, textAlign: "left" }, onclick: () => pick(id) }, text,
      moves && (b - a) * zoom > 22 ? [h("i", { class: "edge l" }), h("i", { class: "edge r" })] : "");
    if (moves) el.onpointerdown = e => drag(e, el, id, a, b);
    return el;
  }

  function drag(e, el, id, a, b) {
    if (e.button || ctx.running()) return;
    const edge = e.target.classList.contains("l") ? "l" : e.target.classList.contains("r") ? "r" : "", x0 = e.clientX;
    let d = 0;
    el.setPointerCapture(e.pointerId);
    el.onpointermove = m => {
      d = (m.clientX - x0) / zoom;
      if (Math.abs(m.clientX - x0) < 4) { d = 0; return; }
      const l = edge === "r" ? a : a + d, r = edge === "l" ? b : b + d;
      el.style.left = px(l); el.style.width = Math.max(4, (r - l) * zoom) + "px";
    };
    el.onpointerup = el.onpointercancel = async () => {
      el.onpointermove = el.onpointerup = el.onpointercancel = null;
      if (!d) return;
      chosen = id;
      try { await edit(edge ? { op: "span", id, t0: edge === "l" ? a + d : a, t1: edge === "r" ? b + d : b } : { op: "move", id, t: a + d }, true); } catch (err) { toast(err.message, true); draw(); }
    };
  }

  function rulerDown(e) {
    const at = m => Math.max(0, Math.min(T(), (m.clientX - inner.getBoundingClientRect().left) / zoom)), a = at(e), el = e.currentTarget;
    seek(a);
    range = null;
    el.setPointerCapture(e.pointerId);
    el.onpointermove = m => {
      const b = at(m);
      range = Math.abs(b - a) * zoom > 5 ? [Math.min(a, b), Math.max(a, b)] : null;
      $(".range", inner)?.remove();
      if (range) inner.append(h("div", { class: "range", style: { left: px(range[0]), width: px(range[1] - range[0]) } }));
    };
    el.onpointerup = () => { el.onpointermove = el.onpointerup = null; drawTools(); };
  }

  function seek(t) { now = Math.max(0, Math.min(T(), t)); if (video.src) video.currentTime = now; drawHead(); }
  function drawHead() { head.style.left = px(now); clock.textContent = time(now, true); }
  function follow() {
    raf = requestAnimationFrame(follow);
    if (video.paused || !video.src) return;
    now = video.currentTime;
    drawHead();
    const x = now * zoom;
    if (x < tracks.scrollLeft || x > tracks.scrollLeft + tracks.clientWidth - 60) tracks.scrollLeft = x - 80;
  }
  video.addEventListener("seeked", () => { if (video.paused) { now = video.currentTime; drawHead(); } });

  function pick(id) {
    chosen = id;
    tab = "sel";
    for (const el of inner.querySelectorAll(".x")) el.classList.toggle("sel", el.dataset.id === id);
    const x = item(id), c = clip(id);
    seek(x ? x.t0 : c.start / 30);
    drawSide();
  }

  // -- under the tracks
  function drawTools() {
    const busy = ctx.running(), s = S();
    tools.replaceChildren(clock, h("button", { disabled: busy || !s.can_undo, title: "Ctrl+Z", onclick: act(() => edit({ op: "undo" })) }, "Zpět o krok"),
      ...range ? [h("button", { class: "main", disabled: busy, onclick: act(() => { const [a, b] = range; now = a; return edit({ op: "cut", a, b }); }) }, `Vystřihnout ${time(range[0], true)} až ${time(range[1], true)}`), views(null, ...range)] : [h("span", { class: "soft small cut-text" }, "Úsek označíš tažením po časové ose. Pak ho můžeš vystřihnout nebo v něm ukázat kameru.")],
      h("span", { class: "grow" }), s.edits && s.has_auto ? h("button", { class: "quiet", disabled: busy, onclick: act(async () => { if (await ask("Zahodit tvoje úpravy?", "Vrátí se střih, jak ho udělal program. Jde to vzít zpět přes Zpět o krok.", "Zahodit úpravy")) await edit({ op: "reset" }); }) }, `Zahodit ${many(s.edits, "úpravu", "úpravy", "úprav")}`) : "",
      h("input", { type: "range", min: 1, max: 60, value: zoom, "aria-label": "Přiblížení časové osy", style: { width: "120px" }, oninput: e => { const mid = (tracks.scrollLeft + tracks.clientWidth / 2) / zoom; zoom = +e.target.value; drawTracks(); tracks.scrollLeft = mid * zoom - tracks.clientWidth / 2; } }),
      h("button", { disabled: busy || !tl(), title: "Celý střih po stopách, všechno v něm jde dál upravit. Finální video k tomu není potřeba.", onclick: act(() => ctx.send("premiere")) }, "Otevřít v Premiere"),
      h("button", { class: "main", disabled: busy || !tl(), onclick: act(() => ctx.render(false)) }, "Vyrobit finální video"));
  }

  // what is seen from a to b; only where the camera is a picture of its own
  function views(value, a, b) {
    if (!tl().clips.some(c => c.view && c.start / 30 < b && (c.start + c.frames) / 30 > a)) return "";
    const box = seg(VIEW, value, what => act(() => edit({ op: "view", what, a, b }))(), "Co je vidět");
    for (const x of box.children) x.disabled = ctx.running();
    return box;
  }

  // -- the side panel
  function drawSide() {
    side.replaceChildren(seg([["sel", "Vybrané"], ["files", "Přidat"], ["look", "Styl"], ["skip", "Vynechané"]], tab, v => { tab = v; drawSide(); }, "Panel"), ({ sel: selected, files, look: () => ctx.lookPanel(draw), skip: skipped })[tab]());
  }

  function selected() {
    const x = item(chosen), c = clip(chosen), busy = ctx.running();
    if (c) {
      const s = S().scenes?.find(s => s.id === c.scene), a = c.start / 30, b = (c.start + c.frames) / 30;
      return h("div", { class: "stack" }, h("h2", {}, s?.title || SHOT[c.kind]), h("p", { class: "soft small num" }, `${SHOT[c.kind]}, ${time(a, true)} až ${time(b, true)}, v záznamu ${time(c.src_in)}`), s?.why ? h("p", {}, s.why) : "",
        views(c.view, a, b),
        c.near ? h("div", { class: "row wrap" }, h("span", { class: "grow soft small" }, c.why || "Záběr je přiblížený."), h("button", { disabled: busy, onclick: act(() => edit({ op: "still", id: c.id })) }, "Zrušit přiblížení")) : "",
        h("button", { disabled: busy, onclick: act(() => edit({ op: "cut", a, b })) }, "Vystřihnout tenhle záběr"),
        s ? h("button", { disabled: busy, onclick: act(() => { const cs = tl().clips.filter(k => k.scene === c.scene && k.kind !== "hook"); return edit({ op: "cut", a: Math.min(...cs.map(k => k.start)) / 30, b: Math.max(...cs.map(k => k.start + k.frames)) / 30 }); }) }, "Vystřihnout celou scénu") : "");
    }
    if (!x) return decisions();
    const src = x.path && `/src/${S().id}?p=${encodeURIComponent(x.path)}`, num = (label, value, set) => h("label", { class: "field" }, h("span", {}, label), h("input", { type: "number", step: .1, min: 0, value: value.toFixed(1), disabled: busy, onchange: act(e => set(+e.target.value)) }));
    const media = !src ? "" : x.type === "meme" || x.type === "photo" ? h("img", { src, alt: name(x) }) : x.type === "vmeme" ? h("video", { src, controls: true }) : h("audio", { src, controls: true });
    return h("div", { class: "stack", style: { gap: "14px" } }, h("div", {}, h("h2", {}, name(x)), h("p", { class: "soft small" }, KIND[x.type])), media, h("p", {}, x.why || ""),
      x.type === "text" && x.user ? words(x) : "",
      h("div", { class: "row wrap" }, num("Začátek (s)", x.t0, v => edit({ op: "move", id: x.id, t: v })), num("Délka (s)", x.t1 - x.t0, v => edit({ op: "span", id: x.id, t0: x.t0, t1: x.t0 + v })),
        ["vmeme", "sfx", "music"].includes(x.type) ? num("Od místa v souboru", x.off || 0, v => edit({ op: "source", id: x.id, off: v })) : ""),
      h("div", { class: "row" }, h("button", { disabled: busy, onclick: act(() => edit({ op: "del", ids: [x.id] })) }, "Vyhodit ze střihu"), h("button", { class: "quiet", onclick: () => { chosen = null; draw(); } }, "Zpět na seznam")));
  }

  // everything a viewer notices, one under another: quick to go through before the final
  function decisions() {
    const ok = S().approvals || {}, busy = ctx.running(), near = (tl()?.clips || []).filter(c => c.near === 2).map(c => ({ id: c.id, t0: c.start / 30, why: c.why, zoom: true }));
    const xs = (tl()?.items || []).filter(x => ["meme", "vmeme", "photo", "look"].includes(x.type) && !x.owner).concat(near).sort((a, b) => a.t0 - b.t0);
    if (!tl()) return h("p", { class: "soft" }, "Tady uvidíš, co jsem do videa přidal a proč.");
    return h("div", { class: "stack" }, h("p", { class: "soft small" }, "Klikni na cokoliv na časové ose, nebo projdi memy, vtipy a přiblížení tady."), xs.length ? xs.map(x => h("div", { class: "row", style: { alignItems: "flex-start" } },
      h("div", { class: "grow" }, h("button", { class: "linky", onclick: () => { seek(x.t0 - 2); if (video.src) video.play(); } }, `${time(x.t0)} ${ok[x.id] ? "✓ " : ""}`, x.zoom ? "Přiblížení" : name(x)), h("div", { class: "soft small" }, x.why)),
      h("button", { class: "quiet", disabled: busy, onclick: act(async () => { if (x.zoom) return edit({ op: "still", id: x.id }); await ctx.send("verdict", { id: x.id, ok: false }); draw(); }) }, "Vyhodit"),
      ok[x.id] || x.zoom ? "" : h("button", { class: "quiet", disabled: busy, onclick: act(async () => { await ctx.send("verdict", { id: x.id, ok: true }); drawSide(); }) }, "Nechat"))) : h("p", { class: "soft" }, "Ve střihu nejsou žádné memy ani vtipy."));
  }

  // the user's own words over the picture; x: those already there
  function words(x) {
    const busy = ctx.running() || !tl(), at = x ? x.place : place;
    const text = h("input", { type: "text", maxlength: 90, value: x ? x.text : "", placeholder: "Třeba: JSI V POHO BRO?", disabled: busy });
    const put = (where = at) => edit({ op: "say", id: x?.id, text: text.value, place: where, t: now }, true);
    return h("form", { class: "stack", onsubmit: e => { e.preventDefault(); act(() => put(x ? at : place))(); } }, h("label", { class: "field" }, h("span", {}, "Vlastní text"), text),
      h("div", { class: "row wrap" }, seg(PLACE, at, v => { if (x) act(() => put(v))(); else place = v; }, "Kde bude"), h("button", { type: "submit", disabled: busy }, x ? "Přepsat" : "Vložit text")));
  }

  function files() {
    const s = S(), busy = ctx.running() || !tl(), put = (m, what) => act(() => edit({ op: "add", what, path: m.path, t: now }, true));
    return h("div", { class: "stack" }, h("p", { class: "soft small" }, "Tvoje vlastní texty, zvuky, obrázky a videa. Vloží se tam, kde stojí modrá čára."), words(),
      h("button", { onclick: act(async () => { await ctx.send("media", { paths: await ctx.pickFiles("media") }); drawSide(); }) }, "Přidat soubory"),
      h("div", { class: "media" }, (s.media || []).map(m => h("div", { class: "row wrap" }, h("span", { class: "grow cut-text", title: m.path }, m.name),
        m.kind === "audio" ? [h("button", { disabled: busy, onclick: put(m, "sfx") }, "Zvuk"), h("button", { disabled: busy, onclick: put(m, "music") }, "Hudba")] : h("button", { disabled: busy, onclick: put(m, "meme") }, "Vložit"),
        h("button", { class: "quiet", "aria-label": `Odebrat ${m.name}`, onclick: act(async () => { await ctx.send("media", { remove: m.path }); drawSide(); }) }, "Odebrat")))));
  }

  function skipped() {
    const xs = tl()?.skipped || [];
    return h("div", { class: "stack" }, h("p", { class: "soft small" }, "Co jsem chtěl přidat a nakonec vynechal."), h("ul", { class: "plain" }, xs.map(x => h("li", {}, h("button", { class: "linky num", onclick: () => seek(x.t) }, time(x.t)), ` ${x.what}`, h("div", { class: "soft small" }, x.why)))));
  }

  function keys(e) {
    if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || $("#dialog").open) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); if (S().can_undo && !ctx.running()) act(() => edit({ op: "undo" }))(); }
    else if (e.key === "Delete" && item(chosen) && !ctx.running()) act(() => edit({ op: "del", ids: [chosen] }))();
    else if (e.key === " " && video.src && e.target.tagName !== "BUTTON" && e.target !== video) { e.preventDefault(); video.paused ? video.play() : video.pause(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); seek(now + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 5 : 1)); }
  }

  function draw() { drawScreen(); drawTracks(); drawTools(); drawSide(); }
  document.addEventListener("keydown", keys);
  requestAnimationFrame(() => { if (tl()) zoom = Math.max(1, Math.min(60, Math.round(tracks.clientWidth / Math.min(T(), 150)))); draw(); });
  follow();
  return () => { document.removeEventListener("keydown", keys); cancelAnimationFrame(raf); video.pause(); };
}
