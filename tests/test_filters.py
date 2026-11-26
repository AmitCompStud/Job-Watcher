"""Regression tests built from REAL rows the local AI model reported (and got wrong) on the first full run.
Checks the hard rules (student wording, navigation pages, Israel-only) and their wiring. Run: python tests/test_filters.py"""
import asyncio, csv, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
P = w.load_prefs(Path(__file__).resolve().parent.parent / "preferences.yaml")
# These are test-only location examples. The public starter preferences intentionally have no location restriction.
P["required_location_keywords"] = ["israel", "tel aviv", "kiryat gat", "hod hasharon", "haifa", "raanana",
                                   "yokneam", "petah tikva", "herzliya", "rishon", "ness ziona", "rehovot"]

# (company, text-as-shown, url, location the AI reported, should it be reported?)
ROWS = [
 # ---- genuine student roles in Israel: must survive -------------------------------------------------------------
 ("Appe", "Software Engineering Student 200676939-6109", "https://jobs.apple.com/en-il/details/200676939-6109/software-engineering-student", "", True),
 ("Google", "Part-Time Software Engineering BS/MS Intern, 2027", "https://www.google.com/about/careers/applications/jobs/results/10363288207691847", "", True),
 ("Intel", "Practical Engineering Student - Kiryat Gat", "https://intel.wd1.myworkdayjobs.com/en-US/External/job/Israel-Kiryat-Gat/Practical-Engineering-Student----Kiryat-Gat_JR0281401", "Israel, Kiryat-Gat", True),
 ("Qualcomm", "FY27 - AI Driven Test Automation Engineering Intern Hod Hasharon, Haifa District, Israel", "https://careers.qualcomm.com/careers/job/446721349370", "Hod Hasharon, Haifa District", True),
 ("SAP", "Student Software Engineer – Cloud, Big Data, Billing & AI Teams", "https://jobs.sap.com/en/jobs/744000154017419/student-software-engineer-cloud-big", "Ra'anana, Israel", True),
 ("Marvell", "Signal Integrity Intern", "https://marvell.wd1.myworkdayjobs.com/MarvellCareers/job/Yokneam/Signal-Integrity-Intern_2604464", "Yokneam", True),
 ("Marvell", "System Chip Validation Intern", "https://marvell.wd1.myworkdayjobs.com/MarvellCareers/job/Petah-Tikva/System-Chip-Validation-Intern_2604495", "Petah-Tikva", True),
 ("Amazon", "Basic qualifications: Experience building test automation frameworks", "https://www.amazon.jobs/en/jobs/10503596/sw-automation-student-annapurna-labs", "Tel Aviv, ISR", True),
 ("Amazon", "Associate Solutions Architect Internship 2027", "https://www.amazon.jobs/en/jobs/10581252/associate-solutions-architect-internship-2027", "Tel Aviv, ISR", True),
 ("rapyd", "NOC - Student Position", "https://www.rapyd.net/company/careers/positions/noc-student-position-tel-aviv-israel/", "Tel Aviv, Israel", True),
 ("etoro", "Solutions Group IT Service Specialist -Student Position", "https://www.etoro.com/about/careers/position/4c.174/", "Tel Aviv District", True),
 ("IAI", "משרה חמה סטודנט/ית לאדמיניסטרציה", "https://jobs.iai.co.il/job/76049517", "", True),
 # ---- not student roles at all (the model scored these 7-9!) ---------------------------------------------------------
 ("Taboola", "Experienced Software Engineer", "https://www.taboola.com/careers/job/experienced-software-engineer", "Tel Aviv, Israel", False),
 ("Taboola", "Staff Engineer Data Platform", "https://www.taboola.com/careers/job/staff-engineer-data-platform", "Tel Aviv, Israel", False),
 ("Intuit", "Staff Front end engineer", "https://jobs.intuit.com/job/mountain-view/staff-front-end-engineer/27595/1023454", "Mountain View, California", False),
 ("Moon Active", "Backend Developer Tel Aviv", "https://www.moonactive.com/moonactive-position?uid=d6b8e001", "Tel Aviv", False),
 ("monday", "AI Engineer (render.ai)", "https://monday.com/careers/077675a8-bfb6-47f4-a466-347561c26258", "Tel-Aviv, IL", False),
 ("Jfrog", "Developer Support Engineer", "https://join.jfrog.com/job/8264438-developer-support-engineer/", "Tel Aviv", False),
 ("amdocs", "Internal Auditor Manager Israel- RAANANA (Amdocs Site)", "https://jobs.amdocs.com/careers/job/563431014975209", "Israel", False),   # 'Internal' is not 'Intern'
 # ---- pages that are not job postings (CATO listed 52 of these) -------------------------------------------------------------
 ("CATO", "Zero Trust Security (SSE)", "https://www.catonetworks.com/solutions/zero-trust-security-sse/", "Tel Aviv District, Israel", False),
 ("meta", "Artificial Intelligence", "https://www.metacareers.com/teams/technology/ai/", "Tel Aviv, Israel", False),
 ("fireblocks", "Fireblocks academy", "https://www.fireblocks.com/academy", "", False),
 ("NOVA", "Nova MARS Nova MARS®", "https://www.novami.com/nova-product/nova-mars/", "", False),
 ("Wix", "Explore Early Talent Opportunities", "https://careers.wix.com/early-talent", "", False),
 # ---- student WORDING but a navigation / landing page ------------------------------------------------------------------------
 ("Intuit", "Back Programs Internships Entry-Level Careers Intuit Careers Pathways", "https://www.intuit.com/careers/programs/internships/", "Israel", False),
 ("GM", "Early Careers Internship Program TRACK Program", "https://search-careers.gm.com/en/early-careers/internship-program/", "Herzliya", False),
 ("IBM", "Entry-Level Opportunities Internships", "https://www.ibm.com/careers/internships", "", False),
 ("Imperva", "Security engineer integration - Students and Graduates", "https://careers.thalesgroup.com/global/en/studentandgraduates2", "Israel", False),
 # ---- student roles OUTSIDE Israel -----------------------------------------------------------------------------------------------
 ("hpe", "Embedded Software Engineer Internship", "https://careers.hpe.com/us/en/job/1214117/Embedded-Software-Engineer-Internship", "United States", False),
 ("CISCO", "Network Engineer Intern, Australia", "https://careers.cisco.com/global/en/job/2024351/Network-Engineer-Intern", "Australia", False),
 ("CISCO", "Software Engineer - Intern", "https://careers.cisco.com/global/en/job/2023625/Software-Engineer-Intern", "Global", False),
 ("Outbrain", "Software Engineer Assistant - Internship", "https://job-boards.eu.greenhouse.io/teads1/jobs/4846998101", "Montpellier", False),
 ("Intuit", "Winter 2027: Software Developer Co-op, Front End (8 months)", "https://jobs.intuit.com/job/toronto/software-developer-co-op/27595/1023", "Toronto, Canada", False),
 ("Jfrog", "Sales Development Representative (SDR - SkillBridge Internship)", "https://join.jfrog.com/job/123456-sdr-skillbridge-internship/", "USA", False),
]
def kept(row):
    _, text, url, loc, _ = row
    link = {"text": text, "href": url}
    return w.is_student_candidate(link, P) and w.location_status(P, loc, text, url) == "ok" or \
           (w.is_student_candidate(link, P) and w.location_status(P, loc, text, url) == "unknown")
