import streamlit as st
import urllib.request
import json
import time
from datetime import datetime, timezone

st.set_page_config(page_title="محلل ICT الاحترافي", page_icon="📊", layout="wide")
st.title("📊 محلل العملات — مدرسة ICT + إشارات Buy/Sell")

# ============ الشريط الجانبي ============
with st.sidebar:
    st.header("⚙️ الإعدادات")
    twelvedata_key = st.text_input("مفتاح TwelveData", type="password")
    telegram_token = st.text_input("توكن بوت تيليغرام (اختياري)", type="password")
    telegram_chat = st.text_input("Chat ID (اختياري)", type="password")

    st.markdown("---")
    st.header("🎯 اختيار الزوج")
    all_symbols = {
        "EUR/USD": ("forex", "EUR/USD"),
        "EUR/CHF": ("forex", "EUR/CHF"),
        "AUD/USD": ("forex", "AUD/USD"),
        "BTC/USD": ("crypto", "bitcoin"),
        "ETH/USD": ("crypto", "ethereum"),
        "XRP/USD": ("crypto", "ripple"),
        "SOL/USD": ("crypto", "solana"),
    }
    selected_name = st.selectbox("اختر الزوج", list(all_symbols.keys()))
    kind, symbol_id = all_symbols[selected_name]

    st.markdown("---")
    st.header("⏱️ الفريمات الزمنية")
    available_tfs = ["1min", "5min", "15min", "1h", "1day"]
    selected_tfs = st.multiselect(
        "اختر الفريمات",
        available_tfs,
        default=["15min", "1h"]
    )

CRYPTO_TF_MAP = {"1min": "1m", "5min": "5m", "15min": "15m", "1h": "1h", "1day": "1d"}

# ============ جلب البيانات مع حماية من 429 ============
@st.cache_data(ttl=300, show_spinner=False)
def get_forex_ohlc(symbol, interval, key, limit=100):
    time.sleep(8)  # احترام حد 8 طلبات/دقيقة
    url = (f"https://api.twelvedata.com/time_series?symbol={symbol}"
           f"&interval={interval}&outputsize={limit}&apikey={key}")
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = json.loads(r.read().decode())
        if "values" not in data:
            raise Exception(data.get("message", "خطأ في جلب البيانات"))
        return [{"open": float(v["open"]), "high": float(v["high"]),
                 "low": float(v["low"]), "close": float(v["close"]),
                 "time": v["datetime"]} for v in reversed(data["values"])]
    except urllib.error.HTTPError as e:
        if e.code == 429:
            time.sleep(30)
            with urllib.request.urlopen(url, timeout=20) as r:
                data = json.loads(r.read().decode())
            return [{"open": float(v["open"]), "high": float(v["high"]),
                     "low": float(v["low"]), "close": float(v["close"]),
                     "time": v["datetime"]} for v in reversed(data["values"])]
        raise

@st.cache_data(ttl=300, show_spinner=False)
def get_crypto_ohlc(coin_id, interval, limit=100):
    time.sleep(2)  # تخفيف الضغط على CoinGecko
    days_map = {"1m": 1, "5m": 1, "15m": 1, "1h": 2, "1d": 30}
    days = days_map.get(interval, 2)
    url = (f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc"
           f"?vs_currency=usd&days={days}")
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            raw = json.loads(r.read().decode())
        return [{"open": c[1], "high": c[2], "low": c[3],
                 "close": c[4], "time": str(c[0])} for c in raw][-limit:]
    except urllib.error.HTTPError as e:
        if e.code == 429:
            time.sleep(10)
            with urllib.request.urlopen(url, timeout=20) as r:
                raw = json.loads(r.read().decode())
            return [{"open": c[1], "high": c[2], "low": c[3],
                     "close": c[4], "time": str(c[0])} for c in raw][-limit:]
        raise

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

# ============ حساب الإشارة والقوة ============
def compute_signal(bias, mss, ob, fvg, sweep, zone):
    """يرجع: (الإشارة، القوة %)"""
    score = 0
    max_score = 5

    bull_votes = 0
    bear_votes = 0

    # 1) MSS
    if mss == "bullish_mss": bull_votes += 1
    elif mss == "bearish_mss": bear_votes += 1

    # 2) Order Block
    if ob and ob["type"] == "bullish_ob": bull_votes += 1
    elif ob and ob["type"] == "bearish_ob": bear_votes += 1

    # 3) FVG
    if fvg and fvg["type"] == "bullish_fvg": bull_votes += 1
    elif fvg and fvg["type"] == "bearish_fvg": bear_votes += 1

    # 4) Sweep
    if sweep == "bullish_sweep": bull_votes += 1
    elif sweep == "bearish_sweep": bear_votes += 1

    # 5) Bias
    if bias == "bullish": bull_votes += 1
    elif bias == "bearish": bear_votes += 1

    # تحديد الإشارة
    if bull_votes > bear_votes:
        signal = "BUY 🟢"
        score = bull_votes
    elif bear_votes > bull_votes:
        signal = "SELL 🔴"
        score = bear_votes
    else:
        signal = "HOLD ⚪"
        score = 0

    # تعديل بسيط حسب المنطقة (Premium/Discount)
    if zone == "discount" and "BUY" in signal: score = min(score + 1, max_score)
    if zone == "premium" and "SELL" in signal: score = min(score + 1, max_score)
    if zone == "premium" and "BUY" in signal: score = max(score - 1, 0)
    if zone == "discount" and "SELL" in signal: score = max(score - 1, 0)

    strength = int((score / max_score) * 100)
    return signal, strength, bull_votes, bear_votes

