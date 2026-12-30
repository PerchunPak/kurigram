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

"""Packets of the common update sequence are applied once each, and a missed one is recovered.

Telegram numbers the `updates` and `updatesCombined` packets with `seq`. A packet starting at
or below the stored `seq` was applied already, and one starting past the next is preceded by a
gap that `updates.getDifference` fills. `handle_updates` stored every `seq` without comparing
it, so a packet sent twice reached the handlers twice and a lost one went unnoticed.
https://core.telegram.org/api/updates
"""

from __future__ import annotations as _annotations

import asyncio
from typing import TYPE_CHECKING, Final
from unittest.mock import AsyncMock

import pytest

from pyrogram import Client, raw
from pyrogram.errors import PersistentTimestampOutdated
from pyrogram.storage import UpdateState

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

_CHANNEL_ID: Final[int] = 1000000000
_USER_ID: Final[int] = 1

_LOCAL_PTS: Final[int] = 100
_LOCAL_DATE: Final[int] = 1000
_LOCAL_SEQ: Final[int] = 10

# Where Telegram is once the gap the tests open is closed: three messages, three packets on.
_CURRENT_PTS: Final[int] = _LOCAL_PTS + 3
_CURRENT_SEQ: Final[int] = _LOCAL_SEQ + 3


def _message(pts: int, /, *, peer: raw.base.Peer) -> raw.types.Message:
    return raw.types.Message(
        id=pts,
        peer_id=peer,
        date=_LOCAL_DATE,
        message="",
        entities=[],
        restriction_reason=[],
    )


def _private_message(pts: int, /) -> raw.types.UpdateNewMessage:
    return raw.types.UpdateNewMessage(
        message=_message(pts, peer=raw.types.PeerUser(user_id=_USER_ID)), pts=pts, pts_count=1
    )


def _channel_message(pts: int, /) -> raw.types.UpdateNewChannelMessage:
    return raw.types.UpdateNewChannelMessage(
        message=_message(pts, peer=raw.types.PeerChannel(channel_id=_CHANNEL_ID)),
        pts=pts,
        pts_count=1,
    )


def _status() -> raw.types.UpdateUserStatus:
    return raw.types.UpdateUserStatus(user_id=_USER_ID, status=raw.types.UserStatusEmpty())


def _packet(
    *updates: raw.base.Update, seq: int, seq_start: int | None = None
) -> raw.types.Updates | raw.types.UpdatesCombined:
    if seq_start is None:
        return raw.types.Updates(
            updates=list(updates), users=[], chats=[], date=_LOCAL_DATE + seq, seq=seq
        )

    return raw.types.UpdatesCombined(
        updates=list(updates),
        users=[],
        chats=[],
        date=_LOCAL_DATE + seq,
        seq_start=seq_start,
        seq=seq,
    )


def _label(update: raw.base.Update) -> str:
    if isinstance(update, raw.types.UpdateNewMessage):
        return f"message {update.message.id}"

    if isinstance(update, raw.types.UpdateNewChannelMessage):
        return f"channel message {update.message.id}"

    return update.QUALNAME


class _Telegram:
    """Answers `updates.getDifference` with the three private messages since the local state."""

    def __init__(self) -> None:
        self.requested: list[raw.functions.updates.GetDifference] = []

    async def invoke(self, query: raw.core.TLObject, /) -> raw.core.TLObject:
        if not isinstance(query, raw.functions.updates.GetDifference):
            raise AssertionError(f"Unexpected request: {query.QUALNAME}")

        self.requested.append(query)
        # Lets a second request in, as a round trip to Telegram would.
        await asyncio.sleep(0)

        return raw.types.updates.Difference(
            new_messages=[
                _message(pts, peer=raw.types.PeerUser(user_id=_USER_ID))
                for pts in range(query.pts + 1, _CURRENT_PTS + 1)
            ],
            new_encrypted_messages=[],
            other_updates=[_status()],
            chats=[],
            users=[],
            state=raw.types.updates.State(
                pts=_CURRENT_PTS,
                qts=0,
                date=_LOCAL_DATE + _CURRENT_SEQ,
                seq=_CURRENT_SEQ,
                unread_count=0,
            ),
        )


@pytest.fixture
def telegram() -> _Telegram:
    return _Telegram()


