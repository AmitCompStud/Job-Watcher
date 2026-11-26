"""Tests the OpenAI-compatible provider (Groq/OpenRouter/OpenAI) and the automatic fallback. No network.
Run: python tests/test_providers.py"""
import asyncio, io, json, os, sys, types as pytypes, urllib.error
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watcher as w
w.DEFAULTS["student_keywords"] = []; w.DEFAULTS["required_location_keywords"] = []   # these tests use plain fake job titles

# ---- fake HTTP layer for urllib ----------------------------------------------------------------
class FakeHTTPResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
SCRIPT, SENT = [], []                     # queue of replies/errors; log of (url, headers, payload)
def fake_urlopen(req, timeout=0):
    payload = json.loads(req.data); SENT.append((req.full_url, dict(req.header_items()), payload))
    step = SCRIPT.pop(0)
    if isinstance(step, tuple):           # ("error", code, body, headers)
        _, code, body, hdrs = step
        raise urllib.error.HTTPError(req.full_url, code, "err", hdrs or {}, io.BytesIO(body.encode()))
    return FakeHTTPResp(json.dumps(step).encode())
w.urllib.request.urlopen = fake_urlopen
w.RETRY_WAITS = (0, 0, 0)

def reply(jobs, finish="stop", pin=300, pout=40):
    return {"choices": [{"message": {"content": json.dumps({"jobs": jobs})}, "finish_reason": finish}],
            "usage": {"prompt_tokens": pin, "completion_tokens": pout}}
def err(code, body, hdrs=None): return ("error", code, body, hdrs)
def reset(): SCRIPT.clear(); SENT.clear(); w.AI_STATE["dead"].clear(); w.USAGE.update(input=0, output=0, calls=0)
run = asyncio.run

os.environ["OPENAI_API_KEY"] = "groq-key"
GROQ = {**w.DEFAULTS, "looking_for": "student roles", "openai_base_url": "https://api.groq.com/openai/v1/",
        "openai_model": "openai/gpt-oss-120b", "openai_requests_per_minute": 6000}
LINKS = lambda n: [{"text": f"Student Dev {i} Tel Aviv", "href": f"https://x.com/job/{i}"} for i in range(n)]
GOODJOB = {"id": 0, "title": "Student Dev 0", "location": "Tel Aviv", "score": 9, "in_preferred_area": True}

# ---- a normal call -------------------------------------------------------------------------------------
reset(); SCRIPT.append(reply([GOODJOB]))
ask = w.make_ask_fn(GROQ, "openai")
jobs = run(ask("X", "https://x.com", LINKS(5)))
url, hdrs, payload = SENT[0]
assert url == "https://api.groq.com/openai/v1/chat/completions"                          # trailing slash tolerated
assert hdrs["Authorization"] == "Bearer groq-key" and payload["model"] == "openai/gpt-oss-120b"
assert payload["response_format"] == {"type": "json_object"} and payload["temperature"] == 0
assert payload["messages"][0]["role"] == "system" and "ONLY a JSON object" in payload["messages"][0]["content"]
assert "[0] Student Dev 0 Tel Aviv  | /job/0" in payload["messages"][1]["content"]       # same prompt as the other providers
assert jobs[0]["title"] == "Student Dev 0" and w.USAGE == {"input": 300, "output": 40, "calls": 1}
print("openai-compatible call ok")

# ---- a service without JSON mode: retried once without it ---------------------------------------------------------
reset(); SCRIPT += [err(400, '{"error": {"message": "response_format is not supported for this model"}}'), reply([GOODJOB])]
assert run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3)))[0]["id"] == 0
assert "response_format" in SENT[0][2] and "response_format" not in SENT[1][2]
print("no-JSON-mode fallback ok")

# ---- big pages are sent in chunks; ids are re-mapped to the full list ----------------------------------------------------
reset()
SCRIPT += [reply([{"id": 1, "title": "a", "score": 9}]), reply([{"id": 0, "title": "b", "score": 8}]), reply([{"id": 4, "title": "c", "score": 7}])]
chunky = w.make_ask_fn({**GROQ, "openai_chunk_links": 10}, "openai")
jobs = run(chunky("X", "u", LINKS(25)))                                              # 25 links -> chunks of 10, 10, 5
assert len(SENT) == 3 and [j["id"] for j in jobs] == [1, 10, 24], jobs
assert "[0] Student Dev 20" in SENT[2][2]["messages"][1]["content"]                  # 3rd chunk starts at link 20
print("chunking ok")

