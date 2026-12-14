"""Data fetchers. All free/public endpoints, stdlib only.

Normalised shapes:
  candles: list of dict(ts[ms, open time], open, high, low, close, volume_usd), oldest first
  options: list of dict(expiry[ms], strike, type 'C'|'P', iv[decimal], mark_usd, underlying)
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone

BYBIT = "https://api.bybit.com/v5/market"
DERIBIT = "https://www.deribit.com/api/v2/public"
BINANCE = "https://data-api.binance.vision/api/v3"
FRED = "https://api.stlouisfed.org/fred"

MONTHS = {m: i for i, m in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}


def get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "btc-vol-report"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def expiry_ms(code):
    """'27DEC24' -> 08:00 UTC that day (Bybit & Deribit settle at 08:00 UTC)."""
    d, m, y = int(code[:-5]), MONTHS[code[-5:-2]], 2000 + int(code[-2:])
    return int(datetime(y, m, d, 8, tzinfo=timezone.utc).timestamp() * 1000)


# ---------- Bybit ----------
def bybit(path, **params):
    j = get(f"{BYBIT}/{path}", params)
    if j.get("retCode") != 0:
        raise RuntimeError(f"Bybit {path}: {j.get('retMsg')}")
    return j["result"]


def parse_bybit_klines(rows):
    # Bybit: newest first, [start, open, high, low, close, volume, turnover]
    return [dict(ts=int(r[0]), open=float(r[1]), high=float(r[2]), low=float(r[3]),
                 close=float(r[4]), volume_usd=float(r[6])) for r in reversed(rows)]


def bybit_candles(interval, limit):
    return parse_bybit_klines(bybit("kline", category="spot", symbol="BTCUSDT",
                                    interval=interval, limit=limit)["list"])


def parse_bybit_options(rows):
    out = []
    for r in rows:
        p = r["symbol"].split("-")  # BTC-27DEC24-100000-C[-USDT]
        iv, mark = float(r.get("markIv") or 0), float(r.get("markPrice") or 0)
        if iv <= 0:
            continue
        out.append(dict(expiry=expiry_ms(p[1]), strike=float(p[2]), type=p[3],
                        iv=iv, mark_usd=mark, underlying=float(r["underlyingPrice"])))
    return out


def bybit_options():
    return parse_bybit_options(bybit("tickers", category="option", baseCoin="BTC")["list"])


def bybit_funding_24h():
    """Funding rates (decimal, per interval) settled in the last 24h of BTCUSDT perp."""
    rows = bybit("funding/history", category="linear", symbol="BTCUSDT", limit=10)["list"]
    cutoff = (time.time() - 86400) * 1000
    return [float(r["fundingRate"]) for r in rows if int(r["fundingRateTimestamp"]) >= cutoff]


# ---------- Binance spot (fallback for price/volume) ----------
def binance_candles(interval, limit):
    iv = {"D": "1d", "240": "4h", "60": "1h"}[interval]
    rows = get(f"{BINANCE}/klines", dict(symbol="BTCUSDT", interval=iv, limit=limit))
    return [dict(ts=int(r[0]), open=float(r[1]), high=float(r[2]), low=float(r[3]),
                 close=float(r[4]), volume_usd=float(r[7])) for r in rows]


# ---------- Deribit ----------
def deribit(method, **params):
    return get(f"{DERIBIT}/{method}", params)["result"]


def dvol_daily(days=400):
    """[(ts_ms, close)] daily DVOL, oldest first."""
    end = int(time.time() * 1000)
    start = end - days * 86400_000
    out = {}
    while True:
        r = deribit("get_volatility_index_data", currency="BTC", resolution="1D",
                    start_timestamp=start, end_timestamp=end)
        for ts, _o, _h, _l, c in r["data"]:
            out[ts] = c
        cont = r.get("continuation")
        if not cont or cont <= start:
            break
        end = cont
    return sorted(out.items())


def dvol_hourly(hours=24):
    end = int(time.time() * 1000)
    r = deribit("get_volatility_index_data", currency="BTC", resolution="3600",
                start_timestamp=end - hours * 3600_000, end_timestamp=end)
    return [(d[0], d[4]) for d in r["data"]]


def deribit_options():
    out = []
    for r in deribit("get_book_summary_by_currency", currency="BTC", kind="option"):
        p = r["instrument_name"].split("-")
        if not r.get("mark_iv"):
            continue
        u = r["underlying_price"]
        out.append(dict(expiry=expiry_ms(p[1]), strike=float(p[2]), type=p[3],
                        iv=r["mark_iv"] / 100, mark_usd=r["mark_price"] * u, underlying=u))
    return out


def deribit_funding_24h():
    end = int(time.time() * 1000)
    rows = deribit("get_funding_rate_history", instrument_name="BTC-PERPETUAL",
                   start_timestamp=end - 86400_000, end_timestamp=end)
    return [r["interest_8h"] for r in rows]


# ---------- FRED (free key) ----------
RELEASES = {10: "CPI", 46: "PPI", 50: "Non-Farm Payrolls", 54: "PCE", 53: "GDP"}


def fred_release_dates(days_ahead=8):
    """[(date, name)] upcoming. Needs free FRED_API_KEY; returns None if unset."""
    key = os.environ.get("FRED_API_KEY")
    if not key:
        return None
    today = date.today()
    out = []
    for rid, name in RELEASES.items():
        r = get(f"{FRED}/release/dates", dict(
            release_id=rid, api_key=key, file_type="json", realtime_start=today.isoformat(),
            include_release_dates_with_no_data="true", sort_order="asc", limit=5))
        for d in r.get("release_dates", []):
            dd = date.fromisoformat(d["date"])
            if (dd - today).days <= days_ahead:
                out.append((dd, name))
    return sorted(out)


def load(source):
    """Everything the report needs. source: 'bybit' or 'deribit' (deribit chain + Binance spot)."""
    if source == "bybit":
        candles, options, funding = bybit_candles, bybit_options, bybit_funding_24h
    else:
        candles, options, funding = binance_candles, deribit_options, deribit_funding_24h
    return dict(
        source=source,
        daily=candles("D", 400),
        h4=candles("240", 180),
        h1=candles("60", 50),
        options=options(),
        funding=funding(),
        dvol=dvol_daily(),
        dvol_1h=dvol_hourly(),
        econ=fred_release_dates(),
        now_ms=int(time.time() * 1000),
    )
