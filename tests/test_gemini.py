"""Tests the Gemini code path with a fake `google.genai` library (no network). Run: python tests/test_gemini.py"""
import asyncio, json, os, sys, time, types as pytypes
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []   # these tests use plain fake job titles

# ---- fake google.genai ------------------------------------------------------------------
class FakeAPIError(Exception):
    def __init__(self, code, msg): super().__init__(msg); self.code = code
class Resp:
    def __init__(self, text, finish="STOP", pin=100, pout=20):
        self.text = text
        self.candidates = [pytypes.SimpleNamespace(finish_reason=finish)]
        self.usage_metadata = pytypes.SimpleNamespace(prompt_token_count=pin, candidates_token_count=pout)
SCRIPT, SEEN = [], []                      # queue of behaviours; log of configs/models/contents the code sent
class FakeModels:
    async def generate_content(self, model, contents, config):
        SEEN.append((model, contents, config))
        step = SCRIPT.pop(0)
        if isinstance(step, Exception): raise step
        return step
class FakeClient:
    def __init__(self, api_key=None): self.api_key = api_key; self.aio = pytypes.SimpleNamespace(models=FakeModels())
genai = pytypes.ModuleType("google.genai"); genai.Client = FakeClient
tmod = pytypes.ModuleType("google.genai.types")
tmod.GenerateContentConfig = lambda **kw: pytypes.SimpleNamespace(**kw)
tmod.ThinkingConfig = lambda **kw: pytypes.SimpleNamespace(**kw)
genai.types = tmod
google = pytypes.ModuleType("google"); google.genai = genai
sys.modules.update({"google": google, "google.genai": genai, "google.genai.types": tmod})

w.RETRY_WAITS = (0, 0, 0)                  # don't really sleep in tests
os.environ["GEMINI_API_KEY"] = "fake-key"
PREFS = {**w.DEFAULTS, "looking_for": "student dev roles", "requests_per_minute": 600}
LINKS = [{"text": f"Student Dev {i} Tel Aviv", "href": f"https://x.com/job/{i}"} for i in range(6)]
GOOD = json.dumps({"jobs": [{"id": 0, "title": "Student Dev 0", "location": "Tel Aviv", "score": 9, "in_preferred_area": True, "reason": "ok"}]})
def reset(): SCRIPT.clear(); SEEN.clear(); w.AI_STATE["dead"].clear(); w.USAGE.update(input=0, output=0, calls=0)
run = asyncio.run

# ---- JSON parsing ---------------------------------------------------------------------------
assert w._parse_jobs_json(GOOD)[0]["id"] == 0
assert w._parse_jobs_json("```json\n" + GOOD + "\n```")[0]["score"] == 9            # markdown fences tolerated
assert w._parse_jobs_json('[{"id": 1, "title": "x", "score": 5}]')[0]["id"] == 1    # bare list tolerated
assert w._parse_jobs_json('{"jobs": []}') == []
for bad in ["not json", '{"jobs": "x"}', '{"other": 1}']:
    try: w._parse_jobs_json(bad); raise SystemExit("should fail: " + bad)
    except ValueError: pass
print("json parsing ok")

# ---- error classification ----------------------------------------------------------------------
assert w._is_rate_limit(FakeAPIError(429, "x")) and w._is_rate_limit(Exception("429 RESOURCE_EXHAUSTED"))
assert not w._is_rate_limit(FakeAPIError(400, "bad request"))
assert w._is_daily_quota(Exception("quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")) and not w._is_daily_quota(Exception("PerMinute"))
assert w._is_transient(FakeAPIError(503, "The model is overloaded")) and not w._is_transient(FakeAPIError(400, "nope"))
print("error classification ok")

# ---- normal call -----------------------------------------------------------------------------------
reset(); SCRIPT.append(Resp(GOOD))
ask = w.make_ask_fn(PREFS, "gemini")
jobs = run(ask("X", "https://x.com", LINKS))
model, contents, cfg = SEEN[0]
assert jobs[0]["title"] == "Student Dev 0" and model == "gemini-3.8-flash"
assert cfg.response_mime_type == "application/json" and not hasattr(cfg, "temperature") and cfg.thinking_config.thinking_budget == 0
assert "ONLY a JSON object" in cfg.system_instruction and "report_jobs" not in cfg.system_instruction
assert "<preferences>" in contents and "[0] Student Dev 0 Tel Aviv  | /job/0" in contents      # same prompt + URL hints as Claude
assert w.USAGE == {"input": 100, "output": 20, "calls": 1}
print("normal call ok")

