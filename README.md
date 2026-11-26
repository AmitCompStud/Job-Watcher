# Job Watcher

Checks company career pages for student and internship roles and notifies you about new matches. The public starter project contains no personal career-page list or job history.

Each notification gives, for every new job:

```
Software Engineering Student
Check Point · Tel Aviv, Israel
https://careers.checkpoint.com/...
```

Jobs in the Center of Israel are listed first. Jobs elsewhere (other parts of Israel, or abroad)
are **still reported**, just after the Center ones.

## The UI: your postings in a web page

Double-click **`start_ui.bat`** (or run `py ui.py`). Your browser opens `http://localhost:8765` with everything the watcher found.
It runs only on your computer and needs nothing installed.

- **Jobs**: open postings with title, company, location, link and when it was found. Search, filter by company, sort. Amber dot = new.
- **Dismiss** (the X) removes a posting you don't want. It's moved to **Dismissed** (restorable) and is **never added again**,
  even if the watcher finds it again later or you reset the watcher's memory. An *Undo* appears for a few seconds.
- **Star** to save one for later, **check** when you've applied, **pencil** to write a note. Applied postings live in **Applied**.
- **Unverified**: student postings whose location couldn't be verified. Press "It's in Israel: add" to move one into Jobs.
- **Sites**: which career pages can't be read (check those yourself), which show no jobs, and which work.
- **Settings**: edit the roles, keywords, locations, and minimum match score. Changes stay on this computer and are used the next time the watcher runs.
- **Keyboard**: `J`/`K` move, `O` open, `S` save, `A` applied, `X` dismiss, `/` search.
- **On your phone** (same Wi-Fi): double-click `start_ui_phone.bat` and type the secret link it prints into your phone's browser.
  Only people with that link can use the page, and it stops working when you close the window. Don't use it on public Wi-Fi.

You can keep the UI open while the watcher runs; new postings show up after "Refresh" (a banner appears when there are new ones).

### Upgrading from an older copy (the safe way)

Don't copy individual files into your old folder (it's easy to miss one, such as the `web` folder, or put one in the wrong place).
Instead: extract the zip into a **new** folder, then copy `preferences.local.yaml`, `companies.local.csv`, and the whole `state` folder from the old folder. Run everything from the new folder. Your old folder stays as a backup.

### Share the code without sharing your data

`preferences.yaml` and `companies.csv` are public starter files. Your personal overrides are `preferences.local.yaml` and `companies.local.csv`; Git ignores them. The database and reports in `state/` are ignored too. The UI saves preference changes in the local preferences file.

Before publishing, review the upload list. `.gitignore` prevents new personal files from being added, but it does not remove a file already committed. If a database or API key was ever committed, remove it from repository history and replace that key.

To use the project on another computer, download/clone it, install the requirements, create `companies.local.csv` with a `company,url` header and your career pages, then edit Settings. Set your own AI key as an environment variable. That computer will keep a separate database, applied list, notes, and settings.

### Where your data lives

Everything is in one file, **`state/jobs.db`** (SQLite): your postings and their status, notes, the "unverified" list, and the watcher's
memory of what it has already looked at. **Back it up by copying that file.** The `MATCHES.md`, `SITES.md` and `UNVERIFIED.md` files
next to it are readable copies generated from it.

When you upgrade from an older version, `state.json`, `matches.jsonl` and `unverified.jsonl` are imported automatically the first
time (not by `--dry-run`) and kept as `*.imported` backups.

## How it works

```
companies.csv ──► open each career page in a headless browser (Playwright)
                          │  collect every link on the page (incl. iframes, a few scrolls)
                          ▼
              same set of links as last time? ──yes──► skip (no AI cost)
                          │ no
                          ▼
              the AI (Gemini by default) reads the links + your preferences.yaml
              → "which are real job postings, and how well does each fit? where are they?"
                          │
                          ▼
              already in state/jobs.db? ──yes──► ignore
                          │ no (genuinely new)
                          ▼
              score ≥ min_score and title not excluded ──► notification (ntfy / Telegram / email)
                                                       └─► state/jobs.db  ──► the UI (py ui.py)
```

The code does the fetching, scheduling and remembering. The AI does the one thing it's good
at: reading messy pages (even Hebrew ones) and judging "is this a student role in a field I want?".

## Set up your career pages

