import urllib.request
import json
import time
import os
from datetime import datetime, timezone

TELEGRAM_TOKEN = "9024856940:AAHYfU7ooCqOlZMemsIFPHD-uc7jnJOgK-I"
CHAT_ID = "5815095690"
TWELVEDATA_KEY = "30b3272d80dc4a12871f83ab08e70cbf"

FOREX_SYMBOLS = {
    "EURUSD": "EUR/USD",
    "EURCHF": "EUR/CHF",
    "AUDUSD": "AUD/USD",
    "XAUUSD": "XAU/USD",
}

CRYPTO_SYMBOLS = {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
    "XRP": "XRPUSDT",
    "SOL": "SOLUSDT",
}

FOREX_TF_MAP = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "1h": "1h",
    "1d": "1day",
}

BINANCE_TF_MAP = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
    "1d": "1d",
}

TF_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "1d": 86400,
}

MIN_STRENGTH = 60
STATE_FILE = "state.json"

last_forex_call = 0
skip_auto_until = 0
scan_index = 0
last_scan_time = 0


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "last_sent": {},
        "active_trades": {},
        "bias_cache": {},
        "tg_offset": 0
    }


def save_state():
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except Exception as e:
        print("save_state error:", e)


state = load_state()


def fmt_price(p):
    if p is None:
        return "—"
    return f"{p:.2f}" if abs(p) >= 100 else f"{p:.5f}"


