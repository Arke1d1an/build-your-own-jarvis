#!/usr/bin/env python3
"""The trading room: a crew of named agents watching a market with PRETEND money (paper trading only).
Serves the room at /room/ and its data at /room/api/*. Python standard library only.
  Scout   - fetches closed 15-minute candles (Coinbase public market data, no key)
  Analyst - EMA 20/50 crossover + RSI 14, using closed bars only (no look-ahead)
  Risk    - checks the trade: max order size, stop loss, take profit, daily loss limit
  Trader  - fills on paper at the next bar's open, with fees and slippage, and writes the ledger
This build never places real orders. Settings and names live in $ROOM_DATA/room.json (written by setup)."""
import json, math, os, random, re, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("ROOM_DATA", os.path.join(HERE, "data"))
PORT = int(os.environ.get("ROOM_PORT", "8791")); BIND = os.environ.get("ROOM_BIND", "127.0.0.1")
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"); MODEL = os.environ.get("ROOM_MODEL", "llama3.2:3b")
UA = "TradingRoom/3.0 (Jarvis project; paper trading)"
os.makedirs(DATA, exist_ok=True)
CFG_F, STATE_F, LEDGER_F = (os.path.join(DATA, f) for f in ("room.json", "state.json", "ledger.jsonl"))
DEFAULT = {"room": "Trading Room", "market": "BTC-USD", "cash": 10000.0, "fee": 0.006, "slip": 0.0005,
           "max_order": 1000.0, "stop": 0.02, "take": 0.04, "daily_loss": 300.0,
           "crew": [{"name": "Scout", "role": "Scout"}, {"name": "Analyst", "role": "Analyst"},
                    {"name": "Risk", "role": "Risk"}, {"name": "Trader", "role": "Trader"}]}
lock = threading.Lock()


def load(f, d):
    try:
        return json.load(open(f))
    except Exception:
        return d


def cfg():
    c = dict(DEFAULT); c.update(load(CFG_F, {})); return c


def save(f, obj):
    tmp = f + ".tmp"; json.dump(obj, open(tmp, "w"), indent=1); os.replace(tmp, f)


def candles(market):
    url = "https://api.exchange.coinbase.com/products/%s/candles?granularity=900" % market
    rows = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20).read())
    rows.sort(key=lambda r: r[0])                       # [time, low, high, open, close, volume]
    now = time.time()
    return [r for r in rows if r[0] + 900 <= now]        # closed bars only


def ema(xs, n):
    k, e, out = 2 / (n + 1), None, []
    for x in xs:
        e = x if e is None else x * k + e * (1 - k); out.append(e)
    return out


