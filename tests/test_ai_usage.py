"""Budget accounting, including concurrency and ambiguous paid attempts."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from marketing_web_analytics.ai.usage import BudgetExceeded, Rates, UsageLedger


class UsageTests(unittest.TestCase):
    def test_rate_units_and_missing_usage(self):
        rates = Rates(100, 500, 50)
        self.assertEqual(rates.cost(1_000_000, 1_000_000), 600_000_000)
        self.assertEqual(rates.cost(100, 10, 50), 12_500)
        self.assertIsNone(rates.cost(None, 10))
        with self.assertRaises(ValueError):
            rates.cost(10, 10, 11)

    def test_reservations_reconciliation_and_overshoot(self):
        with TemporaryDirectory() as directory:
            ledger = UsageLedger(Path(directory) / "usage.sqlite")
            first = ledger.reserve(60, monthly_limit=100, per_call_limit=70)
            with self.assertRaises(BudgetExceeded):
                ledger.reserve(50, monthly_limit=100, per_call_limit=70)
            ledger.settle(first, None)
            self.assertEqual(ledger.summary()["held_nanos"], 60)
            ledger.settle(first, 20)
            ledger.settle(first, 20)
            self.assertEqual(ledger.summary()["settled_nanos"], 20)
            with self.assertRaises(ValueError):
                ledger.settle(first, 0)
            second = ledger.reserve(70, monthly_limit=100, per_call_limit=70)
            ledger.settle(second, 85)
            self.assertEqual(ledger.summary()["committed_nanos"], 105)
            with self.assertRaises(BudgetExceeded):
                ledger.reserve(1, monthly_limit=100, per_call_limit=70)

    def test_atomic_concurrent_limit_and_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "usage.sqlite"
            ledger = UsageLedger(path)

            def attempt(_: int) -> bool:
                try:
                    ledger.reserve(10, monthly_limit=30, per_call_limit=10)
                except BudgetExceeded:
                    return False
                return True

            with ThreadPoolExecutor(max_workers=8) as executor:
                self.assertEqual(sum(executor.map(attempt, range(16))), 3)
            self.assertEqual(UsageLedger(path).summary()["held_nanos"], 30)
