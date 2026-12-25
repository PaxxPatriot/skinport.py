import unittest

import skinport


class ListenTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = skinport.Client()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_single_listener_is_invoked(self):
        received = []

        @self.client.listen("saleFeed")
        async def on_sale_feed(data):
            received.append(data)

        self.assertEqual(self.client.listeners["saleFeed"], [on_sale_feed])

        dispatcher = self.client._event_dispatcher("saleFeed")
        await dispatcher({"event": "listed"})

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

        self.assertEqual(calls, [("first", {"id": 1}), ("second", {"id": 1})])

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

        self.assertEqual(sale_feed_calls, [{"event": "sold"}])
        self.assertEqual(maintenance_calls, [])

    def test_listen_rejects_non_coroutine(self):
        with self.assertRaises(TypeError):

            @self.client.listen("saleFeed")
            def not_a_coroutine(data):
                return data

    def test_listen_requires_event_name(self):
        with self.assertRaises(ValueError):

            @self.client.listen()
            async def on_event(data):
                return data
