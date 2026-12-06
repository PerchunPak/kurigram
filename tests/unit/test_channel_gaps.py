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

"""A channel whose missed updates cannot be recovered one by one is still accounted for.

Telegram answers `updates.getChannelDifference` with `channelDifferenceTooLong` once the gap
is too wide. Recovery used to skip that gap without a word, so the application never learned
that it had to read the channel again.
"""

from __future__ import annotations as _annotations

from typing import TYPE_CHECKING, Final

import pytest

from pyrogram import Client, raw, types, utils
from pyrogram.handlers import ChannelDifferenceTooLongHandler
from pyrogram.storage import UpdateState

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

_CHANNEL_ID: Final[int] = 1000000000
_PEER_ID: Final[int] = utils.get_channel_id(_CHANNEL_ID)

_LOCAL_PTS: Final[int] = 10
_CURRENT_PTS: Final[int] = 50
_UNREAD: Final[int] = 7


def _channel() -> raw.types.Channel:
    return raw.types.Channel(
        id=_CHANNEL_ID,
        title="news",
        photo=raw.types.ChatPhotoEmpty(),
        date=1,
        broadcast=True,
        access_hash=1,
        usernames=[],
        restriction_reason=[],
    )


def _dialog(peer: raw.base.Peer, /, *, pts: int | None) -> raw.types.Dialog:
    return raw.types.Dialog(
        peer=peer,
        top_message=0,
        read_inbox_max_id=0,
        read_outbox_max_id=0,
        unread_count=_UNREAD,
        unread_mentions_count=0,
        unread_reactions_count=0,
        unread_poll_votes_count=0,
        notify_settings=raw.types.PeerNotifySettings(),
        pts=pts,
    )


class _Telegram:
    """Answers a channel difference the way Telegram does on either side of a wide gap."""

    def __init__(self) -> None:
        self.requested_from: list[int] = []

    async def invoke(self, query: raw.core.TLObject, /) -> raw.core.TLObject:
        if not isinstance(query, raw.functions.updates.GetChannelDifference):
            raise AssertionError(f"Unexpected request: {query.QUALNAME}")

        self.requested_from.append(query.pts)

        if query.pts < _CURRENT_PTS:
            return raw.types.updates.ChannelDifferenceTooLong(
                dialog=_dialog(raw.types.PeerChannel(channel_id=_CHANNEL_ID), pts=_CURRENT_PTS),
                messages=[],
                chats=[_channel()],
                users=[],
                final=True,
            )

        return raw.types.updates.ChannelDifferenceEmpty(pts=query.pts, final=True)


async def _resolve_offline(peer_id: int | str, /) -> raw.types.InputPeerChannel:
    return raw.types.InputPeerChannel(channel_id=_CHANNEL_ID, access_hash=1)


@pytest.fixture
def telegram() -> _Telegram:
    return _Telegram()


@pytest.fixture
async def client(
    telegram: _Telegram,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[Client]:
    client = Client(name="channel_gaps_probe", in_memory=True)

    monkeypatch.setattr(client, "invoke", telegram.invoke)
    monkeypatch.setattr(client, "resolve_peer", _resolve_offline)
    await client.storage.open()

    yield client

    await client.storage.close()


async def test_a_difference_too_long_reaches_its_handler(
    client: Client,
    telegram: _Telegram,
) -> None:
    received: list[types.ChannelDifferenceTooLong] = []

    async def record(client: Client, difference: types.ChannelDifferenceTooLong, /) -> None:
        received.append(difference)

    client.add_handler(ChannelDifferenceTooLongHandler(record))
    await client.storage.set_update_state(UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None))

    await client.dispatcher.start()
    await client.recover_gaps(_PEER_ID)
    await client.dispatcher.stop()

    assert [difference.channel.id for difference in received] == [_PEER_ID]
    assert received[0].dialog.unread_messages_count == _UNREAD
    # Recovery goes on from the state the difference carried, and stops there.
    assert telegram.requested_from == [_LOCAL_PTS, _CURRENT_PTS]
    assert await client.storage.get_update_states(_PEER_ID) == [
        UpdateState(_PEER_ID, _CURRENT_PTS, None, None, None)
    ]
