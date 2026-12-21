import streamlit as st
import urllib.request
import json
import time
from datetime import datetime, timezone

st.set_page_config(page_title="محلل ICT الاحترافي", page_icon="📊", layout="wide")
st.title("📊 محلل العملات — ICT + إشارات مع Entry / SL / TP")

# ============ قراءة المفاتيح المحفوظة ============
def load_secret(key, default=""):
    try:
        return st.secrets[key]
    except Exception:
        return default

twelvedata_key_saved = load_secret("TWELVEDATA_KEY")
telegram_token_saved = load_secret("TELEGRAM_TOKEN")
telegram_chat_saved = load_secret("TELEGRAM_CHAT_ID")

# ============ الشريط الجانبي ============
with st.sidebar:
    st.header("⚙️ الإعدادات")

    with st.expander("🔑 المفاتيح (محفوظة مسبقاً)", expanded=False):
        if twelvedata_key_saved:
            st.success("✅ مفتاح TwelveData محفوظ")
        if telegram_token_saved:
            st.success("✅ توكن تيليغرام محفوظ")
        if telegram_chat_saved:
            st.success("✅ Chat ID محفوظ")

        twelvedata_key_input = st.text_input("مفتاح TwelveData (يدوي)", type="password")
        telegram_token_input = st.text_input("توكن تيليغرام (يدوي)", type="password")
        telegram_chat_input = st.text_input("Chat ID (يدوي)", type="password")

    twelvedata_key = twelvedata_key_saved or twelvedata_key_input
    telegram_token = telegram_token_saved or telegram_token_input
    telegram_chat = telegram_chat_saved or telegram_chat_input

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
    selected_tfs = st.multiselect("اختر الفريمات", available_tfs, default=["15min", "1h"])

CRYPTO_TF_MAP = {"1min": "1m", "5min": "5m", "15min": "15m", "1h": "1h", "1day": "1d"}

# ============ جلب البيانات ============
@st.cache_data(ttl=300, show_spinner=False)
def get_forex_ohlc(symbol, interval, key, limit=100):
    time.sleep(8)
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
    time.sleep(2)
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
    if len(highs) < 2 or len(lows) < 2: return "neutral"
    if highs[-1][1] > highs[-2][1] and lows[-1][1] > lows[-2][1]: return "bullish"
    if highs[-1][1] < highs[-2][1] and lows[-1][1] < lows[-2][1]: return "bearish"
    return "neutral"

def premium_discount(ohlc):
    highs, lows = find_swings(ohlc, 3)
    if not highs or not lows: return None
    rh, rl = highs[-1][1], lows[-1][1]
    mid = (rh + rl) / 2
    return {"zone": "premium" if ohlc[-1]["close"] > mid else "discount",
            "high": rh, "low": rl, "mid": mid}

def detect_mss(ohlc):
    highs, lows = find_swings(ohlc, 2)
    if len(highs) < 2 or len(lows) < 2: return None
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

