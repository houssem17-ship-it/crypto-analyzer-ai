import streamlit as st
import pandas as pd
import numpy as np
import requests
from datetime import datetime, timezone, timedelta
import streamlit.components.v1 as components

st.set_page_config(page_title="Crypto Analyzer Pro — MTF", page_icon="📊", layout="wide", initial_sidebar_state="collapsed")

st.markdown("""
<style>
    .stApp { background-color: #0b1220; color: #e6edf3; }
    h1, h2, h3 { color: #00e5a0 !important; text-align: center; }
    section[data-testid="stSidebar"] { background-color: #111a2e; }
    .pair-box { text-align:center; background:#141c2b; border-radius:14px; padding:14px; border:2px solid #00e5a0; margin-bottom:10px; }
    .signal-box { text-align:center; font-size:20px; font-weight:bold; padding:14px; border-radius:12px; margin:8px 0; }
    .signal-buy { background:rgba(0,229,160,0.15); color:#00e5a0; border:2px solid #00e5a0; }
    .signal-wait { background:rgba(255,193,7,0.15); color:#ffc107; border:2px solid #ffc107; }
    .signal-sell { background:rgba(255,71,87,0.15); color:#ff4757; border:2px solid #ff4757; }
    .mtf-table { width:100%; border-collapse: collapse; margin-top:8px; }
    .mtf-table th, .mtf-table td { padding:8px; text-align:center; border-bottom:1px solid #1c2436; }
    .mtf-buy { color:#00e5a0; font-weight:bold; }
    .mtf-sell { color:#ff4757; font-weight:bold; }
    .mtf-wait { color:#ffc107; font-weight:bold; }
    .big-alert {
        text-align:center; font-size:26px; font-weight:900;
        padding:18px; border-radius:16px; margin:10px 0;
        animation: pulse 1.5s infinite;
    }
    @keyframes pulse {
        0% { box-shadow: 0 0 0 0 rgba(0,229,160,0.5); }
        70% { box-shadow: 0 0 0 18px rgba(0,229,160,0); }
        100% { box-shadow: 0 0 0 0 rgba(0,229,160,0); }
    }
</style>
""", unsafe_allow_html=True)

BASE = "https://data-api.binance.vision"
PAIRS = {
    "EUR/USD": "EURUSDT",
    "GBP/USD": "GBPUSDT",
    "BTC/USDT": "BTCUSDT",
    "ETH/USDT": "ETHUSDT",
    "BNB/USDT": "BNBUSDT",
    "AUD/USD": "AUDUSDT",
}

TIMEFRAMES = [
    ("1m", "1 دقيقة", 60),
    ("5m", "5 دقائق", 300),
    ("15m", "15 دقيقة", 900),
    ("1h", "ساعة", 3600),
    ("4h", "4 ساعات", 14400),
    ("1d", "يوم", 86400),
]

