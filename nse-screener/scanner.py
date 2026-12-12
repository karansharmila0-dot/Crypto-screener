
import json
import time
import requests
import pandas as pd
import yfinance as yf

from io import StringIO
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed

IST = ZoneInfo("Asia/Kolkata")

LOOKBACK_DAYS = 30
MIN_MOVEMENT = 6.0
MIN_PRICE = 250.0
MIN_PREVIOUS_VOLUME = 100_000
MIN_CURRENT_VOLUME = 500_000
CANDLE_TIME = "15:15"
MAX_WORKERS = 4

NSE_URLS = [
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
]


def get_nse_symbols():
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/csv,*/*"
    }

    for url in NSE_URLS:
        try:
            response = requests.get(
                url, headers=headers, timeout=30
            )
            response.raise_for_status()

            df = pd.read_csv(StringIO(response.text))
            df.columns = df.columns.str.strip().str.upper()

            symbols = (
                df["SYMBOL"]
                .dropna()
                .astype(str)
                .str.strip()
                .unique()
                .tolist()
            )

            if symbols:
                print(f"Loaded {len(symbols)} NSE stocks")
                return symbols

        except Exception as error:
            print("NSE list error:", error)

    raise RuntimeError("Unable to download NSE stock list")


def scan_stock(symbol):
    try:
        data = yf.download(
            symbol + ".NS",
            period="60d",
            interval="15m",
            auto_adjust=False,
            progress=False,
            threads=False
        )

        if data.empty:
            return []

        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)

        if data.index.tz is None:
            data.index = data.index.tz_localize(IST)

        data.index = data.index.tz_convert(IST)

        data = data[
            (data.index.time >= datetime.strptime(
                "09:15", "%H:%M"
            ).time())
            &
            (data.index.time < datetime.strptime(
                "15:30", "%H:%M"
            ).time())
        ].copy()

        if data.empty:
            return []

        data["Volume"] = pd.to_numeric(
            data["Volume"], errors="coerce"
        ).fillna(0)

        cutoff = (
            datetime.now(IST).date()
            - timedelta(days=LOOKBACK_DAYS)
        )

        daily_groups = []

        for day, group in data.groupby(data.index.date):
            group = group.sort_index()
            daily_groups.append((day, group))

        matches = []

        for i, (day, group) in enumerate(daily_groups):

            if day < cutoff:
                continue

            # Require a complete 25-candle trading session
            if len(group) < 25:
                continue

            # Previous actual trading session
            if i == 0:
                continue

            previous_day, previous_group = daily_groups[i - 1]

            previous_volume = int(
                previous_group["Volume"].sum()
            )

            current_volume = int(
                group["Volume"].sum()
            )

            # Previous day volume condition
            if previous_volume < MIN_PREVIOUS_VOLUME:
                continue

            # Current day volume condition
            if current_volume < MIN_CURRENT_VOLUME:
                continue

            # First candle open = daily opening price
            daily_open = float(group.iloc[0]["Open"])

            if daily_open <= MIN_PRICE:
                continue

            day_high = float(group["High"].max())

            movement = (
                (day_high - daily_open) / daily_open
            ) * 100

            if movement < MIN_MOVEMENT:
                continue

            # 3:15 PM to 3:30 PM candle
            target = group[
                group.index.strftime("%H:%M") == CANDLE_TIME
            ]

            if target.empty:
                continue

            candle = target.iloc[-1]
            candle_high = float(candle["High"])

            # 3:15 candle must equal the day's highest high
            if abs(candle_high - day_high) > 0.01:
                continue

            matches.append({
                "date": str(day),
                "symbol": symbol,
                "open": round(daily_open, 2),
                "day_high": round(day_high, 2),
                "movement": round(movement, 2),
                "candle_high": round(candle_high, 2),
                "previous_trading_day": str(previous_day),
                "previous_volume": previous_volume,
                "current_volume": current_volume
            })

        return matches

    except Exception as error:
        print(f"Error scanning {symbol}: {error}")
        return []


def main():
    print("Starting updated NSE scanner...")

    symbols = get_nse_symbols()
    results = []
    completed = 0

    with ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = {
            executor.submit(scan_stock, symbol): symbol
            for symbol in symbols
        }

        for future in as_completed(futures):
            completed += 1

            try:
                matches = future.result()
                results.extend(matches)

                if matches:
                    print(
                        futures[future],
                        "MATCH:",
                        len(matches)
                    )

            except Exception as error:
                print("Worker error:", error)

            if completed % 50 == 0:
                print(
                    f"Progress: {completed}/{len(symbols)}"
                )

            time.sleep(0.02)

    results.sort(
        key=lambda x: (x["date"], x["symbol"]),
        reverse=True
    )

    output = {
        "updated_at": datetime.now(IST).isoformat(),
        "lookback_days": LOOKBACK_DAYS,
        "total_matches": len(results),
        "conditions": {
            "minimum_movement_percent": MIN_MOVEMENT,
            "minimum_opening_price": MIN_PRICE,
            "minimum_previous_day_volume": MIN_PREVIOUS_VOLUME,
            "minimum_current_day_volume": MIN_CURRENT_VOLUME,
            "required_candle": "15:15-15:30"
        },
        "results": results
    }

    with open(
        "nse-screener/results.json",
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(output, file, indent=2)

    print("Scanner completed.")
    print("Total matches:", len(results))


if __name__ == "__main__":
    main()