# ============ التحليل ============
def analyze_timeframe(ohlc, bias):
    mss = detect_mss(ohlc)
    ob = detect_order_block(ohlc)
    fvg = detect_fvg(ohlc)
    sweep = detect_sweep(ohlc)
    pd = premium_discount(ohlc)
    zone = pd["zone"] if pd else "—"

    signal, strength, bull, bear = compute_signal(bias, mss, ob, fvg, sweep, zone)

    details = []
    if mss: details.append(mss)
    if ob: details.append(f"OB:{ob['type']}")
    if fvg: details.append(f"FVG:{fvg['type']}")
    if sweep: details.append(sweep)

    return {
        "الإشارة": signal,
        "القوة": f"{strength}%",
        "المنطقة": zone,
        "التفاصيل": " | ".join(details) if details else "—",
        "أصوات صعود": bull,
        "أصوات هبوط": bear
    }

# ============ الواجهة ============
st.info(f"⏰ الجلسة الحالية: {current_killzone()} — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

if st.button("🚀 بدء التحليل", type="primary"):
    if not twelvedata_key and kind == "forex":
        st.warning("⚠️ أدخل مفتاح TwelveData لتحليل الفوركس")
    elif not selected_tfs:
        st.warning("⚠️ اختر فريماً واحداً على الأقل")
    else:
        # جلب Bias اليومي أولاً
        with st.spinner(f"جلب الاتجاه اليومي لـ {selected_name}..."):
            try:
                if kind == "forex":
                    daily = get_forex_ohlc(symbol_id, "1day", twelvedata_key)
                else:
                    daily = get_crypto_ohlc(symbol_id, "1d", 60)
                bias = htf_bias(daily)
            except Exception as e:
                st.error(f"خطأ في جلب الاتجاه اليومي: {e}")
                bias = "neutral"

        st.subheader(f"💱 {selected_name} — Bias يومي: {bias.upper()}")

        results = []
        full_report = [
            f"📊 تحليل ICT لـ {selected_name}",
            f"🕐 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            f"Bias يومي: {bias}",
            ""
        ]

        for tf in selected_tfs:
            with st.spinner(f"تحليل فريم {tf}..."):
                try:
                    time.sleep(8 if kind == "forex" else 2)
                    if kind == "forex":
                        ohlc = get_forex_ohlc(symbol_id, tf, twelvedata_key)
                    else:
                        ohlc = get_crypto_ohlc(symbol_id, CRYPTO_TF_MAP[tf])

                    if len(ohlc) < 10:
                        st.warning(f"بيانات غير كافية لفريم {tf}")
                        continue

                    r = analyze_timeframe(ohlc, bias)
                    r["الفريم"] = tf
                    results.append(r)

                    # توقع الشمعة القادمة
                    next_candle = "⏳ القادمة"
                    full_report.append(
                        f"[{tf}] {r['الإشارة']} | القوة: {r['القوة']} | "
                        f"المنطقة: {r['المنطقة']} | {r['التفاصيل']} → توقع {next_candle}"
                    )
                except Exception as e:
                    st.error(f"خطأ في فريم {tf}: {e}")

        if results:
            # جدول النتائج
            table_data = []
            for r in results:
                table_data.append({
                    "الفريم": r["الفريم"],
                    "الإشارة للشمعة القادمة": r["الإشارة"],
                    "القوة %": r["القوة"],
                    "المنطقة": r["المنطقة"],
                    "التفاصيل": r["التفاصيل"]
                })
            st.table(table_data)

            # عرض التوقع النهائي لكل فريم بشكل واضح
            st.markdown("### 🎯 توقع الشمعة القادمة لكل فريم")
            for r in results:
                color = "🟢" if "BUY" in r["الإشارة"] else ("🔴" if "SELL" in r["الإشارة"] else "⚪")
                st.markdown(
                    f"{color} **فريم {r['الفريم']}** → الإشارة: **{r['الإشارة']}** "
                    f"بقوة **{r['القوة']}** (المنطقة: {r['المنطقة']})"
                )

            # زر الإرسال لتيليغرام
            st.markdown("---")
            if st.button("📤 إرسال التقرير إلى تيليغرام"):
                if not telegram_token or not telegram_chat:
                    st.warning("أدخل توكن تيليغرام و Chat ID")
                else:
                    text = "\n".join(full_report)
                    url = f"https://api.telegram.org/bot{telegram_token}/sendMessage"
                    data = json.dumps({"chat_id": telegram_chat, "text": text}).encode()
                    req = urllib.request.Request(url, data=data,
                                                 headers={"Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=15) as resp:
                            if resp.status == 200:
                                st.success("✅ تم الإرسال إلى تيليغرام")
                            else:
                                st.error("فشل الإرسال")
                    except Exception as e:
                        st.error(f"خطأ: {e}")
        else:
            st.warning("لم يتم الحصول على نتائج لأي فريم")
