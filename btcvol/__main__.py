import argparse

from .report import compute, render
from .sources import load

p = argparse.ArgumentParser(description="BTC options vol report (Thai)")
p.add_argument("--source", choices=["bybit", "deribit"], default="bybit",
               help="bybit = Bybit spot/options/funding; deribit = Deribit options+funding, Binance spot")
p.add_argument("--qty", type=float, default=1.0, help="BTC size for the short-put tail example")
a = p.parse_args()
print(render(compute(load(a.source), a.qty)))