The public `companies.csv` is an empty starter. Create `companies.local.csv` beside it with a `company,url` header and one career page per row. This private override is ignored by Git. You can also export a CSV from Google Sheets. If you import a spreadsheet, run `python import_sites.py "Your_Company_Sites.xlsx"` and keep the resulting list private as `companies.local.csv`.

The public `preferences.yaml` is a generic starter. Change preferences in the UI; it writes your changes to the ignored `preferences.local.yaml` file.

## Run it

### 1. Try it on your computer
First create `companies.local.csv` in this folder with a `company,url` header and the career pages you want to check. The public `companies.csv` starter is intentionally empty. The Settings tab edits your preferences.

```bash
pip install -r requirements.txt
python -m playwright install chromium
set GEMINI_API_KEY=your-key-here           # Command Prompt. PowerShell: $env:GEMINI_API_KEY="your-key-here"
                                           # Mac/Linux: export GEMINI_API_KEY=your-key-here
# Free key: https://aistudio.google.com/apikey  ("Create API key"). No card needed.

python watcher.py --fetch-only             # which pages can be read? (no AI, nothing saved)
python watcher.py --fetch-only --only "Intel,Dell"   # re-check just some sites (name substrings, comma-separated)
python watcher.py --dry-run --only "Wix,Check Point"   # does the AI pick the right jobs? (nothing sent/saved)
```
`--fetch-only` is the important one. For each site it prints how many links it found, how many look like
job links, and a sample of those. Read it like this:

- **Job-looking links with titles and locations** (e.g. `Student Software Engineer ...  ->  .../job/123`): good.
- **`[via Workday API]`**: Workday sites (Intel, f5, KLA, ...) are read through Workday's own job-list endpoint, which is
  faster and more reliable than scraping. `0 matching jobs right now` is normal there.
- **`!! too few links`**: the page didn't load, is blocked, or the URL needs fixing. The page title and HTTP status are
  printed, and a screenshot is saved in the `debug` folder: open it to see what the browser actually saw
  (a "verify you are human" page = bot protection; a blank page = it needs a different URL).
- Add `--show-all` to print every link, not just the job-looking ones.

### 2. Choose how to be notified (environment variables / secrets; any combination)

| Channel | Variables | Notes |
|---|---|---|
| **ntfy** (easiest push to phone) | `NTFY_TOPIC` | Install the ntfy app, subscribe to a topic. Anyone who knows the topic name can read it, so make it long and random, e.g. `jobs-k3x9q2m7v1`. |
| **Telegram** | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Create a bot with @BotFather, message it once, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` to find your chat id. |
| **Email** | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `EMAIL_TO` | Gmail needs an *app password*. |

Test with `python watcher.py --test-notify`. Everything found is also written to `state/MATCHES.md`.

### 3. Schedule it
**Your own computer / a small server with cron** is recommended when the code is public. Job history and personal settings remain on that machine.
```
0 8,17 * * *  cd /path/to/job-watcher && GEMINI_API_KEY=your-key-here python3 watcher.py >> watcher.log 2>&1
```
Running from a home connection also helps with sites that block cloud servers.

## Your company list (`companies.local.csv`)

One company per row in `companies.local.csv`: its name, then its careers-page link. You can export it straight from Google Sheets (File, Download, CSV): the tool
accepts headers like `company,url` **or** `Job,Site` (any capital letters), extra empty columns, a missing header, comma/semicolon/tab
separators, and the Hebrew Excel encoding. Notes the tool prints when it starts tell you what it adjusted.

- **Switch a company off** by putting `#` in front of its name.
- **The same company with several pages** (for example a recruiting agency with one page per field) is fine: each page is tracked
  separately and named after its page, such as `Matrix (devops)`. An exact repeat (same name and same link) is used once.
- **No name** in a row? It's named from the link (`jobs.booking.com` becomes `Booking`).
- **Repairs:** a link to a single Workday job becomes that site's job list, and an Eightfold link that is on page 2 becomes page 1.

## What gets reported (the rules)

Two rules are applied **in code**, before the AI sees anything, because small AI models can't be trusted to apply them:

1. **Student rule** (`student_keywords` in preferences.yaml): a posting is only considered if its title (or the job title in its link)
   contains student/intern wording (English whole words, plus Hebrew). "Experienced Software Engineer" never gets through, and
   "Internal Auditor" doesn't count as "intern". Navigation/landing pages ("Students and Graduates", "Early careers", team and product
   pages) are dropped even if they say "student". Pages with nothing that qualifies cost **no AI call at all**.
