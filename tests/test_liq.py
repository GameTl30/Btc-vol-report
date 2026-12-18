import json
import os
import tempfile
import unittest

from btcvol.liq import summarize

H = 3600_000


class Liq(unittest.TestCase):
    def run_rows(self, rows, now):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(json.dumps(r) for r in rows))
        try:
            return summarize(now, f.name)
        finally:
            os.remove(f.name)

    def test_sums_last_24h_by_side(self):
        now = 100 * H
        s = self.run_rows([{"start": 50 * H},
                           {"T": 70 * H, "S": "Buy", "v": "1", "p": "50000"},   # >24h ago
                           {"T": 90 * H, "S": "Buy", "v": "2", "p": "50000"},
                           {"T": 95 * H, "S": "Sell", "v": "0.5", "p": "40000"}], now)
        self.assertEqual(s, dict(hours=24, long_usd=100000, short_usd=20000))

    def test_restart_limits_coverage(self):
        s = self.run_rows([{"start": 0}, {"T": 90 * H, "S": "Buy", "v": "1", "p": "1"},
                           {"start": 94 * H}, {"T": 95 * H, "S": "Buy", "v": "1", "p": "10"}], 100 * H)
        self.assertEqual(s, dict(hours=6, long_usd=10, short_usd=0))

    def test_no_file(self):
        self.assertIsNone(summarize(0, "/nonexistent.jsonl"))
