"""Offline tests: fake page fetcher + fake AI. Run: python tests/test_logic.py"""
import asyncio, csv, os, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []   # these tests use plain fake job titles

PREFS = {**w.DEFAULTS, "looking_for": "backend engineer", "exclude_title_keywords": ["senior"]}

def page(*titles, extra=0):
    nav = [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)]
    jobs = [{"text": f"{t} Tel Aviv", "href": f"https://x.com/jobs/{abs(hash(t))}?utm_source=a"} for t in titles]
    return nav + jobs

def far_page(*titles):
    """Jobs located in Austin, TX (not the preferred area)."""
    nav = [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)]
    return nav + [{"text": f"{t} Austin", "href": f"https://x.com/far/{abs(hash(t))}"} for t in titles]

def fake_fetch(raw):
    async def f(url): return raw
    return f

def fake_ask(scores):
    """scores: {title: score}. Link text is '<title> Tel Aviv'."""
    calls = []
    async def ask(name, url, links):
        calls.append(len(links))
        out = []
        for i, l in enumerate(links):
            near = l["text"].endswith(" Tel Aviv")
            t = l["text"].replace(" Tel Aviv", "").replace(" Austin", "")
            if t in scores:
                out.append({"id": i, "title": t, "location": "Tel Aviv, Israel" if near else "Austin, TX",
                            "score": scores[t], "in_preferred_area": near, "reason": "ok"})
        out.append({"id": 999, "title": "bad id", "score": 10})      # out-of-range id must be ignored
        return out
    ask.calls = calls
    return ask

def run(coro): return asyncio.run(coro)
NOW = "2026-10-23T05:00:00Z"

# ---- url helpers ---------------------------------------------------------
assert w.normalize_url("https://X.com/jobs/1/?utm_source=a&id=5#top") == "https://x.com/jobs/1?id=5"
assert w.normalize_url("https://x.com/c#/job/9") == "https://x.com/c#/job/9"
cl = w.clean_links([{"text": "A", "href": "https://x.com/a"}, {"text": "A longer text", "href": "https://x.com/a/?utm_x=1"},
                    {"text": "", "href": "https://x.com/b"}, {"text": "m", "href": "mailto:a@b.c"},
                    {"text": "self", "href": "https://x.com/careers#team=1"}], "https://x.com/careers#team=")
assert len(cl) == 1 and cl[0]["text"] == "A longer text", cl
print("url helpers ok")

# ---- run 1: baseline -----------------------------------------------------
cs = {}
ask = fake_ask({"Backend Engineer": 9, "Sales Rep": 2, "Senior ML Engineer": 9})
r = run(w.check_company("X", "https://x.com/careers", cs, PREFS, fake_fetch(page("Backend Engineer", "Sales Rep", "Senior ML Engineer")), ask, NOW))
assert r["status"] == "ok" and len(r["new_matches"]) == 1, r           # intern excluded in code, sales scored low
assert r["new_matches"][0]["baseline"] is True
assert cs["baselined"] and len(cs["seen"]) == 9          # every link the AI looked at (6 nav + 3 jobs) counts as judged
print("run 1 (baseline) ok:", r["new_matches"][0]["title"])

# ---- run 2: same page -> skipped, no AI call -------------------------------
ask2 = fake_ask({})
r = run(w.check_company("X", "https://x.com/careers", cs, PREFS, fake_fetch(page("Backend Engineer", "Sales Rep", "Senior ML Engineer")), ask2, NOW))
assert r["status"] == "unchanged" and ask2.calls == [], r
print("run 2 (unchanged, AI skipped) ok")

# ---- run 3: one new relevant job, one new irrelevant ----------------------
ask3 = fake_ask({"Staff Backend Engineer": 8, "Office Manager": 1})
raw3 = page("Backend Engineer", "Sales Rep", "Senior ML Engineer", "Staff Backend Engineer", "Office Manager")
r = run(w.check_company("X", "https://x.com/careers", cs, PREFS, fake_fetch(raw3), ask3, NOW))
assert [m["title"] for m in r["new_matches"]] == ["Staff Backend Engineer"] and not r["new_matches"][0]["baseline"], r
print("run 3 (new job detected, old ones not repeated) ok")

