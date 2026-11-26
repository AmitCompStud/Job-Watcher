"""Tests for link filtering, the Workday adapter, and API-sourced results. Run: python tests/test_new.py"""
import asyncio, io, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []   # these tests use plain fake job titles

# ---- junk / priority / listing ------------------------------------------------
L = lambda t, h: {"text": t, "href": h}
links = [L("Cookie policy", "https://x.com/cookie-policy"), L("Facebook", "https://www.facebook.com/x"),
         L("About", "https://x.com/about"), L("Intern Dev", "https://join.jfrog.com/job/123-intern-dev/"),
         L("Privacy", "https://x.com/privacy"), L("Student SRE", "https://x.com/careers/jobs/55?x=1")]
kept = w.drop_junk(links)
assert [l["text"] for l in kept] == ["About", "Intern Dev", "Student SRE"], kept     # jfrog 'join.' host is NOT dropped
pri = w.prioritize(kept, 400)
assert [l["text"] for l in pri][:2] == ["Intern Dev", "Student SRE"]                  # job-looking URLs first
many = [L(f"n{i}", f"https://x.com/page{i}") for i in range(300)] + [L("J", "https://x.com/job/1")]
cap = w.prioritize(many, 400)
assert cap[0]["text"] == "J" and len(cap) == 151                                      # real job survives; junk bounded
lst = w.render_listing([L("Basic qualifications: foo", "https://amazon.jobs/en/jobs/105/sw-automation-student-annapurna-labs"), L("Home", "https://x.com/")])
assert "| /en/jobs/105/sw-automation-student-annapurna-labs" in lst and lst.splitlines()[1] == "[1] Home"
lv = w.clean_links([L("Apply now", "https://jobs.eu.lever.co/mobileye/e3011eb4-476d-4a98-bcc1-9473d13c338c/apply")], "https://x.com/c")
assert lv[0]["href"].endswith("/e3011eb4-476d-4a98-bcc1-9473d13c338c") and w.is_jobish(lv[0]["href"])
for h in ["https://monday.com/careers/56b5fd35-0d96-4c15-8f47-e7570beed51b", "https://www.comeet.com/jobs/cyera/17.008/careers/9D.171",
          "https://boards.greenhouse.io/embed/job_app?for=x&token=1"]:
    assert w.is_jobish(h), h
assert not w.is_jobish("https://monday.com/pricing")
assert w.is_jobish("https://jobs.smartrecruiters.com/WesternDigital/744000157066549-internship-software-engineering?scriptId=IHL")   # was missed
assert not w.is_jobish("https://careers.smartrecruiters.com/WesternDigital") and not w.is_jobish("https://x.com/about/2026")
print("filtering ok")

# ---- Workday URL parsing --------------------------------------------------------
i = w.parse_workday("https://intel.wd1.myworkdayjobs.com/en-US/External/jobs?locations=loc-a&locations=loc-b&q=student")
assert i["tenant"] == "intel" and i["site"] == "External" and i["locale"] == "en-US" and i["search"] == "student"
k = w.parse_workday("https://kla.wd3.myworkdayjobs.com/Search?Country=US&q=student&utm_source=example"); assert k["site"] == "Search" and k["search"] == "student" and list(k["facets"]) == ["Country"]
f = w.parse_workday("https://ffive.wd5.myworkdayjobs.com/f5jobs?locationCountry=US"); assert f["tenant"] == "ffive" and f["site"] == "f5jobs" and "locationCountry" in f["facets"]
assert w.parse_workday("https://redhat.wd5.myworkdayjobs.com/jobs?a=1") is None  # unknown filter -> browser handles it
assert w.parse_workday("https://taboola.example/jobs") is None
print("Workday URL parsing ok")

# ---- Workday fetch with a fake endpoint ----------------------------------------------
calls = []
class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
def fake_urlopen(req, timeout=0):
    body = json.loads(req.data); calls.append((req.full_url, body))
    jobs = [{"title": f"{body['searchText'].title()} Dev {n}", "externalPath": f"/job/Israel-TLV/{body['searchText']}-{n}_JR{n}",
             "locationsText": "Israel, Tel Aviv", "postedOn": "Posted Today"} for n in range(body["offset"], body["offset"] + (20 if body["offset"] < 20 else 5))]
    return FakeResp(json.dumps({"total": 25, "jobPostings": jobs}).encode())