# ---- JSON repair: one bad reply is retried, two are an error ----------------------------------------------
reset(); SCRIPT += [Resp("Sure! here you go"), Resp(GOOD)]
assert run(ask("X", "u", LINKS))[0]["id"] == 0 and len(SEEN) == 2
reset(); SCRIPT += [Resp("nope"), Resp("still nope")]
try: run(ask("X", "u", LINKS)); raise SystemExit("should fail")
except RuntimeError as e: assert "not valid JSON" in str(e)
print("bad-JSON retry ok")

# ---- per-minute rate limit: retried, then deferred ----------------------------------------------------------------
reset(); SCRIPT += [FakeAPIError(429, "RESOURCE_EXHAUSTED per minute"), FakeAPIError(503, "model overloaded"), Resp(GOOD)]
assert run(ask("X", "u", LINKS))[0]["id"] == 0 and len(SEEN) == 3                  # 429 then 503 then success
reset(); SCRIPT += [FakeAPIError(429, "RESOURCE_EXHAUSTED per minute")] * 4
try: run(ask("X", "u", LINKS)); raise SystemExit("should defer")
except w.QuotaError as e: assert "per-minute" in str(e)
assert "gemini" not in w.AI_STATE["dead"]                                          # only a per-minute blip
print("per-minute limit ok")

# ---- thinking setting rejected by a model: falls back ------------------------------------------------------------------
reset(); SCRIPT += [FakeAPIError(400, "Thinking budget is not supported for this model"), Resp(GOOD)]
ask2 = w.make_ask_fn(PREFS, "gemini")
assert run(ask2("X", "u", LINKS))[0]["id"] == 0
assert hasattr(SEEN[0][2], "thinking_config") and not hasattr(SEEN[1][2], "thinking_config")
print("thinking fallback ok")

# ---- a 400 that never says the word "thinking" (newer models) also falls back, once -------------------------------------
reset(); SCRIPT += [FakeAPIError(400, "Budget 0 is invalid for this model."), Resp(GOOD)]
assert run(w.make_ask_fn(PREFS, "gemini")("X", "u", LINKS))[0]["id"] == 0 and not hasattr(SEEN[1][2], "thinking_config")
print("generic 400 fallback ok")

# ---- the retired-model error you actually got ---------------------------------------------------------------------------------
GONE = FakeAPIError(404, "404 NOT_FOUND. {'error': {'code': 404, 'message': 'This model models/gemini-2.5-flash is no longer "
                         "available to new users. Please update your code to use models/gemini-3.8-flash for the latest model.'}}")
reset(); SCRIPT += [GONE, Resp(GOOD)]
ask5 = w.make_ask_fn({**PREFS, "model": "gemini-2.5-flash"}, "gemini")
assert run(ask5("X", "u", LINKS))[0]["id"] == 0
assert [m for m, _, _ in SEEN] == ["gemini-2.5-flash", "gemini-3.8-flash"]                  # followed Google's suggestion
SCRIPT.append(Resp(GOOD)); run(ask5("Y", "u", LINKS)); assert SEEN[-1][0] == "gemini-3.8-flash"   # and stays switched
assert "gemini" not in w.AI_STATE["dead"]
print("retired model -> auto-switch ok")

# no suggestion (or the suggestion is also gone): clear message, whole run stops wasting calls, nothing marked failed
reset(); SCRIPT += [FakeAPIError(404, "models/gemini-9 is not found for API version v1beta")]
ask6 = w.make_ask_fn({**PREFS, "model": "gemini-9"}, "gemini")
cs_x, cs_y = {}, {}
async def two_sites():
    ra = await w.check_company("A", "https://a.com", cs_x, PREFS, fetch(1), ask6, "2026-10-24T05:00:00Z", pace=ask6.pace)
    rb = await w.check_company("B", "https://b.com", cs_y, PREFS, fetch(2), ask6, "2026-10-24T05:00:00Z", pace=ask6.pace)
    return ra, rb
def fetch(n):
    async def f(url): return [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)] + [{"text": f"Student Dev {n}", "href": f"https://x.com/job/{n}"}]
    return f
ra, rb = run(two_sites())
assert ra["status"] == "deferred" and rb["status"] == "deferred" and len(SEEN) == 1           # B didn't call the API at all
kind, msg = w.AI_STATE["dead"]["gemini"]; assert kind == "model" and "--list-models" in msg and "gemini-9" in msg
assert cs_x.get("fail_streak", 0) == 0 and "fingerprint" not in cs_x
print("unusable model -> clear message, deferred, not failed ok")