@pytest.fixture
async def client(
    telegram: _Telegram,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[Client]:
    client = Client(name="common_sequence_probe", in_memory=True)

    monkeypatch.setattr(client, "invoke", telegram.invoke)
    await client.storage.open()
    await client.storage.set_update_state(UpdateState(0, _LOCAL_PTS, None, _LOCAL_DATE, _LOCAL_SEQ))
    # What `Dispatcher.start()` opens, without the workers that would drain the queue.
    client.dispatcher._accepting_updates = True

    yield client

    await client.storage.close()


@pytest.fixture
def dispatched(client: Client, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    labels: list[str] = []

    def enqueue(update: raw.base.Update, **_: object) -> None:
        labels.append(_label(update))

    monkeypatch.setattr(client.dispatcher, "enqueue", enqueue)

    return labels


async def _stored_state(client: Client, /) -> UpdateState:
    [state] = await client.storage.get_update_states(0)

    return state


async def test_the_next_packet_is_applied_and_its_seq_stored(
    client: Client,
    telegram: _Telegram,
    dispatched: list[str],
) -> None:
    await client.handle_updates(_packet(_status(), seq=_LOCAL_SEQ + 1))

    assert dispatched == ["types.UpdateUserStatus"]
    assert (await _stored_state(client)).seq == _LOCAL_SEQ + 1
    assert telegram.requested == []


async def test_a_packet_already_applied_is_not_applied_again(
    client: Client,
    telegram: _Telegram,
    dispatched: list[str],
) -> None:
    await client.handle_updates(_packet(_private_message(_LOCAL_PTS), seq=_LOCAL_SEQ))

    assert dispatched == []
    assert await _stored_state(client) == UpdateState(0, _LOCAL_PTS, None, _LOCAL_DATE, _LOCAL_SEQ)
    assert telegram.requested == []


async def test_a_combined_packet_is_placed_by_its_seq_start(
    client: Client,
    dispatched: list[str],
) -> None:
    await client.handle_updates(
        _packet(_status(), _status(), seq_start=_LOCAL_SEQ + 1, seq=_LOCAL_SEQ + 2)
    )
    # Overlaps the packet before: it starts inside what is applied.
    await client.handle_updates(
        _packet(_status(), _status(), seq_start=_LOCAL_SEQ + 2, seq=_LOCAL_SEQ + 3)
    )

    assert dispatched == ["types.UpdateUserStatus"] * 2
    assert (await _stored_state(client)).seq == _LOCAL_SEQ + 2


async def test_a_gap_is_filled_from_the_difference(
    client: Client,
    telegram: _Telegram,
    dispatched: list[str],
) -> None:
    # Two packets were lost: this one ends where Telegram is.
    await client.handle_updates(
        _packet(_private_message(_CURRENT_PTS), _channel_message(1), seq=_CURRENT_SEQ)
    )

    assert [(query.pts, query.date) for query in telegram.requested] == [(_LOCAL_PTS, _LOCAL_DATE)]
    # The difference carries this packet's private message as well, and no channel's.
    assert dispatched == [
        f"message {_LOCAL_PTS + 1}",
        f"message {_LOCAL_PTS + 2}",
        f"message {_LOCAL_PTS + 3}",
        "types.UpdateUserStatus",
        "channel message 1",
    ]
    assert await _stored_state(client) == UpdateState(
        0, _CURRENT_PTS, None, _LOCAL_DATE + _CURRENT_SEQ, _CURRENT_SEQ
    )


async def test_a_gap_before_the_dispatcher_starts_is_left_to_its_recovery(
    client: Client,
    telegram: _Telegram,
    dispatched: list[str],
) -> None:
    client.dispatcher._accepting_updates = False

    await client.handle_updates(_packet(_private_message(_CURRENT_PTS), seq=_CURRENT_SEQ))

    assert telegram.requested == []
    assert dispatched == [f"message {_CURRENT_PTS}"]
    assert (await _stored_state(client)).seq == _CURRENT_SEQ


async def test_a_gap_with_no_state_to_recover_from_applies_the_packet(
    client: Client,
    dispatched: list[str],
) -> None:
    await client.storage.delete_update_state(0)
    await client.storage.set_update_state(UpdateState(0, None, None, None, _LOCAL_SEQ))

    await client.handle_updates(_packet(_status(), seq=_CURRENT_SEQ))

    assert dispatched == ["types.UpdateUserStatus"]
    assert (await _stored_state(client)).seq == _CURRENT_SEQ


async def test_a_gap_that_could_not_be_fetched_stays_open(
    client: Client,
    dispatched: list[str],
) -> None:
    client.retries = 0
    client.invoke = AsyncMock(side_effect=PersistentTimestampOutdated)

    with pytest.raises(PersistentTimestampOutdated):
        await client.handle_updates(_packet(_private_message(_CURRENT_PTS), seq=_CURRENT_SEQ))

    # The next packet finds the same gap and recovers this one with it.
    assert dispatched == []
    assert await _stored_state(client) == UpdateState(0, _LOCAL_PTS, None, _LOCAL_DATE, _LOCAL_SEQ)


async def test_a_packet_outside_the_sequence_keeps_the_stored_seq(
    client: Client,
    dispatched: list[str],
) -> None:
    await client.handle_updates(_packet(_channel_message(1), seq=0))

    assert dispatched == ["channel message 1"]
    assert (await _stored_state(client)).seq == _LOCAL_SEQ


async def test_packets_handled_at_once_are_taken_in_order(
    client: Client,
    telegram: _Telegram,
    dispatched: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `Session` hands each packet to a task of its own, and both are suspended here
    #  before either stores its `seq`.
    async def fetch_peers(peers: object, /) -> bool:
        await asyncio.sleep(0)

        return False

    monkeypatch.setattr(client, "fetch_peers", fetch_peers)

    await asyncio.gather(
        client.handle_updates(_packet(_status(), seq=_LOCAL_SEQ + 1)),
        client.handle_updates(_packet(_status(), seq=_LOCAL_SEQ + 2)),
    )

    assert telegram.requested == []
    assert dispatched == ["types.UpdateUserStatus"] * 2
    assert (await _stored_state(client)).seq == _LOCAL_SEQ + 2


async def test_recoveries_at_once_fetch_the_difference_once(
    client: Client,
    telegram: _Telegram,
    dispatched: list[str],
) -> None:
    await asyncio.gather(client.recover_gaps(0), client.recover_gaps(0))

    # The second starts from the state the first stored.
    assert [query.pts for query in telegram.requested] == [_LOCAL_PTS, _CURRENT_PTS]
    assert dispatched.count(f"message {_CURRENT_PTS}") == 1
