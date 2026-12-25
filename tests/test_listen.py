import asyncio
import unittest
from unittest.mock import MagicMock

import skinport


async def wait_for_listeners(client: skinport.Client) -> None:
    pending = tuple(client._listener_tasks)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


class ListenTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = skinport.Client()

    async def asyncTearDown(self):
        await wait_for_listeners(self.client)
        await self.client.close()

    async def test_single_listener_is_invoked(self):
        received = []

        @self.client.listen("saleFeed")
        async def on_sale_feed(data):
            received.append(data)

        self.assertEqual(self.client.listeners["saleFeed"], [on_sale_feed])

        dispatcher = self.client._event_dispatcher("saleFeed")
        await dispatcher({"event": "listed"})
        await wait_for_listeners(self.client)

        self.assertEqual(received, [{"event": "listed"}])

    async def test_multiple_listeners_for_same_event_are_all_invoked(self):
        calls = []

        @self.client.listen("saleFeed")
        async def first_listener(data):
            calls.append(("first", data))

        @self.client.listen("saleFeed")
        async def second_listener(data):
            calls.append(("second", data))

        self.assertEqual(self.client.listeners["saleFeed"], [first_listener, second_listener])

        dispatcher = self.client._event_dispatcher("saleFeed")
        await dispatcher({"id": 1})
        await wait_for_listeners(self.client)

        self.assertCountEqual(calls, [("first", {"id": 1}), ("second", {"id": 1})])

    async def test_listeners_run_concurrently(self):
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        calls = []

        @self.client.listen("saleFeed")
        async def first_listener(data):
            first_started.set()
            await release_first.wait()
            calls.append("first")

        @self.client.listen("saleFeed")
        async def second_listener(data):
            await first_started.wait()
            calls.append("second")
            release_first.set()

        await self.client._event_dispatcher("saleFeed")({"id": 1})
        await asyncio.wait_for(wait_for_listeners(self.client), timeout=1)
        self.assertEqual(calls, ["second", "first"])

    async def test_failing_listener_does_not_prevent_others(self):
        calls = []

        @self.client.listen("saleFeed")
        async def failing_listener(data):
            raise RuntimeError("listener failed")

        @self.client.listen("saleFeed")
        async def working_listener(data):
            calls.append(data)

        await self.client._event_dispatcher("saleFeed")({"id": 1})
        await wait_for_listeners(self.client)

        self.assertEqual(calls, [{"id": 1}])

    async def test_listeners_are_scoped_to_their_event_name(self):
        sale_feed_calls = []
        maintenance_calls = []

        @self.client.listen("saleFeed")
        async def on_sale_feed(data):
            sale_feed_calls.append(data)

        @self.client.listen("maintenanceUpdated")
        async def on_maintenance(data):
            maintenance_calls.append(data)

        await self.client._event_dispatcher("saleFeed")({"event": "sold"})
        await wait_for_listeners(self.client)

        self.assertEqual(sale_feed_calls, [{"event": "sold"}])
        self.assertEqual(maintenance_calls, [])

    async def test_listen_defaults_to_function_name(self):
        received = []

        @self.client.listen()
        async def saleFeed(data):
            received.append(data)

        self.assertEqual(self.client.listeners["saleFeed"], [saleFeed])

        await self.client._event_dispatcher("saleFeed")({"event": "listed"})
        await wait_for_listeners(self.client)

        self.assertEqual(received, [{"event": "listed"}])

    async def test_add_listener_and_remove_listener(self):
        calls = []

        async def sale_feed_listener(data):
            calls.append(data)

        self.client.add_listener(sale_feed_listener, "saleFeed")
        self.assertEqual(self.client.listeners["saleFeed"], [sale_feed_listener])

        await self.client._event_dispatcher("saleFeed")({"id": 1})
        await wait_for_listeners(self.client)
        self.assertEqual(calls, [{"id": 1}])

        self.client.remove_listener(sale_feed_listener, "saleFeed")
        self.assertEqual(self.client.listeners["saleFeed"], [])

        await self.client._event_dispatcher("saleFeed")({"id": 2})
        await wait_for_listeners(self.client)
        self.assertEqual(calls, [{"id": 1}])

    def test_add_listener_attaches_new_event_when_connected(self):
        registered = {}

        def fake_on(name, handler=None, namespace=None):
            registered[name] = handler
            return handler

        mock_ws = MagicMock()
        mock_ws.on.side_effect = fake_on
        self.client.ws = mock_ws

        async def saleFeed(data):
            return data

        self.client.add_listener(saleFeed)

        self.assertIn("saleFeed", registered)
        mock_ws.on.assert_called_once()

    def test_listen_rejects_non_coroutine(self):
        with self.assertRaises(TypeError):

            @self.client.listen("saleFeed")
            def not_a_coroutine(data):
                return data

    def test_add_listener_rejects_non_coroutine(self):
        def not_a_coroutine(data):
            return data

        with self.assertRaises(TypeError):
            self.client.add_listener(not_a_coroutine, "saleFeed")