# ---- unrelated errors are NOT swallowed -----------------------------------------------------------------------------------
reset(); SCRIPT += [FakeAPIError(400, "API key not valid. Please pass a valid API key.")] * 2
try: run(w.make_ask_fn(PREFS, "gemini")("X", "u", LINKS)); raise SystemExit("should raise")
except FakeAPIError: pass
reset(); SCRIPT.append(Resp(GOOD, finish="FinishReason.MAX_TOKENS"))
try: run(w.make_ask_fn(PREFS, "gemini")("X", "u", LINKS)); raise SystemExit("should raise")
except RuntimeError as e: assert "cut off" in str(e)
print("real errors surfaced ok")

# ---- daily quota: whole run defers instead of failing -----------------------------------------------------------------------------
reset()
def page(n): return [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)] + [{"text": f"Student Dev {i} Tel Aviv", "href": f"https://x.com/job/{n}-{i}"} for i in range(3)]
def fetch(n):
    async def f(url): return page(n)
    return f
SCRIPT.append(FakeAPIError(429, "RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
ask3 = w.make_ask_fn(PREFS, "gemini")
cs_a, cs_b = {}, {}
async def two():
    ra = await w.check_company("A", "https://a.com", cs_a, PREFS, fetch(1), ask3, "2026-10-24T05:00:00Z", pace=ask3.pace)
    rb = await w.check_company("B", "https://b.com", cs_b, PREFS, fetch(2), ask3, "2026-10-24T05:00:00Z", pace=ask3.pace)
    return ra, rb
ra, rb = run(two())
assert ra["status"] == "deferred" and rb["status"] == "deferred", (ra, rb)
assert len(SEEN) == 1                                                              # B never even called the API once quota was gone
assert w.AI_STATE["dead"]["gemini"][0] == "quota"
for cs in (cs_a, cs_b):
    assert cs.get("fail_streak", 0) == 0 and "fingerprint" not in cs and not cs.get("baselined")   # not a failure; retried next run
print("daily quota -> deferred (not failed, not saved) ok")

# next run (new day): the same site is processed normally and treated as a first (baseline) run
reset(); SCRIPT.append(Resp(json.dumps({"jobs": [{"id": 6, "title": "Student Dev 0", "score": 9, "in_preferred_area": True}]})))
ask4 = w.make_ask_fn(PREFS, "gemini")
r = run(w.check_company("A", "https://a.com", cs_a, PREFS, fetch(1), ask4, "2026-10-25T05:00:00Z", pace=ask4.pace))
assert r["status"] == "ok" and cs_a["baselined"] and r["new_matches"][0]["baseline"] is True
print("recovery next run ok")

# ---- pacing --------------------------------------------------------------------------------------------------------------------------------
async def paced():
    p = w._Pacer(600); t0 = time.monotonic()
    await asyncio.gather(*(p.wait() for _ in range(4)))
    return time.monotonic() - t0
assert run(paced()) >= 0.29                                                       # 4 calls at 600/min => 3 gaps of 0.1s
print("pacing ok")

# ---- provider choice ---------------------------------------------------------------------------------------------------------------------------
def pick(env, prov="auto"):
    saved = {k: os.environ.pop(k, None) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
    os.environ.update(env)
    try: return w.choose_provider({"provider": prov})
    except SystemExit: return "EXIT"
    finally:
        for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"): os.environ.pop(k, None)
        os.environ.update({k: v for k, v in saved.items() if v})
assert pick({"GEMINI_API_KEY": "k"}) == "gemini" and pick({"GOOGLE_API_KEY": "k"}) == "gemini"
assert pick({"ANTHROPIC_API_KEY": "k"}) == "claude" and pick({"GEMINI_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}) == "gemini"
assert pick({"GEMINI_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}, "claude") == "claude" and pick({}) == "EXIT"
assert pick({"ANTHROPIC_API_KEY": "k"}, "gemini") == "EXIT" and pick({"GEMINI_API_KEY": "k"}, "gpt") == "EXIT"
assert pick({"OPENAI_API_KEY": "k"}) == "openai" and pick({"OPENAI_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}) == "claude"
print("provider choice ok")

# ---- Gemini's hidden "thinking" tokens are counted in the usage report -----------------------------------------------------
reset(); r = Resp(GOOD, pin=1000, pout=50); r.usage_metadata.thoughts_token_count = 700; SCRIPT.append(r)
run(w.make_ask_fn(PREFS, "gemini")("X", "u", LINKS)); assert w.USAGE["output"] == 750 and w.USAGE["input"] == 1000
print("thinking tokens counted ok")

# ---- notification note ----------------------------------------------------------------------------------------------------------------------------
m = [{"company": "A", "title": "T", "location": "TLV", "url": "https://a/1"}]
assert w.build_message(m, 15, [], note="ℹ 3 site(s) weren't analysed").endswith("ℹ 3 site(s) weren't analysed")
assert w.build_message([], 15, [], note="n") == "n"
print("\nALL GEMINI TESTS PASSED")
