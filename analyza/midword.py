"""How many shots start or end inside a spoken word (a clipped syllable), per project timeline."""
import bisect, glob, json, sys

def count(p):
    tl = p.get("timeline") or {}
    ws = {}
    for u in p.get("units", []):
        ws.setdefault(u["take"], []).extend((w["s"], w["e"], w["w"]) for w in u["words"])
    for k in ws:
        ws[k].sort()
    bad = []
    for c in tl.get("clips", []):
        if c["kind"] in ("card", "lapse", "freeze"):
            continue
        L = ws.get(c["take"], [])
        for t, side in ((c["src_in"], "začátek"), (c["src_out"], "konec")):
            i = bisect.bisect_right(L, (t, 9e9, "")) - 1
            if i >= 0 and L[i][0] + 0.06 < t < L[i][1] - 0.06:
                bad.append((side, round(t, 2), L[i][2]))
    return len(tl.get("clips", [])), bad

if __name__ == "__main__":
    for f in sorted(glob.glob(r"C:\Users\Honza\Desktop\neon cut\data\projects2\*\project.json")):
        n, bad = count(json.load(open(f, encoding="utf-8")))
        if n:
            print(f.split("\\")[-2][:24], n, "záběrů,", len(bad), "uvnitř slova", bad[:3] if "-v" in sys.argv else "")
