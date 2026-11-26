"""Real-browser tests of the link extractor against local pages that mimic problem sites.
Run: python tests/test_browser.py     (needs: python -m playwright install chromium)"""
import asyncio, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w

NAV = "<nav>" + "".join(f'<a href="/nav{i}">Nav {i}</a>' for i in range(6)) + "</nav>"
DESC = "Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 12          # ~680 chars: longer than the 400 limit
PAGES = {
 # Oracle-HCM-like: jobs live inside an open shadow root (invisible to normal querySelectorAll)
 "/shadow": NAV + """<job-list></job-list><script>customElements.define('job-list', class extends HTMLElement{
   constructor(){super(); this.attachShadow({mode:'open'}).innerHTML =
   '<ul><li><a href="/job/s1">Student Developer</a> <span>Tel Aviv, Israel</span></li><li><a href="/job/s2">Security Intern</a> <span>Haifa</span></li></ul>';}});</script>""",
 # Mobileye-like: each job is title + long description + a bare "Apply now" link
 "/apply": NAV + "".join(f'<div class="job"><h3>{t}</h3><p>{DESC}</p><a href="/job/{i}/apply">Apply now</a></div>'
                         for i, t in enumerate(["Software Student", "DevOps Intern", "Sales Manager"])),
 # Western-Digital-like: one container holding many job links
 "/multi": NAV + '<div class="results">' + "".join(f'<a href="/job/m{i}">{t}</a>' for i, t in enumerate(
            ["Data Analyst Intern", "Staff Engineer", "Logistics Director", "Intern - Hardware", "Buyer", "Finance Analyst"])) + "</div>",
 # Workday-like: the job list only appears ~4 seconds after load
 "/late": '<a href="/nav0">Home</a><a href="/nav1">Search</a><div id="r"></div><script>setTimeout(()=>{document.getElementById("r").innerHTML='
          + repr("".join(f'<li><a href="/job/l{i}">Software Student {i}</a><span>Herzliya</span></li>' for i in range(8))) + '},4000)</script>',
 # card with title + location in separate inline elements, no whitespace between them
 "/glued": NAV + '<ul><li><a href="/job/g1">Cyber Intern</a><span>Haifa, Israel</span></li></ul>',
 # job list inside an iframe
 # JFrog-like: short card text, preceded by ANOTHER job's heading - must not get that heading as a prefix
 "/cards": NAV + '<div class="card"><h3>Senior Solution Engineer, New Logo</h3><a href="/job/j1">Read More</a></div>'
                 '<div class="card"><span>GRC Manager</span><a href="/job/j2">Read More</a></div>',
 # Varonis-like: job links do not exist until a collapsed section is opened
 "/acc": NAV + '''<button aria-expanded="false" id="b1">R&amp;D</button><div id="d1"></div>
   <div id="dept"><span>Threat Services (1)</span></div><div id="d2"></div>
   <details id="det"><summary>Support (1)</summary><div id="d3"></div></details>
   <a href="/about" aria-expanded="false" id="navlink">Company</a>
   <script>
   b1.onclick = () => { b1.setAttribute('aria-expanded','true'); d1.innerHTML = '<a href="/job/acc1">Student Dev ACC1</a>'; };
   dept.onclick = () => { d2.innerHTML = '<a href="/job/acc2">Security Intern ACC2</a>'; };
   det.addEventListener('toggle', () => { d3.innerHTML = '<a href="/job/acc3">Support Student ACC3</a>'; });
   </script>''',
 # a short list where each item is ONLY a title link: neighbours must not be glued together
 "/titles": NAV + '<ul><li><a href="/job/t1">Student Dev One</a></li><li><a href="/job/t2">Security Intern Two</a></li><li><a href="/job/t3">QA Student Three</a></li></ul>',
 # realistic card shapes: each job's own location must stay attached, neighbours' text must not leak in
 "/shapes": NAV + '''
  <div class="card"><h3><a href="/job/s100">Student Dev Alpha</a></h3><p>Tel Aviv, Israel</p><a class="apply" href="/apply/s100">Apply</a></div>
  <table><tr><td><a href="/job/s200">Security Intern Beta</a></td><td>Haifa</td><td>R&amp;D</td></tr>
         <tr><td><a href="/job/s300">Data Student Gamma</a></td><td>Herzliya</td><td>Data</td></tr></table>
  <ul><li><a href="/job/s400"><h3>QA Student Delta</h3><p>Petah Tikva</p></a></li><li><a href="/job/s500"><h3>DevOps Intern Epsilon</h3><p>Rehovot</p></a></li></ul>
  <article><a href="/job/s600">Cloud Student Zeta</a><div class="meta"><a href="/locations/tlv">Tel Aviv</a> <a href="/teams/rd">R&amp;D</a></div></article>
  <div class="list"><div class="item"><a href="/job/s700">Embedded Intern Eta</a><span>Yokneam</span></div><div class="item"><a href="/job/s800">Backend Student Theta</a><span>Netanya</span></div></div>
  <ul><li><a href="/job/s900">Short Intern</a></li><li><a href="/job/s910">Web Student</a></li><li><a href="/job/s920">UX Intern</a></li></ul>
 ''',
 "/iframe": NAV + '<iframe src="/framed"></iframe>',
 "/framed": '<ul><li><a href="/job/f1">QA Student</a><span>Petah Tikva</span></li></ul>',
}
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path.split("?")[0])
        if body is None: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
        self.wfile.write(f"<html><body>{body}</body></html>".encode())
    def log_message(self, *a): pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); BASE = f"http://127.0.0.1:{srv.server_port}"
