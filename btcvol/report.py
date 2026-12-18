"""Compute metrics from loaded data and render the Thai report."""
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import analytics as A
from .liq import summarize

BKK, NY = ZoneInfo("Asia/Bangkok"), ZoneInfo("America/New_York")
TH_DAY = ["จันทร์", "อังคาร", "พุธ", "พฤหัส", "ศุกร์", "เสาร์", "อาทิตย์"]
TH_MON = "ม.ค. ก.พ. มี.ค. เม.ย. พ.ค. มิ.ย. ก.ค. ส.ค. ก.ย. ต.ค. พ.ย. ธ.ค.".split()


def bkk(ms):
    return datetime.fromtimestamp(ms / 1000, BKK)


def k(x):
    return f"{x / 1000:.1f}K"


def thdate(dt):
    return f"{dt.day} {TH_MON[dt.month - 1]}"


def when(dt):
    return f"{TH_DAY[dt.weekday()]} {thdate(dt)} {dt:%H:%M}"


def compute(d, qty=1.0):
    now = d["now_ms"]
    daily = d["daily"][:-1]  # drop today's unfinished candle
    closes = [c["close"] for c in daily]
    h1 = d["h1"][:-1]  # completed hours only
    m = dict(source=d["source"], now=bkk(now), qty=qty)

    # --- day range vs 1 SD
    last24, prev24 = h1[-24:], h1[-48:-24]
    m["spot"] = d["h1"][-1]["close"]
    m["lo"], m["hi"] = min(c["low"] for c in last24), max(c["high"] for c in last24)
    m["range_pct"] = (m["hi"] / m["lo"] - 1) * 100
    m["rv7"], m["rv30"] = A.realized_vol(closes, 7), A.realized_vol(closes, 30)
    m["sd_day_pct"] = m["rv7"] / math.sqrt(365) * 100
    vol_now, vol_prev = sum(c["volume_usd"] for c in last24), sum(c["volume_usd"] for c in prev24)
    m["vol_chg"] = (vol_now / vol_prev - 1) * 100
    m["liq"] = summarize(now)
    m["funding"] = sum(d["funding"]) / len(d["funding"]) if d["funding"] else None

    # --- RV vs DVOL (yearly)
    m["dvol"] = d["dvol_1h"][-1][1]
    year = [(ts, v) for ts, v in d["dvol"] if ts >= now - A.YEAR_MS]
    m["dvol_pct"] = A.pct_rank([v for _, v in year], m["dvol"])
    rv30 = dict(zip((c["ts"] for c in daily), A.rolling_rv(closes, 30)))
    spreads = [(ts, v - rv30[ts] * 100) for ts, v in year if rv30.get(ts)]
    m["spread"] = m["dvol"] - m["rv30"] * 100
    below = sum(s < m["spread"] for _, s in spreads)
    m["spread_rank_low"], m["spread_rank_high"] = below + 1, len(spreads) - below + 1
    m["spread_n"] = len(spreads)
    m["spread_max"] = max(spreads, key=lambda x: x[1])
    m["spread_min"] = min(spreads, key=lambda x: x[1])

    # --- smile / skew / term
    exps = A.expiries(d["options"], now)
    live = {e: ch for e, ch in exps.items() if ch[0]["T"] * 8760 > 2}
    near_e = next(iter(live))
    month_e = min(live, key=lambda e: abs(live[e][0]["T"] * 365 - 30))
    short_e = next(e for e in live if live[e][0]["T"] * 365 >= 1)
    near, month, short = live[near_e], live[month_e], live[short_e]
    m["near_exp"], m["month_exp"], m["short_exp"] = bkk(near_e), bkk(month_e), bkk(short_e)
    m["wing"] = A.closest_delta(near, "P", -0.02)
    m["skew_near"], m["skew_month"] = A.skew_25d(near), A.skew_25d(month)

    term = [(e, ch[0]["T"], A.atm_iv(ch)) for e, ch in live.items() if ch[0]["T"] * 365 <= 45]
    fwd = [f for f in A.forward_vols(term) if not math.isnan(f[2])]
    m["term"] = term
    m["fwd_max"] = max(fwd, key=lambda f: f[2]) if fwd else None

    # --- strike distance in SD (IV vs RV)
    rv_hi = max(m["rv7"], m["rv30"])
    m["rv_hi_name"] = "RV7" if m["rv7"] >= m["rv30"] else "RV30"
    m["sd_rows"] = []
    for typ, tgt in (("P", -0.15), ("C", 0.15)):
        o = A.closest_delta(short, typ, tgt)
        if o:
            S = o["underlying"]
            m["sd_rows"].append(dict(o=o, z_iv=A.sd_distance(S, o["strike"], o["iv"], o["T"]),
                                     z_rv=A.sd_distance(S, o["strike"], rv_hi, o["T"])))

    # --- tail scenario: worst daily return of the past year
    rets = A.log_returns(closes[-366:])
    worst = min(range(len(rets)), key=lambda i: rets[i])
    m["worst_ret"] = math.exp(rets[worst]) - 1
    m["worst_date"] = bkk(daily[-365 + worst]["ts"])
    w = m["wing"]
    m["scn_price"] = m["spot"] * (1 + m["worst_ret"])
    m["premium"] = w["mark_usd"] * qty
    m["scn_loss"] = max(w["strike"] - m["scn_price"], 0) * qty - m["premium"]

    # --- events
    m["sup"], m["res"] = A.support_resistance(d["h4"], m["spot"])
    m["dvol_24h_chg"] = m["dvol"] - d["dvol_1h"][0][1]
    m["price_24h_chg"] = (m["spot"] / h1[-24]["open"] - 1) * 100
    m["events"] = events(m["now"], d["econ"])
    if m["fwd_max"]:
        a, b = bkk(m["fwd_max"][0]), bkk(m["fwd_max"][1])
        m["fwd_events"] = [n for t, n in m["events"] if a <= t <= b]
    return m


