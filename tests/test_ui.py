"""API + security tests for the UI server (no browser). Run: python tests/test_ui.py"""
import http.client, json, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobdb, ui, ui_seed

def serve(key=None):
    d, csv = ui_seed.seed()
    srv = ui.make_server(d, "127.0.0.1", 0, key, csv)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1], d

def call(port, method, path, body=None, headers=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"localhost:{port}", **(headers or {})}
    data = raw
    if body is not None:
        data = json.dumps(body).encode(); h.setdefault("Content-Type", "application/json"); h.setdefault("X-Job-Watcher", "1")
    c.request(method, path, body=data, headers=h)
    r = c.getresponse(); payload = r.read(); c.close()
    try: js = json.loads(payload)
    except ValueError: js = None
    return r.status, js, payload, dict(r.getheaders())

srv, port, d = serve()
POST = lambda path, body, **kw: call(port, "POST", path, body, **kw)

# ---- the page and read-only API ----------------------------------------------------------------------------------------------
st, _, html, hd = call(port, "GET", "/")
csp = hd["Content-Security-Policy"]
assert st == 200 and b"__NONCE__" not in html and b"Job Watcher" in html
nonce = csp.split("script-src 'nonce-")[1].split("'")[0]
assert f'nonce="{nonce}"'.encode() in html and "unsafe-inline" not in csp and "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
assert hd["Cache-Control"] == "no-store" and hd["X-Content-Type-Options"] == "nosniff"
n2 = call(port, "GET", "/")[3]["Content-Security-Policy"].split("script-src 'nonce-")[1].split("'")[0]
assert n2 != nonce                                                                          # a fresh nonce on every page load
s = call(port, "GET", "/api/summary")[1]
assert s["jobs"] == 11 and s["applied"] == 1 and s["dismissed"] == 2 and s["unverified"] == 2 and s["unviewed"] == 3 and s["sites_attention"] == 3, s
items = call(port, "GET", "/api/postings?view=jobs")[1]["items"]
assert len(items) == 11 and {"id", "company", "title", "location", "url", "score", "found_at", "status", "note", "viewed"} <= set(items[0])
assert call(port, "GET", "/api/postings?view=applied")[1]["items"][0]["note"] == "Applied 27 Oct"
assert call(port, "GET", "/api/postings?view=bogus")[0] == 400 and call(port, "GET", "/api/nope")[0] == 404
assert call(port, "HEAD", "/")[0] == 200
sites = call(port, "GET", "/api/sites")[1]
assert [x["name"] for x in sites["broken"]] == ["Rafael", "Radware"] and [x["name"] for x in sites["nojobs"]] == ["Wix"]
assert {x["name"] for x in sites["pending"] + sites["never"]} == {"Dell", "Never"} and "Off" not in str(sites)    # '#Off' is switched off
print("page + read API ok")

# ---- the protections ------------------------------------------------------------------------------------------------------------
pid = items[0]["id"]
assert call(port, "GET", "/api/summary", headers={"Host": "evil.example.com"})[0] == 403               # DNS-rebinding style request
assert call(port, "GET", "/", headers={"Host": "evil.example.com:8765"})[0] == 403
assert call(port, "GET", "/api/summary", headers={"Host": f"127.0.0.1:{port}"})[0] == 200 and call(port, "GET", "/api/summary", headers={"Host": f"[::1]:{port}"})[0] == 200
assert call(port, "POST", f"/api/postings/{pid}", raw=b'{"status":"dismissed"}', headers={"Content-Type": "application/json"})[0] == 403    # no custom header
assert POST(f"/api/postings/{pid}", {"status": "dismissed"}, headers={"Origin": "http://evil.example.com"})[0] == 403                        # cross-site page
assert POST(f"/api/postings/{pid}", {"status": "dismissed"}, headers={"Origin": f"http://localhost:{port}"})[0] == 200                       # our own page is fine
assert POST(f"/api/postings/{pid}", {"status": "open"})[0] == 200
assert call(port, "POST", f"/api/postings/{pid}", raw=b"status=dismissed", headers={"X-Job-Watcher": "1", "Content-Type": "text/plain"})[0] == 415
assert call(port, "POST", f"/api/postings/{pid}", raw=b"{broken", headers={"X-Job-Watcher": "1", "Content-Type": "application/json"})[0] == 400
assert call(port, "POST", f"/api/postings/{pid}", raw=b"[1,2]", headers={"X-Job-Watcher": "1", "Content-Type": "application/json"})[0] == 400
assert call(port, "POST", f"/api/postings/{pid}", raw=b"x" * 70000, headers={"X-Job-Watcher": "1", "Content-Type": "application/json"})[0] == 413
for bad in [{"status": "deleted"}, {"title": "hacked"}, {"url": "http://evil"}, {"status": "open", "company": "x"}]:
    assert POST(f"/api/postings/{pid}", bad)[0] == 400, bad
