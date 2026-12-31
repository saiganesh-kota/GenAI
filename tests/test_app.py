"""Run:  pip install httpx  &&  python tests/test_app.py     (uses the stand-in memory; no keys, Docker or network needed)"""
import asyncio, json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(tempfile.mkdtemp())                      # the stand-in memory writes fake_memento.json here
os.environ.update(PP_MEMORY="fake", SCAN_INTERVAL_HOURS="0", APP_USERNAME="bob", APP_PASSWORD="pa:ss word!1", CORS_ORIGINS="https://main.d111.amplifyapp.com")
for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "FIRECRAWL_API_KEY", "FIRECRAWL_API_URL"): os.environ.pop(k, None)
import httpx
from fastapi.testclient import TestClient
import procureprice as pp, server

AUTH = ("bob", "pa:ss word!1"); passed = 0
def check(name, cond, extra=""):
    global passed
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else "")); passed += bool(cond)
    if not cond: raise SystemExit(f"FAILED: {name} {extra}")
T = lambda i, p: (f"2026-01-{i:02d}T00:00:00+00:00", p, "USD", True)

# ---- analysis edge cases ----
r = pp.analyze("free", [T(1, 0.0), T(2, 0.0)], [])
check("free plan stays STABLE, no crash", r["signal"] == "STABLE" and "change_pct" not in r)
r = pp.analyze("free->paid", [T(1, 0.0), T(2, 12.0)], [])
check("free -> paid is an ALERT", r["signal"] == "ALERT" and "change_pct" not in r)
r = pp.analyze("zeros", [T(i, 0.0) for i in range(1, 8)], [])
check("flat zero history: z-score does not divide by zero", r["zscore"] == 0 and r["signal"] == "STABLE")
r = pp.analyze("p", [T(1, 10.0), T(2, 11.0)], [("2026-01-01T00:00:00+00:00", 0.0, "bad zero benchmark")])
check("zero benchmark does not crash", "vs_benchmark_pct" not in r and r["benchmark"] == 0.0)
flat = [T(i, 10.0) for i in range(1, 7)]
check("0.5% move on a flat history is not an alert", pp.analyze("f", flat + [T(9, 10.05)], [])["signal"] == "STABLE")
check("20% move on a flat history is an alert", pp.analyze("f", flat + [T(9, 12.0)], [])["signal"] == "ALERT")

# ---- storage parsing / validation ----
e = {"observations": ["URL|https://a.example/p?x=1|2", "PRICE|2026-01-02T00:00:00+00:00|5|USD|1", "PRICE|garbage", "PRICE|t|nan|USD|1",
                      "PRICE|2026-01-03T00:00:00+00:00|6|USD|notint", "BENCHMARK|2026-01-01T00:00:00+00:00|4.5|x|y|z", "BENCHMARK|t|inf|n", "???"]}
pr, be, url = pp.parse(e)
check("damaged/non-finite observation lines are skipped", [p[1] for p in pr] == [5.0] and [b[1] for b in be] == [4.5], str((pr, be)))
check("'|' inside URL and note survives", url == "https://a.example/p?x=1|2" and be[0][2] == "x|y|z")
st = pp.Store(pp.FakeSession(os.path.join(tempfile.mkdtemp(), "m.json")))
async def storage():
    await st.add("x", "https://x.example", supplier="x.example"); bad = 0
    for v in (float("nan"), float("inf"), -1):
        try: await st.record("x", v)
        except ValueError: bad += 1
    await st.record("x", 0, None, None); return bad, pp.parse(await st.get("x"))[0]
bad, pr = asyncio.run(storage())
check("record() rejects NaN/inf/negative, accepts free price + null stock/currency", bad == 3 and pr[0][1:] == (0.0, "USD", True))

# ---- error explanations ----
class E(Exception):
    def __init__(self, m, status=None): super().__init__(m); self.status_code = status
