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

import datetime
from typing import Any, Dict

from .enums import Currency

__all__ = ("Balance",)


class Balance:
    """Represents the balance of a seller account."""

    __slots__ = (
        "_currency",
        "_current",
        "_held",
        "_pending",
        "_updated_at",
    )

    def __init__(self, *, data: Dict[str, Any]) -> None:
        self._currency: str = data.get("currency", Currency.eur.value)
        self._current: float = data.get("current", 0.0)
        self._pending: float = data.get("pending", 0.0)
        self._held: float = data.get("held", 0.0)
        self._updated_at: int = data.get("updated_at", 0)

    def __repr__(self) -> str:
        return f"Balance(data={{'currency': {self._currency!r}, 'current': {self._current!r}, 'pending': {self._pending!r}, 'held': {self._held!r}, 'updated_at': {self._updated_at!r}}})"

    @property
    def currency(self) -> Currency:
        """:class:`Currency`: Returns the currency of the amounts."""
        return Currency(self._currency)

    @property
    def current(self) -> float:
        """:class:`float`: Returns the current balance."""
        return self._current

    @property
    def pending(self) -> float:
        """:class:`float`: Returns money of sales that the payment provider hasn't settled yet."""
        return self._pending

    @property
    def held(self) -> float:
        """:class:`float`: Returns the sale amounts of sold trade-protected items."""
        return self._held

    @property
    def updated_at(self) -> datetime.datetime:
        """:class:`datetime.datetime`: Returns the date and time the balance was updated last."""
        return datetime.datetime.fromtimestamp(self._updated_at)