2. **Country rule** (`required_location_keywords`): only postings located in Israel are reported (the list includes Israeli cities).
   The location comes from what the page shows. If a posting shows **no location**, `unknown_location: url_hint` (the default) accepts
   it only when the page's own address names Israel (e.g. a `location=Israel` filter). Otherwise it is **not** reported as a match, but it
   is listed in `state\UNVERIFIED.md` so you can glance at it. (Other choices: `smart`, `accept`, `reject`; see preferences.yaml.)

The AI then only has to judge two things: is this a real individual job posting, and does its field fit `looking_for`.
Postings from companies whose pages are worldwide lists and show **no location** (check HPE, IBM, Intuit, Cisco, Teads) can still slip
through, so give those links an Israel filter. To switch a rule off, set its list to `[]`. To stop checking a company, put `#` in front of
its name in companies.csv.

## Reports the tool writes (in the `state` folder)

| File | What it tells you |
|---|---|
| `MATCHES.md` | the matches (newest first) |
| `SITES.md` | **which sites it can't read (check these manually)**, which load but show no job links, and which work. Updated every run |
| `UNVERIFIED.md` | student/intern postings left out only because no location was shown and the page has no Israel filter |

The reader also opens collapsed sections ("R&D (12)" department lists, accordions) before reading a page, because the jobs inside only
exist after a click (`expand_sections` in preferences.yaml).

**Where to schedule it matters:** some Israeli sites (defence companies especially) only work from Israeli internet addresses. Run the tool
on your own PC with Windows Task Scheduler rather than on GitHub's foreign servers.

## Starting over

The tool remembers every link it has judged. After changing the rules or the AI model, you can make it re-judge everything:
close the UI, delete **`state/jobs.db`** (and `jobs.db-wal` / `jobs.db-shm` if they exist), then run again.
That also deletes your dismissed list, notes and saved/applied marks, so copy `jobs.db` somewhere first if you want to keep them.

## Run modes

| Command | Checks sites + asks the AI | Sends notifications | Saves what it found (`state/MATCHES.md`) and what it has seen |
|---|---|---|---|
| `py watcher.py --dry-run` | yes | no | **no**: a pure preview, repeatable as often as you like |
| `py watcher.py --no-notify` | yes | **no** | **yes**: a real run that only logs |
| `py watcher.py` | yes | yes | yes |

Open `state\MATCHES.md` in Notepad to read the log (newest first; "baseline" = already open when tracking began).
Remember that `--no-notify` marks what it finds as **seen**, so those jobs won't be announced again later. That's usually
what you want for a test run. To start over, see "Starting over" above.

## Run the AI on your own GPU (Ollama)

A graphics card with about 16 GB of memory (RTX 4080 class) runs the kind of small model this task needs. It's free, private,
has no daily limit, and needs no internet or API key. Downsides: your PC must be on while it runs (so GitHub Actions can't use it;
schedule it with Windows Task Scheduler instead), and small models are a bit less accurate than Gemini, so compare with `--dry-run`.

1. Install **Ollama** for Windows from https://ollama.com and start it (it runs in the system tray).
2. Download a model, in Command Prompt: `ollama pull llama3.1:8b` (about 5 GB; a good start. Larger 12-14B models may judge better;
   see ollama.com/library for current ones).
3. In `preferences.yaml` add the line `ollama_model: llama3.1:8b` (same name as you pulled).
4. Run: `py watcher.py --no-notify --provider ollama` (`--provider` overrides `preferences.yaml` for that run only).
5. Small models have small context windows, so pages are sent in pieces of 40 links (`ollama_chunk_links`). If you raise it, also
   raise Ollama's context length (in recent versions: set the environment variable `OLLAMA_CONTEXT_LENGTH`, e.g. 8192, then restart Ollama).

A good setup: do the **first run with Ollama**, then keep `provider: gemini` with `fallback_provider: ollama` (used automatically
when Gemini is out, as long as your PC is on and Ollama is running).

## Before your first real run (checklist)

1. **Fix links by editing `companies.csv` directly** (open it in Notepad or Excel, change the `url` column). Don't re-run
   `import_sites.py` afterwards unless you also update the spreadsheet, because it rebuilds `companies.csv` from the sheet.
   Best way to get a good link: search on the company's career site (e.g. "student", location Israel), then copy the
   address from the browser's address bar once results show.
