import streamlit as st
import urllib.request
import json
import time
from datetime import datetime, timezone
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="محلل ICT التلقائي", page_icon="📊", layout="wide")
st.title("📊 محلل ICT — إشارات تلقائية كل شمعة")

TWELVEDATA_KEY = "30b3272d80dc4a12871f83ab08e70cbf"
TELEGRAM_TOKEN = "9024856940:AAHYfU7ooCqOlZMemsIFPHD-uc7jnJOgK-I"
TELEGRAM_CHAT_ID = "5815095690"

st_autorefresh(interval=5000, key="autorefresh")

FOREX_MAP = {"EUR/USD": "EUR/USD", "EUR/CHF": "EUR/CHF", "AUD/USD": "AUD/USD"}
CRYPTO_MAP = {"BTC/USD": "bitcoin", "ETH/USD": "ethereum", "XRP/USD": "ripple", "SOL/USD": "solana"}
CRYPTO_TF_MAP = {"1min": "1m", "5min": "5m", "15min": "15m", "1h": "1h", "1day": "1d"}
TF_SECONDS = {"1min": 60, "5min": 300, "15min": 900, "1h": 3600, "1day": 86400}

# ============ جلب البيانات ============
@st.cache_data(ttl=300, show_spinner=False)
def get_forex_ohlc(symbol, interval, limit=100):
    time.sleep(8)
    url = (f"https://api.twelvedata.com/time_series?symbol={symbol}"
           f"&interval={interval}&outputsize={limit}&apikey={TWELVEDATA_KEY}")
    with urllib.request.urlopen(url, timeout=20) as r:
        data = json.loads(r.read().decode())
    if "values" not in data:
        raise Exception(data.get("message", "خطأ"))
    return [{"open": float(v["open"]), "high": float(v["high"]),
             "low": float(v["low"]), "close": float(v["close"]),
             "time": v["datetime"]} for v in reversed(data["values"])]

@st.cache_data(ttl=300, show_spinner=False)
def get_crypto_ohlc(coin_id, interval, limit=100):
    time.sleep(2)
    days_map = {"1m": 1, "5m": 1, "15m": 1, "1h": 2, "1d": 30}
    days = days_map.get(interval, 2)
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc?vs_currency=usd&days={days}"
    with urllib.request.urlopen(url, timeout=20) as r:
        raw = json.loads(r.read().decode())
    return [{"open": c[1], "high": c[2], "low": c[3],
             "close": c[4], "time": str(c[0])} for c in raw][-limit:]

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

def analyze(ohlc, bias):
    mss = detect_mss(ohlc)
    ob = detect_ob(ohlc)
    fvg = detect_fvg(ohlc)
    sweep = detect_sweep(ohlc)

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

    if bull>bear: sig, score = "BUY", bull
    elif bear>bull: sig, score = "SELL", bear
    else: sig, score = "HOLD", 0

    strength = int(score/5*100)

    entry = sl = tp = None
    if sig != "HOLD":
        atr = compute_atr(ohlc)
        if atr:
            entry = ohlc[-1]["close"]
            if sig == "BUY":
                sl = entry - 1.5*atr
                tp = entry + 2*(entry-sl)
            else:
                sl = entry + 1.5*atr
                tp = entry - 2*(sl-entry)
    return sig, strength, entry, sl, tp

def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "Markdown"}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200
    except Exception as e:
        st.error(f"خطأ في الإرسال: {e}")
        return False

# ============ الشريط الجانبي ============
with st.sidebar:
    st.header("⚙️ الإعدادات")
    selected_name = st.selectbox("اختر الزوج", list(FOREX_MAP.keys()) + list(CRYPTO_MAP.keys()))
    selected_tfs = st.multiselect("اختر الفريمات", list(TF_SECONDS.keys()), default=["15min", "1h"])
    auto_mode = st.checkbox("🔁 تشغيل الإرسال التلقائي", value=True)

    if st.button("🧪 إرسال اختبار لتيليغرام"):
        if send_telegram(f"🧪 اختبار — {datetime.now(timezone.utc).strftime('%H:%M UTC')}"):
            st.success("✅ وصلت الرسالة!")
        else:
            st.error("❌ فشل الإرسال")

kind = "forex" if selected_name in FOREX_MAP else "crypto"
symbol_id = FOREX_MAP.get(selected_name) or CRYPTO_MAP[selected_name]

# ============ الإرسال التلقائي (مع منع التكرار) ============
if "last_sent" not in st.session_state:
    st.session_state.last_sent = {}

now = time.time()

for tf in selected_tfs:
    period = TF_SECONDS[tf]
    candle_start = now - (now % period)
    key = f"{selected_name}_{tf}"

    # منع التكرار: نتحقق أن هذه الشمعة لم تُرسل بعد
    if auto_mode and st.session_state.last_sent.get(key) != candle_start:
        try:
            if kind == "forex":
                ohlc = get_forex_ohlc(symbol_id, tf)
                daily = get_forex_ohlc(symbol_id, "1day")
            else:
                ohlc = get_crypto_ohlc(symbol_id, CRYPTO_TF_MAP[tf])
                daily = ohlc
            bias = htf_bias(daily)
            sig, strength, entry, sl, tp = analyze(ohlc, bias)

            # نسجل الشمعة كمرسلة في session_state
            st.session_state.last_sent[key] = candle_start

            # ⚠️ لا نرسل HOLD إلى تيليغرام
            if sig in ("BUY", "SELL"):
                msg = f"📊 *إشارة تلقائية* — {selected_name} ({tf})\n"
                msg += f"🕐 {datetime.now(timezone.utc).strftime('%H:%M UTC')}\n"
                msg += f"Bias: {bias}\n"
                msg += f"الإشارة: *{sig}* ({strength}%)\n"
                if entry:
                    msg += f"الدخول: `{entry:.5f}`\nST: `{sl:.5f}`\nTP: `{tp:.5f}`"
                send_telegram(msg)
                st.success(f"✅ أُرسلت إشارة {selected_name} ({tf}): {sig} ({strength}%)")
            else:
                st.info(f"⚪ {selected_name} ({tf}): HOLD — لن تُرسل إلى تيليغرام")
        except Exception as e:
            st.error(f"خطأ في {tf}: {e}")

st.info("🔄 البوت يعمل تلقائياً. كلما أغلقت شمعة جديدة وكانت الإشارة BUY أو SELL، ستصلك رسالة تيليغرام.")
