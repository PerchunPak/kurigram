#  Kurigram - Telegram MTProto API Client Library for Python
#
#  Copyright (C) 2017-present Dan <https://github.com/delivrance>
#  Copyright (C) 2024-present KurimuzonAkuma <https://github.com/KurimuzonAkuma>
#
#  This file is part of Kurigram.
#
#  Kurigram is free software: you can redistribute it and/or modify
#  it under the terms of the GNU Lesser General Public License as published
#  by the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  Kurigram is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#  GNU Lesser General Public License for more details.
#
#  You should have received a copy of the GNU Lesser General Public License
#  along with Kurigram. If not, see <https://www.gnu.org/licenses/>.

from __future__ import annotations as _annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from pyrogram.errors import FloodWait
from pyrogram.session import session as session_module
from pyrogram.session.session import Session

if TYPE_CHECKING:
    from pyrogram.raw.core import TLObject


class FakeClient:
    name = "test"

    def __init__(self) -> None:
        self.flood_wait_until: dict[str, float] = {}


class _Session(Session):
    """A session whose `send()` always raises FloodWait, without the real transport."""

    def __init__(self, seconds) -> None:
        self.is_started = asyncio.Event()
        self.is_started.set()
        self.client = FakeClient()
        self._auth_key_gone = asyncio.Event()
        self.seconds = seconds
        self.send_calls = 0

    async def send(
        self,
        data: TLObject,
        wait_response: bool = True,
        timeout: float = Session.WAIT_TIMEOUT,
    ) -> TLObject:
        self.send_calls += 1
        raise FloodWait(self.seconds)


class _Query:
    QUALNAME = "test.Query"


@pytest.mark.asyncio
async def test_flood_wait_with_no_parsed_seconds_reraises() -> None:
    # `FloodWait.seconds` is `int | None`: when Telegram's message doesn't match the
    #  expected pattern, `amount` ends up None, and `amount > sleep_threshold >= 0`
    #  raised TypeError instead of the intended FloodWait re-raise.
    session = _Session(seconds=None)

    with pytest.raises(FloodWait):
        await session.invoke(_Query())

    assert session.send_calls == 1


@pytest.mark.asyncio
async def test_flood_wait_past_threshold_reraises() -> None:
    session = _Session(seconds=999)

    with pytest.raises(FloodWait):
        await session.invoke(_Query(), sleep_threshold=10)

    assert session.send_calls == 1


class _Clock:
    """Stands in for `time.monotonic` and `asyncio.sleep`, so no test really waits."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class _Telegram(Session):
    """Answers each method with a flood wait as many times as told, then with "ok"."""

    def __init__(self, client: FakeClient, floods: dict[str, list[int]]) -> None:
        self.is_started = asyncio.Event()
        self.is_started.set()
        self._auth_key_gone = asyncio.Event()
        self.client = client
        self.floods = floods
        self.sent: list[str] = []

    async def send(
        self,
        data: TLObject,
        wait_response: bool = True,
        timeout: float = Session.WAIT_TIMEOUT,
    ) -> TLObject:
        name = data.QUALNAME.split(".", 1)[1]
        self.sent.append(name)

        if self.floods.get(name):
            raise FloodWait(self.floods[name].pop(0))

        return "ok"  # ty: ignore[invalid-return-type]


class _Named:
    def __init__(self, name: str) -> None:
        self.QUALNAME = f"functions.{name}"


_RESOLVE = _Named("contacts.ResolveUsername")
_GET_CHAT = _Named("channels.GetFullChannel")


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    clock = _Clock()
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(session_module.asyncio, "sleep", clock.sleep)
    return clock


@pytest.mark.asyncio
async def test_a_flooded_method_is_not_sent_again_until_the_wait_is_over(
    clock: _Clock,
) -> None:
    client = FakeClient()
    first = _Telegram(client, {"contacts.ResolveUsername": [300]})

    with pytest.raises(FloodWait):
        await first.invoke(_RESOLVE, sleep_threshold=10)

    # another session of the same account, later on
    clock.now += 100
    second = _Telegram(client, {})

    with pytest.raises(FloodWait) as raised:
        await second.invoke(_RESOLVE, sleep_threshold=10)

    assert second.sent == []
    assert raised.value.seconds == 200

    # with a threshold above what is left, it waits that out and then sends
    assert await second.invoke(_RESOLVE, sleep_threshold=600) == "ok"
    assert clock.slept == [200]
    assert second.sent == ["contacts.ResolveUsername"]


@pytest.mark.asyncio
async def test_a_flood_wait_holds_back_only_its_own_method(clock: _Clock) -> None:
    session = _Telegram(FakeClient(), {"contacts.ResolveUsername": [300]})

    with pytest.raises(FloodWait):
        await session.invoke(_RESOLVE, sleep_threshold=10)

    assert await session.invoke(_GET_CHAT, sleep_threshold=10) == "ok"
    assert clock.slept == []


@pytest.mark.asyncio
async def test_a_flood_wait_within_the_threshold_is_slept_through(clock: _Clock) -> None:
    session = _Telegram(FakeClient(), {"contacts.ResolveUsername": [5, 7]})

    assert await session.invoke(_RESOLVE, sleep_threshold=10) == "ok"
    assert clock.slept == [5, 7]
    assert session.sent == ["contacts.ResolveUsername"] * 3


class _AnsweredLate(_Telegram):
    """A request already in flight when another one got a longer flood wait."""

    def __init__(self, client: FakeClient, other_until: float) -> None:
        super().__init__(client, {"contacts.ResolveUsername": [20]})
        self.other_until = other_until

    async def send(
        self,
        data: TLObject,
        wait_response: bool = True,
        timeout: float = Session.WAIT_TIMEOUT,
    ) -> TLObject:
        self.client.flood_wait_until["contacts.ResolveUsername"] = self.other_until
        return await super().send(data, wait_response, timeout)


@pytest.mark.asyncio
async def test_a_shorter_flood_wait_does_not_cut_a_longer_one(clock: _Clock) -> None:
    session = _AnsweredLate(FakeClient(), other_until=clock.now + 300)

    with pytest.raises(FloodWait):
        await session.invoke(_RESOLVE, sleep_threshold=10)

    assert session.client.flood_wait_until["contacts.ResolveUsername"] == clock.now + 300