# ---- run 4: page changes again but nothing new -> no repeat ---------------
raw4 = page("Staff Backend Engineer", "Backend Engineer", extra=0) + [{"text": "New footer link", "href": "https://x.com/footer"}]
r = run(w.check_company("X", "https://x.com/careers", cs, PREFS, fake_fetch(raw4), fake_ask({"Backend Engineer": 9, "Staff Backend Engineer": 8}), NOW))
assert r["new_matches"] == [], r
print("run 4 (no repeat notifications) ok")

# ---- failures -------------------------------------------------------------
cs2 = {}
async def boom(url): raise TimeoutError()
for i in range(1, 4):
    r = run(w.check_company("Y", "https://y.com", cs2, PREFS, boom, fake_ask({}), NOW))
    assert r["status"] == "failed" and r["fail_streak"] == i
assert w.should_alert(3, 3) and not w.should_alert(2, 3) and not w.should_alert(4, 3) and w.should_alert(14, 3)
r = run(w.check_company("Y", "https://y.com", cs2, PREFS, fake_fetch([{"text": "a", "href": "https://y.com/a"}]), fake_ask({}), NOW))
assert r["status"] == "failed" and "only 1 links" in r["error"]            # blocked-page detection
r = run(w.check_company("Y", "https://y.com", cs2, PREFS, fake_fetch(page("Backend Engineer")), fake_ask({"Backend Engineer": 9}), NOW))
assert r["status"] == "ok" and cs2["fail_streak"] == 0                      # streak resets on success
print("failure tracking ok")

# ---- messages: exactly title / company · location / link ------------------------
one = [{"company": "Check Point", "title": "Software Student", "location": "Tel Aviv, Israel", "score": 9, "url": "https://cp.com/j/1"},
       {"company": "Wix", "title": "Data Analyst Intern", "location": "", "score": 8, "url": "https://wix.com/j/2"}]
msg = w.build_message(one, 15, [])
assert msg == ("Software Student\nCheck Point · Tel Aviv, Israel\nhttps://cp.com/j/1\n\n"
               "Data Analyst Intern\nWix · Location not listed\nhttps://wix.com/j/2"), repr(msg)
ms = [{"company": "A", "title": f"T{i}", "location": "TLV", "score": 8, "url": f"https://a.com/{'x'*150}{i}"} for i in range(20)]
msg = w.build_message(ms, 15, [{"company": "Z", "error": "blocked"}])
assert len(msg.encode()) < 3900 and "more - see state/MATCHES.md" in msg and "Z: blocked" in msg   # fits ntfy limit, nothing lost silently
shown = msg.count("https://a.com/")
assert f"...and {20 - shown} more" in msg
assert len(w._clip("é" * 5000, 3900).encode()) <= 3900
print("messages ok")

# ---- location: Center first, everywhere still included ----------------------
cs3 = {}
raw = page("Student Dev", "Security Intern") + far_page("Student SRE")[6:]
ask = fake_ask({"Student Dev": 9, "Security Intern": 7, "Student SRE": 9})
r = run(w.check_company("L", "https://l.com/c", cs3, {**PREFS, "first_run_notify": True}, fake_fetch(raw), ask, NOW))
got = {m["title"]: m for m in r["new_matches"]}
assert set(got) == {"Student Dev", "Security Intern", "Student SRE"}, got      # far-away job NOT dropped
assert got["Student SRE"]["preferred"] is False and got["Student Dev"]["preferred"] is True
ordered = sorted(r["new_matches"], key=lambda m: (not m["preferred"], -m["score"]))
assert [m["title"] for m in ordered] == ["Student Dev", "Security Intern", "Student SRE"]   # Center first, then by score
cs4 = {}
r = run(w.check_company("L", "https://l.com/c", cs4, {**PREFS, "only_preferred_area": True}, fake_fetch(raw), fake_ask({"Student Dev": 9, "Security Intern": 7, "Student SRE": 9}), NOW))
assert {m["title"] for m in r["new_matches"]} == {"Student Dev", "Security Intern"}          # opt-in filter works
# senior titles are excluded in code even if the AI scores them high
cs5 = {}
r = run(w.check_company("L", "https://l.com/c", cs5, {**PREFS, "exclude_title_keywords": ["senior", "sr."]}, fake_fetch(page("Senior Student Mentor", "Sr. Dev Student", "Dev Student")), fake_ask({"Senior Student Mentor": 9, "Sr. Dev Student": 9, "Dev Student": 9}), NOW))
assert [m["title"] for m in r["new_matches"]] == ["Dev Student"]
print("location handling + exclusions ok")

