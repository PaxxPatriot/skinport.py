import datetime
import json
import unittest

from skinport import Balance, Currency

TEST_BALANCE = """{
    "currency": "EUR",
    "current": 125.4,
    "pending": 0,
    "held": 38.12,
    "updated_at": 1793760000
}"""


class BalanceTestCase(unittest.TestCase):
    def setUp(self):
        self._balance = json.loads(TEST_BALANCE)

    def test_balance_constructor(self):
        balance = Balance(data=self._balance)
        self.assertEqual(balance.currency, Currency.eur)
        self.assertEqual(balance.current, 125.4)
        self.assertEqual(balance.pending, 0)
        self.assertEqual(balance.held, 38.12)
        self.assertEqual(
            balance.updated_at,
            datetime.datetime.fromtimestamp(1793760000),
        )

    def test_balance_repr(self):
        balance = Balance(data=self._balance)
        self.assertEqual(
            repr(balance),
            "Balance(data={'currency': 'EUR', 'current': 125.4, 'pending': 0, 'held': 38.12, 'updated_at': 1793760000})",
        )
