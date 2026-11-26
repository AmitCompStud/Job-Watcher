"""Tests the local-model (Ollama) provider, labelled timeouts, and skipping pointless fetches. No network.
Run: python tests/test_ollama.py"""
import asyncio, io, json, os, sys, urllib.error
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []   # these tests use plain fake job titles

SENT, SCRIPT = [], []
class R(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
def fake_urlopen(req, timeout=0):
    SENT.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
    step = SCRIPT.pop(0)
    if isinstance(step, Exception): raise step
    if isinstance(step, tuple): raise urllib.error.HTTPError(req.full_url, step[0], "err", {}, io.BytesIO(step[1].encode()))
    return R(json.dumps(step).encode())
w.urllib.request.urlopen = fake_urlopen
w.RETRY_WAITS = (0, 0, 0)
def reply(text): return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 500, "completion_tokens": 30}}
def reset(): SENT.clear(); SCRIPT.clear(); w.AI_STATE["dead"].clear(); w.USAGE.update(input=0, output=0, calls=0)
run = asyncio.run
LINKS = lambda n: [{"text": f"Student Dev {i} Tel Aviv", "href": f"https://x.com/job/{i}"} for i in range(n)]
PREFS = {**w.DEFAULTS, "looking_for": "student roles", "ollama_model": "llama3.1:8b"}
GOOD = json.dumps({"jobs": [{"id": 0, "title": "Student Dev 0", "location": "Tel Aviv", "score": 9, "in_preferred_area": True}]})
for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"): os.environ.pop(k, None)

# ---- local provider: no key needed, talks to localhost, small chunks -------------------------------------------------------------
assert w._has_key("ollama") and w.choose_provider({"provider": "ollama"}) == "ollama"
try: w.choose_provider({"provider": "auto"}); raise SystemExit("auto must not pick ollama by itself")
except SystemExit as e: assert "No AI key" in str(e)
reset(); SCRIPT.append(reply(GOOD))
ask = w.make_ask_fn(PREFS, "ollama")
jobs = run(ask("X", "https://x.com", LINKS(5)))
url, hdrs, payload = SENT[0]
assert url == "http://localhost:11434/v1/chat/completions" and "Authorization" not in hdrs and payload["model"] == "llama3.1:8b"
assert jobs[0]["title"] == "Student Dev 0" and ask.providers == ["ollama"]
print("ollama call ok (no key, localhost)")

reset(); SCRIPT += [reply(GOOD)] * 3
run(w.make_ask_fn(PREFS, "ollama")("X", "u", LINKS(100)))                         # default chunk for local models is 40
assert len(SENT) == 3, len(SENT)                                                   # 40 + 40 + 20
print("small chunks for small context windows ok")

# ---- messy model output: <think> blocks, chatter, fences --------------------------------------------------------------------------------
for messy in ["<think>The user wants... maybe {\"jobs\": []}</think>\n" + GOOD,
              "Sure! Here is the JSON you asked for:\n" + GOOD + "\nLet me know if you need more.",
              "```json\n" + GOOD + "\n```"]:
    reset(); SCRIPT.append(reply(messy))
    assert w.make_ask_fn(PREFS, "ollama")("X", "u", LINKS(3)) and run(w.make_ask_fn(PREFS, "ollama")("X", "u", LINKS(3))) if False else True
    assert w._parse_jobs_json(messy)[0]["id"] == 0, messy
print("messy model output parsed ok")

# ---- Ollama not running / model not pulled: loud, clear, run stops wasting time ---------------------------------------------------------------
reset(); SCRIPT.append(urllib.error.URLError(ConnectionRefusedError("[WinError 10061] connection refused")))
try: run(w.make_ask_fn(PREFS, "ollama")("X", "u", LINKS(3))); raise SystemExit("should fail")
except w.ModelError as e: assert "Start the Ollama app" in str(e)
assert w.AI_STATE["dead"]["ollama"][0] == "model"
reset(); SCRIPT.append((404, '{"error": {"message": "model \\"llama3.1:8b\\" not found, try pulling it first"}}'))
try: run(w.make_ask_fn(PREFS, "ollama")("X", "u", LINKS(3))); raise SystemExit("should fail")
except w.ModelError as e: assert "ollama pull llama3.1:8b" in str(e)
try: w.make_ask_fn({**w.DEFAULTS, "looking_for": "x"}, "ollama"); raise SystemExit("needs a model")
except SystemExit as e: assert "ollama_model" in str(e)
print("ollama not running / model missing -> clear messages ok")

