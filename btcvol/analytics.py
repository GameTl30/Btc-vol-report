"""Pure calculations. Vols are decimals (0.55 = 55%) unless noted."""
import math
from bisect import bisect_left

YEAR_MS = 365 * 86400_000


def log_returns(closes):
    return [math.log(b / a) for a, b in zip(closes, closes[1:])]


def realized_vol(closes, n):
    """Annualised (365d) stdev of the last n daily log returns."""
    r = log_returns(closes[-(n + 1):])
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1) * 365)


def rolling_rv(closes, n):
    """RV for each index i (using closes up to i), None until enough data."""
    return [realized_vol(closes[:i + 1], n) if i >= n else None for i in range(len(closes))]


def pct_rank(values, x):
    """% of values strictly below x."""
    return 100 * sum(v < x for v in values) / len(values)


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_delta(S, K, T, iv, typ):
    d1 = (math.log(S / K) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
    return norm_cdf(d1) if typ == "C" else norm_cdf(d1) - 1


def sd_distance(S, K, vol, T):
    """How many SDs (lognormal, horizon T years) strike K is from spot S."""
    return abs(math.log(K / S)) / (vol * math.sqrt(T))


def expiries(options, now_ms):
    """{expiry: [options with T, delta]} sorted, excluding expired."""
    out = {}
    for o in options:
        T = (o["expiry"] - now_ms) / YEAR_MS
        if T <= 0:
            continue
        o = dict(o, T=T, delta=bs_delta(o["underlying"], o["strike"], T, o["iv"], o["type"]))
        out.setdefault(o["expiry"], []).append(o)
    return dict(sorted(out.items()))


def atm_iv(chain):
    """IV at the forward: linear interpolation on OTM options around underlying."""
    F = chain[0]["underlying"]
    otm = sorted((o for o in chain if (o["type"] == "C") == (o["strike"] >= F)),
                 key=lambda o: o["strike"])
    ks = [o["strike"] for o in otm]
    i = bisect_left(ks, F)
    if i == 0 or i == len(ks):
        return otm[min(i, len(ks) - 1)]["iv"]
    a, b = otm[i - 1], otm[i]
    w = (F - a["strike"]) / (b["strike"] - a["strike"])
    return a["iv"] + w * (b["iv"] - a["iv"])


def iv_at_delta(chain, typ, target):
    """Interpolate IV at a given delta (e.g. P, -0.25) using OTM options of that type."""
    F = chain[0]["underlying"]
    pts = sorted(((o["delta"], o["iv"]) for o in chain if o["type"] == typ
                  and ((typ == "C") == (o["strike"] >= F))))
    ds = [d for d, _ in pts]
    i = bisect_left(ds, target)
    if i == 0 or i == len(pts):
        return None  # target outside listed range
    (d0, v0), (d1, v1) = pts[i - 1], pts[i]
    return v0 + (target - d0) / (d1 - d0) * (v1 - v0)


def skew_25d(chain):
    p, c = iv_at_delta(chain, "P", -0.25), iv_at_delta(chain, "C", 0.25)
    return None if p is None or c is None else p - c


def closest_delta(chain, typ, target):
    xs = [o for o in chain if o["type"] == typ and o["mark_usd"] > 0]
    return min(xs, key=lambda o: abs(o["delta"] - target)) if xs else None


def forward_vols(term):
    """term: [(expiry_ms, T, atm_iv)] -> [(start_ms, end_ms, fwd_vol)] between consecutive expiries."""
    out = []
    for (e0, t0, v0), (e1, t1, v1) in zip(term, term[1:]):
        var = (v1 * v1 * t1 - v0 * v0 * t0) / (t1 - t0)
        out.append((e0, e1, math.sqrt(var) if var > 0 else float("nan")))
    return out


def pivots(candles, k=2):
    """Fractal swing highs / lows: bar extreme vs k bars on each side."""
    hi, lo = [], []
    for i in range(k, len(candles) - k):
        win = candles[i - k:i + k + 1]
        if candles[i]["high"] == max(c["high"] for c in win):
            hi.append(candles[i]["high"])
        if candles[i]["low"] == min(c["low"] for c in win):
            lo.append(candles[i]["low"])
    return hi, lo


def support_resistance(candles, spot):
    hi, lo = pivots(candles)
    levels = hi + lo
    sup = max((x for x in levels if x < spot), default=None)
    res = min((x for x in levels if x > spot), default=None)
    return sup, res
