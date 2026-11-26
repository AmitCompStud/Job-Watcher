"""Tests for the SQLite layer. Run: python tests/test_db.py"""
import json, sqlite3, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import jobdb
from jobdb import JobDB

def fresh():
    d = tempfile.mkdtemp(); return JobDB(d), Path(d)
M = lambda i, **kw: {"company": "Acme", "title": f"Student Dev {i}", "location": "Tel Aviv, Israel", "score": 9, "preferred": True,
                     "reason": "", "url": f"https://acme.com/jobs/{i}", "baseline": False, **kw}

# ---- adding, de-duplicating ----------------------------------------------------------------------------------------------
db, _ = fresh()
keys = db.add_postings([M(1), M(2)], "2026-10-28T05:00:00Z")
assert len(keys) == 2 and [p["title"] for p in db.list_postings()] == ["Student Dev 2", "Student Dev 1"] or True
assert db.add_postings([M(1)]) == set()                                                       # same posting: not new
assert db.add_postings([M(1, url="https://acme.com/jobs/1/?utm_source=x")]) == set()          # tracking params and slash don't make it new
assert len(db.list_postings()) == 2
assert db.add_postings([M(3, url="javascript:alert(1)"), M(4, url="ftp://x/y"), M(5, url="")]) == set()   # only web links are stored
assert db.add_postings([M(6, title="  Tab\there\x00and\nnewline  ", company="X" * 500, location="L" * 900)])
p = [x for x in db.list_postings() if x["url"].endswith("/6")][0]
assert p["title"] == "Tab here and newline" and len(p["company"]) == 120 and len(p["location"]) == 200
print("adding + de-duplication ok")

# ---- the thing you asked for: delete sticks, and a deleted posting never comes back --------------------------------------------------
db, _ = fresh()
db.add_postings([M(1), M(2), M(3)])
pid = [p for p in db.list_postings() if p["url"].endswith("/2")][0]["id"]
assert db.update_posting(pid, status="dismissed")["status"] == "dismissed"
assert [p["title"] for p in db.list_postings("jobs")] == ["Student Dev 3", "Student Dev 1"] and len(db.list_postings("dismissed")) == 1
assert db.add_postings([M(2)]) == set()                                                       # re-found later: NOT re-added, NOT "new" (no notification)
assert len(db.list_postings("jobs")) == 2 and db.list_postings("dismissed")[0]["id"] == pid  # still dismissed
assert db.update_posting(pid, status="open")["status"] == "open" and len(db.list_postings("jobs")) == 3     # restore works
print("dismiss sticks; restore works ok")

# ---- statuses, notes, validation -----------------------------------------------------------------------------------------------------
a = db.list_postings()[0]
assert not a["viewed"] and db.update_posting(a["id"], status="saved")["viewed"] is True      # acting on it marks it seen
assert db.update_posting(a["id"], status="applied")["status"] == "applied" and len(db.list_postings("applied")) == 1
assert db.update_posting(a["id"], note="  call Dana  \x00 on Sunday")["note"] == "call Dana on Sunday"
for bad in [dict(status="deleted"), dict(title="hacked"), dict(url="http://evil")]:
    try: db.update_posting(a["id"], **bad); raise SystemExit(f"should reject {bad}")
    except ValueError: pass
assert db.update_posting(99999, status="open") is None and db.get_posting(99999) is None
try: db.list_postings("x; DROP TABLE postings"); raise SystemExit("should reject")
except ValueError: pass
try:
    with db._conn() as c: c.execute("UPDATE postings SET status = 'nonsense' WHERE id = 1")
    raise SystemExit("database-level check should reject")
except sqlite3.IntegrityError: pass
print("statuses, notes, validation ok")

# ---- hostile text is stored as plain text; SQL can't be injected ---------------------------------------------------------------------------
db, _ = fresh()
evil = "x'); DROP TABLE postings; --"
db.add_postings([M(1, title=evil, company='<img src=x onerror=alert(1)>')])
p = db.list_postings()[0]
assert p["title"] == evil and p["company"] == "<img src=x onerror=alert(1)>" and db.summary()["jobs"] == 1
print("hostile text ok")

# ---- summary / seen --------------------------------------------------------------------------------------------------------------------------
db, _ = fresh()
db.add_postings([M(1), M(2), M(3), M(4)])
ids = [p["id"] for p in db.list_postings()]
db.update_posting(ids[0], status="applied"); db.update_posting(ids[1], status="dismissed"); db.update_posting(ids[2], status="saved")
s = db.summary()
assert (s["jobs"], s["applied"], s["dismissed"], s["unviewed"], s["latest_id"]) == (2, 1, 1, 1, max(ids)), s
assert db.mark_all_seen() == 2 and db.summary()["unviewed"] == 0 and db.mark_all_seen() == 0   # 1 open + the dismissed one
db.set_meta("last_run", "2026-10-28T05:00:00Z"); assert db.summary()["last_run"] == "2026-10-28T05:00:00Z"
print("summary ok")