assert POST("/api/postings/999999", {"status": "open"})[0] == 404 and POST("/api/nope", {})[0] == 404 and POST("/api/postings/abc", {"status": "open"})[0] == 404
print("protections ok")

# ---- changes ------------------------------------------------------------------------------------------------------------------------
st, row, *_ = POST(f"/api/postings/{pid}", {"status": "dismissed"})
assert st == 200 and row["status"] == "dismissed"
assert pid not in [p["id"] for p in call(port, "GET", "/api/postings?view=jobs")[1]["items"]]
assert pid in [p["id"] for p in call(port, "GET", "/api/postings?view=dismissed")[1]["items"]]
assert POST(f"/api/postings/{pid}", {"status": "open", "note": "x" * 5000})[1]["note"] == "x" * 2000          # capped, not rejected
assert POST("/api/postings/mark-seen", {})[1]["changed"] >= 1 and call(port, "GET", "/api/summary")[1]["unviewed"] == 0
u = call(port, "GET", "/api/unverified")[1]["items"]; uid = u[0]["id"]
assert POST(f"/api/unverified/{uid}", {"action": "dismiss"})[0] == 200 and len(call(port, "GET", "/api/unverified")[1]["items"]) == 1
assert POST(f"/api/unverified/{uid}", {"action": "restore"})[0] == 200 and len(call(port, "GET", "/api/unverified")[1]["items"]) == 2
assert POST(f"/api/unverified/{uid}", {"action": "promote"})[1]["status"] == "open" and call(port, "GET", "/api/summary")[1]["jobs"] == 12
assert POST(f"/api/unverified/{uid}", {"action": "explode"})[0] == 400 and POST("/api/unverified/99999", {"action": "dismiss"})[0] == 404
# what the UI wrote is what the database holds (the watcher reads the same file)
assert jobdb.JobDB(d).get_posting(pid)["note"] == "x" * 2000
print("changes ok")

# ---- LAN mode: protected by a secret link ----------------------------------------------------------------------------------------------
srv2, port2, _ = serve(key="s3cret-key")
anyhost = {"Host": f"192.168.1.20:{port2}"}                                                    # other devices use the PC's address
assert call(port2, "GET", "/", headers=anyhost)[0] == 401 and call(port2, "GET", "/api/summary", headers=anyhost)[0] == 401
st, _, _, hd = call(port2, "GET", "/?key=wrong", headers=anyhost); assert st == 401
st, _, _, hd = call(port2, "GET", "/?key=s3cret-key", headers=anyhost)
assert st == 303 and hd["Location"] == "/" and "jw_key=s3cret-key" in hd["Set-Cookie"] and "HttpOnly" in hd["Set-Cookie"] and "SameSite=Strict" in hd["Set-Cookie"]
cookie = {**anyhost, "Cookie": "jw_key=s3cret-key"}
assert call(port2, "GET", "/", headers=cookie)[0] == 200 and call(port2, "GET", "/api/summary", headers=cookie)[0] == 200
assert call(port2, "POST", "/api/postings/mark-seen", {}, headers=anyhost)[0] == 401                 # no cookie, no changes
assert call(port2, "POST", "/api/postings/mark-seen", {}, headers=cookie)[0] == 200
assert call(port2, "GET", "/api/summary", headers={**anyhost, "Cookie": "jw_key=guess"})[0] == 401
print("LAN access key ok")

# ---- port fallback ---------------------------------------------------------------------------------------------------------------------------
busy = ui.make_server(tempfile.mkdtemp(), "127.0.0.1", port, None)
assert busy.server_address[1] != port; busy.server_close()
print("\nALL UI API TESTS PASSED")
