# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Two stalls at one spot give a goal up; stalls far apart do not."""
from nav_fleet.stall_spots import StallSpots


def test_the_first_stall_does_not_give_the_goal_up():
    assert StallSpots().stalled((1.0, 2.0)) is False


def test_a_second_stall_within_thirty_centimeters_gives_the_goal_up():
    spots = StallSpots()
    spots.stalled((1.0, 2.0))
    assert spots.stalled((1.2, 2.1)) is True


def test_a_second_stall_somewhere_else_does_not():
    spots = StallSpots()
    spots.stalled((1.0, 2.0))
    assert spots.stalled((1.0, 2.5)) is False
    assert spots.stalled((1.05, 2.45)) is True      # back at the second place


def test_a_new_goal_starts_the_count_again():
    spots = StallSpots()
    spots.stalled((1.0, 2.0))
    spots.new_goal()
    assert spots.stalled((1.0, 2.0)) is False
