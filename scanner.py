"""
Crypto Structure Break Scanner
================================
Strategy : Higher High / Lower Low structure break
           4H defines structure → 1H finds entry
Data     : CryptoCompare free API (no key needed)
Run      : python scanner.py (anytime you want trades)
"""

import requests
import pandas as pd
import numpy as np
from datetime import datetime, timezone
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import time

# ─── SETTINGS ──────────────────────────────────────────────────────────────────
GMAIL_USER = "woske2k24@gmail.com"
GMAIL_PASS = "ojyy axdx ocbe kdlb"
TO_EMAIL   = "osilamasteven@gmail.com"
RR_MIN     = 2.0

PAIRS = [
    "BTC", "ETH", "SOL", "XRP", "BNB",
    "DOGE", "AVAX", "LINK", "MATIC", "DOT", "OP", "ARB"
]

BASE = "https://min-api.cryptocompare.com/data/v2"


# ─── FETCH ─────────────────────────────────────────────────────────────────────
def fetch(symbol, interval, limit=200):
    """
    interval: 'histohour' or 'histoday'
    For 4H we fetch hourly and resample to 4H.
    """
    try:
        url = f"{BASE}/{interval}"
        r   = requests.get(url, params={
            "fsym": symbol, "tsym": "USD",
            "limit": limit, "aggregate": 1
        }, timeout=15)
        data = r.json()
        if data.get("Response") != "Success":
            return None
        candles = data["Data"]["Data"]
        df = pd.DataFrame(candles)[['time','open','high','low','close','volumeto']]
        df.columns = ['ts','open','high','low','close','volume']
        df['ts'] = pd.to_datetime(df['ts'], unit='s')
        df.set_index('ts', inplace=True)
        return df.astype(float)
    except Exception as e:
        print(f"  [SKIP] {symbol}: {e}")
        return None


def resample_4h(df1h):
    """Resample 1H candles into 4H candles."""
    return df1h.resample('4h').agg({
        'open':   'first',
        'high':   'max',
        'low':    'min',
        'close':  'last',
        'volume': 'sum'
    }).dropna()


# ─── INDICATORS ────────────────────────────────────────────────────────────────
def calc_atr(df, period=14):
    h, l, c = df['high'], df['low'], df['close']
    tr = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def calc_rsi(series, period=14):
    d    = series.diff()
    gain = d.clip(lower=0).rolling(period).mean()
    loss = -d.clip(upper=0).rolling(period).mean()
    return 100 - 100 / (1 + gain / loss)


# ─── PIVOT DETECTION ───────────────────────────────────────────────────────────
def get_pivots(df, left=3, right=3):
    highs, lows = [], []
    for i in range(left, len(df) - right):
        if df['high'].iloc[i] == df['high'].iloc[i-left:i+right+1].max():
            highs.append(df['high'].iloc[i])
        if df['low'].iloc[i] == df['low'].iloc[i-left:i+right+1].min():
            lows.append(df['low'].iloc[i])
    return highs, lows


# ─── 4H STRUCTURE ──────────────────────────────────────────────────────────────
def get_structure(df4h):
    highs, lows = get_pivots(df4h, left=4, right=4)
    if len(highs) < 2 or len(lows) < 2:
        return "RANGING", None, None
    h1, h2 = highs[-2], highs[-1]
    l1, l2 = lows[-2],  lows[-1]
    last_high = highs[-1]
    last_low  = lows[-1]
    if h2 > h1 and l2 > l1:
        return "BULLISH", last_high, last_low
    elif h2 < h1 and l2 < l1:
        return "BEARISH", last_high, last_low
    return "RANGING", last_high, last_low


# ─── SIGNAL DETECTION ──────────────────────────────────────────────────────────
def detect(df1h, df4h, symbol):
    df1h = df1h.copy()
    df1h['atr'] = calc_atr(df1h)
    df1h['rsi'] = calc_rsi(df1h['close'])

    structure, last_4h_high, last_4h_low = get_structure(df4h)
    if structure == "RANGING" or last_4h_high is None:
        return None

    c    = df1h.iloc[-1]
    atr  = c['atr']
    rsi  = c['rsi']
    price = c['close']

    h1_highs, h1_lows = get_pivots(df1h, left=3, right=3)
    if len(h1_highs) < 2 or len(h1_lows) < 2:
        return None

    # ── LONG: Bullish structure + pullback to HL + 1H break up ──
    if structure == "BULLISH":
        pullback_zone = last_4h_low * 1.04
        if price > pullback_zone:
            return None
        if not (35 <= rsi <= 68):
            return None
        recent_1h_high = h1_highs[-1]
        if price < recent_1h_high * 0.998:
            return None
        entry = round(recent_1h_high * 1.001, 6)
        stop  = round(last_4h_low * 0.997 - atr * 0.3, 6)
        risk  = entry - stop
        if risk <= 0: return None
        tp = round(last_4h_high, 6)
        if (tp - entry) < risk * RR_MIN:
            tp = round(entry + risk * RR_MIN, 6)
        rr = round((tp - entry) / risk, 2)
        if rr < RR_MIN: return None
        return {
            "pair": f"{symbol}/USDT", "direction": "LONG",
            "order": "LIMIT BUY",
            "entry": entry, "stop": stop, "tp": tp, "rr": rr,
            "rsi": round(rsi, 1),
            "structure": "BULLISH — HH + HL on 4H",
            "reason": (
                f"4H chart making Higher Highs & Higher Lows (uptrend confirmed).\n"
                f"  Price pulled back to HL area ({round(last_4h_low, 4)}).\n"
                f"  1H broke above swing high ({round(recent_1h_high, 4)}) — entry trigger."
            ),
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        }

    # ── SHORT: Bearish structure + pullback to LH + 1H break down ──
    elif structure == "BEARISH":
        pullback_zone = last_4h_high * 0.96
        if price < pullback_zone:
            return None
        if not (32 <= rsi <= 65):
            return None
        recent_1h_low = h1_lows[-1]
        if price > recent_1h_low * 1.002:
            return None
        entry = round(recent_1h_low * 0.999, 6)
        stop  = round(last_4h_high * 1.003 + atr * 0.3, 6)
        risk  = stop - entry
        if risk <= 0: return None
        tp = round(last_4h_low, 6)
        if (entry - tp) < risk * RR_MIN:
            tp = round(entry - risk * RR_MIN, 6)
        rr = round((entry - tp) / risk, 2)
        if rr < RR_MIN: return None
        return {
            "pair": f"{symbol}/USDT", "direction": "SHORT",
            "order": "LIMIT SELL",
            "entry": entry, "stop": stop, "tp": tp, "rr": rr,
            "rsi": round(rsi, 1),
            "structure": "BEARISH — LH + LL on 4H",
            "reason": (
                f"4H chart making Lower Highs & Lower Lows (downtrend confirmed).\n"
                f"  Price pulled back to LH area ({round(last_4h_high, 4)}).\n"
                f"  1H broke below swing low ({round(recent_1h_low, 4)}) — entry trigger."
            ),
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        }

    return None


