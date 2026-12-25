import unittest
from typing import Any, Dict, List

from skinport.iterators import TransactionAsyncIterator


def _transaction(transaction_id: int) -> Dict[str, Any]:
    return {
        "id": transaction_id,
        "type": "credit",
        "sub_type": None,
        "status": "complete",
        "amount": 1.0,
        "fee": None,
        "currency": "EUR",
        "items": None,
        "created_at": "2021-10-11T21:22:24.425Z",
        "updated_at": "2021-10-11T21:22:24.425Z",
    }


class FakeTransactionGetter:
    def __init__(self, pages: Dict[int, Dict[str, Any]]) -> None:
        self.pages = pages
        self.calls: List[Dict[str, Any]] = []

    async def __call__(self, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        params = params or {}
        self.calls.append(dict(params))
        page = params.get("page", 1)
        return self.pages[page]


class TransactionAsyncIteratorTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_yields_api_order_across_pages(self):
        getter = FakeTransactionGetter(
            {
                1: {
                    "pagination": {"page": 1, "pages": 2, "limit": 2, "order": "desc"},
                    "data": [_transaction(30), _transaction(20)],
                },
                2: {
                    "pagination": {"page": 2, "pages": 2, "limit": 2, "order": "desc"},
                    "data": [_transaction(10)],
                },
            }
        )

        iterator = TransactionAsyncIterator(getter)
        transactions = await iterator.flatten()

        self.assertEqual([transaction.transaction_id for transaction in transactions], [30, 20, 10])
        self.assertEqual(getter.calls[0].get("page", 1), 1)
        self.assertEqual(getter.calls[1]["page"], 2)

    async def test_preserves_ascending_api_order(self):
        getter = FakeTransactionGetter(
            {
                1: {
                    "pagination": {"page": 1, "pages": 1, "limit": 3, "order": "asc"},
                    "data": [_transaction(10), _transaction(20), _transaction(30)],
                }
            }
        )

        iterator = TransactionAsyncIterator(getter, order="asc")
        transactions = await iterator.flatten()

        self.assertEqual([transaction.transaction_id for transaction in transactions], [10, 20, 30])
        self.assertEqual(getter.calls[0]["order"], "asc")