check("Firecrawl 401 explained", "rejected the API key" in pp.explain_firecrawl_error(E("Unauthorized: Invalid token", 401)))
check("Firecrawl out-of-credits explained", "out of credits" in pp.explain_firecrawl_error(E("Payment Required", 402)))
check("Firecrawl missing key explained", "not set" in pp.explain_firecrawl_error(RuntimeError("FIRECRAWL_API_KEY is not set (add it)")))
check("OpenAI status codes drive the explanation", "rejected the API key" in pp.explain_llm_error(E("x", 401)) and "Model" in pp.explain_llm_error(E("x", 404)) and "rate limit" in pp.explain_llm_error(E("x", 429)))
check("a stray '401' in a message is no longer mistaken for an auth error", "rejected" not in pp.explain_llm_error(E("used 4012 tokens, model busy")))

# ---- API ----
pp.scrape_products = lambda url: [{"name": "Starter", "price": 0, "currency": "USD", "unit": "per month", "in_stock": None},
                                  {"name": None, "price": 5}, {"name": "Pro", "price": 49, "in_stock": True}, {"name": "Bad", "price": -3}, "junk"]
with TestClient(server.app, raise_server_exceptions=False) as c:
    check("login: no credentials -> 401, wrong -> 401, right -> 200, /healthz open", (c.get("/").status_code, c.get("/", auth=("bob", "x")).status_code, c.get("/", auth=AUTH).status_code, c.get("/healthz").status_code) == (401, 401, 200, 200))
    g = lambda p, **k: c.get(p, auth=AUTH, **k); po = lambda p, j=None: c.post(p, json=j, auth=AUTH)
    check("demo loads", po("/api/demo").status_code == 200 and po("/api/demo").status_code == 409)
    gl = [r for r in g("/api/items").json() if "gloves" in r["item"]][0]
    check("demo numbers", gl["signal"] == "ALERT" and gl["vs_benchmark_pct"] > 20 and gl["since_negotiation_pct"] > 10 and gl["change_30d_pct"] is not None)
    bad = {"empty name": ("/api/items", {"name": "  ", "url": "https://a.example"}), "file url": ("/api/items", {"name": "a", "url": "file:///etc/passwd"}),
           "nan price": ("/api/price", {"name": "A4 paper (case)", "price": "NaN"}), "negative price": ("/api/price", {"name": "A4 paper (case)", "price": -1}),
           "zero benchmark": ("/api/benchmark", {"name": "A4 paper (case)", "price": 0}), "pages 99": ("/api/discover", {"url": "https://a.example", "pages": 99})}
    ssrf = ["http://127.0.0.1:8000/admin", "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5/",
            "http://[::1]/", "https://localhost/x", "https://user:pass@a.example/"]
    check("private/internal/credential URLs are rejected (SSRF guard)",
          all(po("/api/items", {"name": "s", "url": u}).status_code == 422 for u in ssrf)
          and po("/api/discover", {"url": "http://192.168.1.1/", "pages": 1}).status_code == 422)
    check("oversized scan name is rejected", po("/api/scan", {"name": "x" * 201}).status_code == 422)
    codes = {k: po(*v).status_code for k, v in bad.items()}
    check("invalid input is rejected with 422", all(v == 422 for v in codes.values()), str(codes))
    check("unknown item -> 404 (log price, benchmark, scan)", (po("/api/price", {"name": "nope", "price": 1}).status_code, po("/api/benchmark", {"name": "nope", "price": 1}).status_code, po("/api/scan", {"name": "nope"}).status_code) == (404, 404, 404))
    d = po("/api/discover", {"url": "https://www.saas.example/pricing", "pages": 1}).json()
    check("discover tolerates null name/stock, negative price and junk entries", d == {"added": 2, "supplier": "saas.example"}, str(d))
    starter = [r for r in g("/api/items").json() if r["item"].endswith("Starter")][0]
    check("free plan item listed without crashing the dashboard", starter["current"] == 0 and starter["signal"] == "STABLE")
    check("price 0 -> 12 via API becomes an ALERT", po("/api/price", {"name": starter["item"], "price": 12}).status_code == 200 and [r for r in g("/api/items").json() if r["item"].endswith("Starter")][0]["signal"] == "ALERT")
    csv_text = g("/api/export.csv").text; check("csv export has history", len(csv_text.splitlines()) > 90 and csv_text.startswith("item,supplier,type"))
    def boom(url): raise E("Unauthorized: Invalid token", 401)
    pp.scrape_products = boom
    r = po("/api/discover", {"url": "https://x.example/p", "pages": 1}); check("discover: bad Firecrawl key is explained, not 'nothing found'", r.status_code == 502 and "rejected the API key" in r.json()["detail"], r.text)
    sc = po("/api/scan", {}).json(); check("scan reports a readable per-item error", all(not x["ok"] and "rejected the API key" in x["error"] for x in sc))
    check("brief works without a key (rule-based)", "OPENAI_API_KEY" in g("/api/brief").json()["brief"])
    check("chat without a key -> clear 400", po("/api/chat", {"messages": [{"role": "user", "content": "hi"}]}).status_code == 400)

    # chat: long history must still start with a user turn
    seen = []
    class FM:
        async def create(self, **kw):
            seen.append(kw["messages"])
            return NS(choices=[NS(message=NS(content="ok", tool_calls=None))])
    class FakeClient:
        def __init__(self): self.chat = NS(completions=FM())
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
    server.get_client = FakeClient; os.environ["OPENAI_API_KEY"] = "sk-test"
    hist = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(13)]
    r = po("/api/chat", {"messages": hist});     check("chat with a 13-message history works and starts with a user turn", r.status_code == 200 and seen[-1][0]["role"] == "system" and seen[-1][1]["role"] == "user" and seen[-1][-1]["role"] == "user", str(r.text))
    check("chat refuses a history that ends with an assistant turn", po("/api/chat", {"messages": hist[:-1]}).status_code == 422)

