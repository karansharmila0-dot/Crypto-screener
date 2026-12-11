
import streamlit as st
import pandas as pd
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from streamlit_autorefresh import st_autorefresh

# ---------------- SETTINGS ----------------

BASE_URL = "https://fapi.binance.com"
TIMEFRAME = "4h"
MIN_GREEN = 6
REFRESH_SECONDS = 60
MAX_WORKERS = 10

st.set_page_config(
    page_title="4H Crypto Screener",
    page_icon="🟢",
    layout="wide"
)

# Automatic refresh every 60 seconds
st_autorefresh(
    interval=REFRESH_SECONDS * 1000,
    key="crypto_refresh"
)

st.title("🟢 4H GREEN CANDLE SCREENER")
st.caption("Binance USDT-M Perpetual Futures | 6+ Continuous Green Candles")

# ---------------- GET SYMBOLS ----------------

@st.cache_data(ttl=3600)
def get_symbols():
    response = requests.get(
        f"{BASE_URL}/fapi/v1/exchangeInfo",
        timeout=20
    )
    response.raise_for_status()

    symbols = []

    for item in response.json()["symbols"]:
        if (
            item["quoteAsset"] == "USDT"
            and item["contractType"] == "PERPETUAL"
            and item["status"] == "TRADING"
        ):
            symbols.append(item["symbol"])

    return symbols

# ---------------- SCAN COIN ----------------

def scan_coin(symbol):

    try:
        response = requests.get(
            f"{BASE_URL}/fapi/v1/klines",
            params={
                "symbol": symbol,
                "interval": TIMEFRAME,
                "limit": 100
            },
            timeout=12
        )

        response.raise_for_status()
        candles = response.json()

        if len(candles) < MIN_GREEN + 1:
            return None

        # Last candle is currently forming.
        closed_candles = candles[:-1]
        live_candle = candles[-1]

        # Count all consecutive completed green candles
        streak = 0

        for candle in reversed(closed_candles):

            open_price = float(candle[1])
            close_price = float(candle[4])

            if close_price > open_price:
                streak += 1
            else:
                break

        # Minimum six completed green candles
        if streak < MIN_GREEN:
            return None

        # Monitor current running candle
        live_open = float(live_candle[1])
        live_price = float(live_candle[4])

        # Remove immediately if running candle turns red
        if live_price < live_open:
            return None

        if live_price > live_open:
            live_status = "🟢 LIVE GREEN"
        else:
            live_status = "⏳ WAITING"

        last_closed = closed_candles[-1]

        return {
            "Coin": symbol,
            "Completed Green Candles": streak,
            "Current Candle": live_status,
            "Live Open": live_open,
            "Live Price": live_price,
            "Last Closed Candle": pd.to_datetime(
                last_closed[6],
                unit="ms",
                utc=True
            )
        }

    except Exception:
        return None

# ---------------- DASHBOARD ----------------

st.info(
    "Rule: Minimum 6 completed consecutive green 4H candles. "
    "The current forming candle is monitored live."
)

col1, col2 = st.columns(2)

col1.metric("Timeframe", "4 Hours")
col2.metric("Minimum Green Candles", "6")

st.divider()

# ---------------- AUTOMATIC SCANNING ----------------

try:

    with st.spinner("Scanning Binance Futures market..."):

        symbols = get_symbols()
        results = []

        progress = st.progress(0)
        status = st.empty()

        with ThreadPoolExecutor(
            max_workers=MAX_WORKERS
        ) as executor:

            futures = {
                executor.submit(scan_coin, symbol): symbol
                for symbol in symbols
            }

            total = len(futures)

            for index, future in enumerate(as_completed(futures)):

                result = future.result()

                if result is not None:
                    results.append(result)

                progress.progress((index + 1) / total)

                status.write(
                    f"Scanning: {index + 1}/{total} coins"
                )

    st.divider()

    if results:

        df = pd.DataFrame(results)

        df = df.sort_values(
            "Completed Green Candles",
            ascending=False
        )

        a, b, c = st.columns(3)

        a.metric("Total Futures Coins", len(symbols))
        b.metric("Matching Coins", len(df))
        c.metric("Timeframe", "4H")

        st.success(
            f"{len(df)} coins match your strategy!"
        )

        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True
        )

        st.download_button(
            "📥 Download Scanner Results",
            data=df.to_csv(index=False),
            file_name="4h_crypto_signals.csv",
            mime="text/csv"
        )

    else:

        st.warning(
            "Currently no coins match your strategy."
        )

    st.caption(
        "Automatic refresh: Every 60 seconds | "
        "Market data only | No trade execution"
    )

except Exception as error:

    st.error(f"Scanner error: {error}")
