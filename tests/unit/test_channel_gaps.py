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

"""Gaps in the updates of a channel are recovered, and the ones that cannot be are reported.

Telegram answers `updates.getChannelDifference` with `channelDifferenceTooLong` once a gap is
too wide, and pushes `updateChannelTooLong` when it has more for a channel than it will send.
The first used to be skipped without a word and the second ended in a log line, so the
application never learned that a channel had to be read again.
"""

from __future__ import annotations as _annotations

import asyncio
from typing import TYPE_CHECKING, Final
from unittest.mock import AsyncMock

import pytest

from pyrogram import Client, raw, types, utils
from pyrogram.errors import PersistentTimestampOutdated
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


def _channel_too_long(*, pts: int | None) -> raw.types.Updates:
    return raw.types.Updates(
        updates=[raw.types.UpdateChannelTooLong(channel_id=_CHANNEL_ID, pts=pts)],
        users=[],
        chats=[],
        date=1,
        seq=1,
    )


async def test_a_channel_too_long_is_recovered_from_the_local_state(
    client: Client,
    telegram: _Telegram,
) -> None:
    await client.storage.set_update_state(UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None))

    # The `pts` of the update is ahead of the local one, and starting from it would skip
    #  everything in between.
    await client.handle_updates(_channel_too_long(pts=_LOCAL_PTS + 1))

    assert telegram.requested_from[0] == _LOCAL_PTS


async def test_a_channel_too_long_without_a_local_state_starts_from_its_own(
    client: Client,
    telegram: _Telegram,
) -> None:
    await client.handle_updates(_channel_too_long(pts=_CURRENT_PTS))

    assert telegram.requested_from == [_CURRENT_PTS]


async def test_a_channel_too_long_with_nothing_to_start_from_requests_nothing(
    client: Client,
    telegram: _Telegram,
) -> None:
    await client.handle_updates(_channel_too_long(pts=None))

    assert telegram.requested_from == []


def _difference(*, pts: int, final: bool) -> raw.types.updates.ChannelDifference:
    return raw.types.updates.ChannelDifference(
        pts=pts, new_messages=[], other_updates=[], chats=[_channel()], users=[], final=final
    )


@pytest.mark.parametrize("ids", [_PEER_ID, None], ids=["one-channel", "every-state"])
async def test_an_outdated_answer_is_requested_again(client: Client, ids: int | None) -> None:
    client.retry_delay = 0
    client.invoke = AsyncMock(
        side_effect=[
            PersistentTimestampOutdated(),
            PersistentTimestampOutdated(),
            _difference(pts=_CURRENT_PTS, final=True),
        ]
    )
    await client.storage.set_update_state(UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None))

    await client.recover_gaps(ids)

    assert [call.args[0].pts for call in client.invoke.await_args_list] == [_LOCAL_PTS] * 3
    [state] = await client.storage.get_update_states(_PEER_ID)
    assert state.pts == _CURRENT_PTS


async def test_a_requested_recovery_that_stays_outdated_raises_and_keeps_its_progress(
    client: Client,
) -> None:
    client.retry_delay = 0
    client.retries = 2
    client.invoke = AsyncMock(
        side_effect=[
            _difference(pts=_LOCAL_PTS + 1, final=False),
            *(PersistentTimestampOutdated() for _ in range(client.retries + 1)),
        ]
    )
    await client.storage.set_update_state(UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None))

    with pytest.raises(PersistentTimestampOutdated):
        await client.recover_gaps(_PEER_ID)

    assert client.invoke.await_count == client.retries + 2
    [state] = await client.storage.get_update_states(_PEER_ID)
    assert state.pts == _LOCAL_PTS + 1


async def test_a_failed_write_does_not_hide_the_cancellation(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await client.storage.set_update_state(UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None))
    client.invoke = AsyncMock(side_effect=asyncio.CancelledError)
    monkeypatch.setattr(client.storage, "set_update_state", AsyncMock(side_effect=OSError))

    with pytest.raises(asyncio.CancelledError):
        await client.recover_gaps()


# Telegram's documented maximum for the `limit` of `updates.getChannelDifference`.
#  https://core.telegram.org/method/updates.getChannelDifference
_MAX_DIFFERENCE_LIMIT: Final[int] = 100000


async def test_a_min_message_of_a_busy_channel_asks_for_a_valid_limit(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested: list[raw.functions.updates.GetChannelDifference] = []

    async def invoke(query: raw.core.TLObject, /) -> raw.core.TLObject:
        assert isinstance(query, raw.functions.updates.GetChannelDifference)
        requested.append(query)

        return raw.types.updates.ChannelDifferenceEmpty(pts=query.pts, final=True)

    monkeypatch.setattr(client, "invoke", invoke)
    pts = _MAX_DIFFERENCE_LIMIT * 2

    # A min user in the batch is what makes `handle_updates` ask for the difference.
    await client.handle_updates(
        raw.types.Updates(
            updates=[
                raw.types.UpdateNewChannelMessage(
                    message=raw.types.Message(
                        id=1,
                        peer_id=raw.types.PeerChannel(channel_id=_CHANNEL_ID),
                        date=1,
                        message="",
                        entities=[],
                        restriction_reason=[],
                    ),
                    pts=pts,
                    pts_count=1,
                )
            ],
            users=[raw.types.User(id=1, min=True)],
            chats=[_channel()],
            date=1,
            seq=1,
        )
    )

    assert [query.pts for query in requested] == [pts - 1]
    assert requested[0].limit <= _MAX_DIFFERENCE_LIMIT


async def _dialogs_of(client: Client, /) -> list[types.Dialog]:
    user = raw.types.User(id=1, access_hash=1)

    return [
        await types.Dialog._parse(
            client,
            _dialog(raw.types.PeerChannel(channel_id=_CHANNEL_ID), pts=_CURRENT_PTS),
            {},
            {},
            {_CHANNEL_ID: _channel()},
        ),
        await types.Dialog._parse(
            client,
            _dialog(raw.types.PeerUser(user_id=user.id), pts=None),
            {},
            {user.id: user},
            {},
        ),
    ]


@pytest.fixture
async def client_with_dialogs(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> Client:
    dialogs = await _dialogs_of(client)

    async def get_dialogs() -> AsyncGenerator[types.Dialog]:
        for dialog in dialogs:
            yield dialog

    monkeypatch.setattr(client, "get_dialogs", get_dialogs)

    return client


async def test_a_session_that_knows_no_channel_is_given_the_state_of_each(
    client_with_dialogs: Client,
) -> None:
    await client_with_dialogs._seed_channel_states()

    # Only the channel: a private chat has no state of its own to write.
    assert await client_with_dialogs.storage.get_update_states() == [
        UpdateState(_PEER_ID, _CURRENT_PTS, None, None, None)
    ]


async def test_a_session_that_knows_a_channel_keeps_its_states(
    client_with_dialogs: Client,
) -> None:
    known = [
        UpdateState(0, 1, None, 1, 1),
        UpdateState(_PEER_ID, _LOCAL_PTS, None, None, None),
    ]
    await client_with_dialogs.storage.set_update_state(known)

    await client_with_dialogs._seed_channel_states()

    assert sorted(
        await client_with_dialogs.storage.get_update_states(), key=lambda state: state.id
    ) == sorted(known, key=lambda state: state.id)


async def test_a_bot_is_given_no_channel_states(client_with_dialogs: Client) -> None:
    await client_with_dialogs.storage.is_bot(True)

    await client_with_dialogs._seed_channel_states()

    assert await client_with_dialogs.storage.get_update_states() == []