bad = [(r[0], r[1][:50]) for r in ROWS if kept(r) != r[4]]
assert not bad, bad
print(f"{len(ROWS)} real rows classified correctly ok")

# ---- location edge cases ---------------------------------------------------------------------------------------------------------------
st = lambda loc, text="", href="https://x.com/job/1": w.location_status(P, loc, text, href)
assert st("Tel-Aviv, IL") == "ok" and st("Ra'anana, Israel (IL)") == "ok" and st("Petah-Tikva") == "ok"
assert st("Hod Hasharon, Haifa District") == "ok" and st("", "Student Dev  Herzliya") == "ok" and st("", "", "https://x.com/en/israel/job/1") == "ok"
assert st("London") == "foreign" and st("Hyderabad, India") == "foreign" and st("") == "unknown"
print("location rules ok")

# ---- the 'smart' unknown-location policy, through the real check_company ------------------------------------------------------------------
NAV = [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)]
def page(*items):  # items: (title, location-the-AI-will-report)
    return NAV + [{"text": t, "href": f"https://x.com/job/{i}1111"} for i, (t, _) in enumerate(items)]
def ai_for(items):
    async def ask(name, url, links):
        loc = dict(items)
        return [{"id": i, "title": l["text"], "location": loc.get(l["text"], ""), "score": 9, "in_preferred_area": True} for i, l in enumerate(links)]
    return ask
def go(items, policy="smart"):
    async def fetch(url): return page(*items)
    r = asyncio.run(w.check_company("X", "https://x.com/careers", {}, {**P, "unknown_location": policy}, fetch, ai_for(items), "2026-10-26T05:00:00Z"))
    return sorted(m["title"] for m in r["new_matches"])
israeli_only = [("Dev Student A", ""), ("Dev Intern B", "Tel Aviv, Israel")]
worldwide = [("Dev Student A", ""), ("Dev Intern B", "Tel Aviv, Israel"), ("Dev Intern C", "London")]
assert go(israeli_only) == ["Dev Intern B", "Dev Student A"]                    # unknown accepted: nothing suggests a worldwide list
assert go(worldwide) == ["Dev Intern B"]                                          # same page also shows London -> unknown is not trusted
assert go(worldwide, "accept") == ["Dev Intern B", "Dev Student A"] and go(israeli_only, "reject") == ["Dev Intern B"]
print("smart unknown-location policy ok")

# ---- 'url_hint' (the default): unknown location is trusted only when the page address itself says Israel ------------------------------------------
def run_page(items, page_url, policy="url_hint"):
    async def fetch(url): return page(*items)
    return asyncio.run(w.check_company("X", page_url, {}, {**P, "unknown_location": policy}, fetch, ai_for(items), "2026-10-26T05:00:00Z"))