2. **Check each change** with `py watcher.py --fetch-only --only "Company name"`. You want to see real job titles with locations.
3. **Remove sites that block automated browsers** (HTTP 403 "Access Denied" / "needs a human touch"). The tool does not try to get
   around bot protection. Use those companies' own "job alert" emails instead. If you leave them in, you'll get a "couldn't read"
   notification after 3 failed runs.
4. **Workday sites showing "Workday is currently unavailable"** are in maintenance. Retry later; this is usually temporary.
5. **Try the AI step on a few sites** before scheduling: `set GEMINI_API_KEY=...` then
   `py watcher.py --dry-run --only "Apple,Marvell,HPE"`. Check the jobs it would notify you about, and the message format.
6. **Test notifications** with `py watcher.py --test-notify`.
7. Run `py watcher.py` once for real (it records what's open now, silently), then schedule it.

Note: links that aren't filtered to Israel (e.g. IBM, Intuit, HPE, Teads) list jobs worldwide, and since you asked for jobs from
everywhere, you'll be told about those too. To avoid that, add a location filter to the link, or set `only_preferred_area: true`.

## What to expect

- **First run** per company only records what's already open (so you don't get ~50 pings at once).
  The relevant ones are in `state/MATCHES.md`, marked *baseline*. Set `first_run_notify: true` to be pinged about those too.
- **After that**, a notification only when a *new* matching posting appears. Several new jobs = one message.
- **Silent failures are the real risk**, so the watcher tracks them: if a page can't be read 3 runs in a row
  you get a notification saying which one.
- Each run prints how many AI calls/tokens it used. The AI is only called when a page's links changed, which keeps usage low.

## The AI: free Gemini by default

