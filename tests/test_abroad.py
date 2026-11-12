"""python3 tests/test_abroad.py: outlets in other languages, their translation, and what a hazard's figures are allowed to say."""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "paper"))
os.environ["PAPER_DATA"] = tempfile.mkdtemp(prefix="paper-test")
os.environ.pop("PAPER_AUTH", None)
os.environ.pop("PAPER_PASSWORD", None)
import abroad  # noqa: E402
import server as s  # noqa: E402
import settings  # noqa: E402

s.init_db()
NOW = int(time.time())

# the lists themselves
assert len({f[2] for f in s.FEEDS}) == len(s.FEEDS), "no feed is read twice"
assert all(lang in abroad.LANGUAGES and url.startswith("https://") for lang, _, url in abroad.FEEDS)
assert len({f[2] for f in abroad.FEEDS}) == len(abroad.FEEDS) and not {f[2] for f in abroad.FEEDS} & {f[2] for f in s.FEEDS}
assert all(any(f[0] == lang for f in abroad.FEEDS) for lang in abroad.LANGUAGES), "every language offered has an outlet"

# which languages are read
settings.update({"LANGUAGES": ""})
assert s.languages() == set() and len(s.all_feeds()) == len(s.FEEDS), "English only until asked"
settings.update({"LANGUAGES": "es, FR  nonsense"})
assert s.languages() == {"es", "fr"} and {f[3] for f in s.all_feeds() if len(f) == 4} == {"es", "fr"}
settings.update({"LANGUAGES": "all"})
assert s.languages() == set(abroad.LANGUAGES)

# translation: off, headlines run as written
item = lambda t, src, lang=None, ts=NOW: {"t": t, "u": f"https://{src.lower().replace(' ', '')}.example/{abs(hash(t))}", "src": src, "desk": "world", "ts": ts, "sum": "resumen", "img": None, **({"lang": lang} if lang else {})}
wire = [item("Ships held at the strait as talks stall", "BBC"), item("Barcos retenidos en el estrecho mientras se estancan las conversaciones", "El Pais", "es"), item("El horóscopo de hoy", "El Pais", "es")]
settings.update({"TRANSLATE": False})
assert s.in_english(wire) == wire

# on: a headline waits for its English, is asked for once, and a line that isn't news never runs
settings.update({"TRANSLATE": True})
s.ai.ready = lambda: True
asked = []
s.ai.ask = lambda system, text, **k: (asked.append(text), "1\tShips held at the strait while talks stall\n2\t-")[1]
assert [i["src"] for i in s.in_english(wire)] == ["BBC"], "nothing untranslated reaches the wire"
for _ in range(100):
    if not s.TRANSLATING.locked():
        break
    time.sleep(.02)
out = s.in_english(wire)
assert len(asked) == 1 and asked[0].count("\n") == 1 and "<" not in s.TRANSLATE_SYSTEM
assert [(i["t"], i.get("o")) for i in out if i.get("lang")] == [("Ships held at the strait while talks stall", wire[1]["t"])], out
assert out[1]["sum"] == "", "a Spanish summary doesn't sit under an English headline"
s.TRANSLATED.clear()
assert s.translations()[wire[1]["t"]].startswith("Ships held") and s.translations()[wire[2]["t"]] == "-", "and both are kept, so a restart pays for nothing twice"

# a report from abroad joins the story the paper already carries, and an outlet the reader can read leads it
story = s.cluster(out + [item("Unrelated budget vote passes in parliament tonight", "NPR")])
held = next(c for c in story if len(c["outlets"]) == 2)
assert held["src"] == "BBC" and "lang" not in held and [o.get("lang") for o in held["outlets"]] == ["es", None] or [o.get("lang") for o in held["outlets"]] == [None, "es"], held
alone = s.cluster([i for i in out if i.get("lang")])[0]
assert alone["lang"] == "es" and alone["o"] == wire[1]["t"]
many = [item(f"alpha{n} beta{n} gamma{n} delta{n}", f"Outlet {n % 7}", ts=NOW - n) for n in range(400)]
assert len(s.cluster(many)) == 400 and len(s.cluster(many + many)) == 400, "the index groups exactly as the pairwise pass did"

# the ceiling: when the day's translations are spent the wire carries on without the new ones
s.TRANSLATED.clear()
with s.db() as c:
    c.execute("DELETE FROM finds")
    c.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", ("finds:translate", s.json.dumps({"day": s.utc_day(), "n": s.FIND_DAILY["translate"]})))
asked.clear()
assert [i["src"] for i in s.in_english(wire)] == ["BBC"]
time.sleep(.2)
assert not asked and not s.TRANSLATING.locked()

# a story's page in English: every paragraph, escaped, and half an answer is no answer
page = {"title": "Titular", "deck": "Resumen", "body": "<p>Uno <a href=\"https://x.example\">dos</a>.</p><h2>Tres</h2><p>Cuatro</p>"}
s.ai.ask = lambda system, text, **k: "1\tHeadline\n2\tSummary\n3\tOne & two.\n4\tThree\n5\tFour"
got = s.page_english(page, "https://x.example/a")
assert got == {"title": "Headline", "deck": "Summary", "body": "<p>One &amp; two.</p><h2>Three</h2><p>Four</p>"}, got
s.ai.ask = lambda system, text, **k: "1\tHeadline"
try:
    s.page_english(page, "https://x.example/b")
    raise AssertionError("half a translation printed")
except ValueError:
    pass