threading.Thread(target=srv.serve_forever, daemon=True).start()

PREFS = {**w.DEFAULTS, "scrolls": 1, "page_timeout_seconds": 15, "render_wait_seconds": 15}
async def get(browser, path):
    dbg = {}
    return w.clean_links(await w.fetch_links(browser, BASE + path, PREFS, dbg), BASE + path), dbg
by_href = lambda ls: {l["href"].replace(BASE, ""): l["text"] for l in ls}

async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)

        t = by_href((await get(b, "/shadow"))[0])
        assert t["/job/s1"] == "Student Developer Tel Aviv, Israel" and t["/job/s2"] == "Security Intern Haifa", t   # each job keeps its OWN text
        print("shadow DOM links found:", t["/job/s1"], "|", t["/job/s2"])

        t = by_href((await get(b, "/apply"))[0])
        assert t["/job/0/apply"].startswith("Software Student") and t["/job/1/apply"].startswith("DevOps Intern"), t
        print("'Apply now' gets the job title:", t["/job/0/apply"])

        t = by_href((await get(b, "/multi"))[0])
        assert t["/job/m1"] == "Staff Engineer" and t["/job/m3"] == "Intern - Hardware", t       # not one merged blob
        assert all(len(v) < 40 for k, v in t.items() if k.startswith("/job/m")), t
        print("multi-job container not merged:", t["/job/m1"], "|", t["/job/m3"])

        t0 = asyncio.get_event_loop().time()
        ls, dbg = await get(b, "/late")
        n = sum(1 for l in ls if "/job/l" in l["href"]); took = asyncio.get_event_loop().time() - t0
        assert n == 8, (n, [l["href"] for l in ls])
        print(f"late-rendering list: found all {n} jobs after waiting ({took:.1f}s)")

        t = by_href((await get(b, "/glued"))[0]); assert t["/job/g1"] == "Cyber Intern Haifa, Israel", t
        print("glued title/location separated:", t["/job/g1"])

        t = by_href((await get(b, "/cards"))[0])
        assert t["/job/j1"] == "Senior Solution Engineer, New Logo Read More" and t["/job/j2"] == "GRC Manager Read More", t
        print("short cards keep their own text:", t["/job/j2"])

        ls, dbg = await get(b, "/acc")
        t = by_href(ls)
        assert {"/job/acc1", "/job/acc2", "/job/acc3"} <= set(t), sorted(t)               # all three kinds of collapsed section opened
        assert dbg["final_url"].endswith("/acc"), dbg["final_url"]                       # a real link was NOT clicked (no navigation)
        off = w.clean_links(await w.fetch_links(b, BASE + "/acc", {**PREFS, "expand_sections": False}), BASE + "/acc")
        assert not [l for l in off if "/job/acc" in l["href"]]                           # and the setting really switches it off
        print("collapsed sections opened:", ", ".join(sorted(k.split("/")[-1] for k in t if "acc" in k)))

        t = by_href((await get(b, "/shapes"))[0])
        want = {"s100": ("Student Dev Alpha", "Tel Aviv, Israel"), "s200": ("Security Intern Beta", "Haifa"), "s300": ("Data Student Gamma", "Herzliya"),
                "s400": ("QA Student Delta", "Petah Tikva"), "s500": ("DevOps Intern Epsilon", "Rehovot"), "s600": ("Cloud Student Zeta", "Tel Aviv"),
                "s700": ("Embedded Intern Eta", "Yokneam"), "s800": ("Backend Student Theta", "Netanya")}
        for k, (title, loc) in want.items():
            txt = t["/job/" + k]
            others = [x for kk, (x, _) in want.items() if kk != k]
            assert title in txt and loc in txt, (k, txt)                           # its own title AND location are present
            assert not any(o in txt for o in others), (k, txt)                      # and no neighbour's title leaked in
        for k, title in {"s900": "Short Intern", "s910": "Web Student", "s920": "UX Intern"}.items():
            assert t["/job/" + k] == title, t["/job/" + k]                          # title-only items stay exactly themselves
        print("realistic card shapes keep their own title + location ok")

        t = by_href((await get(b, "/titles"))[0])
        assert t["/job/t1"] == "Student Dev One" and t["/job/t2"] == "Security Intern Two" and t["/job/t3"] == "QA Student Three", t
        print("title-only list items keep their own text:", t["/job/t2"])

        t = by_href((await get(b, "/iframe"))[0]); assert t["/job/f1"].startswith("QA Student Petah Tikva"), t
        print("iframe job found:", t["/job/f1"])

        ls, dbg = await get(b, "/shadow"); assert dbg["status"] == 200 and dbg["final_url"].endswith("/shadow") and "title" in dbg
        await b.close()
asyncio.run(main())
print("\nALL BROWSER TESTS PASSED")