# ---- rate limits: honour Retry-After, retry, then defer; daily limits mark the provider dead --------------------------------
reset(); SCRIPT += [err(429, "Rate limit reached: tokens per minute", {"Retry-After": "0"}), reply([GOODJOB])]
assert run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3)))[0]["id"] == 0 and len(SENT) == 2
reset(); SCRIPT += [err(429, "Rate limit reached on requests per minute (RPM)")] * 4
try: run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3))); raise SystemExit("should defer")
except w.QuotaError: pass
assert "openai" not in w.AI_STATE["dead"]
reset(); SCRIPT.append(err(429, "Rate limit reached for model on tokens per day (TPD): Limit 200000"))
try: run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3))); raise SystemExit("should be dead")
except w.QuotaError: pass
assert w.AI_STATE["dead"]["openai"][0] == "quota" and len(SENT) == 1
reset(); SCRIPT.append(err(429, '{"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}'))
try: run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3))); raise SystemExit("should be dead")
except w.QuotaError: pass
assert "openai" in w.AI_STATE["dead"]
reset(); SCRIPT.append(err(401, "Invalid API Key"))
try: run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3))); raise SystemExit("should raise")
except RuntimeError as e: assert "401" in str(e)
reset(); SCRIPT.append(reply([GOODJOB], finish="length"))
try: run(w.make_ask_fn(GROQ, "openai")("X", "u", LINKS(3))); raise SystemExit("should raise")
except RuntimeError as e: assert "cut off" in str(e)
print("openai-compatible errors ok")

# ---- model required ---------------------------------------------------------------------------------------------------------------
try: w.make_ask_fn({**w.DEFAULTS, "looking_for": "x"}, "openai"); raise SystemExit("should exit")
except SystemExit as e: assert "openai_model" in str(e)

# ---- FALLBACK: a fake 'primary' that runs out of quota, the OpenAI-compatible one takes over ------------------------------------------
def fake_primary(name, behaviours):
    calls = []
    async def ask(company, url, links):
        calls.append(company); b = behaviours.pop(0) if behaviours else "ok"
        if b == "daily": w.AI_STATE["dead"][name] = ("quota", "daily quota used up"); raise w.QuotaError("daily quota used up")
        if b == "minute": raise w.QuotaError("per-minute rate limit")
        return [{"id": 0, "title": f"from {name}", "score": 9, "in_preferred_area": True}]
    async def pace(): pass
    ask.calls, ask.pace, ask.providers = calls, pace, [name]
    return ask
real_build = w._build_ask
os.environ["GEMINI_API_KEY"] = "g"
def with_primary(prim):
    w._build_ask = lambda provider, prefs: prim if provider == "gemini" else real_build(provider, prefs)
    return w.make_ask_fn({**GROQ, "fallback_provider": "openai"}, "gemini")

reset(); prim = fake_primary("gemini", ["daily", "ok", "ok"])
comp = with_primary(prim)
SCRIPT += [reply([GOODJOB])] * 2
j1 = run(comp("A", "u", LINKS(3)))                                                     # primary: daily limit -> fallback answers
assert j1[0]["title"] == "Student Dev 0" and prim.calls == ["A"] and len(SENT) == 1
j2 = run(comp("B", "u", LINKS(3)))                                                     # primary is dead: goes straight to fallback
assert prim.calls == ["A"] and len(SENT) == 2                                           # the dead primary was NOT called again
assert comp.providers == ["gemini", "openai"]
print("daily limit -> fallback takes over for the rest of the run ok")

reset(); prim = fake_primary("gemini", ["minute", "ok"])
comp = with_primary(prim); SCRIPT.append(reply([GOODJOB]))
run(comp("A", "u", LINKS(3))); assert len(SENT) == 1 and "gemini" not in w.AI_STATE["dead"]     # blip -> fallback for this call only
r = run(comp("B", "u", LINKS(3))); assert prim.calls == ["A", "B"] and r[0]["title"] == "from gemini" and len(SENT) == 1
print("per-minute blip -> fallback for one call, then back to main ok")

# both dead: check_company defers (does not fail) without calling anyone
reset(); w.AI_STATE["dead"].update(gemini=("quota", "gemini quota used up"), openai=("quota", "groq limit used up"))
comp = with_primary(fake_primary("gemini", []))
page = [{"text": f"Nav {i}", "href": f"https://x.com/nav{i}"} for i in range(6)] + [{"text": "Student Dev", "href": "https://x.com/job/1"}]
async def fetch(url): return page
cs = {}
r = run(w.check_company("Z", "https://z.com", cs, {**w.DEFAULTS, "looking_for": "x"}, fetch, comp, "2026-10-24T05:00:00Z", pace=comp.pace))
assert r["status"] == "deferred" and "gemini quota" in r["error"] and not SENT and "fingerprint" not in cs and cs.get("fail_streak", 0) == 0
print("both providers out -> deferred, not failed ok")

# fallback misconfigured: no key / same as main / unknown name -> quietly not used, with a note, main AI still works
reset()
prim = fake_primary("gemini", [])
w._build_ask = lambda provider, prefs: prim if provider == "gemini" else real_build(provider, prefs)
os.environ.pop("OPENAI_API_KEY")
assert w.make_ask_fn({**GROQ, "fallback_provider": "openai"}, "gemini") is prim              # no key for the fallback
os.environ["OPENAI_API_KEY"] = "groq-key"
assert w.make_ask_fn({**GROQ, "fallback_provider": "gemini"}, "gemini") is prim              # same as main
assert w.make_ask_fn({**GROQ, "fallback_provider": "none"}, "gemini") is prim
assert w.make_ask_fn({**GROQ, "fallback_provider": "gpt-9000"}, "gemini") is prim            # not a known provider
assert w.make_ask_fn({**GROQ, "fallback_provider": "openai"}, "gemini") is not prim          # valid + key present -> wrapped
w._build_ask = real_build
print("fallback edge cases ok")
print("\nALL PROVIDER TESTS PASSED")
