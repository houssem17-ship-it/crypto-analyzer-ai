import asyncio
import urllib.request
import json
from datetime import datetime, timezone

# ============ الإعدادات ============
TELEGRAM_TOKEN = "ضع_توكن_البوت_هنا"
TELEGRAM_CHAT_ID = "ضع_معرف_المحادثة_هنا"
TWELVEDATA_KEY = "ضع_مفتاح_TwelveData_هنا"  # مجاني من twelvedata.com

SYMBOLS_FOREX = {
    "EUR/USD": "EURUSD",
    "EUR/CHF": "EURCHF",
    "AUD/USD": "AUDUSD",
}
SYMBOLS_CRYPTO = {
    "BTC/USD": "bitcoin",
    "ETH/USD": "ethereum",
    "XRP/USD": "ripple",
    "SOL/USD": "solana",
}

TIMEFRAMES_FOREX = ["1min", "5min", "15min", "1h", "1day"]
TIMEFRAMES_CRYPTO = ["1m", "5m", "15m", "1h", "1d"]


# ============ جلب البيانات ============
def get_forex_ohlc(symbol, interval, limit=100):
    url = (f"https://api.twelvedata.com/time_series?symbol={symbol}"
           f"&interval={interval}&outputsize={limit}&apikey={TWELVEDATA_KEY}")
    with urllib.request.urlopen(url, timeout=15) as r:
        data = json.loads(r.read().decode())
    if "values" not in data:
        raise Exception(data.get("message", "خطأ في جلب البيانات"))
    candles = []
    for v in reversed(data["values"]):
        candles.append({
            "open": float(v["open"]),
            "high": float(v["high"]),
            "low": float(v["low"]),
            "close": float(v["close"]),
            "time": v["datetime"],
        })
    return candles


def get_crypto_ohlc(coin_id, interval, limit=100):
    days_map = {"1m": 1, "5m": 1, "15m": 1, "1h": 2, "1d": 30}
    days = days_map.get(interval, 2)
    url = (f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc"
           f"?vs_currency=usd&days={days}")
    with urllib.request.urlopen(url, timeout=15) as r:
        raw = json.loads(r.read().decode())
    candles = [{"open": c[1], "high": c[2], "low": c[3],
                "close": c[4], "time": str(c[0])} for c in raw]
    return candles[-limit:]


# ============ أدوات ICT ============
def find_swings(ohlc, lookback=3):
    highs, lows = [], []
    for i in range(lookback, len(ohlc) - lookback):
        window = ohlc[i - lookback:i + lookback + 1]
        if ohlc[i]["high"] == max(c["high"] for c in window):
            highs.append((i, ohlc[i]["high"]))
        if ohlc[i]["low"] == min(c["low"] for c in window):
            lows.append((i, ohlc[i]["low"]))
    return highs, lows


def htf_bias(ohlc_daily):
    """اتجاه الفريم اليومي: صاعد / هابط / محايد"""
    highs, lows = find_swings(ohlc_daily, 2)
    if len(highs) < 2 or len(lows) < 2:
        return "neutral"
    if highs[-1][1] > highs[-2][1] and lows[-1][1] > lows[-2][1]:
        return "bullish"
    if highs[-1][1] < highs[-2][1] and lows[-1][1] < lows[-2][1]:
        return "bearish"
    return "neutral"


def premium_discount(ohlc):
    """تحديد منطقة Premium/Discount بناءً على آخر قمة وقاع"""
    highs, lows = find_swings(ohlc, 3)
    if not highs or not lows:
        return None
    range_high = highs[-1][1]
    range_low = lows[-1][1]
    mid = (range_high + range_low) / 2
    price = ohlc[-1]["close"]
    zone = "premium" if price > mid else "discount"
    return {"zone": zone, "high": range_high, "low": range_low, "mid": mid}


def detect_mss(ohlc):
    highs, lows = find_swings(ohlc, 2)
    if len(highs) < 2 or len(lows) < 2:
        return None
    last_close = ohlc[-1]["close"]
    prev_high = highs[-2][1]
    prev_low = lows[-2][1]
    if last_close > prev_high:
        return "bullish_mss"
    if last_close < prev_low:
        return "bearish_mss"
    return None


def detect_order_block(ohlc):
    if len(ohlc) < 10:
        return None
    bodies = [abs(c["close"] - c["open"]) for c in ohlc[-20:]]
    avg_body = sum(bodies) / len(bodies) if bodies else 0
    for i in range(len(ohlc) - 3, max(len(ohlc) - 15, 0), -1):
        body = abs(ohlc[i]["close"] - ohlc[i]["open"])
        if body > avg_body * 1.5:
            ob = ohlc[i - 1]
            if ohlc[i]["close"] > ohlc[i]["open"]:
                return {"type": "bullish_ob", "low": ob["low"], "high": ob["high"]}
            else:
                return {"type": "bearish_ob", "low": ob["low"], "high": ob["high"]}
    return None


