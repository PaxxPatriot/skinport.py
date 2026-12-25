import json
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from multidict import CIMultiDict

import skinport
from skinport import HTTPException, RateLimited, RateLimitError
from skinport.http import HTTPClient, Route

RATE_LIMIT_BODY = {
    "errors": [
        {
            "id": "rate_limit_exceeded",
            "message": "Your connection is being rate limited.",
        }
    ]
}


class FakeResponse:
    def __init__(
        self,
        status: int,
        *,
        headers: Optional[Dict[str, str]] = None,
        body: Any = None,
        reason: str = "OK",
    ) -> None:
        self.status = status
        self.reason = reason
        self.headers = CIMultiDict(headers or {})
        if body is None:
            self._body = ""
        elif isinstance(body, (dict, list)):
            self._body = json.dumps(body)
            self.headers.setdefault("content-type", "application/json")
        else:
            self._body = str(body)

    async def text(self, encoding: str = "utf-8") -> str:
        return self._body

    async def __aenter__(self) -> "FakeResponse":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class FakeSession:
    def __init__(self, responses: List[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: List[Dict[str, Any]] = []
        self.closed = False

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError("No fake responses remaining")
        return self.responses.pop(0)

    async def close(self) -> None:
        self.closed = True


class RateLimitHandlingTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = HTTPClient()
        self.sleeps: List[float] = []

        async def fake_sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.sleep_patcher = patch("skinport.http.asyncio.sleep", fake_sleep)
        self.sleep_patcher.start()

    async def asyncTearDown(self):
        self.sleep_patcher.stop()
        await self.http.close()

    def _install_session(self, responses: List[FakeResponse]) -> FakeSession:
        session = FakeSession(responses)
        self.http._HTTPClient__session = session
        return session

    def _rate_limited_response(self, retry_after: Optional[str] = "1") -> FakeResponse:
        headers = {"content-type": "application/json"}
        if retry_after is not None:
            headers["Retry-After"] = retry_after
        return FakeResponse(
            429,
            headers=headers,
            body=RATE_LIMIT_BODY,
            reason="Too Many Requests",
        )

    async def test_retry_after_header_is_honored_and_request_succeeds(self):
        session = self._install_session(
            [
                self._rate_limited_response("1"),
                FakeResponse(
                    200,
                    headers={"content-type": "application/json"},
                    body=[{"market_hash_name": "AK-47 | Redline (Field-Tested)"}],
                ),
            ]
        )

        data = await self.http.request(Route("GET", "/items"))

        self.assertEqual(data, [{"market_hash_name": "AK-47 | Redline (Field-Tested)"}])
        self.assertEqual(self.sleeps, [1])
        self.assertEqual(len(session.calls), 2)
        self.assertNotIn("Retry-After", session.calls[0]["headers"])

    async def test_missing_retry_after_uses_default_delay(self):
        self._install_session(
            [
                self._rate_limited_response(None),
                FakeResponse(200, headers={"content-type": "application/json"}, body=[]),
            ]
        )

        data = await self.http.request(Route("GET", "/items"))

        self.assertEqual(data, [])
        self.assertEqual(self.sleeps, [60])

    async def test_exhausted_retries_raise_rate_limited(self):
        session = self._install_session(
            [
                self._rate_limited_response("1"),
                self._rate_limited_response("8"),
            ]
        )

        with self.assertRaises(RateLimited) as ctx:
            await self.http.request(Route("GET", "/items"))

        error = ctx.exception
        self.assertIsInstance(error, HTTPException)
        self.assertEqual(error.status, 429)
        self.assertEqual(error.retry_after, 8)
        self.assertEqual(str(error), "Too many requests. Retry in 8.00 seconds.")
        self.assertEqual(self.sleeps, [1])
        self.assertEqual(len(session.calls), 2)

    async def test_get_items_raises_rate_limited_instead_of_returning_none(self):
        self._install_session(
            [
                self._rate_limited_response("1"),
                self._rate_limited_response("1"),
            ]
        )

        with self.assertRaises(RateLimited):
            await self.http.get_items()

    async def test_client_get_items_raises_rate_limited(self):
        client = skinport.Client()
        await client.http.close()
        client.http._HTTPClient__session = FakeSession(
            [
                self._rate_limited_response("2"),
                self._rate_limited_response("2"),
            ]
        )

        try:
            with self.assertRaises(RateLimited) as ctx:
                await client.get_items()
            self.assertEqual(ctx.exception.retry_after, 2)
        finally:
            await client.close()

    async def test_rate_limited_is_exported(self):
        self.assertIs(skinport.RateLimited, RateLimited)
        self.assertIs(skinport.RateLimitError, RateLimited)
        self.assertTrue(issubclass(RateLimited, HTTPException))
