"""Watcher + database + UI together: dismissed postings stay gone, migration is safe, dry-run touches nothing.
Run: python tests/test_integration.py"""
import argparse, asyncio, json, os, sys, tempfile, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import jobdb, ui, watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []

JOBS = ["Student Dev A", "Student Dev B"]
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = "".join(f'<a href="/nav{i}">Nav {i}</a>' for i in range(6)) + "<ul>" + "".join(
            f'<li><a href="/job/{t.replace(" ", "-")}">{t}</a><span>Tel Aviv, Israel</span></li>' for t in JOBS) + "</ul>"
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
        self.wfile.write(f"<html><body>{body}</body></html>".encode())
    def log_message(self, *a): pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/"

def project(extra_state=None):
    tmp = Path(tempfile.mkdtemp()); (tmp / "state").mkdir()
    (tmp / "preferences.yaml").write_text("looking_for: student dev roles\nfirst_run_notify: true\nscrolls: 1\nrender_wait_seconds: 6\npage_timeout_seconds: 15\n")
    (tmp / "companies.csv").write_text(f"company,url\nAcme,{URL}\n")
    w.ROOT, w.STATE_DIR = tmp, tmp / "state"
    return tmp

def fake_make_ask(prefs, provider=None):
    async def ask(company, url, links):
        return [{"id": i, "title": l["text"].split(" Tel Aviv")[0], "location": "Tel Aviv, Israel", "score": 9, "in_preferred_area": True}
                for i, l in enumerate(links) if "Student" in l["text"]]
    return ask
w.make_ask_fn = fake_make_ask
os.environ["GEMINI_API_KEY"] = "fake"
SENT = []
w.notify = lambda title, body, click_url=None: SENT.append((title, body)) or True
def go(**flags):
    return asyncio.run(w.run(argparse.Namespace(**{"only": None, "fetch_only": False, "dry_run": False, "no_notify": False, "show_all": False,
                                                    "test_notify": False, "list_models": False, "provider": None, **flags})))
titles = lambda db, view="all": sorted(p["title"] for p in db.list_postings(view))

# ---- 1. what the watcher finds is what the UI shows -----------------------------------------------------------------------------------
project(); assert go(no_notify=True) == 0 and not SENT
db = jobdb.JobDB(w.STATE_DIR)
assert titles(db) == ["Student Dev A", "Student Dev B"] and all(p["baseline"] for p in db.list_postings())
uis = ui.make_server(w.STATE_DIR, "127.0.0.1", 0, None, w.ROOT / "companies.csv"); threading.Thread(target=uis.serve_forever, daemon=True).start()
api = json.load(urllib.request.urlopen(urllib.request.Request(f"http://localhost:{uis.server_address[1]}/api/postings?view=jobs")))
assert sorted(p["title"] for p in api["items"]) == ["Student Dev A", "Student Dev B"]
assert json.load(urllib.request.urlopen(f"http://localhost:{uis.server_address[1]}/api/summary"))["last_run"] is not None
print("watcher -> database -> UI ok")

# ---- 2. dismiss in the UI; even after the watcher forgets everything, it never comes back or notifies ------------------------------------
dismissed = [p for p in db.list_postings() if p["title"] == "Student Dev A"][0]
db.update_posting(dismissed["id"], status="dismissed")
cs = db.load_state(); cs["companies"] = {}; db.save_state(cs)
with db._conn() as c: c.execute("DELETE FROM company_state")                              # simulate "delete the state and start over"
JOBS.append("Student Dev C")                                                                # one genuinely new posting appears too
assert go() == 0
assert len(SENT) == 1 and "Student Dev C" in SENT[0][1] and "Student Dev A" not in SENT[0][1] and "Student Dev B" not in SENT[0][1], SENT
db = jobdb.JobDB(w.STATE_DIR)
assert titles(db, "dismissed") == ["Student Dev A"] and titles(db, "jobs") == ["Student Dev B", "Student Dev C"]    # no duplicate, still dismissed
assert "Student Dev A" not in (w.STATE_DIR / "MATCHES.md").read_text()
print("dismissed posting never returns, never notifies ok")

# ---- 3. a later run only announces genuinely new postings (the UI's changes are respected) --------------------------------------------------------
SENT.clear(); JOBS.append("Student Dev D"); assert go() == 0
assert len(SENT) == 1 and "Student Dev D" in SENT[0][1] and "Student Dev C" not in SENT[0][1]
print("only new postings announced ok")

# ---- 4. upgrading: files written by the older version are imported once, nothing is lost or re-announced -----------------------------------------
JOBS[:] = ["Student Dev A", "Student Dev B"]; SENT.clear()
tmp = project(); s = w.STATE_DIR
(s / "matches.jsonl").write_text(json.dumps({"found": "2026-10-20T05:00:00Z", "company": "Acme", "title": "Student Dev A", "location": "Tel Aviv, Israel", "score": 9,
                                              "preferred": True, "reason": "", "url": URL + "job/Student-Dev-A", "baseline": True}) + "\n", encoding="utf-8")
seen = {jobdb.normalize_url(URL + f"nav{i}"): "2026-10-20" for i in range(6)}
seen.update({jobdb.normalize_url(URL + "job/Student-Dev-A"): "2026-10-20", jobdb.normalize_url(URL + "job/Student-Dev-B"): "2026-10-20"})
(s / "state.json").write_text(json.dumps({"companies": {"Acme": {"baselined": True, "seen": seen, "fingerprint": "old"}}, "meta": {}}), encoding="utf-8")

assert go(dry_run=True) == 0                                                                # a preview must not even trigger the import
assert (s / "state.json").exists() and (s / "matches.jsonl").exists() and not (s / "jobs.db").exists() and not list(s.glob("*.imported"))
assert go() == 0
assert not SENT, SENT                                                                       # everything was already seen: no notification
db = jobdb.JobDB(s)
assert titles(db) == ["Student Dev A"] and db.list_postings()[0]["found_at"] == "2026-10-20T05:00:00Z"        # the old match, with its original date
assert sorted(p.name for p in s.glob("*.imported")) == ["matches.jsonl.imported", "state.json.imported"] and not (s / "state.json").exists()
print("upgrade from the old files ok (preview untouched, import once, nothing re-announced)")
print("\nALL INTEGRATION TESTS PASSED")
