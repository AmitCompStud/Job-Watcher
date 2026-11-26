"""
SQLite storage for Job Watcher (standard library only: nothing to install).

One file, state/jobs.db, holds:
  postings       every match found, with a status you control from the UI (open / saved / applied / dismissed)
  unverified     student postings whose location couldn't be verified (you can promote or dismiss them)
  company_state  the watcher's own memory per site (links already judged, page fingerprints, last result)
  meta           small facts such as when the last run finished

The watcher and the UI can use it at the same time (SQLite handles that safely).
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB_NAME = "jobs.db"
STATUSES = ("open", "saved", "applied", "dismissed")
UNVERIFIED_STATUSES = ("open", "dismissed", "promoted")

SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url_key     TEXT NOT NULL UNIQUE,
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    location    TEXT NOT NULL DEFAULT '',
    url         TEXT NOT NULL,
    score       INTEGER NOT NULL DEFAULT 0,
    preferred   INTEGER NOT NULL DEFAULT 0,
    reason      TEXT NOT NULL DEFAULT '',
    found_at    TEXT NOT NULL,
    baseline    INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','saved','applied','dismissed')),
    status_at   TEXT,
    note        TEXT NOT NULL DEFAULT '',
    viewed      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_postings_status ON postings(status, found_at);

CREATE TABLE IF NOT EXISTS unverified (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    url_key   TEXT NOT NULL UNIQUE,
    company   TEXT NOT NULL,
    title     TEXT NOT NULL,
    url       TEXT NOT NULL,
    found_at  TEXT NOT NULL,
    status    TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','dismissed','promoted'))
);

CREATE TABLE IF NOT EXISTS company_state (
    name TEXT PRIMARY KEY,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

_TRACKING = re.compile(r"^(utm_|gclid|fbclid|mc_|trk|ref$|source$|src$)", re.I)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_url(u: str) -> str:
    """Stable key for a job URL: drop tracking params, trailing slash, plain #fragments."""
    p = urllib.parse.urlsplit(u)
    q = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
        if not _TRACKING.match(k)
    ]
    frag = p.fragment if p.fragment.startswith(("/", "!")) else ""  # keep hash-routes
    path = p.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((p.scheme, p.netloc.lower(), path, urllib.parse.urlencode(q), frag))


def _clean(value, limit: int) -> str:
    """Plain single-line text: control characters become spaces, runs of whitespace collapse, length is capped."""
    return re.sub(r"\s+", " ", _CONTROL.sub(" ", str(value or ""))).strip()[:limit]


def _is_web_url(u: str) -> bool:
    return urllib.parse.urlsplit(u or "").scheme.lower() in ("http", "https")


def _posting(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["preferred"] = bool(d["preferred"])
    d["baseline"] = bool(d["baseline"])
    d["viewed"] = bool(d["viewed"])
    return d


NAME_HEADERS = {"company", "companies", "company name", "name", "employer", "job", "שם", "שם חברה", "חברה"}
URL_HEADERS = {"url", "site", "link", "website", "web", "careers", "career page", "careers page", "careers url", "page", "אתר", "קישור", "לינק"}
_GENERIC_HOST_PARTS = {"www", "careers", "career", "jobs", "job", "apply", "recruiting", "hiring", "join", "work", "en", "il"}


def autofix(url: str):
    """Fixes a few clear-cut mistakes in a link. Returns (url, note or None)."""
    p = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
    # Workday: a link to ONE job (.../details/<job>) -> the job list for that site, same filters.
    if "myworkdayjobs.com" in p.netloc and "/details/" in p.path:
        path = p.path.split("/details/")[0]
        if not any(k == "q" for k, _ in q):
            q.append(("q", "student"))
        new = urllib.parse.urlunsplit((p.scheme, p.netloc, path, urllib.parse.urlencode(q), ""))
        return new, "was a single job page; now the job list (filtered to 'student')"
    # Eightfold-style career sites (/careers?domain=...&start=N): start=10 is page 2 -> use page 1.
    d = dict(q)
    if p.path.endswith("/careers") and "domain" in d and d.get("start", "0") not in ("", "0"):
        q = [(k, "0" if k == "start" else v) for k, v in q]
        new = urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), p.fragment))
        return new, f"was page 2 (start={d['start']}); now page 1"
    return url, None


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1255", "cp1252"):  # Excel in Israel often saves Hebrew CSV files as cp1255
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _company_from_url(url: str) -> str:
    """A readable name from a web address, for rows with no (or a URL-looking) name: jobs.booking.com -> Booking."""
    parts = [p for p in urllib.parse.urlsplit(url).netloc.lower().split(":")[0].split(".") if p]
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "ac", "gov"}:
        parts = parts[:-1]  # matrix.co.il
    core = [p for p in parts[:-1] if p not in _GENERIC_HOST_PARTS] or parts[:1]
    return (core[-1] if core else "Unnamed").capitalize()


