#!/usr/bin/env python3
"""
Job Watcher UI: a small web page on your own computer where you triage the postings the watcher found.

    py ui.py                 open http://localhost:8765 (this computer only)
    py ui.py --lan           also reachable from your phone on the same Wi-Fi, protected by a secret link
    py ui.py --port 9000     use another port
    py ui.py --no-browser    don't open the browser automatically

Only Python's standard library is used. Everything stays on your computer.
"""
from __future__ import annotations

import argparse
import hmac
import json
import re
import secrets
import socket
import sys
import threading
import webbrowser
import yaml
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

try:
    import jobdb
except (ImportError, SyntaxError) as _err:
    sys.exit(
        f"Job Watcher can't load jobdb.py ({type(_err).__name__}).\n"
        "That file is missing or has the wrong contents (this happens when another file, such as companies.csv, is copied over it "
        "by mistake).\nFix: copy jobdb.py again from job-watcher.zip into the same folder as ui.py."
    )

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
MAX_BODY = 64 * 1024
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class App:
    """What the request handlers share."""

    def __init__(self, state_dir, companies_csv=None, key=None):
        self.db = jobdb.JobDB(state_dir)
        local_companies = ROOT / "companies.local.csv"
        self.companies_csv = Path(companies_csv) if companies_csv else (local_companies if local_companies.exists() else ROOT / "companies.csv")
        self.preferences_path = ROOT / "preferences.local.yaml"
        if not self.preferences_path.exists():
            self.preferences_path = ROOT / "preferences.yaml"
        self.key = key  # None = this-computer-only mode


