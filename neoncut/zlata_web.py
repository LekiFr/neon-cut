"""The rating page's API (neoncut/web/zlata.html). server.py hands every /api/zlata/… and /zlata/… request here.
Answers are (code, json) or ("file", path)."""
import threading
from pathlib import Path

from . import verze_uceni, zlata

_test = {"bezi": False}


def _moment(mid):
    m = zlata.momenty().get(mid)
    if not m:
        raise LookupError("moment nenalezen")
    return m


def _verze():
    import sys
    sys.path.insert(0, str(zlata.APP_DIR / "analyza"))
    from zlata_eval import verze
    return verze()


def _render(m):
    """The project's rendered video (final, else the preview) and where the moment is in it, or None."""
    st = zlata._load(m["projekt"]) or {}
    tl = st.get("timeline") or {}
    t = zlata._out_time(tl, m["take"], m["t"])
    d = zlata.PROJECTS_DIR / m["projekt"]
    f = next((d / n for n in ("neon_cut.mp4", "preview.mp4") if (d / n).exists()), None)
    return (f, t) if f and t is not None else (None, None)


def get(parts, q):
    if parts[0] == "zlata":                                     # files: /zlata/klip|zdroj|vystup/<id>
        m = _moment(parts[2].removesuffix(".mp4"))
        if parts[1] == "klip":
            return "file", zlata.klip_soubor(m)
        if parts[1] == "zdroj":
            tk = zlata._take(zlata._load(m["projekt"]) or {}, m["take"])
            return "file", Path(tk["path"]) if tk else None
        if parts[1] == "vystup":
            return "file", _render(m)[0]
        return 404, {}
    what = parts[2] if len(parts) > 2 else ""
    rater = q.get("hodnotitel", ["honza"])[0]
    if what == "schema":
        return 200, zlata.schema()
    if what == "stav":
        return 200, {**zlata.postup(rater), "uceni": verze_uceni.stav(), "test_bezi": _test["bezi"],
                     "sady_ok": {s: zlata.over_sadu(s) for s in zlata.sady()}}
    if what == "dalsi":
        m, rep = zlata.dalsi(q.get("sada", [None])[0] or None, rater, set(q.get("vynech", [""])[0].split(",")))
        return 200, {"hotovo": True} if not m else {"moment": zlata.detail(m), "opakovani": rep}
    if what == "moment":
        m = _moment(parts[3])
        mine = [s for s in zlata.stitky(vse=True) if s["moment"] == m["id"] and not s.get("opakovani")
                and not s.get("po_odhaleni") and s.get("hodnotitel", "honza") == rater]
        return 200, {"moment": zlata.detail(m), "stitek": mine[0] if mine else None}
    if what == "d_dalsi":                                       # layer D: test moments that are in the rendered video
        v = _verze()
        done = {(r["moment"], r["varianta"]) for r in zlata.vysledky_d() if r["verze"] == v}
        test = {i for s in zlata.sady() for i in zlata.manifest(s)["momenty"]}
        for mid in sorted(test, key=lambda i: zlata._h("d", i)):
            m = zlata.momenty()[mid]
            f, t = _render(m)
            if f and (mid, "") not in done:
                return 200, {"moment": zlata.detail(m), "video": f"/zlata/vystup/{mid}", "od": max(0.0, t - 12),
                             "bod": t, "do": t + 12, "verze": v, "soubor": f.name}
        return 200, {"hotovo": True, "verze": v}
    return 404, {"error": "nenalezeno"}


def post(parts, b):
    what = "/".join(parts[2:])
    rater = str(b.get("hodnotitel") or "honza")[:40]
    if what == "stitek":
        m = _moment(str(b.get("moment")))
        s = zlata.uloz_stitek(m["id"], b.get("kroky"), rater, opakovani=bool(b.get("opakovani")))
        p = zlata.program(m)
        human = (s["kroky"].get("zasah") or {}).get("volby") or {}
        return 200, {"ok": True, "program": p, "neoznacene": [a for a in (p.get("zasah") or []) if a not in human]}
    if what == "po_odhaleni":
        m = _moment(str(b.get("moment")))
        zlata.uloz_stitek(m["id"], {"zasah": {"volby": b.get("volby") or {}}}, rater, po_odhaleni=True)
        return 200, {"ok": True}
    if what == "moment":                                        # the user's own find (key M)
        tk = str(b.get("take") or "t00")
        t = float(b.get("t"))
        st = zlata._load(str(b.get("projekt"))) or {}
        take = zlata._take(st, tk)
        if not take or not (zlata.CLIP_BEFORE <= t <= take["duration"] - zlata.CLIP_AFTER):
            raise ValueError("moment musí být v záznamu a mít 40 s před a 20 s po")
        sk = b.get("skupina") if b.get("skupina") in zlata.SKUPINY else "nic se neděje"
        m = zlata.pridej_moment(b["projekt"], tk, t, sk, "uživatel", {"proc_vybran": str(b.get("proc") or "")[:200]})
        return 200, {"moment": m, "pozn": "testovací blok – moment čeká na další sadu (T2)" if m["cast"] == "test"
                     and m["id"] not in zlata._v_testu() else ""}
    if what == "d":
        m = _moment(str(b.get("moment")))
        r = zlata.uloz_d(m["id"], _verze(), b.get("kvalita"), b.get("prirozenost"), b.get("divak") or [],
                         b.get("chyby") or [], str(b.get("varianta") or ""), rater)
        return 200, {"ok": True, "d": r}
    if what == "uceni/otestuj":
        if _test["bezi"]:
            return 409, {"error": "Test už běží."}
        def go():
            _test["bezi"] = True
            try:
                verze_uceni.otestuj(lambda *a: None)
            finally:
                _test["bezi"] = False
        threading.Thread(target=go, daemon=True).start()
        return 200, {"ok": True}
    if what == "uceni/schval":
        return 200, {"ok": True, "verze": verze_uceni.schval(str(b.get("popis") or ""))["verze"]}
    if what == "uceni/vrat":
        return 200, {"ok": True, "verze": verze_uceni.vrat(int(b.get("verze")))["verze"]}
    return 404, {"error": "nenalezeno"}


def handle(kind, parts, data):
    """Errors become a readable 400 (a wrong click must never crash the server)."""
    try:
        return get(parts, data) if kind == "get" else post(parts, data)
    except (LookupError, ValueError, PermissionError, RuntimeError, TypeError) as e:
        return 400, {"error": str(e)}
