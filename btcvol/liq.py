"""Bybit BTCUSDT liquidations.

Bybit has no REST endpoint for past liquidations: the `allLiquidation` websocket
only pushes events live. So a 24h total needs this collector running non-stop:

    pip install websockets
    python -m btcvol.liq            # appends to data/liquidations.jsonl

Each (re)connect writes a {"start": ms} marker; coverage counts only from the
latest marker, because events during a disconnect are lost.
"""
import asyncio
import json
import os
import time

WS = "wss://stream.bybit.com/v5/public/linear"
PATH = os.environ.get("LIQ_FILE", "data/liquidations.jsonl")


def summarize(now_ms, path=PATH, window_ms=86400_000):
    """-> None if no file, else dict(hours covered, long_usd, short_usd) in the last 24h."""
    if not os.path.exists(path):
        return None
    start, long_usd, short_usd = None, 0.0, 0.0
    cutoff = now_ms - window_ms
    with open(path) as f:
        rows = [json.loads(line) for line in f if line.strip()]
    for r in rows:
        if "start" in r:
            start, long_usd, short_usd = r["start"], 0.0, 0.0  # gap before this: restart sums
        elif r["T"] >= cutoff:
            usd = float(r["v"]) * float(r["p"])
            if r["S"] == "Buy":  # Bybit: Buy = a long position was liquidated
                long_usd += usd
            else:
                short_usd += usd
    if start is None:
        return None
    return dict(hours=min(now_ms - start, window_ms) / 3600_000,
                long_usd=long_usd, short_usd=short_usd)


async def collect(path=PATH):
    import websockets  # only the collector needs it
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    while True:
        try:
            async with websockets.connect(WS, ping_interval=None) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": ["allLiquidation.BTCUSDT"]}))
                with open(path, "a") as f:
                    f.write(json.dumps({"start": int(time.time() * 1000)}) + "\n")
                    f.flush()
                    last_ping = time.time()
                    while True:
                        if time.time() - last_ping > 20:  # Bybit drops idle sockets
                            await ws.send('{"op":"ping"}')
                            last_ping = time.time()
                        try:
                            msg = json.loads(await asyncio.wait_for(ws.recv(), 20))
                        except asyncio.TimeoutError:
                            continue
                        for e in msg.get("data") or []:
                            f.write(json.dumps({k: e[k] for k in ("T", "S", "v", "p")}) + "\n")
                        f.flush()
        except Exception as ex:  # network drop -> reconnect (new start marker)
            print("reconnect:", ex)
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(collect())
