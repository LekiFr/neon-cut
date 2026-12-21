"""Pictures of what the player names show the REAL look (the user, 19. 12.: "Shakira v realitě, ne v battlepassu;
Thor jak vypadal ve filmu; celý internet, ne jen Wikipedie"). Offline: Wikipedia, Wikidata and Openverse are simulated.

    python analyza/test_obrazky.py     → OK / FAIL, exit 1 on any FAIL; checks() is also run by regrese.py"""
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import assets                                          # noqa: E402

WIKI = {   # search query (en) → page; None = nothing found
    "Shakira": {"title": "Shakira", "description": "Colombian singer-songwriter", "thumbnail": {"source": "img://shakira"}},
    "Thor Marvel Cinematic Universe": {"title": "Thor (Marvel Cinematic Universe)", "description": "Character in the Marvel Cinematic Universe"},
    "Dan": {"title": "Dan", "description": "Topics referred to by the same term"},
    "Fortnite": {"title": "Fortnite", "description": "2017 video game", "thumbnail": {"source": "img://fn"}},
    "Lamborghini Aventador": {"title": "Lamborghini Aventador", "description": "Sports car produced by Lamborghini"},
    "AK-47": {"title": "AK-47", "description": "Soviet assault rifle", "thumbnail": {"source": "img://ak"}},
}
OPENVERSE = {"Lamborghini Aventador": [{"title": "Lamborghini Aventador cosplay figure", "url": "img://toy"},
                                      {"title": "Lamborghini Aventador LP 700-4", "url": "img://lambo", "license": "by",
                                       "creator": "Someone", "foreign_landing_url": "https://flickr.com/x"}],
             "Dan": [{"title": "Dan", "url": "img://friend"}]}
calls = []


def fake_wiki(url):
    import urllib.parse as up
    q = up.parse_qs(up.urlparse(url).query)
    calls.append(url)
    if "openverse" in url:
        return {"results": OPENVERSE.get(q["q"][0], [])}
    if "wikidata" in url:
        if "claims" in q.get("props", [""])[0] and "Q24046102" in q["ids"][0] and "labels" not in q["props"][0]:
            return {"entities": {"Q24046102": {"claims": {"P175": [{"mainsnak": {"datavalue": {"value": {"id": "Q1"}}}}]}}}}
        return {"entities": {"Q1": {"labels": {"en": {"value": "Chris Hemsworth"}}, "claims": {"P18": [1]}}}}
    if "pageprops" in url:
        return {"query": {"pages": {"1": {"pageprops": {"wikibase_item": "Q24046102"}}}}}
    if "titles=Chris" in url:
        return {"query": {"pages": {"2": {"title": "Chris Hemsworth", "thumbnail": {"source": "img://hemsworth"}}}}}
    if "cs.wikipedia" in url:
        return {"query": {"pages": {}}}
    page = WIKI.get(q.get("gsrsearch", [""])[0])
    return {"query": {"pages": {"1": page}}} if page else {}


def fake_get(url, timeout=15):
    from PIL import Image
    calls.append(url)
    b = io.BytesIO()
    Image.new("RGB", (80, 60), (200, 30, 90)).save(b, "PNG")
    return b.getvalue()


def checks():
    tmp = Path(tempfile.mkdtemp(prefix="obrazky_"))
    saved = assets.WEB, assets._wiki, assets._get, assets.skins
    assets.WEB, assets._wiki, assets._get = tmp, fake_wiki, fake_get
    assets.skins = lambda: [{"n": "Thor", "img": "img://thor-skin", "series": "MARVEL SERIES"},
                            {"n": "Shakira", "img": "img://shakira-skin", "series": "Icon Series"},
                            {"n": "Jonesy the First", "img": "img://jonesy-skin", "series": ""}]
    out = []
    try:
        r = assets.skin("shakira")
        out.append(("Shakira (skin Icon) → skutečná zpěvačka z Wikipedie, ne skin", r and r["title"] == "Shakira"
                    and "img://shakira" in calls and "img://shakira-skin" not in calls))
        r = assets.skin("thor")
        out.append(("Thor (skin Marvel) → herec z filmu (Chris Hemsworth), ne skin", r and "Chris Hemsworth" in r["title"]
                    and "img://hemsworth" in calls and "img://thor-skin" not in calls))
        r = assets.skin("jonesy the first")
        out.append(("čistě herní postava (bez série) → obrázek skinu", r and "Fortnite skin" in r["credit"]))
        out.append(("jméno kamaráda (rozcestník) → nic, ani z Openverse", assets.real("Dan") is None and "img://friend" not in calls))
        out.append(("hra sama (video game) → nic", assets.real("Fortnite") is None))
        r = assets.real("AK-47")
        out.append(("zbraň jedním slovem (AK-47) → skutečná fotka", r and r["title"] == "AK-47"))
        r = assets.real("Lamborghini Aventador")
        out.append(("auto bez fotky na Wikipedii → Openverse, figurka/cosplay odmítnuta", r and "img://lambo" in calls
                    and "img://toy" not in calls and "CC BY" in r["credit"]))
        ov = [c for c in calls if "openverse" in c]
        out.append(("Openverse jen s licencí pro komerční použití a úpravy", ov and all("commercial%2Cmodification" in c
                    or "commercial,modification" in c for c in ov)))
        n = len(calls)
        assets.real("Shakira")
        out.append(("výsledek se pamatuje (žádný nový dotaz)", len(calls) == n))
    finally:
        assets.WEB, assets._wiki, assets._get, assets.skins = saved
    return out


if __name__ == "__main__":
    res = checks()
    for name, ok in res:
        print(("OK   " if ok else "FAIL ") + name)
    print(f"{sum(bool(o) for _, o in res)}/{len(res)} v pořádku")
    sys.exit(0 if all(o for _, o in res) else 1)
