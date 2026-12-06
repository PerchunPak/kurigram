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

import pyrogram
from pyrogram import raw, types, utils

from ..object import Object
from ..update import Update


class ChannelDifferenceTooLong(Object, Update):
    """Too many updates were missed in a channel to recover them one by one.

    The updates between the last known state and the one in ``dialog`` are skipped.
    Telegram recommends refetching the history of the channel in this case.
    See https://core.telegram.org/constructor/updates.channelDifferenceTooLong

    Parameters:
        dialog (:obj:`~pyrogram.types.Dialog`):
            Dialog of the channel in its current state, the one recovery continues from.

        channel (:obj:`~pyrogram.types.Chat`):
            Channel the skipped updates belong to.
    """

    def __init__(
        self,
        *,
        client: pyrogram.Client | None = None,
        dialog: types.Dialog,
        channel: types.Chat,
    ):
        super().__init__(client)

        self.dialog = dialog
        self.channel = channel

    @staticmethod
    async def _parse(
        client: pyrogram.Client,
        difference: raw.types.updates.ChannelDifferenceTooLong,
        users: dict[int, raw.base.User],
        chats: dict[int, raw.base.Chat],
    ) -> ChannelDifferenceTooLong:
        messages = {
            utils.get_peer_id(message.peer_id): await types.Message._parse(
                client, message, users, chats, replies=0
            )
            for message in difference.messages
            if not isinstance(message, raw.types.MessageEmpty)
        }

        dialog = await types.Dialog._parse(client, difference.dialog, messages, users, chats)

        return ChannelDifferenceTooLong(
            dialog=dialog,
            channel=dialog.chat,
            client=client,
        )