# ---- matches log / markdown ------------------------------------------------
with tempfile.TemporaryDirectory() as d:
    import jobdb
    w.STATE_DIR = Path(d)
    db = jobdb.JobDB(d); db.add_postings([{**m, "baseline": m is ms[0]} for m in ms[:3]], NOW)
    db.update_posting(db.list_postings()[0]["id"], status="dismissed")                  # a dismissed posting is left out of the readable file
    w.render_matches_md(db)
    md = (Path(d) / "MATCHES.md").read_text()
    assert "## 2026-10-23" in md and "T0" in md and "T1" in md and "T2" not in md and "_(baseline)_" in md, md
print("matches report (from the database) ok")

# ---- shipped config: companies + preferences -----------------------------------
root = Path(__file__).resolve().parent.parent
comps, skipped = w.load_companies(root / "companies.csv")
assert len(comps) == 0 and skipped == [], (len(comps), skipped)       # public starter stays empty; personal list is local
prefs = w.load_prefs(root / "preferences.yaml")                       # public starter passes the placeholder guard
assert prefs["min_score"] == 6 and prefs["only_preferred_area"] is False and "senior" in prefs["exclude_title_keywords"]
assert "intern" not in [k.lower() for k in prefs["exclude_title_keywords"]]   # must never exclude the roles we want
assert "Internship" in prefs["looking_for"]
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "p.yaml"; f.write_text("looking_for: |\n  EXAMPLE - replace\n")
    try: w.load_prefs(f); raise SystemExit("guard failed")
    except SystemExit as e: assert "example text" in str(e)
print("shipped config + placeholder guard ok")

# ---- token saving: after the first run the AI only ever sees NEW links ---------------------------------------------------
sent = []
def spy_ask(scores):
    inner = fake_ask(scores)
    async def ask(name, url, links):
        sent.append([l["text"] for l in links]); return await inner(name, url, links)
    return ask
cs7 = {}
nav = lambda: [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)]
job = lambda t: {"text": f"{t} Tel Aviv", "href": f"https://x.com/jobs/{t.replace(' ', '-')}"}
P7 = {**PREFS, "min_score": 6}
run(w.check_company("T", "https://x.com/c", cs7, P7, fake_fetch(nav() + [job("Student A"), job("Sales B")]), spy_ask({"Student A": 9}), NOW))
assert len(sent[0]) == 8                                             # first run: the whole page (unavoidable)
# page changes (a new footer link + one new job): only the TWO new links are sent
r = run(w.check_company("T", "https://x.com/c", cs7, P7, fake_fetch(nav() + [job("Student A"), job("Sales B"), job("Intern C")] + [{"text": "Blog post", "href": "https://x.com/blog/1"}]),
                        spy_ask({"Intern C": 8}), NOW))
assert sent[1] == ["Intern C Tel Aviv", "Blog post"] and [m["title"] for m in r["new_matches"]] == ["Intern C"], sent
# page changes in a way that adds nothing new (links reordered / one removed): NO AI call at all
n_before = len(sent)
r = run(w.check_company("T", "https://x.com/c", cs7, P7, fake_fetch(list(reversed(nav() + [job("Student A")]))), spy_ask({}), NOW))
assert len(sent) == n_before and r["status"] == "unchanged" and r["n_judged"] == 0, (sent, r)
# a previously-seen job that is NOT reported is never sent again, even after the page changes
r = run(w.check_company("T", "https://x.com/c", cs7, P7, fake_fetch(nav() + [job("Sales B"), job("Student A"), job("Brand New")]), spy_ask({"Brand New": 9}), NOW))
assert sent[-1] == ["Brand New Tel Aviv"], sent[-1]
print("token saving (only new links go to the AI) ok")

# ---- the AI is told the minimum score and no longer asked for reasons -----------------------------------------------------
pt = w.preferences_text({**w.DEFAULTS, "looking_for": "x", "min_score": 6})
assert "Only list postings that score at least 6" in pt
assert "reason" not in w.JSON_SYSTEM_PROMPT and "reason" not in w.REPORT_TOOL["input_schema"]["properties"]["jobs"]["items"]["properties"]
print("prompt trimmed ok")
print("\nALL OFFLINE TESTS PASSED")
