"""Seeds a demo database with realistic data (shared by the UI tests and for taking screenshots)."""
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
import jobdb

def ago(**kw): return (datetime.now(timezone.utc) - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")

POSTINGS = [  # company, title, location, score, found-ago, url
    ("Marvell", "System Chip Validation Intern", "Petah-Tikva", 9, dict(minutes=25), "https://marvell.wd1.myworkdayjobs.com/MarvellCareers/job/Petah-Tikva/System-Chip-Validation-Intern_2604495"),
    ("Marvell", "Design Verification - Intern", "Petah-Tikva", 9, dict(minutes=25), "https://marvell.wd1.myworkdayjobs.com/MarvellCareers/job/Petah-Tikva/Design-Verification---Intern_2604481-1"),
    ("Apple", "Software Engineering Student", "Israel", 9, dict(hours=3), "https://jobs.apple.com/en-il/details/200676939-6109/software-engineering-student"),
    ("Apple", "Hardware Engineering Student", "Israel", 7, dict(hours=3), "https://jobs.apple.com/en-il/details/200676938-1451/hardware-engineering-student"),
    ("Intel", "DevOps Engineering Student", "Israel-Petah-Tikva", 9, dict(hours=9), "https://intel.wd1.myworkdayjobs.com/en-US/External/job/Israel-Petah-Tikva/DevOps-Engineering-Student_JR0288513"),
    ("Google", "Student Researcher, 2027", "Israel", 9, dict(days=1, hours=2), "https://www.google.com/about/careers/applications/jobs/results/120211620121977542-student-researcher-2027"),
    ("Amazon", "SW Automation Student - Annapurna Labs", "Tel Aviv, ISR", 9, dict(days=1, hours=5), "https://www.amazon.jobs/en/jobs/10503596/sw-automation-student-annapurna-labs"),
    ("Qualcomm", "AI Driven Test Automation Engineering Intern", "Hod Hasharon, Haifa District, Israel", 9, dict(days=2), "https://careers.qualcomm.com/careers/job/446721349370"),
    ("SAP", "Student Software Engineer - Cloud, Big Data, Billing & AI Teams", "Ra'anana, Israel", 9, dict(days=3), "https://jobs.sap.com/en/jobs/744000154017419/student-software-engineer-cloud-big-data-billing-ai/"),
    ("KLA", "Research Scientist Student", "Migdal Ha'emek, Israel", 8, dict(days=4), "https://kla.wd1.myworkdayjobs.com/Search/job/Migdal-Haemek-Israel/Research-Scientist-Student_2638234-1"),
    ("Check Point", "Cyber Research Student", "Tel Aviv, Israel", 8, dict(days=6), "https://careers.checkpoint.com/jobs/1234567/cyber-research-student"),
    ("etoro", "IT Service Specialist - Student Position", "Tel Aviv District", 6, dict(days=9), "https://www.etoro.com/about/careers/position/4c.174/"),
    ("rapyd", "NOC - Student Position", "Tel Aviv, Israel", 6, dict(days=20), "https://www.rapyd.net/company/careers/positions/noc-student-position-tel-aviv-israel/"),
    ("Dell", "Internships Recent Graduates", "Israel", 9, dict(days=20), "https://enterpriseplatform.dell.com/hcmUI/CandidateExperience/en/sites/careers/jobs"),
]

def seed(state_dir=None):
    d = Path(state_dir or tempfile.mkdtemp())
    db = jobdb.JobDB(d)
    for company, title, loc, score, age, url in POSTINGS:
        db.add_postings([{"company": company, "title": title, "location": loc, "score": score, "url": url, "preferred": True}], ago(**age))
    ps = {p["title"]: p["id"] for p in db.list_postings("all")}
    db.mark_all_seen()
    for t in ["System Chip Validation Intern", "Design Verification - Intern", "Software Engineering Student"]:
        db.update_posting(ps[t], viewed=False)                                         # "new"
    db.update_posting(ps["Student Researcher, 2027"], status="saved", note="Deadline end of November. Ask Dana for a referral.")
    db.update_posting(ps["Cyber Research Student"], status="applied", note="Applied 27 Oct")
    db.update_posting(ps["Internships Recent Graduates"], status="dismissed")
    db.update_posting(ps["NOC - Student Position"], status="dismissed")
    db.add_unverified([{"company": "WD", "title": "Internship - Software Engineering", "url": "https://jobs.smartrecruiters.com/WesternDigital/744000157066549-internship-software-engineering"},
                       {"company": "WD", "title": "Intern, Firmware Engineering", "url": "https://jobs.smartrecruiters.com/WesternDigital/744000141840819-intern-firmware-engineering"}], ago(hours=5))
    db.save_state({"companies": {
        "Marvell": {"report": {"status": "ok", "n_links": 9, "n_jobish": 9, "via_api": True}},
        "Apple": {"report": {"status": "ok", "n_links": 79, "n_jobish": 15, "via_api": False}},
        "Rafael": {"report": {"status": "failed", "n_links": 0, "error": "RuntimeError: only 0 links found - page may be blocked, empty, or need a different URL"}},
        "Radware": {"report": {"status": "failed", "n_links": 0, "error": "RuntimeError: only 0 links found - page may be blocked, empty, or need a different URL"}},
        "Wix": {"report": {"status": "ok", "n_links": 49, "n_jobish": 0, "via_api": False}},
        "Dell": {"report": {"status": "deferred"}}}, "meta": {}})
    db.set_meta("last_run", ago(hours=2))
    csv = d / "companies.csv"
    csv.write_text("company,url\nMarvell,https://m.wd1.myworkdayjobs.com/x\nApple,https://jobs.apple.com\nRafael,https://career.rafael.co.il\n"
                   "Radware,https://radware.taleo.net\nWix,https://careers.wix.com\nDell,https://dell.com/careers\nNever,https://never.example.com\n#Off,https://off.example.com\n")
    return d, csv
