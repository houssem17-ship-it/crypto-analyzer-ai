import streamlit as st
import urllib.request
import json
from datetime import datetime, timezone

# ============ إعداد الصفحة ============
st.set_page_config(page_title="محلل العملات ICT", page_icon="📊", layout="wide")
st.title("📊 محلل العملات الرقمية والفوركس — مدرسة ICT")

# ============ الشريط الجانبي ============
with st.sidebar:
    st.header("⚙️ الإعدادات")
    twelvedata_key = st.text_input("مفتاح TwelveData", type="password")
    telegram_token = st.text_input("توكن بوت تيليغرام", type="password")
    telegram_chat = st.text_input("Chat ID", type="password")
    
    st.markdown("---")
    st.markdown("**الفريمات المطلوبة**")
    selected_tfs = st.multiselect(
        "اختر الفريمات",
        ["1min", "5min", "15min", "1h", "1day"],
        default=["15min", "1h", "1day"]
    )

# ============ قوائم الأزواج ============
SYMBOLS_FOREX = {
    "EUR/USD": "EUR/USD",
    "EUR/CHF": "EUR/CHF",
    "AUD/USD": "AUD/USD",
}
SYMBOLS_CRYPTO = {
    "BTC/USD": "bitcoin",
    "ETH/USD": "ethereum",
    "XRP/USD": "ripple",
    "SOL/USD": "solana",
}
CRYPTO_TF_MAP = {
    "1min": "1m", "5min": "5m", "15min": "15m", "1h": "1h", "1day": "1d"
}

# ============ جلب البيانات ============
def get_forex_ohlc(symbol, interval, limit=100):
    url = (f"https://api.twelvedata.com/time_series?symbol={symbol}"
           f"&interval={interval}&outputsize={limit}&apikey={twelvedata_key}")
    with urllib.request.urlopen(url, timeout=15) as r:
        data = json.loads(r.read().decode())
    if "values" not in data:
        raise Exception(data.get("message", "خطأ في جلب البيانات"))
    return [{
        "open": float(v["open"]), "high": float(v["high"]),
        "low": float(v["low"]), "close": float(v["close"]),
        "time": v["datetime"],
    } for v in reversed(data["values"])]

def get_crypto_ohlc(coin_id, interval, limit=100):
    days_map = {"1m": 1, "5m": 1, "15m": 1, "1h": 2, "1d": 30}
    days = days_map.get(interval, 2)
    url = (f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc"
           f"?vs_currency=usd&days={days}")
    with urllib.request.urlopen(url, timeout=15) as r:
        raw = json.loads(r.read().decode())
    return [{"open": c[1], "high": c[2], "low": c[3],
             "close": c[4], "time": str(c[0])} for c in raw][-limit:]

# ============ أدوات ICT (نفس الكود السابق) ============
def find_swings(ohlc, lookback=3):
    highs, lows = [], []
    for i in range(lookback, len(ohlc) - lookback):
        window = ohlc[i - lookback:i + lookback + 1]
        if ohlc[i]["high"] == max(c["high"] for c in window):
            highs.append((i, ohlc[i]["high"]))
        if ohlc[i]["low"] == min(c["low"] for c in window):
            lows.append((i, ohlc[i]["low"]))
    return highs, lows

def htf_bias(ohlc):
    highs, lows = find_swings(ohlc, 2)
    if len(highs) < 2 or len(lows) < 2:
        return "neutral"
    if highs[-1][1] > highs[-2][1] and lows[-1][1] > lows[-2][1]:
        return "bullish"
    if highs[-1][1] < highs[-2][1] and lows[-1][1] < lows[-2][1]:
        return "bearish"
    return "neutral"

def premium_discount(ohlc):
    highs, lows = find_swings(ohlc, 3)
    if not highs or not lows:
        return None
    rh, rl = highs[-1][1], lows[-1][1]
    mid = (rh + rl) / 2
    return {"zone": "premium" if ohlc[-1]["close"] > mid else "discount",
            "high": rh, "low": rl, "mid": mid}

def detect_mss(ohlc):
    highs, lows = find_swings(ohlc, 2)
    if len(highs) < 2 or len(lows) < 2:
        return None
    close = ohlc[-1]["close"]
    if close > highs[-2][1]: return "bullish_mss"
    if close < lows[-2][1]: return "bearish_mss"
    return None

def detect_order_block(ohlc):
    if len(ohlc) < 10: return None
    bodies = [abs(c["close"] - c["open"]) for c in ohlc[-20:]]
    avg = sum(bodies) / len(bodies) if bodies else 0
    for i in range(len(ohlc) - 3, max(len(ohlc) - 15, 0), -1):
        if abs(ohlc[i]["close"] - ohlc[i]["open"]) > avg * 1.5:
            ob = ohlc[i - 1]
            t = "bullish_ob" if ohlc[i]["close"] > ohlc[i]["open"] else "bearish_ob"
            return {"type": t, "low": ob["low"], "high": ob["high"]}
    return None