def _qualifier(url: str) -> str:
    segs = [urllib.parse.unquote(x) for x in urllib.parse.urlsplit(url).path.split("/") if x]
    q = re.sub(r"[_\s]+", "-", (segs[-1] if segs else urllib.parse.urlsplit(url).netloc).strip())
    return q[:32] or "page"


def read_companies(path):
    """Reads companies.csv leniently. Returns (companies, skipped_names, notes).
    Accepts: any delimiter (comma, semicolon, tab), UTF-8 or Hebrew Excel encodings, headers like company/url or Job/Site (any case),
    extra empty columns, a missing header, '#' rows (switched off), rows with no name (named from the link), and the same company
    listed several times with different pages (each gets a distinct name such as 'Matrix (devops)')."""
    notes: list[str] = []
    try:
        text = _decode(Path(path).read_bytes())
    except OSError:
        return [], [], []
    first = (text.splitlines() or [""])[0]
    delim = max((",", ";", "\t"), key=first.count) if any(first.count(d) for d in (",", ";", "\t")) else ","
    rows = [r for r in csv.reader(text.splitlines(), delimiter=delim) if any(c.strip() for c in r)]
    if not rows:
        return [], [], []
    is_web = lambda v: v.strip().lower().startswith(("http://", "https://"))
    head = [c.strip().lower() for c in rows[0]]
    has_header = not any(is_web(c) for c in rows[0])
    body = rows[1:] if has_header else rows
    name_i = next((i for i, h in enumerate(head) if h in NAME_HEADERS), None) if has_header else None
    url_i = next((i for i, h in enumerate(head) if h in URL_HEADERS), None) if has_header else None
    width = max(len(r) for r in rows)
    if url_i is None:  # no recognised header: the column where most values are web links
        score = [sum(is_web(r[i]) for r in body if i < len(r)) for i in range(width)]
        url_i = max(range(width), key=score.__getitem__) if score and max(score) else None
    if url_i is None:
        return [], [], [f"No column with web links was found in companies.csv (columns: {', '.join(c for c in rows[0] if c.strip()) or 'none'})."]
    if name_i is None or name_i == url_i:
        name_i = next((i for i in range(width) if i != url_i), None)
    if has_header and (head[url_i] not in URL_HEADERS or (name_i is not None and head[name_i] not in NAME_HEADERS)):
        notes.append(f"Using column '{rows[0][url_i].strip()}' for the links" + (f" and '{rows[0][name_i].strip()}' for the names." if name_i is not None else "."))

    entries, skipped = [], []
    for r in body:
        name = (r[name_i].strip() if name_i is not None and name_i < len(r) else "")
        url = (r[url_i].strip() if url_i < len(r) else "")
        if name.startswith("#"):
            continue  # switched off
        if not is_web(url):
            skipped.append(name or "(unnamed row)")
            continue
        if not name or is_web(name):
            guess = _company_from_url(url if not name else name)
            notes.append(f"A row had {'no name' if not name else 'a web address as its name'}: using '{guess}' for {url[:60]}")
            name = guess
        fixed, note = autofix(url)
        if note:
            notes.append(f"{name}: {note}")
        entries.append((name, fixed))

    # the same name more than once: drop exact repeats, give different pages different names
    seen_pairs, kept = set(), []
    for name, url in entries:
        key = (name, normalize_url(url))
        if key in seen_pairs:
            notes.append(f"{name}: listed twice with the same link; using it once.")
            continue
        seen_pairs.add(key)
        kept.append((name, url))
    counts = {}
    for name, _ in kept:
        counts[name] = counts.get(name, 0) + 1
    used, out = set(), []
    for name, url in kept:
        final = name
        if counts[name] > 1:
            final = f"{name} ({_qualifier(url)})"
            n = 2
            while final in used:
                final, n = f"{name} ({_qualifier(url)} {n})", n + 1
        used.add(final)
        out.append((final, url))
    for name, c in counts.items():
        if c > 1:
            notes.append(f"{name}: {c} different pages; they are tracked separately as '{name} (...)'.")
    return out, skipped, notes


