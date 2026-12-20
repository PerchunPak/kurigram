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

"""The update state of a channel the user is not in is dropped.

Telegram answers `updates.getChannelDifference` for a public channel the user is not in,
so a state kept after leaving one made every start deliver the channel's new messages.
"""

from __future__ import annotations as _annotations

from typing import TYPE_CHECKING, Final

import pytest

from pyrogram import Client, raw, utils
from pyrogram.errors import UserNotParticipant
from pyrogram.storage import UpdateState

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

_CHANNEL_ID: Final[int] = 1000000000
_PEER_ID: Final[int] = utils.get_channel_id(_CHANNEL_ID)

_LOCAL_PTS: Final[int] = 10
_CURRENT_PTS: Final[int] = 50

_STATE: Final = UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None)


def _channel(*, left: bool = False, min: bool = False) -> raw.types.Channel:
    return raw.types.Channel(
        id=_CHANNEL_ID,
        title="news",
        photo=raw.types.ChatPhotoEmpty(),
        date=1,
        broadcast=True,
        left=left,
        min=min,
        access_hash=1,
        usernames=[],
        restriction_reason=[],
    )


def _message() -> raw.types.Message:
    return raw.types.Message(
        id=1,
        peer_id=raw.types.PeerChannel(channel_id=_CHANNEL_ID),
        date=1,
        message="",
        entities=[],
        restriction_reason=[],
    )


async def _resolve_offline(peer_id: int | str, /) -> raw.types.InputPeerChannel:
    return raw.types.InputPeerChannel(channel_id=_CHANNEL_ID, access_hash=1)


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[Client]:
    client = Client(name="left_channel_probe", in_memory=True)

    monkeypatch.setattr(client, "resolve_peer", _resolve_offline)
    await client.storage.open()
    await client.storage.set_update_state(_STATE)

    yield client

    await client.storage.close()


def _answer_difference(
    client: Client, monkeypatch: pytest.MonkeyPatch, channel: raw.base.Chat, /
) -> None:
    async def invoke(query: raw.core.TLObject, /) -> raw.core.TLObject:
        assert isinstance(query, raw.functions.updates.GetChannelDifference)

        return raw.types.updates.ChannelDifference(
            pts=_CURRENT_PTS,
            new_messages=[_message()],
            other_updates=[],
            chats=[channel],
            users=[],
            final=True,
        )

    monkeypatch.setattr(client, "invoke", invoke)


async def test_recovery_drops_the_state_of_a_channel_the_user_left(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answer_difference(client, monkeypatch, _channel(left=True))

    recovered = await client.recover_gaps(_PEER_ID)

    assert recovered == (0, 0)
    assert await client.storage.get_update_states(_PEER_ID) == []


@pytest.mark.parametrize(
    "channel",
    [_channel(), _channel(left=True, min=True)],
    ids=["member", "min"],
)
async def test_recovery_keeps_the_state_of_a_channel_not_known_to_be_left(
    client: Client, monkeypatch: pytest.MonkeyPatch, channel: raw.types.Channel
) -> None:
    _answer_difference(client, monkeypatch, channel)

    recovered = await client.recover_gaps(_PEER_ID)

    assert recovered == (1, 0)
    assert await client.storage.get_update_states(_PEER_ID) == [
        UpdateState(_PEER_ID, _CURRENT_PTS, None, None, None)
    ]


def _update_channel(channel: raw.base.Chat, /) -> raw.types.Updates:
    return raw.types.Updates(
        updates=[raw.types.UpdateChannel(channel_id=_CHANNEL_ID)],
        users=[],
        chats=[channel],
        date=1,
        seq=0,
    )


@pytest.mark.parametrize(
    "channel",
    [
        _channel(left=True),
        raw.types.ChannelForbidden(id=_CHANNEL_ID, access_hash=1, title="news"),
    ],
    ids=["left", "forbidden"],
)
async def test_leaving_from_another_device_drops_the_state(
    client: Client, channel: raw.base.Chat
) -> None:
    await client.handle_updates(_update_channel(channel))

    assert await client.storage.get_update_states(_PEER_ID) == []


async def test_a_change_to_a_joined_channel_keeps_the_state(client: Client) -> None:
    await client.handle_updates(_update_channel(_channel()))

    assert await client.storage.get_update_states(_PEER_ID) == [_STATE]


async def test_leaving_a_channel_drops_the_state(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def invoke(query: raw.core.TLObject, /) -> raw.core.TLObject:
        assert isinstance(query, raw.functions.channels.LeaveChannel)

        return raw.types.Updates(updates=[], users=[], chats=[], date=1, seq=0)

    monkeypatch.setattr(client, "invoke", invoke)

    await client.leave_chat(_PEER_ID)

    assert await client.storage.get_update_states(_PEER_ID) == []


async def test_leaving_a_channel_already_left_drops_the_state(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def invoke(query: raw.core.TLObject, /) -> raw.core.TLObject:
        raise UserNotParticipant

    monkeypatch.setattr(client, "invoke", invoke)

    with pytest.raises(UserNotParticipant):
        await client.leave_chat(_PEER_ID)

    assert await client.storage.get_update_states(_PEER_ID) == []
