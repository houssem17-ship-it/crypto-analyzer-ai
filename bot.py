import urllib.request
import json
import time
from datetime import datetime, timezone

TWELVEDATA_KEY = "30b3272d80dc4a12871f83ab08e70cbf"
TELEGRAM_TOKEN = "9024856940:AAHYfU7ooCqOlZMemsIFPHD-uc7jnJOgK-I"
CHAT_ID = "5815095690"

FOREX_MAP = {"EURUSD": "EUR/USD", "EURCHF": "EUR/CHF", "AUDUSD": "AUD/USD"}
CRYPTO_MAP = {"BTC": "bitcoin", "ETH": "ethereum", "XRP": "ripple", "SOL": "solana"}
CRYPTO_TF_MAP = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "1d": "1d"}
TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "1d": 86400}

last_sent = {}
last_forex_call = 0
scan_index = 0
last_scan_time = 0
skip_auto_until = 0

# ============ Telegram ============
def tg_send(text, chat_id=CHAT_ID):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = json.dumps({"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
    except Exception as e:
        print("tg_send error:", e)

def tg_get_updates(offset):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates?offset={offset}&timeout=10"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return json.loads(r.read().decode()).get("result", [])
    except Exception:
        return []

# ============ جلب البيانات ============
def rate_limit_forex():
    global last_forex_call
    elapsed = time.time() - last_forex_call
    if elapsed < 10:
        time.sleep(10 - elapsed)
    last_forex_call = time.time()

def get_forex_ohlc(symbol, interval):
    rate_limit_forex()
    url = (f"https://api.twelvedata.com/time_series?symbol={symbol}"
           f"&interval={interval}&outputsize=60&apikey={TWELVEDATA_KEY}")
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = json.loads(r.read().decode())
        if "values" not in data:
            raise Exception(data.get("message", "Error"))
        return [{"open": float(v["open"]), "high": float(v["high"]),
                 "low": float(v["low"]), "close": float(v["close"])}
                for v in reversed(data["values"])]
    finally:
        last_forex_call = time.time()  # تحديث الوقت حتى في حالة الخطأ

def get_crypto_ohlc(coin_id, interval):
    days_map = {"1m": 1, "5m": 1, "15m": 1, "1h": 2, "1d": 30}
    days = days_map.get(interval, 2)
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc?vs_currency=usd&days={days}"
    with urllib.request.urlopen(url, timeout=20) as r:
        raw = json.loads(r.read().decode())
    return [{"open": c[1], "high": c[2], "low": c[3], "close": c[4]} for c in raw]

# ============ أدوات ICT ============
def find_swings(ohlc, lb=2):
    h, l = [], []
    for i in range(lb, len(ohlc)-lb):
        w = ohlc[i-lb:i+lb+1]
        if ohlc[i]["high"] == max(c["high"] for c in w): h.append((i, ohlc[i]["high"]))
        if ohlc[i]["low"] == min(c["low"] for c in w): l.append((i, ohlc[i]["low"]))
    return h, l

def htf_bias(ohlc):
    h, l = find_swings(ohlc)
    if len(h)<2 or len(l)<2: return "neutral"
    if h[-1][1]>h[-2][1] and l[-1][1]>l[-2][1]: return "bullish"
    if h[-1][1]<h[-2][1] and l[-1][1]<l[-2][1]: return "bearish"
    return "neutral"

def detect_mss(ohlc):
    h, l = find_swings(ohlc)
    if len(h)<2 or len(l)<2: return None
    c = ohlc[-1]["close"]
    if c > h[-2][1]: return "bullish_mss"
    if c < l[-2][1]: return "bearish_mss"
    return None

def detect_ob(ohlc):
    if len(ohlc)<10: return None
    bodies = [abs(c["close"]-c["open"]) for c in ohlc[-20:]]
    avg = sum(bodies)/len(bodies) if bodies else 0
    for i in range(len(ohlc)-3, max(len(ohlc)-15,0), -1):
        if abs(ohlc[i]["close"]-ohlc[i]["open"]) > avg*1.5:
            ob = ohlc[i-1]
            t = "bullish_ob" if ohlc[i]["close"]>ohlc[i]["open"] else "bearish_ob"
            return {"type": t, "low": ob["low"], "high": ob["high"]}
    return None

def detect_fvg(ohlc):
    if len(ohlc)<3: return None
    c0, c2 = ohlc[-3], ohlc[-1]
    if c2["low"]>c0["high"]: return {"type":"bullish_fvg","low":c0["high"],"high":c2["low"]}
    if c2["high"]<c0["low"]: return {"type":"bearish_fvg","low":c2["high"],"high":c0["low"]}
    return None

def detect_sweep(ohlc):
    h, l = find_swings(ohlc)
    if not h or not l: return None
    last = ohlc[-1]
    if last["high"]>h[-1][1] and last["close"]<h[-1][1]: return "bearish_sweep"
    if last["low"]<l[-1][1] and last["close"]>l[-1][1]: return "bullish_sweep"
    return None

def compute_atr(ohlc, p=14):
    if len(ohlc)<p+1: return None
    trs = []
    for i in range(1,p+1):
        trs.append(max(ohlc[i]["high"]-ohlc[i]["low"],
                       abs(ohlc[i]["high"]-ohlc[i-1]["close"]),
                       abs(ohlc[i]["low"]-ohlc[i-1]["close"])))
    return sum(trs)/len(trs)

def detect_support_resistance(ohlc):
    h, l = find_swings(ohlc, 3)
    if not h or not l: return None, None
    current = ohlc[-1]["close"]
    resistances = [x[1] for x in h if x[1] > current]
    supports = [x[1] for x in l if x[1] < current]
    nearest_res = min(resistances) if resistances else None
    nearest_sup = max(supports) if supports else None
    return nearest_sup, nearest_res

def premium_discount(ohlc):
    h, l = find_swings(ohlc, 3)
    if not h or not l: return "—"
    rh, rl = h[-1][1], l[-1][1]
    mid = (rh + rl) / 2
    return "premium" if ohlc[-1]["close"] > mid else "discount"

# ============ التحليل الشامل ============
def analyze(ohlc, bias):
    mss = detect_mss(ohlc)
    ob = detect_ob(ohlc)
    fvg = detect_fvg(ohlc)
    sweep = detect_sweep(ohlc)
    zone = premium_discount(ohlc)
    sup, res = detect_support_resistance(ohlc)

    bull = bear = 0
    if mss=="bullish_mss": bull+=1
    elif mss=="bearish_mss": bear+=1
    if ob and ob["type"]=="bullish_ob": bull+=1
    elif ob and ob["type"]=="bearish_ob": bear+=1
    if fvg and fvg["type"]=="bullish_fvg": bull+=1
    elif fvg and fvg["type"]=="bearish_fvg": bear+=1
    if sweep=="bullish_sweep": bull+=1
    elif sweep=="bearish_sweep": bear+=1
    if bias=="bullish": bull+=1
    elif bias=="bearish": bear+=1
    if zone == "discount": bull+=1
    elif zone == "premium": bear+=1

    if bull>bear: sig, score = "BUY", bull
    elif bear>bull: sig, score = "SELL", bear
    else: sig, score = "HOLD", 0

    total_tools = 7
    strength = int((score / total_tools) * 100)

    entry = sl = tp = None
    if sig != "HOLD":
        atr = compute_atr(ohlc)
        if atr:
            entry = ohlc[-1]["close"]
            if sig == "BUY":
                sl = min(entry - 1.5*atr, sup) if sup else entry - 1.5*atr
                tp = entry + 2*(entry-sl)
            else:
                sl = max(entry + 1.5*atr, res) if res else entry + 1.5*atr
                tp = entry - 2*(sl-entry)
    return sig, strength, entry, sl, tp, zone, sup, res

# ============ معالجة أوامر تيليغرام ============
def handle_command(text, chat_id):
    global skip_auto_until
    t = text.strip().upper().rstrip("/")
    if not t.startswith("/"):
        t = "/" + t

    if t == "/START":
        tg_send("👋 مرحباً! أنا بوت تحليل ICT.\n\nالأوامر:\n/analyze EURUSD 1h\n/analyze BTC 1h\n/list\n/help", chat_id)
        return

    if t == "/LIST":
        tg_send("📋 الفوركس: EURUSD, EURCHF, AUDUSD\nالكريبتو: BTC, ETH, XRP, SOL", chat_id)
        return

    if t == "/HELP":
        tg_send("📖 الاستخدام:\n/analyze <الزوج> <الفريم>\nمثال: /analyze EURUSD 1h\nالفريمات: 1m, 5m, 15m, 1h, 1d", chat_id)
        return

    if t.startswith("/ANALYZE"):
        parts = t.split()
        if len(parts) < 3:
            tg_send("⚠️ استخدم: /analyze <الزوج> <الفريم>\nمثال: /analyze EURUSD 1h", chat_id)
            return
        sym = parts[1].replace("/", "")
        tf = parts[2].lower()
        tf_fx = "1day" if tf == "1d" else tf
        try:
            if sym in FOREX_MAP:
                ohlc = get_forex_ohlc(FOREX_MAP[sym], tf_fx)
                daily = get_forex_ohlc(FOREX_MAP[sym], "1day")
                bias = htf_bias(daily)
            elif sym in CRYPTO_MAP:
                ohlc = get_crypto_ohlc(CRYPTO_MAP[sym], CRYPTO_TF_MAP.get(tf, "1h"))
                bias = htf_bias(ohlc)
            else:
                tg_send(f"⚠️ الزوج {sym} غير مدعوم", chat_id)
                return
            sig, strength, entry, sl, tp, zone, sup, res = analyze(ohlc, bias)
            msg = f"📊 تحليل {sym} — فريم {tf}\n"
            msg += f"Bias: {bias} | المنطقة: {zone}\n\n"
            msg += f"الإشارة: *{sig}* ({strength}%)\n"
            if entry:
                msg += f"الدخول: `{entry:.5f}`\nST: `{sl:.5f}`\nTP: `{tp:.5f}`\n"
            if sup: msg += f"الدعم: `{sup:.5f}`\n"
            if res: msg += f"المقاومة: `{res:.5f}`"
            tg_send(msg, chat_id)
        except Exception as e:
            tg_send(f"❌ خطأ: {e}", chat_id)
        skip_auto_until = time.time() + 60
        return

    tg_send("🤔 أمر غير مفهوم. اكتب /help", chat_id)

# ============ الفحص التلقائي المخفف ============
def auto_scan():
    global scan_index, last_scan_time, skip_auto_until
    if time.time() < skip_auto_until:
        return
    watched = [
        ("EURUSD", "forex", "15m"),
        ("EURUSD", "forex", "1h"),
        ("BTC", "crypto", "1h"),
    ]
    now = time.time()
    if now - last_scan_time < 60:
        return
    last_scan_time = now

    sym, kind, tf = watched[scan_index % len(watched)]
    scan_index += 1

    period = TF_SECONDS[tf]
    candle_start = now - (now % period)
    key = f"{sym}_{tf}"
    if last_sent.get(key) == candle_start:
        return

    try:
        if kind == "forex":
            ohlc = get_forex_ohlc(FOREX_MAP[sym], "1day" if tf=="1d" else tf)
            daily = get_forex_ohlc(FOREX_MAP[sym], "1day")
            bias = htf_bias(daily)
        else:
            ohlc = get_crypto_ohlc(CRYPTO_MAP[sym], CRYPTO_TF_MAP[tf])
            bias = htf_bias(ohlc)
        sig, strength, entry, sl, tp, zone, sup, res = analyze(ohlc, bias)
        last_sent[key] = candle_start
        if sig in ("BUY", "SELL"):
            msg = f"📊 *إشارة تلقائية* — {sym} ({tf})\n"
            msg += f"🕐 {datetime.now(timezone.utc).strftime('%H:%M UTC')}\n"
            msg += f"Bias: {bias} | المنطقة: {zone}\n"
            msg += f"الإشارة: *{sig}* ({strength}%)\n"
            if entry:
                msg += f"الدخول: `{entry:.5f}`\nST: `{sl:.5f}`\nTP: `{tp:.5f}`"
            tg_send(msg)
    except Exception as e:
        print("scan error:", e)

def main():
    print("Bot started...")
    offset = 0
    while True:
        try:
            updates = tg_get_updates(offset)
            for upd in updates:
                offset = upd["update_id"] + 1
                msg = upd.get("message", {})
                text = msg.get("text", "")
                chat_id = msg.get("chat", {}).get("id")
                if text and chat_id:
                    handle_command(text, chat_id)
            auto_scan()
        except Exception as e:
            print("main error:", e)
        time.sleep(3)

if __name__ == "__main__":
    main()
