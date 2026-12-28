

import yfinance as yf
import pandas as pd
import requests
import json
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "results.json"

def get_symbols():
    url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(url, headers=headers, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(pd.io.common.BytesIO(r.content))
    return [
        str(s).strip() + ".NS"
        for s in df["SYMBOL"].dropna()
        if str(s).strip()
    ]

def get_frame(data, symbol):
    if data is None or data.empty:
        return pd.DataFrame()

    if isinstance(data.columns, pd.MultiIndex):
        for level in range(data.columns.nlevels):
            if symbol in data.columns.get_level_values(level):
                try:
                    return data.xs(symbol, axis=1, level=level)
                except Exception:
                    pass
        return pd.DataFrame()

    return data

def local_frame(df):
    if df.empty:
        return df
    df = df.copy()
    if df.index.tz is not None:
        df.index = df.index.tz_convert("Asia/Kolkata")
    df.index = df.index.date
    return df

def scan():
    symbols = get_symbols()
    print("NSE symbols:", len(symbols))

    results = []
    failed = 0
    scanned = 0

    # Yahoo Finance intraday history is limited to approximately 60 days.
    for start in range(0, len(symbols), 40):
        batch = symbols[start:start + 40]

        try:
            intraday = yf.download(
                batch,
                period="60d",
                interval="15m",
                group_by="ticker",
                auto_adjust=False,
                progress=False,
                threads=False
            )

            daily = yf.download(
                batch,
                period="1y",
                interval="1d",
                group_by="ticker",
                auto_adjust=False,
                progress=False,
                threads=False
            )

            for symbol in batch:
                try:
                    i = get_frame(intraday, symbol)
                    d = get_frame(daily, symbol)

                    if i.empty or d.empty:
                        failed += 1
                        continue

                    i = i.dropna(subset=["Open", "High", "Low", "Close"])
                    d = d.dropna(subset=["High", "Close", "Volume"])

                    if i.empty or len(d) < 2:
                        failed += 1
                        continue

                    if i.index.tz is not None:
                        i.index = i.index.tz_convert("Asia/Kolkata")

                    d = local_frame(d)
                    i["session_date"] = [x.date() for x in i.index]

                    daily_dates = sorted(d.index)
                    latest_date = max(i["session_date"])

                    for session in sorted(set(i["session_date"])):
                        if session not in daily_dates:
                            continue

                        pos = daily_dates.index(session)
                        if pos == 0:
                            continue

                        previous_date = daily_dates[pos - 1]
                        previous = d.loc[previous_date]

                        previous_close = float(previous["Close"])
                        previous_high = float(previous["High"])
                        previous_volume = float(previous["Volume"])

                        if previous_close <= 200 or previous_volume <= 100000:
                            continue

                        candles = i[i["session_date"] == session]
                        candles = candles[
                            (candles.index.hour == 9) &
                            (candles.index.minute == 15)
                        ]

                        if candles.empty:
                            continue

                        candle = candles.iloc[0]

                        o = float(candle["Open"])
                        h = float(candle["High"])
                        l = float(candle["Low"])
                        c = float(candle["Close"])

                        if not (c > o):
                            continue

                        if not all(
                            value > previous_high
                            for value in (o, h, l, c)
                        ):
                            continue

                        distance = len([
                            x for x in daily_dates
                            if session < x <= latest_date
                        ])

                        results.append({
                            "symbol": symbol.replace(".NS", ""),
                            "price": round(previous_close, 2),
                            "date": str(session),
                            "lookback_day": distance
                        })

                    scanned += 1

                except Exception as e:
                    failed += 1
                    print("Stock error:", symbol, str(e)[:100])

        except Exception as e:
            failed += len(batch)
            print("Batch error:", str(e)[:150])

        print("Progress:", min(start + len(batch), len(symbols)),
              "/", len(symbols))
        time.sleep(1)

    results.sort(key=lambda x: (x["date"], x["symbol"]), reverse=True)

    output = {
        "updated": datetime.now().isoformat(),
        "scanned": scanned,
        "failed": failed,
        "results": results,
        "note": "Yahoo 15-minute history does not reliably cover 90 trading days."
    }

    OUTPUT.write_text(
        json.dumps(output, indent=2),
        encoding="utf-8"
    )

    print("Saved:", OUTPUT)
    print("Matched:", len(results))
    print("Scanned:", scanned)
    print("Failed:", failed)

if __name__ == "__main__":
    scan()