def _host_name(host_header: str) -> str:
    h = (host_header or "").strip().lower()
    if h.startswith("["):  # [::1]:8765
        return h[1:].split("]")[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


class Handler(BaseHTTPRequestHandler):
    server_version = "JobWatcherUI"
    sys_version = ""

    # ------------------------------------------------------------------ plumbing
    @property
    def app(self) -> App:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj, extra: dict | None = None):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def _error(self, status: int, message: str):
        self._json(status, {"error": message})

    def _guard(self, write: bool) -> bool:
        """Refuses requests that didn't come from this app's own page. Returns True if the request may proceed."""
        host = self.headers.get("Host", "")
        if self.app.key is None:
            # this-computer-only mode: only accept requests addressed to localhost (blocks DNS-rebinding tricks)
            if _host_name(host) not in LOCAL_HOSTS:
                self._error(403, "This page is only available at localhost.")
                return False
        else:
            if not self._has_key():
                self._send(401, b"Open the full link printed in the Job Watcher console window (it contains the access key).",
                           "text/plain; charset=utf-8")
                return False
        if write:
            if self.headers.get("X-Job-Watcher") != "1":
                self._error(403, "Missing X-Job-Watcher header.")
                return False
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc.lower() != host.lower():
                self._error(403, "Cross-site request refused.")
                return False
        return True

    def _has_key(self) -> bool:
        cookie = ""
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "jw_key":
                cookie = v
        return bool(cookie) and hmac.compare_digest(cookie, self.app.key or "")

    def _read_json(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self._error(413 if length > MAX_BODY else 400, "Request body missing or too large.")
            return None
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            self._error(415, "Content-Type must be application/json.")
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            self._error(400, "Body is not valid JSON.")
            return None
        if not isinstance(data, dict):
            self._error(400, "Body must be a JSON object.")
            return None
        return data

    # ------------------------------------------------------------------- routing
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlsplit(self.path)
        qs = parse_qs(url.query)
        # LAN mode: the secret link sets a cookie, then sends you to the clean address
        if self.app.key is not None and "key" in qs and hmac.compare_digest(qs["key"][0], self.app.key):
            self._send(303, b"", "text/plain", {
                "Location": url.path or "/",
                "Set-Cookie": f"jw_key={self.app.key}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000",
            })
            return
        if not self._guard(write=False):
            return
        try:
            if url.path in ("/", "/index.html"):
                self._page()
            elif url.path == "/api/summary":
                self._json(200, self._summary())
            elif url.path == "/api/postings":
                view = (qs.get("view") or ["jobs"])[0]
                try:
                    self._json(200, {"items": self.app.db.list_postings(view)})
                except ValueError as e:
                    self._error(400, str(e))
            elif url.path == "/api/unverified":
                self._json(200, {"items": self.app.db.list_unverified("open")})
            elif url.path == "/api/sites":
                self._json(200, self._sites())
            elif url.path == "/api/preferences":
                prefs = yaml.safe_load(self.app.preferences_path.read_text(encoding="utf-8")) or {}
                defaults = {"looking_for": "", "avoid": "", "preferred_area": [], "only_preferred_area": False,
                            "student_keywords": [], "required_location_keywords": [], "exclude_title_keywords": [], "min_score": 6}
                self._json(200, {k: prefs.get(k, v) for k, v in defaults.items()})
            else:
                self._error(404, "Not found.")
        except Exception as e:  # noqa: BLE001
            print(f"[ui] error on {self.path}: {e!r}", file=sys.stderr)
            self._error(500, "Something went wrong. Details are in the console window.")

    def do_POST(self):
        if not self._guard(write=True):
            return
        url = urlsplit(self.path)
        data = self._read_json()
        if data is None:
            return
        try:
            if url.path == "/api/preferences":
                allowed = {"looking_for", "avoid", "preferred_area", "only_preferred_area", "student_keywords",
                           "required_location_keywords", "exclude_title_keywords", "min_score"}
                if set(data) != allowed:
                    return self._error(400, "Please provide all preference fields.")
                for key in ("looking_for", "avoid"):
                    if not isinstance(data[key], str) or len(data[key]) > 12000:
                        return self._error(400, f"{key} must be text under 12,000 characters.")
                for key in ("preferred_area", "student_keywords", "required_location_keywords", "exclude_title_keywords"):
                    if not isinstance(data[key], list) or any(not isinstance(v, str) or len(v) > 150 for v in data[key]):
                        return self._error(400, f"{key} must be a list of short text entries.")
                if not data["looking_for"].strip():
                    return self._error(400, "Describe the roles you want before saving.")
                if not isinstance(data["only_preferred_area"], bool):
                    return self._error(400, "only_preferred_area must be on or off.")
                try:
                    score = int(data["min_score"])
                except (TypeError, ValueError):
                    return self._error(400, "Minimum score must be a number from 0 to 10.")
                if not 0 <= score <= 10:
                    return self._error(400, "Minimum score must be from 0 to 10.")
                current = yaml.safe_load(self.app.preferences_path.read_text(encoding="utf-8")) or {}
                current.update(data)
                current["min_score"] = score
                target = ROOT / "preferences.local.yaml"
                target.write_text(yaml.safe_dump(current, allow_unicode=True, sort_keys=False), encoding="utf-8")
                self.app.preferences_path = target
                return self._json(200, {"ok": True})
            m = re.fullmatch(r"/api/postings/(\d+)", url.path)
            u = re.fullmatch(r"/api/unverified/(\d+)", url.path)
            if m:
                fields = {k: data[k] for k in ("status", "note", "viewed") if k in data}
                unknown = set(data) - {"status", "note", "viewed"}
                if unknown:
                    return self._error(400, f"Unknown field(s): {', '.join(sorted(unknown))}")
                try:
                    row = self.app.db.update_posting(int(m.group(1)), **fields)
                except ValueError as e:
                    return self._error(400, str(e))
                if row is None:
                    return self._error(404, "No such posting.")
                self._json(200, row)
            elif url.path == "/api/postings/mark-seen":
                self._json(200, {"changed": self.app.db.mark_all_seen()})
            elif u:
                uid, action = int(u.group(1)), data.get("action")
                if action == "promote":
                    row = self.app.db.promote_unverified(uid)
                    return self._json(200, row) if row else self._error(404, "No such posting.")
                if action in ("dismiss", "restore"):
                    ok = self.app.db.update_unverified(uid, "dismissed" if action == "dismiss" else "open")
                    return self._json(200, {"ok": True}) if ok else self._error(404, "No such posting.")
                self._error(400, "action must be promote, dismiss or restore.")
            else:
                self._error(404, "Not found.")
        except Exception as e:  # noqa: BLE001
            print(f"[ui] error on {self.path}: {e!r}", file=sys.stderr)
            self._error(500, "Something went wrong. Details are in the console window.")

    # ------------------------------------------------------------------ responses
    def _page(self):
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        nonce = secrets.token_urlsafe(16)
        csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src data:; "
               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self._send(200, html.replace("__NONCE__", nonce).encode("utf-8"), "text/html; charset=utf-8",
                   {"Content-Security-Policy": csp})

    def _sites(self) -> dict:
        companies = jobdb.load_companies_csv(self.app.companies_csv)
        return jobdb.classify_sites(self.app.db.site_reports(), companies)

    def _summary(self) -> dict:
        s = self.app.db.summary()
        sites = self._sites()
        s["sites_attention"] = len(sites["broken"]) + len(sites["nojobs"])
        return s


def make_server(state_dir, host="127.0.0.1", port=8765, key=None, companies_csv=None, tries=10) -> ThreadingHTTPServer:
    """Starts listening on the first free port from `port` up. (Not serving yet: call serve_forever().)"""
    page = WEB_DIR / "index.html"
    if not page.exists():
        raise SystemExit(
            f"The UI page file is missing: {page}\n"
            "Fix: copy the whole 'web' folder from job-watcher.zip into the same folder as ui.py "
            "(the folder must be called web and contain index.html). Then start the UI again."
        )
    app = App(state_dir, companies_csv, key)
    last_error = None
    for p in range(port, port + max(1, tries)):
        try:
            server = ThreadingHTTPServer((host, p), Handler)
            server.app = app  # type: ignore[attr-defined]
            server.daemon_threads = True
            return server
        except OSError as e:
            last_error = e
            if port == 0:
                break
    raise SystemExit(f"Couldn't open a port ({last_error}). Close other copies of the UI, or try: py ui.py --port 9000")


def lan_address() -> str:
    """This computer's address on the home network (no data is sent; this just asks the OS which interface it would use)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Local web UI for Job Watcher.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--lan", action="store_true", help="also allow other devices on your Wi-Fi (protected by a secret link)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser automatically")
    ap.add_argument("--state-dir", default=str(ROOT / "state"), help="folder holding jobs.db (default: ./state)")
    args = ap.parse_args(argv)

    key = secrets.token_urlsafe(9) if args.lan else None
    server = make_server(args.state_dir, "0.0.0.0" if args.lan else "127.0.0.1", args.port, key)
    port = server.server_address[1]
    local = f"http://localhost:{port}/"
    print(f"\nJob Watcher is running at {local}")
    if key:
        print(f"On your phone (same Wi-Fi):  http://{lan_address()}:{port}/?key={key}")
        print("Anyone with that link can use the page, so don't share it. It stops working when you close this window.")
    print("Press Ctrl+C (or close this window) to stop.\n")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(local + (f"?key={key}" if key else ""))).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
