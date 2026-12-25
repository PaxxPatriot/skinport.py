import json
import unittest
from typing import List

from skinport import Transaction, TransactionStatus, TransactionType

TEST_TRANSACTIONS = """{
    "pagination": {
        "page": 1,
        "pages": 1,
        "limit": 100,
        "order": "desc"
    },
    "data": [
        {
            "id": 9999993,
            "type": "credit",
            "sub_type": "item",
            "status": "complete",
            "amount": 1.57,
            "fee": 0.09,
            "currency": "EUR",
            "items": [
                {
                    "sale_id": 9999321,
                    "market_hash_name": "Mann Co. Supply Crate Key",
                    "seller_country": "DE",
                    "buyer_country": "DE"
                }
            ],
            "created_at": "2021-10-11T21:22:24.425Z",
            "updated_at": "2021-10-11T21:22:24.425Z"
        },
        {
            "id": 9999992,
            "type": "withdraw",
            "sub_type": null,
            "status": "complete",
            "amount": 1333.70,
            "fee": null,
            "currency": "EUR",
            "items": null,
            "created_at": "2021-10-11T05:30:10.880Z",
            "updated_at": "2021-10-11T06:14:07.427Z"
        },
        {
            "id": 9999991,
            "type": "purchase",
            "sub_type": null,
            "status": "complete",
            "amount": 90.01,
            "fee": null,
            "currency": "EUR",
            "items": [
                {
                    "sale_id": 9999123,
                    "market_hash_name": "★ Huntsman Knife",
                    "seller_country": "US",
                    "buyer_country": "DE"
                }
            ],
            "created_at": "2021-08-27T03:00:34.728Z",
            "updated_at": "2021-08-27T03:00:58.488Z"
        }
    ]
}"""


class TransactionTestCase(unittest.TestCase):
    def setUp(self):
        self._transactions = json.loads(TEST_TRANSACTIONS)

    def test_transaction_constructors(self):
        transactions: List[Transaction] = []
        for transaction in self._transactions["data"]:
            transactions.append(Transaction(data=transaction))

    def test_transaction_type_refund_and_reversal(self):
        refund = Transaction(
            data={
                "id": 9999994,
                "type": "refund",
                "sub_type": "item",
                "status": "pending",
                "amount": 90.01,
                "fee": None,
                "currency": "EUR",
                "items": [
                    {
                        "sale_id": 9999123,
                        "market_hash_name": "★ Huntsman Knife",
                        "seller_country": "US",
                        "buyer_country": "DE",
                    }
                ],
                "created_at": "2021-08-27T03:00:34.728Z",
                "updated_at": "2021-08-27T03:00:58.488Z",
            }
        )
        reversal = Transaction(
            data={
                "id": 9999995,
                "type": "reversal",
                "sub_type": "item",
                "status": "complete",
                "amount": 1.57,
                "fee": 0.09,
                "currency": "EUR",
                "items": [
                    {
                        "sale_id": 9999321,
                        "market_hash_name": "Mann Co. Supply Crate Key",
                        "seller_country": "DE",
                        "buyer_country": "DE",
                    }
                ],
                "created_at": "2021-10-11T21:22:24.425Z",
                "updated_at": "2021-10-11T21:22:24.425Z",
            }
        )

        self.assertEqual(TransactionType("refund"), TransactionType.refund)
        self.assertEqual(TransactionType("reversal"), TransactionType.reversal)
        self.assertEqual(refund.type, TransactionType.refund)
        self.assertEqual(refund.status, TransactionStatus.pending)
        self.assertEqual(reversal.type, TransactionType.reversal)
        self.assertEqual(reversal.status, TransactionStatus.complete)

        refunding = Transaction(
            data={
                "id": 9999996,
                "type": "refund",
                "sub_type": None,
                "status": "refunding",
                "amount": 90.01,
                "fee": None,
                "currency": "EUR",
                "items": None,
                "created_at": "2021-08-27T03:00:34.728Z",
                "updated_at": "2021-08-27T03:00:58.488Z",
            }
        )
        self.assertEqual(refunding.type, TransactionType.refund)
        self.assertEqual(refunding.status, TransactionStatus.refunding)
