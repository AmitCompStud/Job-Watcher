#!/usr/bin/env python3
"""
Turn your company sheet into companies.local.csv *with the real URLs*.

Why this exists: when a Google Sheet is exported as CSV, cells that show the word
"link" lose the URL behind them. An .xlsx export keeps them. So:

  Google Sheets -> File -> Download -> Microsoft Excel (.xlsx)
  python import_sites.py "Big Company Sites for jobs.xlsx"

Assumes column A = company name, column B = the link cell, with a header row.
"""
import csv
import re
import sys
import urllib.parse

from openpyxl import load_workbook

FORMULA = re.compile(r'=HYPERLINK\(\s*"([^"]+)"', re.I)


def url_from_cell(cell) -> str:
    if cell is None:
        return ""
    val = str(cell.value or "").strip()
    if val.lower().startswith(("http://", "https://")):
        return val  # visible URL wins: it can carry filters (#location=...) the hidden link lost
    if cell.hyperlink is not None and cell.hyperlink.target:  # text like "link" with a real link behind it
        return cell.hyperlink.target.strip()
    m = FORMULA.match(val)  # =HYPERLINK("https://...", "link")
    return m.group(1).strip() if m else ""


from jobdb import autofix  # noqa: E402  (shared with the watcher, so a hand-edited company list gets the same repairs)


def main(src: str, out: str = "companies.local.csv") -> None:
    ws = load_workbook(src).active  # full mode (not read_only): hyperlinks need it
    rows, missing, fixed = [], [], []
    for n, row in enumerate(ws.iter_rows(min_row=2), start=2):
        name = str(row[0].value or "").strip() if row else ""
        url = url_from_cell(row[1] if len(row) > 1 else None) or url_from_cell(row[0] if row else None)
        if not name and not url:
            continue
        if not name:
            name = f"Unnamed (sheet row {n})"
        if url:
            url, note = autofix(url)
            if note:
                fixed.append(f"{name}: {note}")
        rows.append((name, url))
        if not url:
            missing.append(name)

    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["company", "url"])
        w.writerows(rows)

    print(f"Wrote {len(rows)} companies to {out}; {len(rows) - len(missing)} have a URL.")
    for f in fixed:
        print(f"  adjusted - {f}")
    if missing:
        print(f"{len(missing)} have no URL and will be skipped until you add one:")
        print("  " + ", ".join(missing))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "companies.local.csv")
