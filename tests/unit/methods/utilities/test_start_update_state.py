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

"""`start()` writes the common update state from `updates.getState` when it has to.

A client that skips what arrived offline starts from the current state. Kept, the state of
the previous run reads as a gap in the first packet of the common sequence, and filling it
delivers the updates the client was asked to skip.
"""

from __future__ import annotations as _annotations

from typing import TYPE_CHECKING, Final

from pyrogram.storage import UpdateState

if TYPE_CHECKING:
    import pytest

    from pyrogram import Client

# Behind every field of the state the `offline_client` fixture answers `updates.getState` with.
_PREVIOUS_RUN: Final[UpdateState] = UpdateState(0, 0, 0, 0, 0)
_CURRENT: Final[UpdateState] = UpdateState(0, 1, 1, 1, 1)


async def _start_after_a_previous_run(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    connect = client.connect

    async def connect_to_a_session_with_a_state() -> bool:
        is_authorized = await connect()
        await client.storage.set_update_state(_PREVIOUS_RUN)

        return is_authorized

    monkeypatch.setattr(client, "connect", connect_to_a_session_with_a_state)

    await client.start()


async def test_skipping_updates_starts_from_the_current_state(
    offline_client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offline_client.skip_updates = True

    await _start_after_a_previous_run(offline_client, monkeypatch)

    try:
        assert await offline_client.storage.get_update_states(0) == [_CURRENT]
    finally:
        await offline_client.stop()


async def test_recovering_updates_keeps_the_previous_state(
    offline_client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offline_client.skip_updates = False

    # Only the stored state is under test, not what recovering it would fetch.
    async def recover_nothing() -> None:
        return None

    monkeypatch.setattr(offline_client, "_seed_channel_states", recover_nothing)
    monkeypatch.setattr(offline_client, "recover_gaps", recover_nothing)

    await _start_after_a_previous_run(offline_client, monkeypatch)

    try:
        assert await offline_client.storage.get_update_states(0) == [_PREVIOUS_RUN]
    finally:
        await offline_client.stop()
