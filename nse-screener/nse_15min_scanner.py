
import yfinance as yf
import pandas as pd
import requests
import json
import time
import os
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "results.json"

BATCH_SIZE = 30
MAX_RETRIES = 2

def save_results(results, scanned, failed, total):
    data = {
        "updated": datetime.now().isoformat(),
        "scanned": scanned,
        "failed": failed,
        "total": total,
        "results": sorted(
            results,
            key=lambda x: (x["date"], x["symbol"]),
            reverse=True
        ),
        "coverage_days": 60,
        "note": "Yahoo Finance intraday history is limited to approximately 60 calendar days."
    }

    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(temp, OUTPUT)

def get_symbols():
    url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/csv,*/*"
    }

    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()

    df = pd.read_csv(pd.io.common.BytesIO(response.content))

    return sorted(set(
        str(x).strip() + ".NS"
        for x in df["SYMBOL"].dropna()
        if str(x).strip()
    ))

def extract_stock(data, symbol):
    if data is None or data.empty:
        return pd.DataFrame()

    if isinstance(data.columns, pd.MultiIndex):
        for level in range(data.columns.nlevels):
            values = data.columns.get_level_values(level)
            matches = [
                x for x in values
                if str(x).upper() == symbol.upper()
            ]

            if matches:
                try:
                    return data.xs(
                        matches[0],
                        axis=1,
                        level=level
                    )
                except Exception:
                    pass

        return pd.DataFrame()

    return data.copy()

def clean_daily(df):
    if df.empty:
        return df

    df = df.copy()
    idx = pd.to_datetime(df.index)

    if idx.tz is not None:
        idx = idx.tz_convert("Asia/Kolkata").tz_localize(None)

    df.index = idx.date
    return df.sort_index()

def clean_intraday(df):
    if df.empty:
        return df

    df = df.copy()
    idx = pd.to_datetime(df.index)

    if idx.tz is not None:
        idx = idx.tz_convert("Asia/Kolkata")

    df.index = idx
    return df.sort_index()

def download_batch(batch):
    for attempt in range(MAX_RETRIES + 1):
        try:
            intraday = yf.download(
                tickers=batch,
                period="60d",
                interval="15m",
                group_by="ticker",
                auto_adjust=False,
                progress=False,
                threads=True,
                timeout=60
            )

            daily = yf.download(
                tickers=batch,
                period="1y",
                interval="1d",
                group_by="ticker",
                auto_adjust=False,
                progress=False,
                threads=True,
                timeout=60
            )

            return intraday, daily

        except Exception as error:
            print("Download attempt", attempt + 1, "failed:", error)
            time.sleep(3 * (attempt + 1))

    return None, None

def scan_stock(symbol, intraday_data, daily_data):
    intraday = extract_stock(intraday_data, symbol)
    daily = extract_stock(daily_data, symbol)

    if intraday.empty or daily.empty:
        return None, "Missing data"

    required = ["Open", "High", "Low", "Close", "Volume"]

    if any(x not in daily.columns for x in required):
        return None, "Daily columns missing"

    if any(x not in intraday.columns for x in required[:4]):
        return None, "Intraday columns missing"

    daily = clean_daily(daily)
    intraday = clean_intraday(intraday)

    daily = daily.dropna(subset=required)
    intraday = intraday.dropna(subset=required[:4])

    if len(daily) < 2 or intraday.empty:
        return None, "Insufficient candles"

    daily_dates = sorted(daily.index)
    latest_date = daily_dates[-1]

    intraday["session_date"] = [
        x.date() for x in intraday.index
    ]

    matches = []

    for session in sorted(set(intraday["session_date"])):

        previous_rows = daily[
            [x < session for x in daily.index]
        ]

        if previous_rows.empty:
            continue

        previous = previous_rows.iloc[-1]

        previous_close = float(previous["Close"])
        previous_high = float(previous["High"])
        previous_volume = float(previous["Volume"])

        if previous_close <= 200:
            continue

        if previous_volume <= 100000:
            continue

        candles = intraday[
            (intraday["session_date"] == session) &
            (intraday.index.hour == 9) &
            (intraday.index.minute == 15)
        ]

        if candles.empty:
            continue

        candle = candles.iloc[0]

        o = float(candle["Open"])
        h = float(candle["High"])
        l = float(candle["Low"])
        c = float(candle["Close"])

        if c <= o:
            continue

        if not all(
            value > previous_high
            for value in (o, h, l, c)
        ):
            continue

        if session not in daily_dates:
            continue

        age = sum(
            1 for day in daily_dates
            if day > session
        )

        matches.append({
            "symbol": symbol.replace(".NS", ""),
            "price": round(previous_close, 2),
            "date": str(session),
            "lookback_day": age
        })

    return matches, None

def main():
    print("Downloading NSE stock list...")

    symbols = get_symbols()
    total = len(symbols)

    print("Total NSE symbols:", total)

    results = []
    scanned = 0
    failed = 0

    save_results(results, scanned, failed, total)

    batches = [
        symbols[i:i + BATCH_SIZE]
        for i in range(0, total, BATCH_SIZE)
    ]

    for number, batch in enumerate(batches, 1):

        print(
            "\nBATCH", number, "/", len(batches),
            "| Stocks:", len(batch)
        )

        intraday, daily = download_batch(batch)

        if intraday is None or daily is None:
            failed += len(batch)
            save_results(results, scanned, failed, total)
            continue

        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = [
                executor.submit(
                    scan_stock,
                    symbol,
                    intraday,
                    daily
                )
                for symbol in batch
            ]

            for future in futures:
                try:
                    matches, error = future.result()

                    if error:
                        failed += 1
                    else:
                        scanned += 1
                        results.extend(matches)

                except Exception as error:
                    failed += 1
                    print("Stock processing error:", error)

        save_results(results, scanned, failed, total)

        print(
            "PROGRESS:", min(number * BATCH_SIZE, total),
            "/", total,
            "| Scanned:", scanned,
            "| Failed:", failed,
            "| Found:", len(results)
        )

        time.sleep(1)

    save_results(results, scanned, failed, total)

    print("\n========== SCAN COMPLETE ==========")
    print("Total:", total)
    print("Scanned:", scanned)
    print("Failed:", failed)
    print("Results:", len(results))
    print("Saved:", OUTPUT)

if __name__ == "__main__":
    main()
