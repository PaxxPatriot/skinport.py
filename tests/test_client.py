import asyncio
import datetime
import os
import sys
import unittest
from typing import Optional
from unittest.mock import AsyncMock

import config
import skinport
from skinport import AuthenticationError, Balance, Currency


class SkinportClientTestCase(unittest.IsolatedAsyncioTestCase):
    def run(self, result: Optional[unittest.TestResult] = None):
        if sys.version_info[0] == 3 and sys.version_info[1] >= 8 and sys.platform.startswith("win"):
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        return super().run(result)

    async def asyncSetUp(self):
        self.client = skinport.Client()

    async def test_get_items(self):
        await self.client.get_items()

    async def test_get_items_with_currency(self):
        items = await self.client.get_items(currency=Currency.cny)
        self.assertIsInstance(items[0].currency, Currency)

    async def test_get_items_datetime(self):
        items = await self.client.get_items()
        self.assertIsInstance(items[0].created_at, datetime.datetime)

    async def test_get_sales_history(self):
        await self.client.get_sales_history()

    async def test_get_sales_out_of_stock(self):
        await self.client.get_sales_out_of_stock()

    async def test_get_account_transactions(self):
        with self.assertRaises(AuthenticationError):
            await self.client.get_account_transactions()

    async def test_get_account_balance(self):
        with self.assertRaises(AuthenticationError):
            await self.client.get_account_balance()

    async def test_get_account_balance_returns_balance(self):
        payload = {
            "currency": "USD",
            "current": 125.4,
            "pending": 0,
            "held": 38.12,
            "updated_at": 1793760000,
        }
        self.client.http.get_account_balance = AsyncMock(return_value=payload)

        balance = await self.client.get_account_balance(currency=Currency.usd)

        self.client.http.get_account_balance.assert_awaited_once_with(
            params={"currency": "USD"}
        )
        self.assertIsInstance(balance, Balance)
        self.assertEqual(balance.currency, Currency.usd)
        self.assertEqual(balance.current, 125.4)
        self.assertEqual(balance.pending, 0)
        self.assertEqual(balance.held, 38.12)
        self.assertEqual(
            balance.updated_at, datetime.datetime.fromtimestamp(1793760000)
        )

    async def test_get_account_balance_default_currency(self):
        payload = {
            "currency": "EUR",
            "current": 125.4,
            "pending": 0,
            "held": 38.12,
            "updated_at": 1793760000,
        }
        self.client.http.get_account_balance = AsyncMock(return_value=payload)

        await self.client.get_account_balance()

        self.client.http.get_account_balance.assert_awaited_once_with(
            params={"currency": "EUR"}
        )

    @unittest.skipIf(os.getenv('GITHUB_ACTOR') == 'dependabot[bot]', 'dependabot[bot] is not allowed to access secrets')
    async def test_get_account_inventory(self):
        self.client.set_auth(client_id=config.client_id, client_secret=config.client_secret)
        await self.client.get_account_transactions()

    @unittest.skipIf(os.getenv('GITHUB_ACTOR') == 'dependabot[bot]', 'dependabot[bot] is not allowed to access secrets')
    async def test_get_account_balance_authenticated(self):
        self.client.set_auth(
            client_id=config.client_id, client_secret=config.client_secret
        )
        balance = await self.client.get_account_balance()
        self.assertIsInstance(balance.currency, Currency)
        self.assertIsInstance(balance.current, (int, float))
        self.assertIsInstance(balance.pending, (int, float))
        self.assertIsInstance(balance.held, (int, float))
        self.assertIsInstance(balance.updated_at, datetime.datetime)

    async def asyncTearDown(self):
        await self.client.close()