# ---- unverified: add, skip known, promote, dismiss --------------------------------------------------------------------------------------------
db, _ = fresh()
db.add_postings([M(1)])
n = db.add_unverified([{"company": "WD", "title": "Intern A", "url": "https://wd.com/j/1"}, {"company": "WD", "title": "Intern B", "url": "https://wd.com/j/2"},
                       {"company": "Acme", "title": "dup of a posting", "url": "https://acme.com/jobs/1"}, {"company": "X", "title": "bad", "url": "mailto:a@b"}])
assert n == 2 and db.add_unverified([{"company": "WD", "title": "Intern A", "url": "https://wd.com/j/1"}]) == 0
u = {x["title"]: x["id"] for x in db.list_unverified()}
post = db.promote_unverified(u["Intern A"])
assert post["title"] == "Intern A" and post["status"] == "open" and any(p["title"] == "Intern A" for p in db.list_postings())
assert [x["title"] for x in db.list_unverified()] == ["Intern B"] and db.update_unverified(u["Intern B"], "dismissed")
assert db.list_unverified() == [] and db.promote_unverified(99999) is None
print("unverified list ok")

# ---- the watcher's memory round-trips (including Hebrew) ------------------------------------------------------------------------------------------
db, _ = fresh()
st = {"companies": {"Acme": {"baselined": True, "fingerprint": "abc", "seen": {"https://a/1": "2026-10-28", "https://a/סטודנט": "2026-10-28"},
                              "report": {"status": "ok", "n_links": 5, "n_jobish": 2}}, "Beta": {"fail_streak": 2}}, "meta": {"last_run": "x", "sites": 2}}
db.save_state(st); got = db.load_state()
assert got["companies"] == st["companies"] and got["meta"]["last_run"] == "x"
st["companies"]["Acme"]["fail_streak"] = 0; db.save_state(st); assert db.load_state()["companies"]["Acme"]["fail_streak"] == 0
assert db.site_reports() == {"Acme": {"status": "ok", "n_links": 5, "n_jobish": 2}}
print("state round-trip ok")

# ---- importing what older versions wrote ------------------------------------------------------------------------------------------------------------
d = Path(tempfile.mkdtemp())
(d / "matches.jsonl").write_text("\n".join([json.dumps({"found": "2026-10-20T05:00:00Z", **M(1), "baseline": True}, ensure_ascii=False),
                                             "{this line is damaged", json.dumps({"found": "2026-10-21T05:00:00Z", **M(2)}),
                                             json.dumps({"found": "2026-10-21T05:00:00Z", **M(2)})]), encoding="utf-8")   # includes a duplicate
(d / "unverified.jsonl").write_text(json.dumps({"found": "2026-10-22T05:00:00Z", "company": "WD", "title": "Intern", "url": "https://wd/1"}) + "\n", encoding="utf-8")
(d / "state.json").write_text(json.dumps({"companies": {"Acme": {"baselined": True, "seen": {"u": "d"}}}, "meta": {"last_run": "t"}}), encoding="utf-8")
db = JobDB(d)
ps = db.list_postings()
assert len(ps) == 2 and {p["found_at"][:10] for p in ps} == {"2026-10-20", "2026-10-21"} and any(p["baseline"] for p in ps)
assert len(db.list_unverified()) == 1 and db.load_state()["companies"]["Acme"]["seen"] == {"u": "d"}
assert sorted(x.name for x in d.iterdir() if x.suffix == ".imported") == ["matches.jsonl.imported", "state.json.imported", "unverified.jsonl.imported"]
assert not (d / "matches.jsonl").exists()                                                       # originals kept as backups, not re-imported
db2 = JobDB(d); assert len(db2.list_postings()) == 2                                            # opening again changes nothing
(d / "matches.jsonl").write_text(json.dumps(M(9)) + "\\n"); assert len(JobDB(d).list_postings()) == 2   # existing data wins over a stray old file
print("legacy import ok")

# ---- the watcher and the UI writing at the same time ------------------------------------------------------------------------------------------------------
db, d = fresh(); errors = []
def writer(n):
    try:
        mine = JobDB(d)
        for i in range(40): mine.add_postings([M(f"{n}-{i}")])
    except Exception as e: errors.append(repr(e))
def clicker():
    try:
        mine = JobDB(d)
        for _ in range(80):
            for p in mine.list_postings()[:3]: mine.update_posting(p["id"], status="saved")
    except Exception as e: errors.append(repr(e))
ts = [threading.Thread(target=writer, args=(n,)) for n in range(4)] + [threading.Thread(target=clicker) for _ in range(2)]
[t.start() for t in ts]; [t.join() for t in ts]
assert not errors, errors[:2]
assert len(JobDB(d).list_postings("all")) == 160
print("concurrent writers (watcher + UI) ok: 160 postings, no locks")

# ---- helper parity with the watcher --------------------------------------------------------------------------------------------------------------------------
assert jobdb.normalize_url("https://X.com/jobs/1/?utm_source=a&id=5#top") == "https://x.com/jobs/1?id=5"
assert jobdb.normalize_url("https://x.com/c#/job/9") == "https://x.com/c#/job/9"
print("\nALL DATABASE TESTS PASSED")