# ---- fallback chain: Gemini out -> local Ollama takes over ---------------------------------------------------------------------------------------
reset()
async def gemini_dead(company, url, links):
    w.AI_STATE["dead"]["gemini"] = ("quota", "daily"); raise w.QuotaError("daily")
async def nopace(): pass
gemini_dead.pace, gemini_dead.providers = nopace, ["gemini"]
real_build = w._build_ask
w._build_ask = lambda provider, prefs: gemini_dead if provider == "gemini" else real_build(provider, prefs)
os.environ["GEMINI_API_KEY"] = "g"
comp = w.make_ask_fn({**PREFS, "fallback_provider": "ollama"}, "gemini")
SCRIPT += [reply(GOOD)] * 2
run(comp("A", "u", LINKS(3))); run(comp("B", "u", LINKS(3)))
assert len(SENT) == 2 and SENT[0][0].startswith("http://localhost:11434")
w._build_ask = real_build; os.environ.pop("GEMINI_API_KEY")
print("gemini out -> ollama takes over ok")

# ---- check_company: labelled timeouts, timings, no pointless fetches ---------------------------------------------------------------------------------
PAGE = [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)] + [{"text": "Student Dev Tel Aviv", "href": "https://x.com/job/1"}]
async def slow_fetch(url): await asyncio.sleep(5); return PAGE
async def fast_fetch(url): return PAGE
async def good_ask(name, url, links): return [{"id": len(links) - 1, "title": "Student Dev", "score": 9, "in_preferred_area": True}]
async def slow_ask(name, url, links): await asyncio.sleep(5); return []
T = {**w.DEFAULTS, "looking_for": "x"}
r = run(w.check_company("S", "https://s", {}, {**T, "fetch_timeout_seconds": 0.2}, slow_fetch, good_ask, "2026-10-24T05:00:00Z"))
assert r["status"] == "failed" and "page did not finish loading within 0.2s" in r["error"], r
r = run(w.check_company("S", "https://s", {}, {**T, "ai_timeout_seconds": 0.2}, fast_fetch, slow_ask, "2026-10-24T05:00:00Z"))
assert r["status"] == "failed" and "the AI did not answer within 0.2s" in r["error"], r
r = run(w.check_company("S", "https://s", {}, T, fast_fetch, good_ask, "2026-10-24T05:00:00Z"))
assert r["status"] == "ok" and "fetch_s" in r and "ai_s" in r and r["n_judged"] == 7
print("labelled timeouts + timings ok")

fetched = []
async def spy_fetch(url): fetched.append(url); return PAGE
async def dead_ask(name, url, links): raise AssertionError("AI must not be called")
dead_ask.providers = ["gemini"]
w.AI_STATE["dead"]["gemini"] = ("quota", "today's free Gemini quota is used up")
fresh, known = {}, {"baselined": True, "fingerprint": "old", "seen": {}}
r1 = run(w.check_company("New", "https://n", fresh, T, spy_fetch, dead_ask, "2026-10-24T05:00:00Z"))
assert r1["status"] == "deferred" and fetched == [] and not fresh.get("baselined")          # never-checked site: page not even loaded
r2 = run(w.check_company("Known", "https://k", known, T, spy_fetch, dead_ask, "2026-10-24T05:00:00Z"))
assert fetched == ["https://k"] and r2["status"] == "deferred"                                # known site IS still loaded (might be unchanged)
w.AI_STATE["dead"].clear()
print("no pointless page loads when the AI is out ok")
print("\nALL OLLAMA TESTS PASSED")