# a batch the provider refuses is dropped after two tries, so it can't stand at the head of the queue for good
s.TRANSLATED.clear()
with s.db() as c:
    c.execute("DELETE FROM finds")
    c.execute("DELETE FROM meta WHERE k = 'finds:translate'")
def _refuse(system, text, **k):
    raise OSError("refused")
s.ai.ask = _refuse
for _ in range(2):
    s.in_english(wire)
    for _ in range(100):
        if not s.TRANSLATING.locked():
            break
        time.sleep(.02)
assert s.TRANSLATED.get(wire[1]["t"]) == "-" and not s.TRANSLATING.locked()
assert s.hazard_head({"kind": "earthquake", "name": "Earthquake in Chile", "country": "Chile", "severity_text": "Magnitude 6.1."}) == "Magnitude 6.1 earthquake in Chile", "a stray full stop is not a number"

# hazards: a headline a person would write, and what the figures mean
assert s.hazard_head({"kind": "cyclone", "name": "MURASU-26", "country": "India"}) == "Cyclone Murasu, India"
assert s.hazard_head({"kind": "earthquake", "name": "Earthquake in China", "country": "China", "severity_text": "Magnitude 7M, Depth:18km"}) == "Magnitude 7 earthquake in China"
assert s.hazard_head({"kind": "drought", "name": "Northern South America, Panama Isthmus-2026", "country": "Aruba, , Brazil, Colombia, Panama"}) == "Drought in Northern South America, Panama Isthmus"
assert s.places_of("Aruba, , Brazil") == "Aruba, Brazil"
assert s.as_big_as(1735191) == "about the size of Alaska" and s.as_big_as(64.8) == "about the size of Manhattan" and s.as_big_as(5) == ""
day = 86400
drought = {"kind": "drought", "alert": "orange", "current": True, "from_ts": NOW - int(4.15 * 365.25 * day), "to_ts": NOW, "severity_text": "Medium impact for agricultural drought in 1735191 km2"}
facts, over = s.hazard_facts(drought, {"regions": [["High", "Aruba", "Aruba"], ["High", "Cesar", "Colombia"], ["High", "Sucre", "Colombia"], ["Medium", "Para", "Brazil"]]}, NOW)
assert not over and facts[0] == "Farmland is short of water across 1,735,191 square kilometres, about the size of Alaska."
assert "Of the 4 regions it covers, 3 are at the worst of three levels: Aruba; Colombia: Cesar, Sucre." in facts and any("more than four years on" in f for f in facts)
quake = {"kind": "earthquake", "alert": "orange", "current": False, "from_ts": NOW - 21 * day, "to_ts": NOW - 21 * day, "severity_text": "Magnitude 7M, Depth:18km"}
facts, over = s.hazard_facts(quake, {"impact": [["People within 20 km", "11,438"], ["People within 200 km", "466,747"]]}, NOW)
assert over and facts[0].startswith("It struck 18 km below ground, which is shallow") and "11,438 people live within 20 km of its centre and 466,747 within 200 km." in facts and any(f.endswith("21 days ago.") for f in facts)
storm = {"kind": "cyclone", "alert": "red", "current": False, "from_ts": NOW - 12 * day, "to_ts": NOW - 10 * day, "severity_text": "Tropical Storm (maximum wind speed of 222 km/h)"}
facts, over = s.hazard_facts(storm, {"track": [{"v": 157, "gale": 13196678, "storm": 1940986}, {"v": 300, "fc": True}]}, NOW)
assert over and facts[0] == "Its winds reached 157 km/h, the strength of a Category 2 hurricane.", "the track's own winds, never a forecast and never the agency's mislabelled heading"
assert facts[1] == "13.2 million people lived where its winds reached gale force, and 1.9 million of them where they reached hurricane force." and any("and is over" in f for f in facts)

# the telling may bring background, never a figure or a toll of its own
record = "Farmland is short of water across 1,735,191 square kilometres. Of the 60 regions it covers, 11 are at the worst. It began on 21 September 2022, more than four years on."
holds = lambda told: s.hazard_holds(record, {"what": told})
assert holds("Nine countries, six Colombian regions and 11 at the worst level since 2022. Hydropower usually suffers.")
assert holds("Casualty figures are not in the record.")
for wrong in ("At least five people have died.", "About 40 regions are affected.", "Some 2 million people were displaced.", "President Petro declared an emergency.", "Losses reached $3 billion."):
    assert not holds(wrong), wrong

# a hazard's news is about the hazard, not about its country
s.live = lambda name: {"data": {"stories": [{"t": "China approves new chip exports", "u": "a", "src": "X", "ts": 1}, {"t": "Rescuers reach villages after China earthquake", "u": "b", "src": "Y", "ts": 2}, {"t": "Cyclone Murasu floods Chennai streets", "u": "c", "src": "Z", "ts": 3}]}}
assert [r["u"] for r in s.related_news("earthquake", ["China"])] == ["b"] and [r["u"] for r in s.related_news("cyclone", ["India"], "Murasu")] == ["c"]

# the front page's opening is the story's prose, not the furniture round it
_page = "<p>Published : Nov. 12, 2026 - 23:20:27 Updated : Nov. 12, 2026 - 23:36:17</p><p>Add The Herald on Google</p><p>Tech Reporter</p><p>The chipmaker named its finance chief as interim head on Thursday, hours after its founder resigned.</p>"
assert s.opening(_page, "") == "<p>The chipmaker named its finance chief as interim head on Thursday, hours after its founder resigned.</p>"
print("abroad ok")
