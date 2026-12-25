import asyncio
import json
import unittest
import warnings
from typing import Any, Dict, List
from unittest.mock import patch

import skinport
from skinport.http import HTTPClient

SAMPLE_ITEMS: List[Dict[str, Any]] = [
    {
        "market_hash_name": "AK-47 | Aquamarine Revenge (Battle-Scarred)",
        "currency": "EUR",
        "suggested_price": 13.18,
        "item_page": "https://skinport.com/item/ak-47-aquamarine-revenge-battle-scarred",
        "market_page": "https://skinport.com/market/730?cat=Rifle&item=Aquamarine+Revenge",
        "min_price": 11.33,
        "max_price": 18.22,
        "mean_price": 12.58,
        "quantity": 25,
        "created_at": 1535988253,
        "updated_at": 1568073728,
    }
]


class FakeResponse:
    def __init__(self, payload: Any, status: int = 200) -> None:
        self.status = status
        self.headers = {"content-type": "application/json"}
        self._payload = payload

    async def text(self, encoding: str = "utf-8") -> str:
        return json.dumps(self._payload)

    async def __aenter__(self) -> "FakeResponse":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


def fake_request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
    return FakeResponse(SAMPLE_ITEMS)


def _session_of(client: skinport.Client):
    return client.http._HTTPClient__session


def _clear_client_caches() -> None:
    for name in ("get_items", "get_sales_history", "get_sales_out_of_stock"):
        func = getattr(skinport.Client, name)
        for cell in getattr(func, "__closure__", None) or ():
            value = cell.cell_contents
            if hasattr(value, "clear") and hasattr(value, "__setitem__"):
                value.clear()


class ClientSessionLifecycleTestCase(unittest.TestCase):
    def setUp(self):
        _clear_client_caches()

    def test_client_created_before_event_loop_can_request(self):
        client = skinport.Client()
        self.assertIsNone(_session_of(client))

        async def runner():
            items = await client.get_items()
            self.assertEqual(len(items), 1)
            self.assertEqual(
                items[0].market_hash_name, SAMPLE_ITEMS[0]["market_hash_name"]
            )
            session = _session_of(client)
            self.assertIsNotNone(session)
            self.assertFalse(session.closed)
            await client.close()
            self.assertIsNone(_session_of(client))
            self.assertTrue(session.closed)

        with patch("aiohttp.ClientSession.request", fake_request):
            asyncio.run(runner())

    def test_client_created_inside_async_function_can_request(self):
        async def runner():
            client = skinport.Client()
            self.assertIsNone(_session_of(client))
            items = await client.get_items()
            self.assertEqual(len(items), 1)
            session = _session_of(client)
            self.assertIsNotNone(session)
            self.assertFalse(session.closed)
            await client.close()
            self.assertTrue(session.closed)

        with patch("aiohttp.ClientSession.request", fake_request):
            asyncio.run(runner())

    def test_close_without_initialized_session(self):
        client = skinport.Client()

        async def runner():
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                await client.close()
                await client.close()

            resource_warnings = [
                warning
                for warning in caught
                if issubclass(warning.category, ResourceWarning)
            ]
            self.assertEqual(resource_warnings, [])
            self.assertIsNone(_session_of(client))

        asyncio.run(runner())

    def test_close_after_request_and_second_close(self):
        client = skinport.Client()

        async def runner():
            await client.get_items()
            session = _session_of(client)
            self.assertIsNotNone(session)

            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                await client.close()
                await client.close()

            resource_warnings = [
                warning
                for warning in caught
                if issubclass(warning.category, ResourceWarning)
            ]
            self.assertEqual(resource_warnings, [])
            self.assertTrue(session.closed)
            self.assertIsNone(_session_of(client))

        with patch("aiohttp.ClientSession.request", fake_request):
            asyncio.run(runner())

    def test_request_after_close_recreates_session(self):
        client = skinport.Client()

        async def runner():
            await client.get_items()
            first_session = _session_of(client)
            await client.close()
            self.assertTrue(first_session.closed)

            _clear_client_caches()
            items = await client.get_items()
            second_session = _session_of(client)
            self.assertEqual(len(items), 1)
            self.assertIsNotNone(second_session)
            self.assertIsNot(second_session, first_session)
            self.assertFalse(second_session.closed)
            await client.close()

        with patch("aiohttp.ClientSession.request", fake_request):
            asyncio.run(runner())

    def test_start_session_reuses_open_session(self):
        http = HTTPClient()

        async def runner():
            await http.start_session()
            first_session = http._HTTPClient__session
            self.assertIsNotNone(first_session)
            await http.start_session()
            self.assertIs(http._HTTPClient__session, first_session)
            await http.close()
            self.assertTrue(first_session.closed)
            await http.close()

        asyncio.run(runner())

    def test_closed_session_is_recreated_on_start_session(self):
        http = HTTPClient()

        async def runner():
            await http.start_session()
            first_session = http._HTTPClient__session
            await first_session.close()
            self.assertTrue(first_session.closed)

            await http.start_session()
            second_session = http._HTTPClient__session
            self.assertIsNot(second_session, first_session)
            self.assertFalse(second_session.closed)
            await http.close()

        asyncio.run(runner())