The tool uses **Gemini** through a free Google AI Studio API key (https://aistudio.google.com/apikey). A Gemini Pro / AI Pro
student subscription is for the Gemini app and is separate from the API, but the API's free tier needs no payment and is
enough for this tool. (Your plan may raise some AI Studio limits, but don't count on it.)

- **The free tier is strict**: only a few requests per minute and a daily cap, and the exact numbers depend on the model.
  They're shown at https://aistudio.google.com/rate-limit when you're signed in. The tool paces itself
  (`requests_per_minute` in preferences.yaml, default 5), retries when told to slow down, and if you run out for the day it marks
  the remaining sites as **deferred** (not failed) and tries them again on the next run.
- **The first run asks the AI about every site once**, so with ~70 sites and 5 requests/minute that takes about 15 minutes.
  If you hit the daily cap, the rest finish over the next run or two. After that, only pages that changed use the AI.
- **Model names change, and old ones get retired** (gemini-2.5-flash already is for new keys). Default is `gemini-3.8-flash`.
  `py watcher.py --list-models` shows what your key can use; put a name in `model:` in preferences.yaml. If Google says a model is
  gone and suggests a replacement, the tool switches to it for that run and tells you. Use a "flash" model: bigger "pro" models are
  slower and usually have much tighter free limits. A "lite" model has higher free limits but may be less accurate.
- Prefer Claude? Set `ANTHROPIC_API_KEY`, `provider: claude` in preferences.yaml, and `pip install anthropic`.

### Using fewer tokens / requests

The tool is built to send as little as possible: pages are only sent when their links changed, and **after the first run the AI
only sees links it has never judged before** (usually zero to a few), and only reports postings that reach `min_score`.
The first run is the big one (every page once); after that most runs make no AI calls at all. The summary line at the end of
each run shows how many calls and tokens were used. Shorter `looking_for` / `avoid` text in preferences.yaml also trims every call.

### When Gemini runs out of quota

- **Per-minute limits** roll over every minute. **Daily limits reset at midnight Pacific Time**, which is about 9-10am Israel time.
- Limits are **per model and per Google project**, and the free daily cap for the newest models can be very small (a handful of
  requests). The exact numbers for your key are at https://aistudio.google.com/rate-limit.
- The first run needs about one AI request per website, so it usually can't finish on a small free cap. What happens then is safe:
  sites it couldn't analyse are marked *deferred*, nothing is lost, and running the tool again later (after the reset, or with a
  different AI) continues where it stopped. Sites already done are skipped at no cost.
- Two good ways to get past the first run: **run it on your own GPU** (below, unlimited), or add a free fallback (next section).
  After the first run, usage is tiny, so Gemini's free tier is fine for the scheduled runs.

### Free fallback when Gemini runs out (optional)

- **ChatGPT / OpenAI**: the ChatGPT apps (free or paid) don't include API access, and OpenAI's API has no standing free tier
  (it's pay-as-you-go). So it isn't a free fallback.
- **Groq** has a free API tier (no card; limits are per model and published at console.groq.com) and works with the `openai`
  provider below. OpenRouter also has a very small free tier. Free tiers can change, and some use submitted text to improve
  their products (here: public job-listing text plus your preferences).
- Setup: get a key, then `set OPENAI_API_KEY=your-groq-key`, and in preferences.yaml set `fallback_provider: openai`, `openai_base_url`
  and `openai_model` (see the commented lines there). When Gemini hits its daily limit, the rest of that run uses the fallback;
  if both are out, remaining sites are deferred to the next run.
- Free-tier terms may allow Google to use submitted content to improve its products. Here that's just public job-listing text
  plus your job preferences.


## Check these URLs (the "first page only" risk)

The watcher sees what the page shows on first load plus a few scrolls. Your link filters decide what that is.
20 of your 73 links already filter for student/intern (e.g. Apple, Meta, Wix, Check Point, SAP, ServiceNow, GM; 18 are your own filters, Intel and Digital Turbine got one from the importer).
These **don't**, and are big sites where student roles could sit beyond the first results:

- **No student filter, large job lists:** IBM, Cisco, Dell, Akamai, Amdocs, Intuit, Western Digital, Booking.com, Broadcom, Marvell,
  Samsung, Red Hat, F5, Palo Alto Networks, Imperva (Thales), Microsoft.
  Fix: on each site, search "student" or "intern", then paste that results URL into your sheet and re-import.
- **Show very few results per page:** Amazon (`result_limit=10`), Siemens (`folderRecordsPerPage=6`).
- **Filtered to one department:** Moon Active (`dept=data-analytics`, so software student roles there are not seen).
- Smaller companies whose page lists all openings at once (most of the Israeli startups) should be fine.

## Sites that were hard (first `--fetch-only` on your list)

Seven Workday sites (Intel, f5, Digital Turbine, KLA, Broadcom, Marvell, Samsung) returned nothing or little through the browser;
they now use Workday's job-list endpoint. If a Workday link has a filter the tool doesn't recognise (Red Hat's `?a=...`) it
falls back to the browser. When your Workday link has no `q=` keyword, the tool searches for both "student" and "intern".
Dell and Akamai (Oracle HCM sites) and several others were empty or timed out; the browser reader now waits for slow pages
and looks inside "shadow DOM" components, which is how those sites are built. If a site still shows `!! too few links`,
look at its screenshot in `debug`. Sites behind bot protection (Fiverr is a likely one) can't be fixed here; use that company's own job-alert emails.

## Other limitations

- Pages that need clicking "Load more", or that list jobs inside an inner scrolling panel, may only show some jobs.
- If a posting's title/card doesn't say it's a student role (e.g. it's only mentioned in the full description), the AI can't tell.
- Some sites (Google, Amazon, Meta, and others) use bot protection and may block automated browsers, especially from cloud servers.
  You'll be told after repeated failures.
- Fit scores are an AI judgment. Too much noise: raise `min_score` or tighten `avoid`. Missing things: lower `min_score` and read `state/MATCHES.md`.
- Be a good citizen: twice a day is gentle, but check each site's terms. Don't point this at sites that forbid automated access (e.g. LinkedIn).

## Files

| File | Purpose |
|---|---|
| `preferences.yaml` | what jobs you want + tuning |
| `companies.csv` | company name + career-page URL |
| `watcher.py` | the whole thing |
| `import_sites.py` | `.xlsx` → `companies.csv`, keeping hyperlinks and fixing a few URL mistakes |
| `jobdb.py`, `ui.py`, `web/index.html` | the database layer and the UI |
| `start_ui.bat`, `start_ui_phone.bat` | double-click launchers for the UI |
| `state/` | `jobs.db` (all your data) plus readable reports `MATCHES.md`, `SITES.md`, `UNVERIFIED.md` |
| `tests/` | `test_logic.py`, `test_new.py`, `test_gemini.py`, `test_providers.py` (offline), `test_ollama.py` (local model, timeouts), `test_filters.py` (the rules and reports, from real wrong matches), `test_run.py` (whole run), `test_db.py`, `test_ui.py`, `test_ui_browser.py` and `test_integration.py` (database, UI and how they work with the watcher) and `test_browser.py` (real browser on local pages) |
| `debug/` | screenshots of pages that couldn't be read (created by `--fetch-only`) |
