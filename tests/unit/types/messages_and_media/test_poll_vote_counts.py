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

import pytest

from pyrogram import raw, types


def _media(
    voters: list[int | None],
    total_voters: int,
) -> raw.types.MessageMediaPoll:
    options = [str(index).encode() for index in range(len(voters))]

    return raw.types.MessageMediaPoll(
        poll=raw.types.Poll(
            id=1,
            question=raw.types.TextWithEntities(text="Tea?", entities=[]),
            answers=[
                raw.types.PollAnswer(
                    text=raw.types.TextWithEntities(text="Option", entities=[]),
                    option=option,
                )
                for option in options
            ],
            hash=0,
        ),
        results=raw.types.PollResults(
            results=[
                raw.types.PollAnswerVoters(
                    option=option,
                    chosen=index == 0,
                    voters=count,
                    recent_voters=None if count is None else [],
                )
                for index, (option, count) in enumerate(zip(options, voters, strict=True))
            ],
            total_voters=total_voters,
        ),
    )


@pytest.mark.parametrize(
    ("voters", "counts", "percentages"),
    [
        # Telegram omits `voters` while the results are hidden, even after a vote
        ([None, None], [0, 0], [0, 0]),
        ([3, 1], [3, 1], [75, 25]),
    ],
)
async def test_poll_option_counts(
    voters: list[int | None],
    counts: list[int],
    percentages: list[int],
) -> None:
    poll = await types.Poll._parse(None, _media(voters, total_voters=4))

    assert [option.voter_count for option in poll.options] == counts
    assert [option.vote_percentage for option in poll.options] == percentages
    assert poll.total_voter_count == 4
    assert poll.chosen_option_ids == [0]
