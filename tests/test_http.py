import json
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from multidict import CIMultiDict

import skinport
from skinport import HTTPException, RateLimited, RateLimitError
from skinport.http import DEFAULT_RETRY_AFTER, HTTPClient, Route, get_retry_after, parse_retry_after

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

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError("No fake responses remaining")
        return self.responses.pop(0)

    async def close(self) -> None:
        return None


class ParseRetryAfterTestCase(unittest.TestCase):
    def test_integer_delay_seconds(self):
        self.assertEqual(parse_retry_after({"Retry-After": "1"}), 1.0)

    def test_float_delay_seconds(self):
        self.assertEqual(parse_retry_after({"Retry-After": "1.5"}), 1.5)

    def test_missing_header_uses_default(self):
        self.assertEqual(parse_retry_after({}), DEFAULT_RETRY_AFTER)
        self.assertEqual(parse_retry_after(None), DEFAULT_RETRY_AFTER)

    def test_empty_header_uses_default(self):
        self.assertEqual(parse_retry_after({"Retry-After": "  "}), DEFAULT_RETRY_AFTER)

    def test_non_integer_header_uses_default(self):
        self.assertEqual(parse_retry_after({"Retry-After": "soon"}), DEFAULT_RETRY_AFTER)

    def test_negative_delay_uses_default(self):
        self.assertEqual(parse_retry_after({"Retry-After": "-5"}), DEFAULT_RETRY_AFTER)

    def test_http_date_header(self):
        now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
        retry_at = now + timedelta(seconds=12)
        header = format_datetime(retry_at, usegmt=True)
        self.assertEqual(parse_retry_after({"Retry-After": header}, now=now), 12.0)

    def test_http_date_in_the_past_returns_zero(self):
        now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
        retry_at = now - timedelta(seconds=5)
        header = format_datetime(retry_at, usegmt=True)
        self.assertEqual(parse_retry_after({"Retry-After": header}, now=now), 0.0)

    def test_header_lookup_is_case_insensitive_for_multidict(self):
        headers = CIMultiDict({"retry-after": "7"})
        self.assertEqual(parse_retry_after(headers), 7.0)


class GetRetryAfterTestCase(unittest.TestCase):
    def test_json_retry_after_is_preferred(self):
        response = FakeResponse(429, headers={"Retry-After": "9"}, body={"retry_after": 1.25})
        self.assertEqual(get_retry_after(response, {"retry_after": 1.25}), 1.25)

    def test_invalid_json_retry_after_falls_back_to_header(self):
        response = FakeResponse(429, headers={"Retry-After": "4"}, body={"retry_after": "soon"})
        self.assertEqual(get_retry_after(response, {"retry_after": "soon"}), 4.0)


class RateLimitHandlingTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = HTTPClient()
        await self.http.close()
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
        self.assertEqual(self.sleeps, [1.0])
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
        self.assertEqual(self.sleeps, [DEFAULT_RETRY_AFTER])

    async def test_invalid_retry_after_uses_default_delay(self):
        self._install_session(
            [
                self._rate_limited_response("later"),
                FakeResponse(200, headers={"content-type": "application/json"}, body=[]),
            ]
        )

        await self.http.request(Route("GET", "/items"))

        self.assertEqual(self.sleeps, [DEFAULT_RETRY_AFTER])

    async def test_http_date_retry_after_is_honored(self):
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=9)
        self._install_session(
            [
                self._rate_limited_response(format_datetime(retry_at, usegmt=True)),
                FakeResponse(200, headers={"content-type": "application/json"}, body=[]),
            ]
        )

        await self.http.request(Route("GET", "/items"))

        self.assertEqual(len(self.sleeps), 1)
        self.assertGreaterEqual(self.sleeps[0], 7.0)
        self.assertLessEqual(self.sleeps[0], 9.0)

    async def test_exhausted_retries_raise_rate_limit_error(self):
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
        self.assertEqual(error.retry_after, 8.0)
        self.assertEqual(str(error), "Too many requests. Retry in 8.00 seconds.")
        self.assertEqual(self.sleeps, [1.0])
        self.assertEqual(len(session.calls), 2)

    async def test_get_items_raises_rate_limit_error_instead_of_returning_none(self):
        self._install_session(
            [
                self._rate_limited_response("1"),
                self._rate_limited_response("1"),
            ]
        )

        with self.assertRaises(RateLimited):
            await self.http.get_items()

    async def test_client_get_items_raises_rate_limit_error(self):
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
            self.assertEqual(ctx.exception.retry_after, 2.0)
        finally:
            await client.close()

    async def test_json_retry_after_is_used_for_sleep(self):
        self._install_session(
            [
                FakeResponse(
                    429,
                    headers={"content-type": "application/json", "Retry-After": "9"},
                    body={"retry_after": 1.5, **RATE_LIMIT_BODY},
                    reason="Too Many Requests",
                ),
                FakeResponse(200, headers={"content-type": "application/json"}, body=[]),
            ]
        )

        await self.http.request(Route("GET", "/items"))

        self.assertEqual(self.sleeps, [1.5])

    async def test_rate_limited_is_exported(self):
        self.assertIs(skinport.RateLimited, RateLimited)
        self.assertIs(skinport.RateLimitError, RateLimited)
        self.assertTrue(issubclass(RateLimited, HTTPException))