def events(now, econ):
    out = []
    utc = now.astimezone(timezone.utc)
    monday = (utc + timedelta(days=(7 - utc.weekday()) % 7 or 7)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    out.append((monday.astimezone(BKK), "ปิดแท่ง Week"))
    d = now.astimezone(NY)
    while True:  # next US cash open (weekends skipped; US holidays NOT checked)
        op = d.replace(hour=9, minute=30, second=0, microsecond=0)
        if op > d and op.weekday() < 5:
            break
        d = (d + timedelta(days=1)).replace(hour=0, minute=0)
    out.append((op.astimezone(BKK), "หุ้นเมกาเปิด"))
    for day, name in econ or []:
        t = datetime(day.year, day.month, day.day, 8, 30, tzinfo=NY).astimezone(BKK)
        if t > now:
            out.append((t, name))
    return sorted(out)


def render(m):
    L = []
    quiet = m["range_pct"] < m["sd_day_pct"]
    wk = m["now"].weekday() >= 5
    day = "เสาร์–อาทิตย์" if wk else TH_DAY[m["now"].weekday()]
    L += ["อัปเดตเก็บเหรียญหน้ารถสิบล้อสักนิด วัยรุ่น",
          f"{day} BTC Vol {'หายหมด5555' if quiet else 'ยังมาเต็ม'} อัปเดตคนขาย Premium กันหน่อยครับผม", ""]

    L.append(f"📌 {'วีคเอนด์นี้' if wk else 'วันนี้'}{'เงียบแค่ไหน' if quiet else 'แกว่งแค่ไหน'}")
    cmp_ = "ทั้งที่" if quiet else "เทียบกับ"
    L.append(f"• 24 ชม. แกว่ง ~{m['range_pct']:.1f}% ({k(m['lo'])}–{k(m['hi'])}) "
             f"{cmp_}ช่วง 7 วันก่อน 1 SD ต่อวันอยู่ที่ราว {m['sd_day_pct']:.1f}% (จาก RV7)")
    f = m["funding"]
    flab = "N/A" if f is None else (f"{f * 100:+.4f}%/8h " +
                                    ("แบน" if abs(f) <= 0.0001 else "บวกแรง" if f > 0 else "ติดลบ"))
    q = m["liq"]
    if q is None:
        liq = "N/A (ต้องรัน python -m btcvol.liq เก็บไว้ หรือใช้ Coinglass ซึ่งเสียเงิน)"
    else:
        part = "" if q["hours"] >= 24 else f" (เก็บได้แค่ {q['hours']:.1f} ชม.)"
        tot = q["long_usd"] + q["short_usd"]
        liq = (f"${tot / 1e6:.1f}M เฉพาะ Bybit{part} [Long ${q['long_usd'] / 1e6:.1f}M / "
               f"Short ${q['short_usd'] / 1e6:.1f}M]")
    L += [f"• Liquidation 24 ชม. {liq}, Funding {flab}, Volume spot {m['vol_chg']:+.0f}% (24 ชม. vs 24 ชม.ก่อนหน้า)", ""]

    L.append("📌 RV vs DVOL")
    sp = m["spread"]
    rank = f"ต่ำเป็นอันดับ {m['spread_rank_low']}" if sp < 0 else f"สูงเป็นอันดับ {m['spread_rank_high']}"
    L.append(f"• DVOL {m['dvol']:.1f} สูงกว่า {m['dvol_pct']:.0f}% ของวันทั้งปี, RV7 {m['rv7'] * 100:.1f} / "
             f"RV30 {m['rv30'] * 100:.1f} แปลว่า DVOL {'ต่ำ' if sp < 0 else 'สูง'}กว่า vol จริง(RV30) "
             f"{abs(sp):.1f} จุด {rank} จาก {m['spread_n']} วันของปี")
    (t1, s1), (t2, s2) = m["spread_max"], m["spread_min"]
    L += [f"• {thdate(bkk(t1))} ส่วนต่างเคยกว้างสุดที่ {s1:+.1f} / ต่ำสุด {thdate(bkk(t2))} ที่ {s2:+.1f}", ""]

    L.append("📌Vol Smile บอกอะไร")
    w = m["wing"]
    L.append(f"① ปีกแพงเมื่อวัดเป็น IV แต่ได้เงินนิดเดียว: Put {k(w['strike'])} (หมด {thdate(m['near_exp'])}) "
             f"IV ~{w['iv'] * 100:.0f}% แต่ราคาแค่ {w['mark_usd']:.2f} USDT")
    sn, sm = m["skew_near"], m["skew_month"]
    fmt = lambda s: "N/A" if s is None else f"{s * 100:+.1f}"
    L.append(f"② Skew 25Δ (Put−Call IV): สัญญาใกล้ ({thdate(m['near_exp'])}) {fmt(sn)} vs "
             f"สัญญา ~1 เดือน ({thdate(m['month_exp'])}) {fmt(sm)}"
             + (" → 1 เดือนยังจ่ายแพงเพื่อกันขาลง" if sm and sm > 0.02 and (sn is None or sn < sm) else ""))
    if m["fwd_max"]:
        a, b, v = m["fwd_max"]
        ivs = {e: iv for e, _, iv in m["term"]}
        ev = f" ช่วงนี้มี: {', '.join(m['fwd_events'])}" if m["fwd_events"] else ""
        L.append(f"③ ช่วงที่ตลาดตั้งราคาแพงสุด (forward vol) คือ {when(bkk(a))} ถึง {when(bkk(b))} "
                 f"~{v * 100:.0f}% (ATM IV {ivs[a] * 100:.0f}→{ivs[b] * 100:.0f}%){ev}")
    L.append("")

    L.append("📌 ถ้าจะ Short Call/Put ระวังอะไร")
    for r in m["sd_rows"]:
        o = r["o"]
        name = "Put" if o["type"] == "P" else "Call"
        L.append(f"• {name} {k(o['strike'])} หมด {thdate(m['short_exp'])} (IV {o['iv'] * 100:.0f}%): วัดด้วย IV ห่าง "
                 f"{r['z_iv']:.2f} SD แต่วัดด้วย {m['rv_hi_name']} ห่าง {r['z_rv']:.2f} SD")
    iv_lt_rv = any(r["z_rv"] < r["z_iv"] for r in m["sd_rows"])
    L.append("  → ตอนนี้ IV < RV ให้วัดด้วยตัวที่สูงกว่าเสมอ" if iv_lt_rv
             else "  → ตอนนี้ IV ≥ RV ระยะที่วัดด้วย IV คือตัวที่ระวังกว่า")
    loss = (f"จะเสีย ~${m['scn_loss']:,.0f}" if m["scn_loss"] > 0
            else "ยังไม่ถึง strike (แต่ไม่ได้แปลว่าปลอดภัย)")
    L += [f"• ได้ทีละนิด เสียทีละเยอะ: ขาย Put {k(w['strike'])} × {m['qty']:g} BTC ได้ ${m['premium']:,.2f} "
          f"แต่ถ้าร่วงเท่าวันที่แย่สุดของปี ({m['worst_ret'] * 100:.1f}% เมื่อ {thdate(m['worst_date'])}) "
          f"ไปที่ {k(m['scn_price'])} {loss}", ""]

    L.append("📌ตามต่อ")
    ev = [f"{n} {when(t)}" for t, n in m["events"]]
    if not any(n not in ("ปิดแท่ง Week", "หุ้นเมกาเปิด") for _, n in m["events"]):
        ev.append("ตัวเลขเศรษฐกิจ: ใส่ FRED_API_KEY (ฟรี) เพื่อดึงวัน CPI/PPI/NFP/PCE/GDP")
    sr = f"กราฟ 4H แนวรับ {k(m['sup'])}" if m["sup"] else "กราฟ 4H แนวรับ N/A"
    sr += f" แนวต้าน {k(m['res'])}" if m["res"] else " แนวต้าน N/A"
    ev.append(sr)
    ev.append(f"DVOL 24 ชม. {m['dvol_24h_chg']:+.1f} จุด ขณะราคา {m['price_24h_chg']:+.1f}% — "
              "ถ้า DVOL เด้งขึ้นเร็วทั้งที่ราคายังไม่ขยับ คือสัญญาณเตือน")
    L += [" / ".join(ev), ""]

    src = "Bybit" if m["source"] == "bybit" else "Deribit options + Binance spot"
    L += [f"ข้อมูล: {src}, DVOL จาก Deribit | ณ {m['now']:%Y-%m-%d %H:%M} (เวลาไทย)",
          "เพื่อการศึกษา ไม่ใช่คำแนะนำการลงทุน"]
    return "\n".join(L)