def tg_send(text, chat_id=CHAT_ID):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = json.dumps({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown"
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
    except Exception as e:
        print("tg_send error:", e)


def tg_get_updates(offset):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates?offset={offset}&timeout=10"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return json.loads(r.read().decode("utf-8")).get("result", [])
    except Exception:
        return []


def rate_limit_forex():
    global last_forex_call
    elapsed = time.time() - last_forex_call
    if elapsed < 10:
        time.sleep(10 - elapsed)
    last_forex_call = time.time()


def get_forex_ohlc(symbol, interval):
    global last_forex_call
    rate_limit_forex()
    url = (
        f"https://api.twelvedata.com/time_series?symbol={symbol}"
        f"&interval={interval}&outputsize=60&apikey={TWELVEDATA_KEY}"
    )
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        if "values" not in data:
            raise Exception(data.get("message", "Error fetching data"))
        candles = [
            {
                "open": float(v["open"]),
                "high": float(v["high"]),
                "low": float(v["low"]),
                "close": float(v["close"]),
            }
            for v in reversed(data["values"])
        ]
        return candles[:-1]
    finally:
        last_forex_call = time.time()


def get_binance_ohlc(symbol, interval):
    url = (
        f"https://api.binance.com/api/v3/klines?"
        f"symbol={symbol}&interval={interval}&limit=60"
    )
    with urllib.request.urlopen(url, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    candles = [
        {
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
        }
        for k in data
    ]
    return candles[:-1]


def find_swings(ohlc, lb=2):
    h, l = [], []
    for i in range(lb, len(ohlc) - lb):
        w = ohlc[i - lb:i + lb + 1]
        if ohlc[i]["high"] == max(c["high"] for c in w):
            h.append((i, ohlc[i]["high"]))
        if ohlc[i]["low"] == min(c["low"] for c in w):
            l.append((i, ohlc[i]["low"]))
    return h, l


def htf_bias(ohlc):
    h, l = find_swings(ohlc)
    if len(h) < 2 or len(l) < 2:
        return "neutral"
    if h[-1][1] > h[-2][1] and l[-1][1] > l[-2][1]:
        return "bullish"
    if h[-1][1] < h[-2][1] and l[-1][1] < l[-2][1]:
        return "bearish"
    return "neutral"


def detect_mss(ohlc):
    h, l = find_swings(ohlc)
    if len(h) < 2 or len(l) < 2:
        return None
    c = ohlc[-1]["close"]
    if c > h[-2][1]:
        return "bullish_mss"
    if c < l[-2][1]:
        return "bearish_mss"
    return None


def detect_ob(ohlc):
    if len(ohlc) < 10:
        return None
    bodies = [abs(c["close"] - c["open"]) for c in ohlc[-20:]]
    avg = sum(bodies) / len(bodies) if bodies else 0
    for i in range(len(ohlc) - 3, max(len(ohlc) - 15, 0), -1):
        if abs(ohlc[i]["close"] - ohlc[i]["open"]) > avg * 1.5:
            ob = ohlc[i - 1]
            t = "bullish_ob" if ohlc[i]["close"] > ohlc[i]["open"] else "bearish_ob"
            return {"type": t, "low": ob["low"], "high": ob["high"]}
    return None


def detect_fvg(ohlc):
    if len(ohlc) < 3:
        return None
    c0, c2 = ohlc[-3], ohlc[-1]
    if c2["low"] > c0["high"]:
        return {"type": "bullish_fvg", "low": c0["high"], "high": c2["low"]}
    if c2["high"] < c0["low"]:
        return {"type": "bearish_fvg", "low": c2["high"], "high": c0["low"]}
    return None


def detect_sweep(ohlc):
    h, l = find_swings(ohlc)
    if not h or not l:
        return None
    last = ohlc[-1]
    if last["high"] > h[-1][1] and last["close"] < h[-1][1]:
        return "bearish_sweep"
    if last["low"] < l[-1][1] and last["close"] > l[-1][1]:
        return "bullish_sweep"
    return None


def compute_atr(ohlc, p=14):
    if len(ohlc) < p + 1:
        return None
    trs = []
    for i in range(1, p + 1):
        trs.append(max(
            ohlc[i]["high"] - ohlc[i]["low"],
            abs(ohlc[i]["high"] - ohlc[i - 1]["close"]),
            abs(ohlc[i]["low"] - ohlc[i - 1]["close"])
        ))
    return sum(trs) / len(trs)


def detect_support_resistance(ohlc):
    h, l = find_swings(ohlc, 3)
    current = ohlc[-1]["close"]
    resistances = [x[1] for x in h if x[1] > current]
    supports = [x[1] for x in l if x[1] < current]
    nearest_res = min(resistances) if resistances else None
    nearest_sup = max(supports) if supports else None
    return nearest_sup, nearest_res


def premium_discount(ohlc):
    h, l = find_swings(ohlc, 3)
    if not h or not l:
        return "—"
    rh, rl = h[-1][1], l[-1][1]
    mid = (rh + rl) / 2
    return "premium" if ohlc[-1]["close"] > mid else "discount"


def analyze(ohlc, bias):
    mss = detect_mss(ohlc)
    ob = detect_ob(ohlc)
    fvg = detect_fvg(ohlc)
    sweep = detect_sweep(ohlc)
    zone = premium_discount(ohlc)
    sup, res = detect_support_resistance(ohlc)

    bull = 0
    bear = 0

    if mss == "bullish_mss":
        bull += 1
    elif mss == "bearish_mss":
        bear += 1

    if ob and ob["type"] == "bullish_ob":
        bull += 1
    elif ob and ob["type"] == "bearish_ob":
        bear += 1

    if fvg and fvg["type"] == "bullish_fvg":
        bull += 1
    elif fvg and fvg["type"] == "bearish_fvg":
        bear += 1

    if sweep == "bullish_sweep":
        bull += 1
    elif sweep == "bearish_sweep":
        bear += 1

    if bias == "bullish":
        bull += 1
    elif bias == "bearish":
        bear += 1

    if zone == "discount":
        bull += 1
    elif zone == "premium":
        bear += 1

    atr = compute_atr(ohlc)
    if atr and sup and (ohlc[-1]["close"] - sup) <= atr * 0.5:
        bull += 1
    if atr and res and (res - ohlc[-1]["close"]) <= atr * 0.5:
        bear += 1

    if bull > bear:
        sig, score = "BUY", bull
    elif bear > bull:
        sig, score = "SELL", bear
    else:
        sig, score = "HOLD", 0

    strength = int((score / 7) * 100)

    entry = sl = tp = None
    if sig != "HOLD" and atr:
        entry = ohlc[-1]["close"]
        if sig == "BUY":
            sl = entry - 1.5 * atr
            tp = entry + 2 * (entry - sl)
        else:
            sl = entry + 1.5 * atr
            tp = entry - 2 * (sl - entry)

    current_price = ohlc[-1]["close"]
    return sig, strength, entry, sl, tp, zone, sup, res, bull, bear, current_price


def get_bias(sym_key, kind):
    cache = state["bias_cache"].get(sym_key)
    now = time.time()
    if cache and (now - cache["ts"] < 6 * 3600):
        return cache["bias"]

    if kind == "forex":
        daily = get_forex_ohlc(FOREX_SYMBOLS[sym_key], "1day")
    else:
        daily = get_binance_ohlc(CRYPTO_SYMBOLS[sym_key], "1d")

    bias = htf_bias(daily)
    state["bias_cache"][sym_key] = {"ts": now, "bias": bias}
    save_state()
    return bias


def handle_command(text, chat_id):
    global skip_auto_until
    t = text.strip().upper().rstrip("/")
    if not t.startswith("/"):
        t = "/" + t

    if t == "/START":
        tg_send(
            "👋 مرحباً! أنا بوت تحليل ICT.\n\n"
            "/analyze EURUSD 15m\n"
            "/analyze XAUUSD 1h\n"
            "/analyze BTC 1h\n"
            "/list\n/help",
            chat_id
        )
        return

    if t == "/LIST":
        tg_send(
            "📋 الأزواج المتاحة:\n"
            "الفوركس والذهب:\nEURUSD, EURCHF, AUDUSD, XAUUSD\n\n"
            "العملات الرقمية:\nBTC, ETH, XRP, SOL",
            chat_id
        )
        return

    if t == "/HELP":
        tg_send(
            "📖 الاستخدام:\n/analyze <الزوج> <الفريم>\n"
            "الفريمات: 1m, 5m, 15m, 1h, 1d\n"
            "أمثلة: /analyze EURUSD 15m\n/analyze XAUUSD 1h",
            chat_id
        )
        return

    if t.startswith("/ANALYZE"):
        parts = t.split()
        if len(parts) < 3:
            tg_send("⚠️ استخدم: /analyze <الزوج> <الفريم>\nمثال: /analyze XAUUSD 15m", chat_id)
            return

        sym = parts[1].replace("/", "").upper()
        if sym in ("XAU", "GOLD"):
            sym = "XAUUSD"

        tf = parts[2].lower()
        if tf == "15min":
            tf = "15m"
        elif tf == "5min":
            tf = "5m"
        elif tf == "1min":
            tf = "1m"
        elif tf in ("1day", "d"):
            tf = "1d"

        try:
            if sym in FOREX_SYMBOLS:
                ohlc = get_forex_ohlc(FOREX_SYMBOLS[sym], FOREX_TF_MAP.get(tf, "1h"))
                bias = get_bias(sym, "forex")
            elif sym in CRYPTO_SYMBOLS:
                ohlc = get_binance_ohlc(CRYPTO_SYMBOLS[sym], BINANCE_TF_MAP.get(tf, "1h"))
                bias = get_bias(sym, "crypto")
            else:
                tg_send(f"⚠️ الزوج {sym} غير مدعوم. اكتب /list", chat_id)
                return

            sig, strength, entry, sl, tp, zone, sup, res, bull, bear, price = analyze(ohlc, bias)

            msg = f"📊 تحليل {sym} — فريم {tf}\n"
            msg += f"السعر الحالي: `{fmt_price(price)}`\n"
            msg += f"Bias: {bias} | المنطقة: {zone}\n\n"
            msg += f"الإشارة: *{sig}* ({strength}%)\n"
            msg += f"الأصوات: شراء {bull} | بيع {bear}\n"

            if entry:
                msg += f"\nالدخول: `{fmt_price(entry)}`\n"
                msg += f"ST: `{fmt_price(sl)}`\n"
                msg += f"TP: `{fmt_price(tp)}`\n"
            else:
                msg += "\n⚪ لا توجد صفقة واضحة حالياً (تعادل أو ضعف الشروط).\n"

            if sup:
                msg += f"الدعم: `{fmt_price(sup)}`\n"
            if res:
                msg += f"المقاومة: `{fmt_price(res)}`"
            tg_send(msg, chat_id)

        except Exception as e:
            tg_send(f"❌ خطأ: {e}", chat_id)

        skip_auto_until = time.time() + 60
        return

    tg_send("🤔 أمر غير مفهوم. اكتب /help", chat_id)


def check_active_trade(key, last_candle):
    at = state["active_trades"].get(key)
    if not at:
        return None

    direction = at["dir"]
    sl, tp = at["sl"], at["tp"]
    high, low = last_candle["high"], last_candle["low"]

    if direction == "SELL":
        if high >= sl:
            del state["active_trades"][key]
            save_state()
            return "❌ ضرب وقف الخسارة (ST)"
        if low <= tp:
            del state["active_trades"][key]
            save_state()
            return "✅ تحقق الهدف (TP)"
    else:
        if low <= sl:
            del state["active_trades"][key]
            save_state()
            return "❌ ضرب وقف الخسارة (ST)"
        if high >= tp:
            del state["active_trades"][key]
            save_state()
            return "✅ تحقق الهدف (TP)"

    return "active"


def auto_scan():
    global scan_index, last_scan_time, skip_auto_until
    if time.time() < skip_auto_until:
        return

    now_ts = time.time()
    if now_ts - last_scan_time < 15:
        return
    last_scan_time = now_ts

    watched = [
        ("EURUSD", "forex", "15m"),
        ("EURUSD", "forex", "1h"),
        ("XAUUSD", "forex", "15m"),
        ("XAUUSD", "forex", "1h"),
        ("BTC", "crypto", "1h"),
    ]

    sym, kind, tf = watched[scan_index % len(watched)]
    scan_index += 1

    now = int(time.time())
    period = TF_SECONDS[tf]
    if (now % period) > 180:
        return

    closed_candle_ts = now - (now % period)
    key = f"{sym}_{tf}"
    if state["last_sent"].get(key) == closed_candle_ts:
        return

    try:
        if kind == "forex":
            ohlc = get_forex_ohlc(FOREX_SYMBOLS[sym], FOREX_TF_MAP[tf])
            bias = get_bias(sym, "forex")
        else:
            ohlc = get_binance_ohlc(CRYPTO_SYMBOLS[sym], BINANCE_TF_MAP[tf])
            bias = get_bias(sym, "crypto")

        if len(ohlc) < 15:
            return

        res = check_active_trade(key, ohlc[-1])
        if res and res != "active":
            tg_send(f"🔔 صفقة {sym} ({tf}): {res}")

        if res == "active":
            state["last_sent"][key] = closed_candle_ts
            save_state()
            return

        sig, strength, entry, sl, tp, zone, sup, res_lvl, bull, bear, price = analyze(ohlc, bias)
        state["last_sent"][key] = closed_candle_ts
        save_state()

        if sig in ("BUY", "SELL") and strength >= MIN_STRENGTH:
            state["active_trades"][key] = {
                "dir": sig,
                "entry": entry,
                "sl": sl,
                "tp": tp,
                "strength": strength,
                "ts": closed_candle_ts,
            }
            save_state()

            msg = f"📊 *إشارة تلقائية* — {sym} ({tf})\n"
            msg += f"🕐 {datetime.now(timezone.utc).strftime('%H:%M UTC')}\n"
            msg += f"Bias: {bias} | المنطقة: {zone}\n"
            msg += f"الإشارة: *{sig}* ({strength}%)\n"
            msg += f"الدخول: `{fmt_price(entry)}`\n"
            msg += f"ST: `{fmt_price(sl)}`\n"
            msg += f"TP: `{fmt_price(tp)}`"
            tg_send(msg)

    except Exception as e:
        print(f"scan error ({key}):", e)


def main():
    print("Bot started...")
    offset = state.get("tg_offset", 0)
    while True:
        try:
            updates = tg_get_updates(offset)
            for upd in updates:
                offset = upd["update_id"] + 1
                state["tg_offset"] = offset
                save_state()

                msg = upd.get("message", {})
                text = msg.get("text", "")
                chat_id = msg.get("chat", {}).get("id")
                msg_date = msg.get("date", 0)

                # تجاهل الرسائل القديمة (أكثر من 90 ثانية) لمنع التكرار عند إعادة التشغيل
                if time.time() - msg_date > 90:
                    continue

                if text and chat_id:
                    handle_command(text, chat_id)

            auto_scan()
        except Exception as e:
            print("main error:", e)
        time.sleep(3)


if __name__ == "__main__":
    main()
