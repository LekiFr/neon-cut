// Small helpers shared by all pages. Text from a transcript or a file name never becomes HTML: everything goes through h().
export const $ = (s, el = document) => el.querySelector(s);

export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k in el && k !== "list" && !k.startsWith("aria")) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter(x => x != null && x !== false));
  return el;
}

export async function api(path, body) {
  let r, data;
  try {
    r = await fetch("/api/" + path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    data = await r.json();
  } catch { throw new Error("Program neodpovídá. Zavři okno a otevři NEON CUT znovu."); }
  if (!r.ok) throw new Error(data.error || "Něco se nepovedlo.");
  return data;
}

let timer;
export function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "on" + (bad ? " bad" : "");
  clearTimeout(timer);
  timer = setTimeout(() => (t.className = ""), bad ? 7000 : 3000);
}

// runs an action of a button: it is off while it works, an error is shown in words
export const act = fn => async e => {
  const b = e?.currentTarget;
  if (b?.tagName === "BUTTON") b.disabled = true;
  try { await fn(e); } catch (err) { toast(err.message, true); } finally { if (b?.tagName === "BUTTON") b.disabled = false; }
};

export function ask(title, text, yes, no = "Zpět") {
  return new Promise(done => {
    const d = $("#dialog");
    d.replaceChildren(h("div", { class: "stack" }, h("h2", {}, title), h("p", { class: "soft" }, text),
      h("div", { class: "row" }, h("button", { onclick: () => d.close() }, no), h("button", { class: "main", onclick: () => d.close("yes") }, yes))));
    d.onclose = () => { const v = d.returnValue === "yes"; d.returnValue = ""; done(v); };
    d.showModal();
  });
}

export function time(t, tenths) {
  t = Math.max(0, t);
  const s = tenths ? (t % 60).toFixed(1).padStart(4, "0") : String(Math.floor(t % 60)).padStart(2, "0"), m = Math.floor(t / 60);
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${s}` : `${m}:${s}`;
}
export const about = s => { const m = Math.round(s / 60); return m < 1 ? "méně než minuta" : m < 60 ? `asi ${m} min` : `asi ${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`; };
export const many = (n, one, few, lot) => `${n} ${n === 1 ? one : n > 1 && n < 5 ? few : lot}`;

// the recording as a tube, lit where it is in the video
export function tube(takes, scenes, cls = "", pick) {
  const total = takes.reduce((a, t) => a + t.duration, 0) || 1, start = {};
  let at = 0;
  for (const t of takes) { start[t.id] = at; at += t.duration; }
  return h("div", { class: "tube " + cls, role: "img", "aria-label": "Záznam a místa, která jsou ve videu" }, scenes.filter(s => pick || s.selected).map(s =>
    h("i", { class: s.selected ? (s.mine ? "mine" : "") : "off", title: pick ? `${time(s.s)} ${s.title || s.text || ""}`.slice(0, 90) : null, onclick: pick && (() => pick(s)),
      style: { left: 100 * (start[s.take] + s.s) / total + "%", width: 100 * (s.e - s.s) / total + "%" } })));
}

export function seg(options, value, set, label) {
  const box = h("div", { class: "seg", role: "group", "aria-label": label });
  for (const [v, name] of options) {
    box.append(h("button", { type: "button", "aria-pressed": String(v === value), onclick: e => {
      for (const b of box.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
      set(v);
    } }, name));
  }
  return box;
}
export const check = (label, note, value, set) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: value, onchange: e => set(e.target.checked) }),
  h("span", {}, label, note && h("div", { class: "soft small" }, note)));
export const field = (label, el) => h("label", { class: "field" }, h("span", {}, label), el);
export const select = (options, value, set) => {
  const s = h("select", { onchange: e => set(e.target.value) }, options.map(([v, n]) => h("option", { value: v }, n)));
  s.value = value;
  return s;
};