# ============ حساب ATR + الأسعار ============
def compute_atr(ohlc, period=14):
    if len(ohlc) < period + 1: return None
    trs = []
    for i in range(1, period + 1):
        high = ohlc[i]["high"]
        low = ohlc[i]["low"]
        prev_close = ohlc[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
    return sum(trs) / len(trs) if trs else None

def compute_signal(bias, mss, ob, fvg, sweep, zone):
    bull_votes, bear_votes = 0, 0
    if mss == "bullish_mss": bull_votes += 1
    elif mss == "bearish_mss": bear_votes += 1
    if ob and ob["type"] == "bullish_ob": bull_votes += 1
    elif ob and ob["type"] == "bearish_ob": bear_votes += 1
    if fvg and fvg["type"] == "bullish_fvg": bull_votes += 1
    elif fvg and fvg["type"] == "bearish_fvg": bear_votes += 1
    if sweep == "bullish_sweep": bull_votes += 1
    elif sweep == "bearish_sweep": bear_votes += 1
    if bias == "bullish": bull_votes += 1
    elif bias == "bearish": bear_votes += 1

    if bull_votes > bear_votes:
        signal, score = "BUY", bull_votes
    elif bear_votes > bull_votes:
        signal, score = "SELL", bear_votes
    else:
        signal, score = "HOLD", 0

    max_score = 5
    if zone == "discount" and signal == "BUY": score = min(score + 1, max_score)
    if zone == "premium" and signal == "SELL": score = min(score + 1, max_score)
    if zone == "premium" and signal == "BUY": score = max(score - 1, 0)
    if zone == "discount" and signal == "SELL": score = max(score - 1, 0)

    strength = int((score / max_score) * 100)
    return signal, strength

def compute_levels(signal, ohlc, ob=None, fvg=None):
    if signal == "HOLD": return None, None, None
    current = ohlc[-1]["close"]
    atr = compute_atr(ohlc, 14)
    if atr is None: return None, None, None

    entry = current
    if signal == "BUY":
        if ob and ob["type"] == "bullish_ob" and ob["high"] <= current:
            entry = ob["high"]
        elif fvg and fvg["type"] == "bullish_fvg" and fvg["high"] <= current:
            entry = fvg["high"]
        sl = entry - (1.5 * atr)
        tp = entry + (2 * (entry - sl))
    else:  # SELL
        if ob and ob["type"] == "bearish_ob" and ob["low"] >= current:
            entry = ob["low"]
        elif fvg and fvg["type"] == "bearish_fvg" and fvg["low"] >= current:
            entry = fvg["low"]
        sl = entry + (1.5 * atr)
        tp = entry - (2 * (sl - entry))

    return round(entry, 5), round(sl, 5), round(tp, 5)

# ============ التحليل ============
def analyze_timeframe(ohlc, bias):
    mss = detect_mss(ohlc)
    ob = detect_order_block(ohlc)
    fvg = detect_fvg(ohlc)
    sweep = detect_sweep(ohlc)
    pd = premium_discount(ohlc)
    zone = pd["zone"] if pd else "—"

    signal, strength = compute_signal(bias, mss, ob, fvg, sweep, zone)
    entry, sl, tp = compute_levels(signal, ohlc, ob, fvg)

    details = []
    if mss: details.append(mss)
    if ob: details.append(f"OB:{ob['type']}")
    if fvg: details.append(f"FVG:{fvg['type']}")
    if sweep: details.append(sweep)

    return {
        "الإشارة": signal,
        "القوة": f"{strength}%",
        "المنطقة": zone,
        "الدخول": entry if entry else "—",
        "SL": sl if sl else "—",
        "TP": tp if tp else "—",
        "التفاصيل": " | ".join(details) if details else "—"
    }

# ============ الواجهة ============
st.info(f"⏰ الجلسة الحالية: {current_killzone()} — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

if st.button("🚀 بدء التحليل", type="primary"):
    if not twelvedata_key and kind == "forex":
        st.warning("⚠️ أدخل مفتاح TwelveData لتحليل الفوركس")
    elif not selected_tfs:
        st.warning("⚠️ اختر فريماً واحداً على الأقل")
    else:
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

                    if r["الإشارة"] in ("BUY", "SELL"):
                        full_report.append(
                            f"[{tf}] {r['الإشارة']} بقوة {r['القوة']} | "
                            f"الدخول: {r['الدخول']} | SL: {r['SL']} | TP: {r['TP']}"
                        )
                    else:
                        full_report.append(f"[{tf}] HOLD — لا إشارة واضحة")

                except Exception as e:
                    st.error(f"خطأ في فريم {tf}: {e}")

        if results:
            table_data = []
            for r in results:
                table_data.append({
                    "الفريم": r["الفريم"],
                    "الإشارة": r["الإشارة"],
                    "القوة": r["القوة"],
                    "المنطقة": r["المنطقة"],
                    "الدخول": r["الدخول"],
                    "ST (وقف الخسارة)": r["SL"],
                    "TP (الهدف)": r["TP"],
                    "التفاصيل": r["التفاصيل"]
                })
            st.table(table_data)

            st.markdown("### 🎯 التوصية للشمعة القادمة")
            for r in results:
                if r["الإشارة"] == "BUY":
                    st.success(
                        f"🟢 **فريم {r['الفريم']} — BUY** | قوة {r['القوة']}\n\n"
                        f"- **الدخول:** {r['الدخول']}\n"
                        f"- **ST:** {r['SL']}\n"
                        f"- **TP:** {r['TP']}\n"
                        f"- المنطقة: {r['المنطقة']} | {r['التفاصيل']}"
                    )
                elif r["الإشارة"] == "SELL":
                    st.error(
                        f"🔴 **فريم {r['الفريم']} — SELL** | قوة {r['القوة']}\n\n"
                        f"- **الدخول:** {r['الدخول']}\n"
                        f"- **ST:** {r['SL']}\n"
                        f"- **TP:** {r['TP']}\n"
                        f"- المنطقة: {r['المنطقة']} | {r['التفاصيل']}"
                    )
                else:
                    st.info(f"⚪ فريم {r['الفريم']} — HOLD")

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
