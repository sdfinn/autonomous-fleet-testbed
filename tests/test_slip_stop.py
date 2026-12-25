# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Acting on a slip verdict (nav_fleet/slip_stop.py). Pure logic, no ROS."""
from nav_fleet.scan_motion import (
    VERDICT_IDLE, VERDICT_OK, VERDICT_SLIP, VERDICT_SUSPECT, VERDICT_UNKNOWN,
)
from nav_fleet.slip_stop import (
    BACKWARD, BLOCK_STALE_S, CLEAR, FORWARD, DirectionBlock, SlipStop, refuses,
)

W = 0.5     # one slip_monitor window, seconds


def test_nothing_is_blocked_while_the_wheels_and_the_walls_agree():
    stop = SlipStop()
    for verdict in (VERDICT_IDLE, VERDICT_OK, VERDICT_SUSPECT, VERDICT_UNKNOWN):
        assert stop.update(verdict, 0.25, 0.0, W) == CLEAR
    assert stop.stops == 0


def test_a_confirmed_slip_blocks_the_direction_the_wheels_were_pushing_in():
    stop = SlipStop()
    assert stop.update(VERDICT_SLIP, 0.24, 0.0, W) == FORWARD
    assert SlipStop().update(VERDICT_SLIP, -0.15, 0.0, W) == BACKWARD


def test_the_block_outlasts_the_slip_the_wheels_stopping_does_not_lift_it():
    """2026-12-25: 'slip' ended (idle) each time the wheels paused, three times."""
    stop = SlipStop()
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    for _ in range(40):                       # 20 s standing still
        assert stop.update(VERDICT_IDLE, 0.0, 0.0, W) == FORWARD
    assert stop.stops == 1


def test_backing_off_lifts_the_block():
    stop = SlipStop(back_off_m=0.08)
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    assert stop.update(VERDICT_OK, -0.10, 0.0, W) == FORWARD      # 5 cm back: not yet
    assert stop.update(VERDICT_OK, -0.10, 0.0, W) == CLEAR        # 10 cm back


def test_wheels_turning_toward_the_thing_never_lift_the_block():
    stop = SlipStop()
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    for _ in range(20):
        assert stop.update(VERDICT_UNKNOWN, 0.24, 0.0, W) == FORWARD


def test_turning_away_lifts_the_block():
    stop = SlipStop(turn_away_rad=0.8)
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    assert stop.update(VERDICT_IDLE, 0.0, -1.0, W) == FORWARD     # 0.5 rad
    assert stop.update(VERDICT_IDLE, 0.0, 1.0, W) == CLEAR        # 1.0 rad, either way


def test_a_second_slip_after_backing_off_counts_as_a_second_stop():
    stop = SlipStop()
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)                       # same slip, still one
    assert stop.stops == 1
    stop.update(VERDICT_OK, -0.2, 0.0, W)
    assert stop.blocked == CLEAR
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    assert stop.stops == 2


def test_a_slip_while_backing_off_blocks_backward_instead():
    stop = SlipStop()
    stop.update(VERDICT_SLIP, 0.24, 0.0, W)
    assert stop.update(VERDICT_SLIP, -0.15, 0.0, W) == BACKWARD


def test_only_commands_in_the_blocked_direction_are_refused():
    assert refuses(FORWARD, 0.25)
    assert not refuses(FORWARD, -0.15)        # Nav2's back-up recovery passes
    assert not refuses(FORWARD, 0.0)          # so does a turn on the spot
    assert not refuses(FORWARD, 0.01)         # and the tiny forward speed inside one
    assert refuses(BACKWARD, -0.15)
    assert not refuses(BACKWARD, 0.25)
    assert not refuses(CLEAR, 0.25)


def test_the_wheel_side_obeys_a_fresh_block_and_forgets_a_stale_one():
    block = DirectionBlock()
    assert not block.refuses(0.25, now=100.0)           # never heard: nothing blocked
    block.update(1, now=100.0)
    assert block.refuses(0.25, now=100.5)
    assert not block.refuses(-0.15, now=100.5)
    # slip_monitor died: its last word must not trap the robot for ever.
    assert not block.refuses(0.25, now=100.0 + BLOCK_STALE_S)
    block.update(0, now=101.0)
    assert not block.refuses(0.25, now=101.1)
