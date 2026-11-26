"""End-to-end test of run(): real browser, local pages, fake AI, fake notifier.
Checks --dry-run, --no-notify and a normal run. Run: python tests/test_run.py"""
import argparse, asyncio, os, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []   # these tests use plain fake job titles

NAV = "".join(f'<a href="/nav{i}">Nav {i}</a>' for i in range(6))
JOBS = {"a": ["Student Dev A"]}
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = NAV + "<ul>" + "".join(f'<li><a href="/job/{t.replace(" ", "-")}">{t}</a>' + ("" if "Unverified" in t else "<span>Tel Aviv, Israel</span>") + "</li>" for t in JOBS["a"]) + "</ul>"
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
        self.wfile.write(f"<html><body>{body}</body></html>".encode())
    def log_message(self, *a): pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}/"

tmp = Path(tempfile.mkdtemp())
(tmp / "state").mkdir()
(tmp / "preferences.yaml").write_text("looking_for: student dev roles\nfirst_run_notify: true\nscrolls: 1\nrender_wait_seconds: 6\npage_timeout_seconds: 15\n"
                                       "student_keywords: [student]\nrequired_location_keywords: [israel, tel aviv]\n")
(tmp / "companies.csv").write_text(f"company,url\nAcme,{URL}\nBroken,http://127.0.0.1:9/\n")
w.ROOT, w.STATE_DIR = tmp, tmp / "state"
import jobdb
os.environ["GEMINI_API_KEY"] = "fake"

CHOSEN = []
def fake_make_ask(prefs, provider=None):
    CHOSEN.append(provider)
    async def ask(company, url, links):
        return [{"id": i, "title": l["text"].split(" Tel Aviv")[0], "location": "" if "Unverified" in l["text"] else "Tel Aviv, Israel", "score": 9, "in_preferred_area": True}
                for i, l in enumerate(links) if "Student" in l["text"]]
    return ask
w.make_ask_fn = fake_make_ask
SENT = []
w.notify = lambda title, body, click_url=None: SENT.append((title, body)) or True
def go(**flags):
    return asyncio.run(w.run(argparse.Namespace(**{"only": None, "fetch_only": False, "dry_run": False, "no_notify": False,
                                                    "show_all": False, "test_notify": False, "list_models": False, **flags})))
files = lambda: sorted(p.name for p in w.STATE_DIR.iterdir())

# 1) --dry-run: nothing sent, NOTHING written
assert go(dry_run=True) == 0 and not SENT and files() == []
print("--dry-run: nothing sent, nothing saved ok")

# --provider overrides preferences.yaml for that run only
assert go(dry_run=True, provider="ollama") == 0 and CHOSEN[-1] == "ollama"
assert go(dry_run=True) == 0 and CHOSEN[-1] == "gemini"
print("--provider override ok")

# 2) --no-notify: nothing sent, but state + MATCHES.md ARE written (even though first_run_notify is on and a notification was due)
assert go(no_notify=True) == 0 and not SENT
assert files() == ["MATCHES.md", "SITES.md", "UNVERIFIED.md", "jobs.db"], files()
assert [p["title"] for p in jobdb.JobDB(w.STATE_DIR).list_postings()] == ["Student Dev A"]   # the match is in the database, where the UI reads it
md = (w.STATE_DIR / "MATCHES.md").read_text()
assert "Student Dev A" in md and "Acme" in md and URL in md and "baseline" in md
sites = (w.STATE_DIR / "SITES.md").read_text()
assert "**Broken**" in sites.split("Can't read")[1].split("\n## ")[0] and "Acme" in sites.split("## Working")[1]       # the unreadable site is listed for manual checking
print("--no-notify: nothing sent, MATCHES.md + state saved, SITES.md lists the broken site ok")

# a posting with no location, on a page whose address has no Israel filter: not a match, but listed for a human glance
JOBS["a"].append("Student Dev Unverified")
assert go(no_notify=True) == 0 and not SENT
assert "Student Dev Unverified" not in (w.STATE_DIR / "MATCHES.md").read_text()
assert "Student Dev Unverified" in (w.STATE_DIR / "UNVERIFIED.md").read_text()
print("unverified location -> UNVERIFIED.md, not a match ok")

# 3) a new job appears; --no-notify again: logged, still silent, and it is now 'seen'
JOBS["a"].append("Student Dev B")
assert go(no_notify=True) == 0 and not SENT
assert "Student Dev B" in (w.STATE_DIR / "MATCHES.md").read_text()
print("new job logged silently ok")

# 4) another new job, normal run: exactly one notification, only the NEW job (the earlier silent ones don't repeat)
JOBS["a"].append("Student Dev C")
assert go() == 0 and len(SENT) == 1
title, body = SENT[0]
assert title == "Job Watcher: 1 new match" and body == f"Student Dev C\nAcme · Tel Aviv, Israel\n{URL}job/Student-Dev-C", body
assert "Student Dev B" not in body
print("normal run: notified only about the new job ok")
print("\nALL RUN TESTS PASSED")