def rsi(xs, n=14):
    if len(xs) <= n:
        return 50.0
    g = [max(0, xs[i] - xs[i - 1]) for i in range(1, len(xs))]; l = [max(0, xs[i - 1] - xs[i]) for i in range(1, len(xs))]
    ag, al = sum(g[:n]) / n, sum(l[:n]) / n
    for i in range(n, len(g)):
        ag, al = (ag * (n - 1) + g[i]) / n, (al * (n - 1) + l[i]) / n
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def tick():
    c = cfg(); names = {m["role"]: m["name"] for m in c["crew"]}
    st = load(STATE_F, {"cash": c["cash"], "qty": 0.0, "entry": 0, "peak": 0, "pending": None, "day": "", "day_pnl": 0.0, "log": []})
    say = lambda role, msg: st["log"].insert(0, {"t": time.time(), "who": names.get(role, role), "role": role, "msg": msg})
    bars = candles(c["market"]); closes = [b[4] for b in bars]
    if len(closes) < 60:
        return say("Scout", "not enough closed bars yet")
    last = bars[-1]; price = closes[-1]
    st["price"], st["bar"] = price, last[0]
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if st["day"] != today:
        st["day"], st["day_pnl"] = today, 0.0
    if st.get("pending") and st["pending"]["after"] < last[0]:      # fill at this bar's open (the next bar after the signal)
        p = st.pop("pending"); px = last[3] * (1 + c["slip"] if p["side"] == "buy" else 1 - c["slip"])
        if p["side"] == "buy":
            usd = min(c["max_order"], st["cash"]); fee = usd * c["fee"]; q = (usd - fee) / px
            st.update(cash=st["cash"] - usd, qty=st["qty"] + q, entry=px, peak=px)
        else:
            usd = st["qty"] * px; fee = usd * c["fee"]; pnl = usd - fee - st["qty"] * st["entry"]
            st.update(cash=st["cash"] + usd - fee, qty=0.0, entry=0, peak=0); st["day_pnl"] += pnl
        rec = {"t": time.time(), "side": p["side"], "price": round(px, 2), "fee": round(fee, 2), "why": p["why"]}
        open(LEDGER_F, "a").write(json.dumps(rec) + "\n")
        say("Trader", "paper %s at %.2f (fee %.2f): %s" % (p["side"], px, fee, p["why"]))
        st["pending"] = None
    f, s, r = ema(closes, 20), ema(closes, 50), rsi(closes)
    st["signal"] = {"ema20": round(f[-1], 2), "ema50": round(s[-1], 2), "rsi": round(r, 1)}
    cross_up, cross_dn = f[-2] <= s[-2] and f[-1] > s[-1], f[-2] >= s[-2] and f[-1] < s[-1]
    say("Scout", "%s closed at %.2f" % (c["market"], price))
    if st["qty"] > 0:
        st["peak"] = max(st["peak"], price)
        why = ("trend turned down" if cross_dn else "trailing stop hit" if price < st["peak"] * (1 - c["stop"])
               else "take profit reached" if price > st["entry"] * (1 + c["take"]) else "")
        if why and not st.get("pending"):
            st["pending"] = {"side": "sell", "after": last[0], "why": why}; say("Risk", "exit approved: " + why)
    elif cross_up and r < 70:
        if st["day_pnl"] <= -c["daily_loss"]:
            say("Risk", "buy blocked: daily loss limit reached")
        elif not st.get("pending"):
            st["pending"] = {"side": "buy", "after": last[0], "why": "EMA20 crossed above EMA50, RSI %.0f" % r}
            say("Analyst", "buy signal: " + st["pending"]["why"]); say("Risk", "approved, max %.0f per order" % c["max_order"])
    else:
        say("Analyst", "no trade: RSI %.0f, EMA20 %s EMA50" % (r, "above" if f[-1] > s[-1] else "below"))
    st["equity"] = round(st["cash"] + st["qty"] * price, 2); st["log"] = st["log"][:80]; st["updated"] = time.time()
    save(STATE_F, st)


def engine():
    while True:
        try:
            with lock:
                tick()
        except Exception as e:
            print("tick failed:", e, flush=True)
        time.sleep(60)


def suggest(movie, n):
    """Ask the local AI for names inspired by a movie (never the film's own character names)."""
    prompt = ("Invent %d short, original code names for trading agents and one name for their trading room, inspired by "
              "the mood, places and gadgets of the movie \"%s\". Do NOT use any character names, actor names or "
              "trademarks from it. Answer only JSON: {\"room\": \"...\", \"crew\": [\"...\"]}" % (n, movie[:80]))
    body = json.dumps({"model": MODEL, "prompt": prompt, "stream": False, "format": "json"}).encode()
    try:
        r = json.loads(urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/generate", body,
                       {"Content-Type": "application/json"}), timeout=90).read())
        d = json.loads(r.get("response") or "{}")
        crew = [re.sub(r"[^\w\s'-]", "", str(x))[:28] for x in d.get("crew", [])][:n]
        if crew:
            return {"room": str(d.get("room", ""))[:40], "crew": crew, "by": "local AI"}
    except Exception:
        pass
    import names
    return {"room": names.room(movie), "crew": names.crew(n, movie), "by": "built-in list"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ct="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ct); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/room", "/room/"):
            return self.send(200, open(os.path.join(HERE, "room.html"), "rb").read(), "text/html; charset=utf-8")
        if p == "/room/api/state":
            c = cfg(); st = load(STATE_F, {})
            ledger = [json.loads(l) for l in open(LEDGER_F)][-50:] if os.path.exists(LEDGER_F) else []
            return self.send(200, {"room": c["room"], "market": c["market"], "crew": c["crew"], "start": c["cash"],
                                   "state": st, "ledger": ledger, "paper": True})
        if p == "/room/health":
            return self.send(200, {"ok": True})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        p = self.path.split("?")[0]
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
        if p == "/room/api/suggest":
            return self.send(200, suggest(str(body.get("movie", "")), max(2, min(8, int(body.get("n", 4))))))
        if p == "/room/api/names":   # rename the room / crew (roles stay)
            c = load(CFG_F, dict(DEFAULT))
            if body.get("room"):
                c["room"] = str(body["room"])[:40]
            for m, nm in zip(c.get("crew", DEFAULT["crew"]), body.get("crew", [])):
                if nm:
                    m["name"] = str(nm)[:28]
            save(CFG_F, c)
            return self.send(200, {"ok": True})
        self.send(404, {"error": "not found"})


if __name__ == "__main__":
    threading.Thread(target=engine, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()