def detect_fvg(ohlc):
    if len(ohlc) < 3:
        return None
    c0, c1, c2 = ohlc[-3], ohlc[-2], ohlc[-1]
    if c2["low"] > c0["high"]:
        return {"type": "bullish_fvg", "low": c0["high"], "high": c2["low"]}
    if c2["high"] < c0["low"]:
        return {"type": "bearish_fvg", "low": c2["high"], "high": c0["low"]}
    return None


def detect_liquidity_sweep(ohlc):
    highs, lows = find_swings(ohlc, 2)
    if not highs or not lows:
        return None
    last = ohlc[-1]
    last_high = highs[-1][1]
    last_low = lows[-1][1]
    if last["high"] > last_high and last["close"] < last_high:
        return "bearish_sweep"
    if last["low"] < last_low and last["close"] > last_low:
        return "bullish_sweep"
    return None


# ============ جلسات القتل (Killzones) ============
def current_killzone():
    hour = datetime.now(timezone.utc).hour
    if 7 <= hour < 10:
        return "London Killzone (7-10 UTC)"
    if 12 <= hour < 15:
        return "New York Killzone (12-15 UTC)"
    if 0 <= hour < 3:
        return "Asia Killzone (0-3 UTC)"
    return "خارج الجلسات النشطة"


# ============ التحليل ============
def analyze_symbol(symbol, kind, name):
    try:
        if kind == "forex":
            daily = get_forex_ohlc(symbol, "1day")
            bias = htf_bias(daily)
            tfs = TIMEFRAMES_FOREX
        else:
            daily = get_crypto_ohlc(symbol, "1d", 60)
            bias = htf_bias(daily)
            tfs = TIMEFRAMES_CRYPTO

        lines = [f"\n*{name}* — Bias يومي: {bias}"]
        for tf in tfs:
            ohlc = get_forex_ohlc(symbol, tf) if kind == "forex" else get_crypto_ohlc(symbol, tf)
            if len(ohlc) < 10:
                continue

            pd = premium_discount(ohlc)
            mss = detect_mss(ohlc)
            ob = detect_order_block(ohlc)
            fvg = detect_fvg(ohlc)
            sweep = detect_liquidity_sweep(ohlc)

            signals = []
            if mss: signals.append(mss)
            if ob: signals.append(f"OB:{ob['type']}")
            if fvg: signals.append(f"FVG:{fvg['type']}")
            if sweep: signals.append(f"Sweep:{sweep}")

            # فلتر القوة: لا إشارة إلا إذا توافق MSS مع Bias
            strength = "—"
            if mss and bias != "neutral":
                if ("bullish" in mss and bias == "bullish") or \
                   ("bearish" in mss and bias == "bearish"):
                    strength = "✅ إشارة قوية (توافق Bias)"
                else:
                    strength = "⚠️ إشارة معاكسة للاتجاه"

            zone_txt = f" | {pd['zone']}" if pd else ""
            if signals:
                lines.append(f"  [{tf}]{zone_txt} | {' | '.join(signals)} | {strength}")
        return "\n".join(lines)
    except Exception as e:
        return f"\n*{name}*: خطأ — {e}"


def build_report():
    tz = current_killzone()
    lines = [
        "📊 *تحليل ICT شامل*",
        f"🕐 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"⏰ الجلسة الحالية: {tz}",
        "────────────────────"
    ]

    for name, sym in SYMBOLS_FOREX.items():
        lines.append(analyze_symbol(sym, "forex", name))
    for name, cid in SYMBOLS_CRYPTO.items():
        lines.append(analyze_symbol(cid, "crypto", name))

    if "خارج" in tz:
        lines.append("\n⚠️ خارج Killzone — الإشارات أقل موثوقية")
    else:
        lines.append("\n✅ داخل Killzone — بيئة مناسبة للإشارات")

    return "\n".join(lines)


# ============ تيليغرام ============
async def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = json.dumps({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "Markdown"
    }).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except Exception as e:
        print(f"خطأ في الإرسال: {e}")
        return False


async def main():
    print("جاري التحليل...")
    report = build_report()
    print(report)
    ok = await send_telegram(report)
    print("✅ تم الإرسال إلى تيليغرام" if ok else "❌ فشل الإرسال")


if __name__ == "__main__":
    asyncio.run(main())
