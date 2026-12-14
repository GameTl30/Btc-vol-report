import math
import unittest

from btcvol import analytics as A
from btcvol.sources import expiry_ms, parse_bybit_klines, parse_bybit_options


class Core(unittest.TestCase):
    def test_bs_delta_atm(self):
        # ATM, T=1, vol=0.5: d1 = 0.25 -> N(0.25)=0.5987
        self.assertAlmostEqual(A.bs_delta(100, 100, 1, 0.5, "C"), 0.5987, 4)
        self.assertAlmostEqual(A.bs_delta(100, 100, 1, 0.5, "P"), 0.5987 - 1, 4)

    def test_realized_vol_constant_returns_zero(self):
        closes = [100 * math.exp(0.01 * i) for i in range(10)]
        self.assertAlmostEqual(A.realized_vol(closes, 7), 0, 9)

    def test_forward_vol_flat(self):
        f = A.forward_vols([(1, 0.1, 0.5), (2, 0.2, 0.5)])
        self.assertAlmostEqual(f[0][2], 0.5)

    def test_forward_vol_event(self):
        # 0.6 total to T=0.2 with 0.5 to T=0.1 -> fwd = sqrt((0.36*0.2-0.25*0.1)/0.1)
        self.assertAlmostEqual(A.forward_vols([(1, .1, .5), (2, .2, .6)])[0][2], math.sqrt(0.47))

    def test_sd_distance(self):
        self.assertAlmostEqual(A.sd_distance(100, 100 * math.exp(-0.1), 0.5, 0.04), 1.0)

    def test_pct_rank(self):
        self.assertEqual(A.pct_rank([1, 2, 3, 4], 3), 50)

    def test_expiry(self):
        self.assertEqual(expiry_ms("27DEC24"), 1735286400000)  # 2024-12-27 08:00 UTC

    def test_bybit_parsing(self):
        opts = parse_bybit_options([
            {"symbol": "BTC-27DEC24-100000-C-USDT", "markIv": "0.55", "markPrice": "1234.5",
             "underlyingPrice": "98000"},
            {"symbol": "BTC-27DEC24-90000-P", "markIv": "0", "markPrice": "0", "underlyingPrice": "98000"}])
        self.assertEqual(opts, [dict(expiry=1735286400000, strike=100000.0, type="C", iv=0.55,
                                     mark_usd=1234.5, underlying=98000.0)])
        k = parse_bybit_klines([["2", "1", "2", "0.5", "1.5", "10", "15"],
                                ["1", "1", "1", "1", "1", "1", "1"]])
        self.assertEqual([c["ts"] for c in k], [1, 2])
        self.assertEqual(k[1]["volume_usd"], 15.0)

    def test_support_resistance(self):
        c = [dict(high=h, low=h - 1) for h in [5, 6, 9, 6, 5, 4, 3, 4, 5, 6, 7]]
        self.assertEqual(A.support_resistance(c, 5.5), (2, 9))


if __name__ == "__main__":
    unittest.main()