def detect_fvg(ohlc):
    if len(ohlc) < 3: return None
    c0, c2 = ohlc[-3], ohlc[-1]
    if c2["low"] > c0["high"]:
        return {"type": "bullish_fvg", "low": c0["high"], "high": c2["low"]}
    if c2["high"] < c0["low"]:
        return {"type": "bearish_fvg", "low": c2["high"], "high": c0["low"]}
    return None

def detect_sweep(ohlc):
    highs, lows = find_swings(ohlc, 2)
    if not highs or not lows: return None
    last = ohlc[-1]
    if last["high"] > highs[-1][1] and last["close"] < highs[-1][1]:
        return "bearish_sweep"
    if last["low"] < lows[-1][1] and last["close"] > lows[-1][1]:
        return "bullish_sweep"
    return None

def current_killzone():
    h = datetime.now(timezone.utc).hour
    if 7 <= h < 10: return "London Killzone"
    if 12 <= h < 15: return "New York Killzone"
    if 0 <= h < 3: return "Asia Killzone"
    return "خارج الجلسات"

# ============ التحليل ============
def analyze_symbol(symbol, kind, tfs):
    try:
        if kind == "forex":
            daily = get_forex_ohlc(symbol, "1day")
        else:
            daily = get_crypto_ohlc(symbol, "1d", 60)
        bias = htf_bias(daily)

        results = []
        for tf in tfs:
            try:
                if kind == "forex":
                    ohlc = get_forex_ohlc(symbol, tf)
                else:
                    ohlc = get_crypto_ohlc(symbol, CRYPTO_TF_MAP[tf])
                if len(ohlc) < 10:
                    continue

                pd = premium_discount(ohlc)
                mss = detect_mss(ohlc)
                ob = detect_order_block(ohlc)
                fvg = detect_fvg(ohlc)
                sweep = detect_sweep(ohlc)

                sigs = [x for x in [mss, 
                                    f"OB:{ob['type']}" if ob else None,
                                    f"FVG:{fvg['type']}" if fvg else None,
                                    f"Sweep:{sweep}" if sweep else None] if x]

                strength = "—"
                if mss and bias != "neutral":
                    if ("bullish" in mss and bias == "bullish") or \
                       ("bearish" in mss and bias == "bearish"):
                        strength = "✅ قوية"
                    else:
                        strength = "⚠️ معاكسة"

                results.append({
                    "الفريم": tf,
                    "المنطقة": pd["zone"] if pd else "—",
                    "الإشارات": " | ".join(sigs) if sigs else "لا إشارة",
                    "القوة": strength
                })
            except Exception:
                continue
        return bias, results
    except Exception as e:
        return f"خطأ: {e}", []

# ============ الواجهة ============
st.info(f"⏰ الجلسة الحالية: {current_killzone()} — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

if st.button("🚀 بدء التحليل", type="primary"):
    if not twelvedata_key:
        st.warning("⚠️ أدخل مفتاح TwelveData أولاً في الشريط الجانبي")
    else:
        full_report = []
        full_report.append(f"📊 تحليل ICT — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
        full_report.append(f"الجلسة: {current_killzone()}\n")

        for name, sym in SYMBOLS_FOREX.items():
            with st.spinner(f"تحليل {name}..."):
                bias, results = analyze_symbol(sym, "forex", selected_tfs)
            st.subheader(f"💱 {name} — Bias يومي: {bias}")
            if results:
                st.table(results)
                full_report.append(f"\n{name} (Bias: {bias})")
                for r in results:
                    full_report.append(f"  {r['الفريم']} | {r['المنطقة']} | {r['الإشارات']} | {r['القوة']}")
            else:
                st.write("لا توجد بيانات كافية")

        for name, cid in SYMBOLS_CRYPTO.items():
            with st.spinner(f"تحليل {name}..."):
                bias, results = analyze_symbol(cid, "crypto", selected_tfs)
            st.subheader(f"🪙 {name} — Bias يومي: {bias}")
            if results:
                st.table(results)
                full_report.append(f"\n{name} (Bias: {bias})")
                for r in results:
                    full_report.append(f"  {r['الفريم']} | {r['المنطقة']} | {r['الإشارات']} | {r['القوة']}")
            else:
                st.write("لا توجد بيانات كافية")

        # زر إرسال تيليغرام
        st.markdown("---")
        if st.button("📤 إرسال التقرير إلى تيليغرام"):
            if not telegram_token or not telegram_chat:
                st.warning("أدخل توكن تيليغرام و Chat ID")
            else:
                text = "\n".join(full_report)
                url = f"https://api.telegram.org/bot{telegram_token}/sendMessage"
                data = json.dumps({"chat_id": telegram_chat, "text": text}).encode()
                req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        if resp.status == 200:
                            st.success("✅ تم الإرسال بنجاح")
                        else:
                            st.error("فشل الإرسال")
                except Exception as e:
                    st.error(f"خطأ: {e}")