w.urllib.request.urlopen = fake_urlopen
nokw = w.parse_workday("https://ffive.wd5.myworkdayjobs.com/f5jobs?locationCountry=ABC")
out = w._workday_fetch_sync(nokw, pages=3)
assert calls[0][0] == "https://ffive.wd5.myworkdayjobs.com/wday/cxs/ffive/f5jobs/jobs"
assert calls[0][1] == {"appliedFacets": {"locationCountry": ["ABC"]}, "limit": 20, "offset": 0, "searchText": "student"}
assert {c[1]["searchText"] for c in calls} == {"student", "intern"}                # no keyword in link -> both searched
assert len(out) == 50 and all(j["api"] for j in out)                                # 2 terms x 25, de-duplicated by URL
assert out[0]["href"] == "https://ffive.wd5.myworkdayjobs.com/f5jobs/job/Israel-TLV/student-0_JR0"
assert out[0]["text"] == "Student Dev 0 Israel, Tel Aviv Posted Today"
calls.clear()
kw = w.parse_workday("https://intel.wd1.myworkdayjobs.com/en-US/External?q=student&locations=L1")
out = w._workday_fetch_sync(kw, pages=3)
assert {c[1]["searchText"] for c in calls} == {"student"} and out[0]["href"].startswith("https://intel.wd1.myworkdayjobs.com/en-US/External/job/")
print("workday fetch ok")

# ---- check_company with API results (few jobs is fine; zero jobs is fine) -------------
PREFS = {**w.DEFAULTS, "looking_for": "x"}
def fetch(raw):
    async def f(url): return raw
    return f
async def ask(name, url, links):
    return [{"id": i, "title": l["text"], "score": 9, "in_preferred_area": True} for i, l in enumerate(links)]
api_jobs = [{"text": "Student Dev", "href": "https://h/x/job/1", "api": True}, {"text": "Intern QA", "href": "https://h/x/job/2", "api": True}]
cs = {}
r = asyncio.run(w.check_company("W", "https://h/x", cs, PREFS, fetch(api_jobs), ask, "2026-10-24T05:00:00Z"))
assert r["status"] == "ok" and len(r["new_matches"]) == 2, r                        # only 2 'links' but NOT treated as a blocked page
cs = {}
r = asyncio.run(w.check_company("W", "https://h/x", cs, PREFS, fetch([{"api": True, "text": "", "href": ""}]), ask, "2026-10-24T05:00:00Z"))
assert r["status"] == "unchanged" and cs["baselined"] is True, (r, cs)               # zero matches is valid, not a failure
r = asyncio.run(w.check_company("W", "https://h/x", cs, PREFS, fetch(api_jobs), ask, "2026-10-25T05:00:00Z"))
assert len(r["new_matches"]) == 2 and not r["new_matches"][0]["baseline"]           # a job appearing later is announced, not 'baseline'
r = asyncio.run(w.check_company("S", "https://s", {}, PREFS, fetch([L("a", "https://s/a")]), ask, "2026-10-24T05:00:00Z"))
assert r["status"] == "failed"                                                       # a scraped page with 1 link is still a failure
print("API-result handling ok")
print("\nALL NEW TESTS PASSED")

# ---- Windows console: printing Hebrew must not crash ---------------------------------
import os, subprocess
code = "import sys; sys.path.insert(0, %r); import watcher; watcher._utf8_console(); print('\u05e1\u05d8\u05d5\u05d3\u05e0\u05d8 Espa\u00f1ol')" % str(Path(__file__).resolve().parent.parent)
r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONIOENCODING": "cp1252"}, capture_output=True)
assert r.returncode == 0 and "\u05e1\u05d8\u05d5\u05d3\u05e0\u05d8".encode() in r.stdout, r.stderr
print("legacy-console printing ok")