def load_companies_csv(path) -> list[tuple[str, str]]:
    """(name, url) rows of companies.csv, as the watcher sees them."""
    return read_companies(path)[0]


def classify_sites(reports: dict, companies: list[tuple[str, str]]) -> dict:
    """Sorts every company into: broken (can't be read), nojobs (loads but no job links seen), pending (AI limit
    paused it), never (not checked yet), working. `reports` maps company name -> the watcher's last report."""
    out = {"broken": [], "nojobs": [], "pending": [], "never": [], "working": []}
    for name, url in companies:
        rep = reports.get(name)
        if not rep:
            out["never"].append({"name": name, "url": url})
        elif rep.get("status") == "failed":
            out["broken"].append({"name": name, "url": url, "error": rep.get("error") or "could not be read"})
        elif rep.get("status") == "deferred":
            out["pending"].append({"name": name, "url": url})
        elif not rep.get("via_api") and not rep.get("n_jobish"):
            out["nojobs"].append({"name": name, "url": url, "n_links": rep.get("n_links") or 0})
        else:
            out["working"].append({"name": name, "url": url, "n_jobish": rep.get("n_jobish") or 0,
                                   "via_api": bool(rep.get("via_api"))})
    return out


class JobDB:
    def __init__(self, state_dir):
        self.dir = Path(state_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / DB_NAME
        with self._conn() as c:
            c.executescript(SCHEMA)
        self._import_legacy()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")  # reader (UI) and writer (watcher) don't block each other
            conn.execute("PRAGMA busy_timeout=30000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ postings
    def add_postings(self, matches: list[dict], found_at: str | None = None) -> set[str]:
        """Adds new matches. Returns the url_keys that were NEW. A posting you already have (even one you
        dismissed) is never added again and never comes back."""
        found_at = found_at or now_iso()
        inserted: set[str] = set()
        with self._conn() as c:
            for m in matches:
                url = str(m.get("url") or "").strip()
                if not _is_web_url(url):
                    continue
                key = normalize_url(url)
                cur = c.execute(
                    "INSERT OR IGNORE INTO postings (url_key, company, title, location, url, score, preferred, reason,"
                    " found_at, baseline) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (key, _clean(m.get("company"), 120) or "Unknown", _clean(m.get("title"), 300) or "(untitled)",
                     _clean(m.get("location"), 200), url[:2000], int(m.get("score") or 0), int(bool(m.get("preferred"))),
                     _clean(m.get("reason"), 300), m.get("found") or found_at, int(bool(m.get("baseline")))),
                )
                if cur.rowcount == 1:
                    inserted.add(key)
        return inserted

    def known_keys(self, urls) -> set[str]:
        """Which of these URLs are already in your postings (in ANY status, dismissed ones included)?"""
        keys = sorted({normalize_url(u) for u in urls if _is_web_url(str(u))})
        found: set[str] = set()
        with self._conn() as c:
            for i in range(0, len(keys), 500):
                part = keys[i:i + 500]
                rows = c.execute(f"SELECT url_key FROM postings WHERE url_key IN ({','.join('?' * len(part))})", part)
                found |= {r["url_key"] for r in rows}
        return found

    def list_postings(self, view: str = "jobs") -> list[dict]:
        where = {
            "jobs": "status IN ('open','saved')",
            "applied": "status = 'applied'",
            "dismissed": "status = 'dismissed'",
            "all": "1=1",
        }.get(view)
        if where is None:
            raise ValueError(f"unknown view: {view}")
        with self._conn() as c:
            rows = c.execute(f"SELECT * FROM postings WHERE {where} ORDER BY found_at DESC, id DESC").fetchall()
        return [_posting(r) for r in rows]

    def get_posting(self, pid: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM postings WHERE id = ?", (pid,)).fetchone()
        return _posting(row) if row else None

    def update_posting(self, pid: int, **fields) -> dict | None:
        """status / note / viewed. Returns the updated posting, or None if there's no such posting."""
        allowed = {"status", "note", "viewed"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"cannot change: {', '.join(sorted(unknown))}")
        sets, args = [], []
        if "status" in fields:
            if fields["status"] not in STATUSES:
                raise ValueError(f"status must be one of {', '.join(STATUSES)}")
            sets += ["status = ?", "status_at = ?"]
            args += [fields["status"], now_iso()]
            if fields["status"] != "dismissed":
                sets.append("viewed = 1")  # acting on a posting means you've seen it
        if "note" in fields:
            sets.append("note = ?")
            args.append(_clean(fields["note"], 2000))
        if "viewed" in fields:
            sets.append("viewed = ?")
            args.append(int(bool(fields["viewed"])))
        if not sets:
            return self.get_posting(pid)
        with self._conn() as c:
            cur = c.execute(f"UPDATE postings SET {', '.join(sets)} WHERE id = ?", (*args, pid))
            if cur.rowcount == 0:
                return None
        return self.get_posting(pid)

    def mark_all_seen(self) -> int:
        with self._conn() as c:
            return c.execute("UPDATE postings SET viewed = 1 WHERE viewed = 0").rowcount

    # ---------------------------------------------------------------- unverified
    def add_unverified(self, items: list[dict], found_at: str | None = None) -> int:
        found_at = found_at or now_iso()
        n = 0
        with self._conn() as c:
            for m in items:
                url = str(m.get("url") or "").strip()
                if not _is_web_url(url):
                    continue
                key = normalize_url(url)
                if c.execute("SELECT 1 FROM postings WHERE url_key = ?", (key,)).fetchone():
                    continue
                cur = c.execute(
                    "INSERT OR IGNORE INTO unverified (url_key, company, title, url, found_at) VALUES (?,?,?,?,?)",
                    (key, _clean(m.get("company"), 120) or "Unknown", _clean(m.get("title"), 300) or "(untitled)",
                     url[:2000], m.get("found") or found_at),
                )
                n += cur.rowcount
        return n

    def list_unverified(self, status: str = "open") -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM unverified WHERE status = ? ORDER BY found_at DESC, id DESC", (status,)).fetchall()
        return [dict(r) for r in rows]

    def update_unverified(self, uid: int, status: str) -> bool:
        if status not in UNVERIFIED_STATUSES:
            raise ValueError(f"status must be one of {', '.join(UNVERIFIED_STATUSES)}")
        with self._conn() as c:
            return c.execute("UPDATE unverified SET status = ? WHERE id = ?", (status, uid)).rowcount == 1

    def promote_unverified(self, uid: int) -> dict | None:
        """You checked it and it IS in the right place: move it into your postings."""
        with self._conn() as c:
            row = c.execute("SELECT * FROM unverified WHERE id = ?", (uid,)).fetchone()
        if not row:
            return None
        self.add_postings([{"company": row["company"], "title": row["title"], "url": row["url"], "location": "",
                            "score": 0, "found": row["found_at"], "reason": "Added from the unverified list"}])
        self.update_unverified(uid, "promoted")
        with self._conn() as c:
            p = c.execute("SELECT * FROM postings WHERE url_key = ?", (row["url_key"],)).fetchone()
        return _posting(p) if p else None

    # ------------------------------------------------- the watcher's own memory
    def load_state(self) -> dict:
        with self._conn() as c:
            companies = {r["name"]: json.loads(r["data"]) for r in c.execute("SELECT name, data FROM company_state")}
            meta = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM meta WHERE key LIKE 'state.%'")}
        return {"companies": companies, "meta": {k[len('state.'):]: v for k, v in meta.items()}}

    def save_state(self, state: dict) -> None:
        with self._conn() as c:
            for name, data in (state.get("companies") or {}).items():
                c.execute("INSERT OR REPLACE INTO company_state (name, data) VALUES (?, ?)",
                          (name, json.dumps(data, ensure_ascii=False)))
            for k, v in (state.get("meta") or {}).items():
                c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (f"state.{k}", str(v)))

    def site_reports(self) -> dict[str, dict]:
        with self._conn() as c:
            rows = c.execute("SELECT name, data FROM company_state").fetchall()
        out = {}
        for r in rows:
            rep = (json.loads(r["data"]) or {}).get("report")
            if rep:
                out[r["name"]] = rep
        return out

    # ---------------------------------------------------------------------- meta
    def set_meta(self, key: str, value) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, str(value)))

    def get_meta(self, key: str, default=None):
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def summary(self) -> dict:
        with self._conn() as c:
            counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) AS n FROM postings GROUP BY status")}
            unviewed = c.execute("SELECT COUNT(*) FROM postings WHERE viewed = 0 AND status IN ('open','saved')").fetchone()[0]
            unverified = c.execute("SELECT COUNT(*) FROM unverified WHERE status = 'open'").fetchone()[0]
            latest = c.execute("SELECT COALESCE(MAX(id), 0) FROM postings").fetchone()[0]
        return {
            "jobs": counts.get("open", 0) + counts.get("saved", 0),
            "applied": counts.get("applied", 0),
            "dismissed": counts.get("dismissed", 0),
            "unviewed": unviewed,
            "unverified": unverified,
            "latest_id": latest,
            "last_run": self.get_meta("last_run"),
        }

    # ------------------------------------------------ one-time import of old files
    def _count(self, table: str) -> int:
        with self._conn() as c:
            return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def _import_legacy(self) -> None:
        """Brings in the files older versions wrote (state.json, matches.jsonl, unverified.jsonl), once. The
        originals are kept, renamed to *.imported, as a backup."""
        def retire(path: Path) -> None:
            try:
                os.replace(path, path.with_name(path.name + ".imported"))
            except OSError:
                pass

        def read_jsonl(path: Path) -> list[dict]:
            rows = []
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    if line.strip():
                        rows.append(json.loads(line))
                except ValueError:
                    continue  # a damaged line shouldn't block the rest
            return rows

        state_file = self.dir / "state.json"
        if state_file.exists() and self._count("company_state") == 0:
            try:
                self.save_state(json.loads(state_file.read_text(encoding="utf-8")))
                retire(state_file)
            except (ValueError, OSError):
                pass
        matches_file = self.dir / "matches.jsonl"
        if matches_file.exists() and self._count("postings") == 0:
            try:
                rows = read_jsonl(matches_file)
                for r in rows:
                    r["found"] = r.get("found") or now_iso()
                self.add_postings(rows)
                retire(matches_file)
            except OSError:
                pass
        unverified_file = self.dir / "unverified.jsonl"
        if unverified_file.exists() and self._count("unverified") == 0:
            try:
                self.add_unverified(read_jsonl(unverified_file))
                retire(unverified_file)
            except OSError:
                pass