# ---- CORS: a separately hosted page (AWS Amplify) may call the API ----
with TestClient(server.app, raise_server_exceptions=False) as c:
    OK = "https://main.d111.amplifyapp.com"
    pf = c.options("/api/items", headers={"Origin": OK, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization,ngrok-skip-browser-warning"})
    check("CORS preflight from the Amplify origin succeeds WITHOUT a login", pf.status_code == 200 and pf.headers.get("access-control-allow-origin") == OK, str(pf.headers))
    r = c.get("/api/items", auth=AUTH, headers={"Origin": OK}); check("CORS: real request from the Amplify origin is allowed", r.status_code == 200 and r.headers.get("access-control-allow-origin") == OK)
    check("CORS: 401 responses also carry the header (so the page can show its login form)", c.get("/api/items", headers={"Origin": OK}).headers.get("access-control-allow-origin") == OK)
    r = c.get("/api/items", auth=AUTH, headers={"Origin": "https://evil.example"}); check("CORS: other origins get no permission header", "access-control-allow-origin" not in r.headers)

# ---- deployment hardening ----
with TestClient(server.app, raise_server_exceptions=False) as c:
    r401, r200 = c.get("/"), c.get("/api/items", auth=AUTH)
    need = {"x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": "no-referrer"}
    check("security headers on both normal and 401 responses", all(r.headers.get(k) == v for r in (r401, r200) for k, v in need.items()), str(r401.headers))
    check("API answers are never cached", r200.headers.get("cache-control") == "no-store")
    server.DISCOVER_TIMEOUT = 0.3; pp.discover = lambda url, pages=3: (time.sleep(1.2), [])[1]
    r = c.post("/api/discover", json={"url": "https://slow.example/p", "pages": 2}, auth=AUTH)
    check("slow discovery returns a clear 504 instead of hanging behind a tunnel", r.status_code == 504 and "too long" in r.json()["detail"], r.text); server.DISCOVER_TIMEOUT = 90
    for i in range(4): c.post("/api/items", json={"name": f"Limit item {i}", "url": f"https://limit.example/{i}"}, auth=AUTH)
    server.SCAN_REQUEST_LIMIT = 0.5; pp.scrape_products = lambda url: (time.sleep(0.4), [{"name": "Pro", "price": 49}])[1]
    res = c.post("/api/scan", json={}, auth=AUTH).json(); server.SCAN_REQUEST_LIMIT = 80
    done = [x for x in res if x["ok"]]; skipped = [x for x in res if not x["ok"] and "Skipped" in x["error"]]
    check("a long 'scan all' stops at the time limit and says what was skipped", len(done) >= 1 and len(skipped) >= 1, str(res))
    server.get_client = FakeClient
    os.environ["OPENAI_API_KEY"] = "sk-test"; big = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(101)]
    check("a 101-message chat history is accepted (server trims it)", c.post("/api/chat", json={"messages": big}, auth=AUTH).status_code == 200)

# ---- features: freshness, alerts, removing items, sign-in lockout ----
hooks = []
class HK(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        hooks.append(json.loads(self.rfile.read(int(self.headers["content-length"])))); self.send_response(200); self.send_header("content-length", "2"); self.end_headers(); self.wfile.write(b"ok")
hk = HTTPServer(("127.0.0.1", 0), HK); threading.Thread(target=hk.serve_forever, daemon=True).start(); GOOD = f"http://127.0.0.1:{hk.server_port}/hook"
with TestClient(server.app, raise_server_exceptions=False) as c:
    po = lambda p, j=None, **k: c.post(p, json=j, auth=AUTH, **k); g = lambda p, **k: c.get(p, auth=AUTH, **k)
    rows = g("/api/items").json(); check("every item reports when it was last checked", len(rows) > 3 and all(isinstance(r.get("last_checked"), str) for r in rows if "error" not in r))
    po("/api/items", {"name": "Hook item", "url": "https://hook.example/p", "benchmark": 10})
    for _ in range(6): po("/api/price", {"name": "Hook item", "price": 10})
    prices = iter([20, 40, 40, 40, 40]); pp.scrape_products = lambda url: [{"name": "Hook item", "price": next(prices)}]
    server.ALERT_WEBHOOK_URL = ""; check("test alert without a webhook -> clear 400", po("/api/test-alert").status_code == 400)
    server.ALERT_WEBHOOK_URL = "http://127.0.0.1:1/x"; check("test alert to a dead webhook -> 502 with a reason", po("/api/test-alert").status_code == 502)
    r = po("/api/scan", {"name": "Hook item"}); h = g("/api/health").json()
    check("a dead webhook never breaks a scan; the problem shows up in health", r.status_code == 200 and r.json()[0]["ok"] and h["alert_error"] and h["alert_webhook"], str(h))
    server.ALERT_WEBHOOK_URL = GOOD; n0 = len(hooks)
    check("test alert reaches a working webhook", po("/api/test-alert").status_code == 200 and len(hooks) == n0 + 1 and "connected" in hooks[-1]["text"])
    po("/api/scan", {"name": "Hook item"}); new = hooks[n0 + 1:]
    check("a price jump sends ONE alert (retrying the one that failed), naming the item and its change", len(new) == 1 and "Hook item" in new[0]["text"] and "+100.0% vs last check" in new[0]["text"] and new[0]["text"] == new[0]["content"], str(new))
    po("/api/scan", {"name": "Hook item"}); check("the same alert is never sent twice", len(hooks[n0 + 1:]) == 1)
    check("remove an item", po("/api/items/delete", {"name": "Hook item"}).status_code == 200 and not any(r["item"] == "Hook item" for r in g("/api/items").json()))
    check("removing an unknown item -> 404", po("/api/items/delete", {"name": "Hook item"}).status_code == 404)
    server.ALERT_WEBHOOK_URL = ""
with TestClient(server.app, raise_server_exceptions=False) as c:
    server.LOGIN_MAX_FAILS = 3; server.FAILS.clear(); XF = {"X-Forwarded-For": "9.9.9.9"}; bad = lambda: c.get("/api/items", auth=("bob", "nope"), headers=XF).status_code
    wrong = [bad() for _ in range(3)]; locked = c.get("/api/items", auth=AUTH, headers=XF)
    other = c.get("/api/items", auth=AUTH, headers={"X-Forwarded-For": "8.8.8.8"}); plain = [c.get("/", headers=XF).status_code for _ in range(5)]
    check("3 wrong passwords lock that address out (even the right password gets 429 with a clear message)", wrong == [401, 401, 401] and locked.status_code == 429 and "Too many" in locked.json()["detail"] and locked.headers.get("retry-after"), str(locked.text))
    check("lockout is per address, and plain page loads never count toward it", other.status_code == 200 and plain == [401] * 5)
    server.FAILS.clear(); check("lockout lifts when the window passes", c.get("/api/items", auth=AUTH, headers=XF).status_code == 200)
    bad(); bad(); c.get("/api/items", auth=AUTH, headers=XF); bad(); bad(); check("a successful sign-in resets the failure count", c.get("/api/items", auth=AUTH, headers=XF).status_code == 200)
    server.LOGIN_MAX_FAILS = 10; server.FAILS.clear()

# ---- scans must not freeze the app (scraping happens outside the lock) ----
async def lock_test():
    pp.scrape_products = lambda url: (time.sleep(1.5), [{"name": "Pro", "price": 49}])[1]
    async with server.app.router.lifespan_context(server.app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t", auth=AUTH) as cl:
            await cl.post("/api/items", json={"name": "Slow item", "url": "https://slow.example/p"})
            scan = asyncio.create_task(cl.post("/api/scan", json={})); await asyncio.sleep(0.4)
            t0 = time.time(); r = await cl.get("/api/items"); dt = time.time() - t0; await scan
            return r.status_code, dt
code, dt = asyncio.run(lock_test()); check(f"dashboard answers in {dt:.2f}s while a 1.5 s scan is running", code == 200 and dt < 0.8)

# ---- real OpenAI SDK against a local stand-in: status codes -> explanations ----
MODE = {"v": "401"}
BODIES = {"401": (401, "invalid_api_key", "Invalid API key"),
          "403": (403, "permission_denied", "Project access denied"),
          "404": (404, "model_not_found", "Model not found"),
          "429": (429, "rate_limit_exceeded", "Rate limit exceeded")}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"])); code, typ, msg = BODIES[MODE["v"]]
        b = json.dumps({"error": {"type": typ, "message": msg, "code": typ}}).encode(); self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["OPENAI_API_KEY"] = "sk-test"
os.environ["OPENAI_BASE_URL"] = f"http://127.0.0.1:{srv.server_port}/v1"
from openai import AsyncOpenAI
server.get_client = AsyncOpenAI
want = {"401": "rejected the API key", "403": "denied access", "404": "unavailable", "429": "rate limit"}
with TestClient(server.app, raise_server_exceptions=False) as c:
    for m, frag in want.items():
        MODE["v"] = m; r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]}, auth=AUTH)
        b = c.get("/api/brief", auth=AUTH).json()["brief"]
        check(f"real SDK, API says '{m}': chat explains it and the brief still returns a summary", r.status_code == 502 and frag in r.json()["detail"] and "AI brief unavailable" in b, r.text[:120])

# ---- rate limiting ----
import time as _time
with TestClient(server.app, raise_server_exceptions=False) as c:
    server.HITS[("testclient", "costly")] = [_time.monotonic()] * server.RATE_LIMITS["costly"]
    r = c.post("/api/scan", json={}, auth=AUTH)
    check("costly endpoints are rate limited (429 + Retry-After)",
          r.status_code == 429 and r.headers.get("retry-after") == "60", r.text[:120])
    server.HITS.clear()
    check("rate limit clears after the window bucket is emptied",
          c.get("/api/items", auth=AUTH).status_code == 200)

# ---- config robustness ----
import subprocess
out = subprocess.run([sys.executable, "-c", "import server;print(server.SCAN_HOURS)"], cwd=HERE, env={**os.environ, "SCAN_INTERVAL_HOURS": "24h", "PYTHONPATH": HERE}, capture_output=True, text=True)
check("a typo in SCAN_INTERVAL_HOURS no longer stops the app from starting", out.stdout.strip() == "24.0", out.stderr[-200:])
print(f"\nALL {passed} CHECKS PASSED")