@st.cache_data(ttl=15)
def get_klines(symbol, interval, limit=500):
    r = requests.get(f"{BASE}/api/v3/klines",
                     params={"symbol": symbol, "interval": interval, "limit": limit}, timeout=20)
    r.raise_for_status()
    raw = r.json()
    cols = ["open_time","open","high","low","close","volume","close_time",
            "quote_volume","trades","taker_buy_base","taker_buy_quote","ignore"]
    df = pd.DataFrame(raw, columns=cols)
    for c in ["open","high","low","close","volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    return df

@st.cache_data(ttl=15)
def get_ticker(symbol):
    r = requests.get(f"{BASE}/api/v3/ticker/24hr", params={"symbol": symbol}, timeout=15)
    r.raise_for_status()
    return r.json()

def add_indicators(df):
    d = df.copy()
    d["ema20"] = d["close"].ewm(span=20, adjust=False).mean()
    d["ema50"] = d["close"].ewm(span=50, adjust=False).mean()
    d["ema200"] = d["close"].ewm(span=200, adjust=False).mean()
    delta = d["close"].diff()
    gain = delta.clip(lower=0); loss = -delta.clip(upper=0)
    ag = gain.ewm(alpha=1/14, min_periods=14, adjust=False).mean()
    al = loss.ewm(alpha=1/14, min_periods=14, adjust=False).mean()
    d["rsi"] = 100 - 100/(1 + ag/al.replace(0, np.nan))
    rsi_min = d["rsi"].rolling(14).min(); rsi_max = d["rsi"].rolling(14).max()
    d["stoch_rsi"] = (d["rsi"] - rsi_min) / (rsi_max - rsi_min).replace(0, np.nan) * 100
    d["stoch_rsi_k"] = d["stoch_rsi"].rolling(3).mean()
    d["stoch_rsi_d"] = d["stoch_rsi_k"].rolling(3).mean()
    ema12 = d["close"].ewm(span=12, adjust=False).mean()
    ema26 = d["close"].ewm(span=26, adjust=False).mean()
    d["macd"] = ema12 - ema26
    d["macd_signal"] = d["macd"].ewm(span=9, adjust=False).mean()
    d["macd_hist"] = d["macd"] - d["macd_signal"]
    high, low, close = d["high"], d["low"], d["close"]
    plus_dm = high.diff(); minus_dm = -low.diff()
    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)
    tr = pd.concat([high-low, (high-close.shift()).abs(), (low-close.shift()).abs()], axis=1).max(axis=1)
    atr14 = tr.ewm(alpha=1/14, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1/14, adjust=False).mean() / atr14
    minus_di = 100 * minus_dm.ewm(alpha=1/14, adjust=False).mean() / atr14
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    d["adx"] = dx.ewm(alpha=1/14, adjust=False).mean()
    d["bb_mid"] = d["close"].rolling(20).mean()
    bb_std = d["close"].rolling(20).std()
    d["bb_up"] = d["bb_mid"] + 2 * bb_std
    d["bb_low"] = d["bb_mid"] - 2 * bb_std
    hl2 = (d["high"] + d["low"]) / 2
    atr_st = tr.rolling(10).mean()
    upper = hl2 + 3 * atr_st; lower = hl2 - 3 * atr_st
    st_dir = np.ones(len(d)); st_val = np.zeros(len(d))
    for i in range(1, len(d)):
        if d["close"].iloc[i] > upper.iloc[i-1]: st_dir[i] = 1
        elif d["close"].iloc[i] < lower.iloc[i-1]: st_dir[i] = -1
        else:
            st_dir[i] = st_dir[i-1]
            if st_dir[i] == 1: lower.iloc[i] = max(lower.iloc[i], lower.iloc[i-1])
            else: upper.iloc[i] = min(upper.iloc[i], upper.iloc[i-1])
        st_val[i] = lower.iloc[i] if st_dir[i] == 1 else upper.iloc[i]
    d["supertrend"] = st_val; d["st_dir"] = st_dir
    d["obv"] = (np.sign(d["close"].diff()) * d["volume"]).cumsum()
    d["obv_ema"] = d["obv"].ewm(span=20, adjust=False).mean()
    d["atr"] = tr.rolling(14).mean()
    d["vol_avg20"] = d["volume"].rolling(20).mean()
    d["vol_ratio"] = d["volume"] / d["vol_avg20"].replace(0, np.nan)
    return d

def weighted_score(x):
    score = 0; notes = []
    if x["close"] > x["ema200"]: score += 2; notes.append("فوق EMA200")
    else: score -= 2; notes.append("تحت EMA200")
    if x["st_dir"] == 1: score += 2; notes.append("SuperTrend صاعد")
    else: score -= 2; notes.append("SuperTrend هابط")
    if x["adx"] > 25: score += 1; notes.append(f"ADX قوي ({x['adx']:.0f})")
    elif x["adx"] < 20: score -= 2; notes.append("ADX ضعيف — سوق عرضي")
    if x["ema20"] > x["ema50"]: score += 1
    else: score -= 1
    if x["macd_hist"] > 0: score += 1
    else: score -= 1
    if 50 <= x["rsi"] <= 68: score += 1
    elif x["rsi"] > 75: score -= 1
    if x["stoch_rsi_k"] < 20 and x["stoch_rsi_k"] > x["stoch_rsi_d"]: score += 1
    elif x["stoch_rsi_k"] > 80 and x["stoch_rsi_k"] < x["stoch_rsi_d"]: score -= 1
    if x["close"] <= x["bb_low"]: score += 1
    elif x["close"] >= x["bb_up"]: score -= 1
    if x["obv"] > x["obv_ema"]: score += 1
    else: score -= 1
    if pd.notna(x["vol_ratio"]) and x["vol_ratio"] >= 1.2: score += 1
    return score, notes