assert w.DEFAULTS["unknown_location"] == "url_hint" and P["unknown_location"] == "url_hint"
wd_like = [("Intern - Software Engineering", ""), ("Intern, Firmware Engineering", "")]                 # no location shown anywhere (Western Digital)
r = run_page(wd_like, "https://careers.smartrecruiters.com/WesternDigital")
assert r["new_matches"] == [] and sorted(m["title"] for m in r["unverified"]) == sorted(t for t, _ in wd_like), r      # not reported, but listed
r = run_page(wd_like, "https://careers.example.com/search?location=Israel&q=student")
assert len(r["new_matches"]) == 2 and not r.get("unverified")                                         # the page is Israel-filtered: trusted
r = run_page([("Dev Intern B", "Tel Aviv, Israel")] + wd_like, "https://careers.smartrecruiters.com/WesternDigital")
assert [m["title"] for m in r["new_matches"]] == ["Dev Intern B"] and len(r["unverified"]) == 2        # shown locations still count
print("url_hint policy ok (Western Digital case)")

# ---- the status reports -----------------------------------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as d:
    w.STATE_DIR = Path(d)
    state = {"companies": {
        "Good": {"report": {"status": "ok", "n_links": 80, "n_jobish": 12, "via_api": False}},
        "Api": {"report": {"status": "unchanged", "n_links": 0, "n_jobish": 0, "via_api": True}},
        "Hidden": {"report": {"status": "ok", "n_links": 40, "n_jobish": 0, "via_api": False}},
        "Blocked": {"report": {"status": "failed", "n_links": 0, "error": "RuntimeError: only 0 links found"}},
        "Paused": {"report": {"status": "deferred"}}}}
    companies = [(n, f"https://{n.lower()}.com") for n in ["Good", "Api", "Hidden", "Blocked", "Paused", "Never"]]
    assert w.render_sites_md(state, companies) == (1, 1)
    md = (Path(d) / "SITES.md").read_text()
    sec = lambda name: md.split(name)[1].split("\n## ")[0]
    assert "**Blocked**" in sec("Can't read") and "**Hidden**" in sec("no job links were visible") and "Good" not in sec("Can't read")
    assert "Paused" in sec("Not checked yet") and "Never" in sec("Not checked yet") and "Good: 12 job-like links" in md and "Api: 0 job-like links (via Workday API)" in md
    import jobdb
    udb = jobdb.JobDB(d); udb.add_unverified([{"company": "WD", "title": "Intern X", "url": "https://wd/1"}], "2026-10-27T05:00:00Z"); w.render_unverified_md(udb)
    assert "WD - [Intern X](https://wd/1)" in (Path(d) / "UNVERIFIED.md").read_text()
print("SITES.md / UNVERIFIED.md reports ok")

# ---- the student rule means pages without student wording cost NO AI call -------------------------------------------------------------------
calls = []
async def spy(name, url, links): calls.append(len(links)); return []
async def fetch_plain(url): return NAV + [{"text": "Senior Engineer Tel Aviv", "href": "https://x.com/job/111"}, {"text": "Product Manager", "href": "https://x.com/job/222"}]
cs = {}
r = asyncio.run(w.check_company("Y", "https://y.com", cs, P, fetch_plain, spy, "2026-10-26T05:00:00Z"))
assert calls == [] and r["status"] == "unchanged" and cs["baselined"] and len(cs["seen"]) == 8          # nothing sent, all marked judged
print("no student wording -> no AI call ok")

# ---- timeouts scale with the number of chunks a provider needs -------------------------------------------------------------------------------
async def slow_chunked(name, url, links): await asyncio.sleep(0.4); return []
slow_chunked.chunk = 10
async def fetch_many(url): return NAV + [{"text": f"Dev Intern {i}", "href": f"https://x.com/job/{i}00"} for i in range(25)]
T = {**P, "ai_timeout_seconds": 0.2}
r = asyncio.run(w.check_company("Z", "https://z.com", {}, T, fetch_many, slow_chunked, "2026-10-26T05:00:00Z"))
assert r["status"] == "ok", r                                                     # 25 candidates / 10 per call = 3 calls -> 0.6s allowed
del slow_chunked.chunk
r = asyncio.run(w.check_company("Z", "https://z.com", {}, T, fetch_many, slow_chunked, "2026-10-26T05:00:00Z"))
assert r["status"] == "failed" and "within 0.2s" in r["error"]
print("chunk-aware timeouts ok")

# ---- companies.csv: '#' switches a row off ----------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "c.csv"; f.write_text("company,url\nA,https://a.com\n#Rafael,https://r.com\nB,https://b.com\n")
    comps, skipped = w.load_companies(f)
    assert [n for n, _ in comps] == ["A", "B"] and skipped == []
print("# comment rows ok")
print("\nALL FILTER TESTS PASSED")