# ─── EMAIL ─────────────────────────────────────────────────────────────────────
def format_signal(s):
    arrow = "📈" if s['direction'] == 'LONG' else "📉"
    return f"""
╔═══════════════════════════════════════════╗
  {arrow}  {s['pair']}  —  {s['direction']}
╚═══════════════════════════════════════════╝

  Order       :  {s['order']}
  Entry       :  {s['entry']}
  Stop Loss   :  {s['stop']}
  Take Profit :  {s['tp']}
  R : R       :  1 : {s['rr']}

  4H Structure : {s['structure']}
  1H RSI       : {s['rsi']}

  WHY THIS TRADE:
  {s['reason']}

  ─────────────────────────────────────────
  HOW TO PLACE:
  1. Open Bybit or Binance
  2. Search {s['pair']}
  3. Place {s['order']} at {s['entry']}
  4. Stop Loss   → {s['stop']}
  5. Take Profit → {s['tp']}
  Order fills automatically when price hits entry.

  ⏰ {s['time']}
  ─────────────────────────────────────────
  Max 1-2% risk per trade.
"""

def send_email(body, subject):
    try:
        msg = MIMEMultipart()
        msg['From'], msg['To'], msg['Subject'] = GMAIL_USER, TO_EMAIL, subject
        msg.attach(MIMEText(body, 'plain'))
        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as s:
            s.login(GMAIL_USER, GMAIL_PASS)
            s.sendmail(GMAIL_USER, TO_EMAIL, msg.as_string())
        print(f"  ✅ Email sent → {TO_EMAIL}")
    except Exception as e:
        print(f"  ❌ Email failed: {e}")


# ─── MAIN ──────────────────────────────────────────────────────────────────────
def run():
    now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    print(f"\n{'═'*52}")
    print(f"  📡 Structure Break Scanner | {now}")
    print(f"  4H structure → 1H entry | HH/HL + LH/LL")
    print(f"{'═'*52}\n")

    signals = []

    for symbol in PAIRS:
        print(f"  Scanning {symbol}...", end=" ", flush=True)

        # Fetch 1H data and resample to 4H
        df1h = fetch(symbol, "histohour", limit=300)
        time.sleep(0.5)

        if df1h is None or len(df1h) < 60:
            print("no data")
            continue

        df4h = resample_4h(df1h)

        if len(df4h) < 20:
            print("not enough 4H candles")
            continue

        signal = detect(df1h, df4h, symbol)
        if signal:
            signals.append(signal)
            print(f"✅ {signal['direction']} | R:R 1:{signal['rr']} | RSI {signal['rsi']}")
        else:
            struct, _, _ = get_structure(df4h)
            print(f"⬜ no setup ({struct})")

    print(f"\n{'─'*52}")

    if not signals:
        print("  No valid setups right now.\n")
        return {"status": "no_setup", "signals": []}
        send_email(
            f"Scan ran at {now}\n\nNo valid structure break setups found across {len(PAIRS)} pairs.\n\nRun again later when structure is clearer.",
            f"📊 No Setup | {now}"
        )
        return

    best = max(signals, key=lambda x: x['rr'])
    body = format_signal(best)
    subj = f"🚨 {best['pair']} {best['direction']} | Entry: {best['entry']} | R:R 1:{best['rr']}"

    print("\n  📡 BEST SIGNAL:")
    print(body)

    if len(signals) > 1:
        print(f"  Other setups ({len(signals)-1}):")
        for s in signals:
            if s != best:
                print(f"  → {s['pair']} {s['direction']} | Entry: {s['entry']} | R:R 1:{s['rr']}")

    send_email(body, subj)
    return {"status": "ok", "signals": signals}


if __name__ == "__main__":
    run()