def analyze_timeframe(df, interval_seconds):
    """يحلل إطاراً واحداً ويعيد: الإشارة، القوة %، الوقت المتبقي للشمعة، المدة المتوقعة للإشارة"""
    d = add_indicators(df)
    valid = d.dropna(subset=["ema200", "adx", "supertrend", "stoch_rsi_k", "obv_ema"])
    if len(valid) < 10:
        return None
    x = valid.iloc[-1]
    score, notes = weighted_score(x)
    max_score = 12
    pct = (score / max_score) * 100

    # الإشارة
    if pct >= 40:
        signal = "شراء"
        arrow = "▲"
        css = "mtf-buy"
        action = "BUY"
    elif pct <= -30:
        signal = "بيع"
        arrow = "▼"
        css = "mtf-sell"
        action = "SELL"
    else:
        signal = "انتظار"
        arrow = "●"
        css = "mtf-wait"
        action = "WAIT"

    # الوقت المتبقي للشمعة الحالية
    now = datetime.now(timezone.utc)
    last_time = x["time"]
    if last_time.tzinfo is None:
        last_time = last_time.replace(tzinfo=timezone.utc)
    elapsed = (now - last_time).total_seconds()
    remaining = max(0, interval_seconds - elapsed)
    # وقت انتهاء الشمعة الحالية = بداية الشمعة القادمة
    next_candle_in = remaining

    # مدة صلاحية الإشارة المتوقعة: من 1 إلى 3 شموع حسب قوة الإشارة
    if abs(pct) >= 60:
        validity_candles = 1
    elif abs(pct) >= 45:
        validity_candles = 2
    else:
        validity_candles = 3
    validity_seconds = validity_candles * interval_seconds

    return {
        "signal": signal, "arrow": arrow, "css": css, "action": action,
        "pct": pct, "score": score, "notes": notes,
        "remaining_seconds": remaining,
        "next_candle_in": next_candle_in,
        "validity_seconds": validity_seconds,
        "validity_candles": validity_candles,
        "last_time": last_time, "x": x, "d": d,
    }

def fmt_time(seconds):
    """تنسيق الوقت المتبقي"""
    if seconds < 60: return f"{int(seconds)} ثانية"
    if seconds < 3600: return f"{int(seconds/60)} دقيقة"
    if seconds < 86400: return f"{seconds/3600:.1f} ساعة"
    return f"{seconds/86400:.1f} يوم"

# ===== الشريط الجانبي =====
with st.sidebar:
    st.header("⚙️ الإعدادات")
    pair_label = st.selectbox("العملة", list(PAIRS.keys()))
    symbol = PAIRS[pair_label]
    chart_tf = st.radio("الفريم الرئيسي للشارت", [l for _, l, _ in TIMEFRAMES], index=1)
    chart_interval = [c for c, l, _ in TIMEFRAMES if l == chart_tf][0]
    auto = st.checkbox("تحديث تلقائي كل 10 ثوانٍ", value=True)
    if st.button("🔄 تحديث الآن", use_container_width=True):
        st.cache_data.clear(); st.rerun()

st.markdown("<h1>📊 محلل العملات — تحليل متعدد الفريمات</h1>", unsafe_allow_html=True)

