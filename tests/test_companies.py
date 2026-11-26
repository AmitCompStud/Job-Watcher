"""companies.csv is read leniently, whatever a spreadsheet exports. Run: python tests/test_companies.py"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import jobdb, watcher as w

def read(text, enc="utf-8", name="c.csv"):
    p = Path(tempfile.mkdtemp()) / name; p.write_bytes(text.encode(enc) if isinstance(text, str) else text); return jobdb.read_companies(p)
names = lambda r: [n for n, _ in r[0]]

# ---- the REAL file that failed in the field: Google Sheets export, headers 'Job,Site', 24 empty columns, repeated names ------------------
E = "," * 24
real = "\r\n".join([
 "Job,Site" + E,
 "Nividia,https://jobs.nvidia.com/careers?start=0&location=Israel&filter_job_type=intern" + E,
 "Intel,https://intel.wd1.myworkdayjobs.com/en-US/External/details/Practical-Engineering-Student_JR0281401?locations=abc" + E,
 "MicroSoft,https://apply.careers.microsoft.com/careers?domain=microsoft.com&start=10&location=Israel" + E,
 ",https://www.walkme.com/careers/careers_list/?region=emea" + E,
 "http://booking.com/,https://jobs.booking.com/booking/jobs?location=Israel" + E,
 "Playtika,https://www.playtika.com/careers/data-ai/" + E,
 "Playtika,https://www.playtika.com/careers/analytics/" + E,
 "Exodigo,https://www.exodigo.com/open-roles" + E,
 "Exodigo,https://www.exodigo.com/open-roles" + E,
 "Matrix,https://www.matrix.co.il/jobs/%D7%9E%D7%A9%D7%A8%D7%95%D7%AA/devops/" + E,
 "Matrix,https://www.matrix.co.il/jobs/%D7%9E%D7%A9%D7%A8%D7%95%D7%AA/cloud/" + E,
 "Matrix,https://www.matrix.co.il/jobs/%D7%9E%D7%A9%D7%A8%D7%95%D7%AA/%d7%a4%d7%99%d7%aa%d7%95%d7%97-%d7%aa%d7%95%d7%9b" + E,
 "," * 25, "," * 25])
comps, skipped, notes = read(real)
by = dict(comps)
assert len(comps) == 11 and skipped == [] and len(by) == 11, names((comps,))                       # blank rows ignored; one exact repeat dropped
assert "Nividia" in by and "Intel" in by and "MicroSoft" in by
assert "/details/" not in by["Intel"] and by["Intel"].endswith("&q=student") and by["Intel"].startswith("https://intel.wd1.myworkdayjobs.com/en-US/External?")   # job page -> job list
assert "start=0" in by["MicroSoft"] and "start=10" not in by["MicroSoft"]                         # page 2 -> page 1
assert "Walkme" in by and "Booking" in by and by["Booking"].startswith("https://jobs.booking.com/")  # nameless / URL-as-name rows get a readable name
assert {"Playtika (data-ai)", "Playtika (analytics)", "Exodigo", "Matrix (devops)", "Matrix (cloud)"} <= set(by) and "Matrix (פיתוח-תוכ)" in by
assert "Playtika" not in by and "Matrix" not in by                                                 # a repeated name is never left ambiguous
assert any("listed twice" in n for n in notes) and any("Matrix: 3 different pages" in n for n in notes)
assert w.load_companies(Path(tempfile.mkdtemp()) / "none.csv") == ([], [])                         # a missing file is an empty list, not a crash
print("the real failing file loads: 11 companies, repairs and names ok")

# ---- other headers / delimiters / encodings people really have ------------------------------------------------------------------------------
ROWS = "Acme,https://acme.com/jobs\nBeta,https://beta.com/careers\n"
for label, text in {"company,url": "company,url\n" + ROWS, "Company,URL (any case)": "Company,URL\n" + ROWS, "Name,Website": "Name,Website\n" + ROWS,
                    "Employer,Careers page": "Employer,Careers Page\n" + ROWS, "Hebrew headers": "שם חברה,קישור\n" + ROWS,
                    "columns swapped": "url,company\nhttps://acme.com/jobs,Acme\nhttps://beta.com/careers,Beta\n",
                    "no header at all": ROWS, "unknown header names": "Firm,Careers thing\n" + ROWS, "extra leading column": "id,company,url\n1,Acme,https://acme.com/jobs\n2,Beta,https://beta.com/careers\n"}.items():
    r = read(text); assert r[0] == [("Acme", "https://acme.com/jobs"), ("Beta", "https://beta.com/careers")], (label, r)
semi = read("company;url\nAcme;https://acme.com/jobs\nBeta;https://beta.com/careers\n"); assert len(semi[0]) == 2                  # European Excel
tab = read("company\turl\nAcme\thttps://acme.com/jobs\n"); assert len(tab[0]) == 1
heb = read("חברה,url\nנייס,https://nice.com/careers\nמטריקס,https://matrix.co.il/jobs\n", enc="cp1255"); assert names(heb) == ["נייס", "מטריקס"]      # Hebrew Excel "CSV"
bom = read("\ufeffcompany,url\nAcme,https://acme.com/jobs\n", enc="utf-8"); assert names(bom) == ["Acme"]
quoted = read('company,url\n"Acme, Inc.","https://acme.com/jobs?a=1,2"\n'); assert quoted[0] == [("Acme, Inc.", "https://acme.com/jobs?a=1,2")]
print("header / delimiter / encoding variants ok")

# ---- switching rows off, skipping rows, and not mangling good data ----------------------------------------------------------------------------------------
r = read("company,url\nAcme,https://acme.com/jobs\n#Rafael,https://r.com\n  Beta  , https://beta.com/x \nGamma,\nDelta,not a link\n")
assert [n for n, _ in r[0]] == ["Acme", "Beta"] and r[0][1][1] == "https://beta.com/x" and r[1] == ["Gamma", "Delta"]           # '#' off, trimmed, rows without links skipped by name
assert read("company,url\n")[0] == [] and read("")[0] == [] and read("a,b\nx,y\n")[0] == [] and "No column with web links" in read("a,b\nx,y\n")[2][0]
# an already-correct file is read exactly as written (no surprises, no notes)
clean = read("company,url\nAcme,https://acme.com/jobs?x=1&y=2\nBeta,https://beta.com/careers\n"); assert clean[0][0][1] == "https://acme.com/jobs?x=1&y=2" and clean[2] == []
# name collisions after qualifying
r = read("company,url\nA,https://a.com/x/p\nA,https://a.com/y/p\nA,https://a.com/z/p\n"); assert len(set(names(r))) == 3 and names(r)[0] == "A (p)"
print("switch-off, skipping, and collisions ok")

# ---- the same reader feeds the UI and the importer -------------------------------------------------------------------------------------------------------------
p = Path(tempfile.mkdtemp()) / "c.csv"; p.write_text(real, encoding="utf-8")
assert jobdb.load_companies_csv(p) == read(real)[0]
import import_sites; assert import_sites.autofix is jobdb.autofix
print("\nALL COMPANIES-FILE TESTS PASSED")
