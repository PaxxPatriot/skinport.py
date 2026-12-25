"""
MIT License

Copyright (c) 2022-present PaxxPatriot

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import asyncio
import logging
import ssl
from collections.abc import Callable
from typing import Any, Coroutine, Dict, List, Optional, Set

import aiohttp
import socketio
from asyncache import cached
from cachetools import TTLCache

from .account import Balance, Transaction
from .enums import AppID, Currency, Locale
from .http import HTTPClient
from .item import Item, ItemOutOfStock, ItemWithSales
from .iterators import TransactionAsyncIterator
from .skinport_msgpack_packet import SkinportMsgPackPacket

__all__ = ("Client",)


_log = logging.getLogger(__name__)


class Client:
    def __init__(self):
        self.http: HTTPClient = HTTPClient()
        self._connected = False
        self.ws = None
        self.listeners: Dict[str, List[Callable[..., Coroutine[Any, Any, Any]]]] = {}
        self._listener_tasks: Set[asyncio.Task[Any]] = set()
        self.sale_feeds = list()

    def set_auth(self, *, client_id: str, client_secret: str):
        self.http.set_auth(client_id, client_secret)

    def run(
        self,
        *,
        app_id: AppID = AppID.cs2,
        currency: Currency = Currency.eur,
        locale: Locale = Locale.en,
    ) -> None:
        """A blocking call that abstracts away the event loop
        initialisation from you.
        If you want more control over the event loop then this
        function should not be used. Use :meth:`connect`.

        Parameters
        ----------
        app_id: :class:`AppID`
            The app_id for the inventory's game.
            Defaults to ``AppID.csgo``.
        currency: :class:`Currency`
            The currency for pricing.
            Defaults to ``Currency.eur``.
        locale: :class:`Locale`
            Whether or not to show only tradable items.
            Defaults to ``Locale.en``.


        .. warning::

            This function must be the last function to call due to the fact that it
            is blocking. That means that registration of events or anything being
            called after this function call will not execute until it returns.
        """

        async def runner():
            try:
                await self.connect(app_id=app_id, currency=currency, locale=locale)
            finally:
                if self._connected:
                    await self.close()

        try:
            asyncio.run(runner())
        except KeyboardInterrupt:
            # nothing to do here
            # `asyncio.run` handles the loop cleanup
            # and `self.connect` closes all sockets and the HTTPClient instance.
            return

    async def catch_all(self, event, data):
        _log.debug(f"Received event {event} with data: {data}")

    def listen(self, name: str = None) -> Callable[[Callable[..., Coroutine[Any, Any, Any]]], Callable[..., Coroutine[Any, Any, Any]]]:
        """A decorator that registers another function as an event listener.
        This allows you to listen to the same event from multiple places.

        The functions being listened to must be a coroutine, if not,
        :exc:`TypeError` is raised. If ``name`` is not given, it defaults
        to the function's name.

        Example
        ---------
        .. code-block:: python3

           @client.listen("saleFeed")
           async def on_sale_feed(data):
               print("one")

           # in some other file...

           @client.listen("saleFeed")
           async def sale_feed_logger(data):
               print("two")

        Raises
        --------
        :exc:`TypeError`
            The coroutine passed is not actually a coroutine.
        """

        def decorator(func):
            self.add_listener(func, name)
            return func

        return decorator

    def add_listener(
        self,
        func: Callable[..., Coroutine[Any, Any, Any]],
        name: Optional[str] = None,
    ) -> None:
        """The non-decorator alternative to :meth:`listen`.

        Parameters
        ----------
        func: coroutine
            The function to call.
        name: Optional[:class:`str`]
            The name of the event to listen for.
            Defaults to ``func.__name__``.
        """
        if name is None:
            name = func.__name__

        if not asyncio.iscoroutinefunction(func):
            raise TypeError("event listener registered must be a coroutine function")

        is_new_event = name not in self.listeners
        self.listeners.setdefault(name, []).append(func)
        _log.debug("%s has successfully been registered as an event", func.__name__)

        # Attach immediately when the websocket already exists so listeners
        # registered after connect still receive events, matching discord.py.
        if is_new_event and self.ws is not None:
            self.ws.on(name, self._event_dispatcher(name))

    def remove_listener(
        self,
        func: Callable[..., Coroutine[Any, Any, Any]],
        name: Optional[str] = None,
    ) -> None:
        """Removes a listener from the pool of listeners.

        Parameters
        ----------
        func: coroutine
            The function that was used as a listener to remove.
        name: Optional[:class:`str`]
            The name of the event we want to remove.
            Defaults to ``func.__name__``.
        """
        if name is None:
            name = func.__name__

        if name in self.listeners:
            try:
                self.listeners[name].remove(func)
            except ValueError:
                pass

    async def on_error(self, event_name: str, *args: Any, **kwargs: Any) -> None:
        """*coroutine*
        The default error handler for event listeners.

        By default this logs the exception and ignores it so other listeners
        for the same event can still run.
        """
        _log.exception("Ignoring exception in %s", event_name)

    async def _run_listener(
        self,
        listener: Callable[..., Coroutine[Any, Any, Any]],
        event_name: str,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        try:
            await listener(*args, **kwargs)
        except asyncio.CancelledError:
            pass
        except Exception:
            try:
                await self.on_error(event_name, *args, **kwargs)
            except asyncio.CancelledError:
                pass

    def _schedule_listener(
        self,
        listener: Callable[..., Coroutine[Any, Any, Any]],
        event_name: str,
        *args: Any,
        **kwargs: Any,
    ) -> asyncio.Task[Any]:
        task = asyncio.create_task(
            self._run_listener(listener, event_name, *args, **kwargs),
            name=f"skinport.py: {event_name}",
        )
        self._listener_tasks.add(task)
        task.add_done_callback(self._listener_tasks.discard)
        return task

    def _event_dispatcher(self, name: str) -> Callable[..., Coroutine[Any, Any, Any]]:
        async def dispatcher(*args: Any, **kwargs: Any) -> None:
            for listener in tuple(self.listeners.get(name, ())):
                self._schedule_listener(listener, name, *args, **kwargs)

        return dispatcher

    async def connect(
        self,
        *,
        app_id: AppID = AppID.cs2,
        currency: Currency = Currency.eur,
        locale: Locale = Locale.en,
        reconnection_delay_max: int = 300,
    ) -> None:
        """*coroutine*
        Connects to the socket.io websocket.

        Parameters
        ----------
        app_id: :class:`AppID`
            The app_id for the inventory's game.
            Defaults to ``730``.
        currency: :class:`Currency`
            The currency for pricing.
            Defaults to ``EUR``.
        locale: :class:`Locale`
            Whether or not to show only tradable items.
            Defaults to ``en``.
        """
        # Create the aiohttp.ClientSession now that the event loop is running
        await self.http.start_session()

        # Pinning to TLS v1.3 (thanks CloudFlare)
        ssl_context = ssl.create_default_context()
        ssl_context.minimum_version = ssl.TLSVersion.TLSv1_3
        ssl_context.maximum_version = ssl.TLSVersion.TLSv1_3
        connector = aiohttp.TCPConnector(ssl=ssl_context)
        http_session = aiohttp.ClientSession(connector=connector)
        self.ws: socketio.AsyncClient = socketio.AsyncClient(
            serializer=SkinportMsgPackPacket, http_session=http_session, timestamp_requests=False, reconnection_delay_max=reconnection_delay_max
        )

        # Attach the listeners
        for name in self.listeners:
            self.ws.on(name, self._event_dispatcher(name))

        if self._connected:
            _log.info("Client is already connected. Closing the existing connection.")
            await self.close()

        
        if len(self.sale_feeds) == 0:
            self.add_sale_feed(app_id=app_id, currency=currency, locale=locale)

        try:
            self.ws.on("*", self.catch_all)
            self.ws.on("connect", lambda: asyncio.ensure_future(self.on_connect()))
            await self.ws.connect("https://skinport.com", transports=["websocket"], retry=True)
            self._connected = True
            await self.ws.wait()
        except asyncio.TimeoutError:
            _log.info("Connection timed out.")
            await self.close()
            self._connected = False
        except socketio.exceptions.ConnectionError:
            _log.warning("Client is already connected. Skipping connection attempt.")

    async def on_connect(self) -> None:
        _log.info("Connected to Skinport. Emitting saleFeedJoin event...")
        await self._emit_sale_feed_join()

    def add_sale_feed(self, app_id: AppID = AppID.cs2, currency: Currency = Currency.eur, locale: Locale = Locale.en):
        """
        Allows the user to emit multiple saleFeedJoin events to listen to multiple streams on the socket.io websocket.

        Parameters
        ----------
        app_id: :class:`AppID`
            The app_id for the inventory's game.
            Defaults to ``730``.
        currency: :class:`Currency`
            The currency for pricing.
            Defaults to ``EUR``.
        locale: :class:`Locale`
            Whether or not to show only tradable items.
            Defaults to ``en``.
        """
        self.sale_feeds.append({"currency": currency.value, "locale": locale.value, "appid": app_id.value})

    async def _emit_sale_feed_join(self) -> None:
        for sale_feed in self.sale_feeds:
            _log.debug(f"Emitting saleFeedJoin event for {sale_feed} ...")
            await self.ws.emit(
                "saleFeedJoin",
                {
                    "currency": sale_feed["currency"],
                    "locale": sale_feed["locale"],
                    "appid": sale_feed["appid"],
                },
            )
        await self.ws.wait()

    async def close(self) -> None:
        """*coroutine*
        Closes the `aiohttp.ClientSession`.
        """
        # Always close the underlying session of the HTTPClient
        await self.http.close()

        ws = self.ws
        was_connected = self._connected
        self._connected = False

        if not was_connected or ws is None:
            return

        eio = getattr(ws, "eio", None)
        http_session = getattr(eio, "http", None) if eio is not None else None
        if http_session is not None and not getattr(http_session, "closed", False):
            await http_session.close()

    @cached(cache=TTLCache(maxsize=128, ttl=300))
    async def get_items(
        self,
        *,
        app_id: AppID = AppID.csgo,
        currency: Currency = Currency.eur,
        tradable: bool = False,
    ) -> List[Item]:
        """*coroutine*
        Returns a :class:`list` of :class:`Item`.

        Parameters
        ----------
        app_id: :class:`.AppID`
            The app_id for the inventory's game.
            Defaults to ``730``.
        currency: :class:`.Currency`
            The currency for pricing.
            Defaults to ``EUR``.
        tradable: :class:`bool`
            Whether or not to show only tradable items.
            Defaults to ``False``.

        Returns
        -------
        :class:`list` of :class:`Item`
        """

        _tradable = str(tradable).lower()
        params = {
            "app_id": app_id,
            "currency": currency.value,
            "tradable": _tradable,
        }
        data = await self.http.get_items(params=params)
        return [Item(data=item) for item in data]

    @cached(cache=TTLCache(maxsize=128, ttl=300))
    async def get_sales_history(
        self,
        /,
        *market_hash_names,
        app_id: AppID = AppID.csgo,
        currency: Currency = Currency.eur,
    ) -> List[ItemWithSales]:  # sourcery skip: default-mutable-arg
        """*coroutine*
        Returns a :class:`list` of :class:`ItemWithSales`.

        Parameters
        ----------
        *market_hash_names: :class:`str`
            A variable number of market_hash_names to get the sale history for.
            If the function is called without any positional argument,
            the sale history for all items is retrieved.
        app_id: :class:`.AppID`
            The app_id for the inventory's game.
            Defaults to ``730``.
        currency: :class:`.Currency`
            The currency for pricing.
            Defaults to ``EUR``.

        Returns
        -------
        :class:`list` of :class:`ItemWithSales`
        """
        params = {
            "app_id": app_id,
            "currency": currency.value,
        }

        if len(market_hash_names) > 0:
            params["market_hash_name"] = ",".join(market_hash_names)

        data = await self.http.get_sales_history(params=params)
        return [ItemWithSales(data=sale) for sale in data]

    @cached(cache=TTLCache(maxsize=16, ttl=3600))
    async def get_sales_out_of_stock(
        self, *, app_id: AppID = AppID.csgo, currency: Currency = Currency.eur
    ) -> List[ItemOutOfStock]:
        """*coroutine*
        Returns a :class:`list` of :class:`ItemOutOfStock`.

        Parameters
        ----------
        app_id: :class:`.AppID`
            The app_id for the inventory's game.
            Defaults to ``730``.
        currency: :class:`.Currency`
            The currency for pricing.
            Defaults to ``EUR``.

        Returns
        -------
        :class:`list` of :class:`ItemOutOfStock`
        """
        params = {"app_id": app_id, "currency": currency.value}
        data = await self.http.get_sales_out_of_stock(params=params)
        return [ItemOutOfStock(data=sale) for sale in data]

    async def get_account_transactions(self, *, page: int = 1, limit: int = 100, order: str = "desc") -> List[Transaction]:
        """*coroutine*
        Returns a :class:`list` of :class:`Transaction`.

        Parameters
        ----------
        page: :class:`int`
            Pagination Page.
            Defaults to ``1``.
        limit: :class:`int`
            Limit results between ``1`` and ``100``.
            Defaults to ``100``.
        order: :class:`str`
            Order results by asc or desc.
            Defaults to ``desc``.

        Returns
        -------
        :class:`list` of :class:`Transaction`

        Raises
        ------
        :exc:`AuthenticationError`
        """
        params = {"page": page, "limit": limit, "order": order}
        data = await self.http.get_account_transactions(params=params)

        transactions: List[Transaction] = []
        for transaction in data["data"]:
            transactions.append(Transaction(data=transaction))
        return transactions

    async def get_account_balance(self, *, currency: Currency = Currency.eur) -> Balance:
        """*coroutine*
        Returns a :class:`Balance`.

        Parameters
        ----------
        currency: :class:`.Currency`
            The currency of the amounts.
            Defaults to ``EUR``.

        Returns
        -------
        :class:`Balance`

        Raises
        ------
        :exc:`AuthenticationError`
        """
        params = {"currency": currency.value}
        data = await self.http.get_account_balance(params=params)
        return Balance(data=data)

    async def fetch_all_account_transactions(self) -> TransactionAsyncIterator:
        """
        Returns an AsyncIterator that iterates over all transactions of the authenticated client.


        Returns
        -------
        :class:`TransactionAsyncIterator` of :class:`Item`

        Raises
        ------
        :exc:`AuthenticationError`
        """
        return TransactionAsyncIterator(self.http.get_account_transactions)
