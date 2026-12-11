
import streamlit as st
import pandas as pd
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_URL = "https://fapi.binance.com"

st.set_page_config(
    page_title="Crypto Screener",
    page_icon="📊",
    layout="wide"
)

st.title("📊 BINANCE FUTURES SCREENER")
st.caption("Custom Crypto Scanner | Live Public Market Data")

@st.cache_data(ttl=60)
def get_symbols():
    url = f"{BASE_URL}/fapi/v1/exchangeInfo"
    response = requests.get(url, timeout=15)
    response.raise_for_status()

    return [
        s["symbol"]
        for s in response.json()["symbols"]
        if s["quoteAsset"] == "USDT"
        and s["contractType"] == "PERPETUAL"
        and s["status"] == "TRADING"
    ]

@st.cache_data(ttl=60)
def get_tickers():
    url = f"{BASE_URL}/fapi/v1/ticker/24hr"
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    return {x["symbol"]: x for x in response.json()}

def scan_coin(symbol, interval):
    try:
        url = f"{BASE_URL}/fapi/v1/klines"
        params = {
            "symbol": symbol,
            "interval": interval,
            "limit": 3
        }
        response = requests.get(url, params=params, timeout=12)
        response.raise_for_status()
        candles = response.json()

        # Last candle may still be forming.
        # Use the previous, fully closed candle.
        candle = candles[-2]

        open_price = float(candle[1])
        high = float(candle[2])
        low = float(candle[3])
        close = float(candle[4])
        volume = float(candle[5])

        candle_range = high - low
        body = abs(close - open_price)

        body_percent = (
            body / candle_range * 100
            if candle_range > 0 else 0
        )

        direction = (
            "BULLISH" if close > open_price
            else "BEARISH" if close < open_price
            else "DOJI"
        )

        return {
            "Coin": symbol,
            "Direction": direction,
            "Open": open_price,
            "High": high,
            "Low": low,
            "Close": close,
            "Body %": round(body_percent, 2),
            "Volume": volume,
        }

    except Exception:
        return None

st.sidebar.header("Scanner Settings")

interval = st.sidebar.selectbox(
    "Timeframe",
    ["1h", "15m", "30m", "4h", "1d"],
    index=0
)

coin_limit = st.sidebar.selectbox(
    "Coins to scan",
    [20, 30, 50, 100],
    index=1
)

if st.button("🔄 SCAN MARKET", type="primary"):
    try:
        with st.spinner("Connecting to Binance Futures..."):
            symbols = get_symbols()
            tickers = get_tickers()

            # Initially scan the most active coins.
            available = [
                s for s in symbols if s in tickers
            ]

            available.sort(
                key=lambda s: float(
                    tickers[s].get("quoteVolume", 0)
                ),
                reverse=True
            )

            selected = available[:coin_limit]

            results = []
            progress = st.progress(0)

            with ThreadPoolExecutor(max_workers=5) as pool:
                futures = {
                    pool.submit(scan_coin, symbol, interval): symbol
                    for symbol in selected
                }

                for i, future in enumerate(as_completed(futures)):
                    result = future.result()
                    if result:
                        result["24h Change %"] = round(
                            float(tickers[result["Coin"]]["priceChangePercent"]),
                            2
                        )
                        result["24h Quote Volume"] = round(
                            float(tickers[result["Coin"]]["quoteVolume"]),
                            2
                        )
                        results.append(result)

                    progress.progress((i + 1) / len(selected))

        if results:
            df = pd.DataFrame(results)
            df = df.sort_values("24h Quote Volume", ascending=False)

            st.success(f"Successfully scanned {len(df)} coins!")

            col1, col2, col3 = st.columns(3)
            col1.metric("Eligible USDT Perpetuals", len(symbols))
            col2.metric("Coins Scanned", len(df))
            col3.metric("Timeframe", interval)

            direction_filter = st.selectbox(
                "Filter candle direction",
                ["ALL", "BULLISH", "BEARISH", "DOJI"]
            )

            if direction_filter != "ALL":
                df = df[df["Direction"] == direction_filter]

            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True
            )

            st.caption(
                "Candle values use the last fully closed candle. "
                "This initial version scans the highest-volume coins."
            )
        else:
            st.warning("No candle data received. Try again later.")

    except Exception as e:
        st.error(f"Connection error: {e}")

st.info(
    "Next upgrade: Your custom candle-pattern conditions, "
    "automatic signals and advanced filters."
          )