try:
    ticker = get_ticker(symbol)
    price = float(ticker["lastPrice"]); change = float(ticker["priceChangePercent"])

    st.markdown(f"""
    <div class="pair-box">
        <h2>{pair_label}</h2>
        <h1 style="font-size:38px; margin:5px 0;">{price:,.5f}</h1>
        <p style="color:{'#00e5a0' if change >= 0 else '#ff4757'}; font-size:17px;">
            {'▲' if change >= 0 else '▼'} {change:.2f}%
        </p>
    </div>
    """, unsafe_allow_html=True)

    # ===== تحليل جميع الفريمات =====
    mtf_results = {}
    for code, label, secs in TIMEFRAMES:
        try:
            raw = get_klines(symbol, code, limit=500)
            res = analyze_timeframe(raw, secs)
            if res:
                mtf_results[label] = (code, secs, res)
        except Exception:
            continue

    # ===== الإشارة الرئيسية المبنية على توافق الفريمات =====
    buy_count = sum(1 for _,_,r in mtf_results.values() if r["action"] == "BUY")
    sell_count = sum(1 for _,_,r in mtf_results.values() if r["action"] == "SELL")
    total = len(mtf_results)

    if buy_count >= 4:
        main_alert = f"🚀 إشارة شراء قوية جداً — {buy_count}/{total} فريمات متفقة على الشراء"
        main_css = "signal-buy"
        main_arrow = "▲"
    elif sell_count >= 4:
        main_alert = f"🔻 إشارة بيع قوية جداً — {sell_count}/{total} فريمات متفقة على البيع"
        main_css = "signal-sell"
        main_arrow = "▼"
    elif buy_count > sell_count:
        main_alert = f"↗️ ميل شرائي — {buy_count} شراء / {sell_count} بيع / {total-buy_count-sell_count} انتظار"
        main_css = "signal-buy"
        main_arrow = "▲"
    elif sell_count > buy_count:
        main_alert = f"↘️ ميل بيعي — {sell_count} بيع / {buy_count} شراء / {total-buy_count-sell_count} انتظار"
        main_css = "signal-sell"
        main_arrow = "▼"
    else:
        main_alert = f"⏸️ السوق متذبذب — لا توافق واضح ({buy_count} شراء / {sell_count} بيع)"
        main_css = "signal-wait"
        main_arrow = "●"

    st.markdown(f'<div class="big-alert {main_css}">{main_arrow} {main_alert}</div>', unsafe_allow_html=True)

    # ===== جدول الفريمات فوق الشارت =====
    st.markdown("### 📋 جدول تحليل الفريمات (فوق الشارت)")
    rows_html = """
    <table class="mtf-table">
        <thead>
            <tr style="background:#141c2b;">
                <th>الفريم</th>
                <th>الإشارة</th>
                <th>القوة</th>
                <th>الشمعة تنتهي بعد</th>
                <th>الإشارة صالحة لـ</th>
            </tr>
        </thead>
        <tbody>
    """
    for label, (code, secs, res) in mtf_results.items():
        rows_html += f"""
        <tr>
            <td><b>{label}</b></td>
            <td class="{res['css']}">{res['arrow']} {res['signal']}</td>
            <td class="{res['css']}">{res['pct']:+.0f}%</td>
            <td>{fmt_time(res['remaining_seconds'])}</td>
            <td>{fmt_time(res['validity_seconds'])} ({res['validity_candles']} شموع)</td>
        </tr>
        """
    rows_html += "</tbody></table>"
    st.markdown(rows_html, unsafe_allow_html=True)

    # ===== إشارة الفريم المختار للشارت (فوق الشارت مباشرة) =====
    if chart_tf in mtf_results:
        _, _, chart_res = mtf_results[chart_tf]
        st.markdown(f"""
        <div class="signal-box signal-{'buy' if chart_res['action']=='BUY' else ('sell' if chart_res['action']=='SELL' else 'wait')}">
            📌 إشارة فريم {chart_tf}: {chart_res['arrow']} {chart_res['signal']} — قوة {chart_res['pct']:+.0f}%<br>
            <span style="font-size:15px;">
                ⏱️ الشمعة الحالية تنتهي بعد: {fmt_time(chart_res['remaining_seconds'])} —
                الإشارة صالحة للـ {chart_res['validity_candles']} شمعة القادمة ({fmt_time(chart_res['validity_seconds'])})
            </span>
        </div>
        """, unsafe_allow_html=True)
        d = chart_res["d"]
    else:
        d = add_indicators(get_klines(symbol, chart_interval, limit=500))

    # ===== الشارت =====
    chart_data = d.tail(300).copy()
    ohlc = chart_data[["time","open","high","low","close"]].copy()
    ohlc["time"] = (ohlc["time"].astype("int64") // 10**9).astype(int)
    candles = ohlc.values.tolist()
    ema20 = chart_data[["time","ema20"]].dropna().copy()
    ema20["time"] = (ema20["time"].astype("int64") // 10**9).astype(int)
    ema50 = chart_data[["time","ema50"]].dropna().copy()
    ema50["time"] = (ema50["time"].astype("int64") // 10**9).astype(int)
    ema200 = chart_data[["time","ema200"]].dropna().copy()
    ema200["time"] = (ema200["time"].astype("int64") // 10**9).astype(int)

    html = f"""
    <div id="tvchart" style="width:100%;height:520px;"></div>
    <script src="https://unpkg.com/lightweight-charts@4.1.1/dist/lightweight-charts.standalone.production.js"></script>
    <script>
        const candles = {candles};
        const ema20 = {ema20.values.tolist()};
        const ema50 = {ema50.values.tolist()};
        const ema200 = {ema200.values.tolist()};
        const chart = LightweightCharts.createChart(document.getElementById('tvchart'), {{
            layout: {{ background: {{ color: '#0b1220' }}, textColor: '#e6edf3' }},
            grid: {{ vertLines: {{ color: '#1c2436' }}, horzLines: {{ color: '#1c2436' }} }},
            timeScale: {{ timeVisible: true, borderColor: '#2a3446' }},
            rightPriceScale: {{ borderColor: '#2a3446' }},
        }});
        const cs = chart.addCandlestickSeries({{ upColor:'#00e5a0', downColor:'#ff4757', borderUpColor:'#00e5a0', borderDownColor:'#ff4757', wickUpColor:'#00e5a0', wickDownColor:'#ff4757' }});
        cs.setData(candles.map(c => ({{ time:c[0], open:c[1], high:c[2], low:c[3], close:c[4] }})));
        const e20 = chart.addLineSeries({{ color:'#f7b731', lineWidth:2 }}); e20.setData(ema20.map(p => ({{ time:p[0], value:p[1] }})));
        const e50 = chart.addLineSeries({{ color:'#a55eea', lineWidth:2 }}); e50.setData(ema50.map(p => ({{ time:p[0], value:p[1] }})));
        const e200 = chart.addLineSeries({{ color:'#ff4757', lineWidth:2 }}); e200.setData(ema200.map(p => ({{ time:p[0], value:p[1] }})));
        const ws = new WebSocket(`wss://stream.binance.com:9443/ws/{symbol.lower()}@kline_{chart_interval}`);
        ws.onmessage = (e) => {{
            const k = JSON.parse(e.data).k;
            cs.update({{ time: Math.floor(k.t/1000), open:+k.o, high:+k.h, low:+k.l, close:+k.c }});
        }};
    </script>
    """
    components.html(html, height=540)

    # ===== تفاصيل المؤشرات =====
    with st.expander("🔍 تفاصيل مؤشرات الفريم المختار"):
        if chart_tf in mtf_results:
            _, _, r = mtf_results[chart_tf]
            x = r["x"]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("RSI", f"{x['rsi']:.1f}")
            c2.metric("ADX", f"{x['adx']:.1f}")
            c3.metric("Stoch RSI", f"{x['stoch_rsi_k']:.1f}")
            c4.metric("SuperTrend", "صاعد ▲" if x["st_dir"] == 1 else "هابط ▼")
            for n in r["notes"]:
                st.write("• " + n)

    st.caption("آخر تحديث: " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"))
    st.warning("⚠️ الإشارات تعليمية فقط وليست توصية مالية. الوقت المتوقع للكسب تقديري بناءً على قوة الإشارة.")

    if auto:
        st.markdown("<meta http-equiv='refresh' content='10'>", unsafe_allow_html=True)

except Exception as e:
    st.error(f"❌ خطأ: {e}")
