# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The stall response: stop, wait for the pack to recover, back out, carry on.

Pure logic, no ROS. Numbers in these tests come from the robot: at rest the pack read
11.74 V, driving 11.5 V, turning 11.33 V; against the desk chair on 2026-12-25 it fell
to 9.74 V and read 11.49 V once the motors stopped.
"""
import pytest

from nav_fleet.slip_stop import BACKWARD, CLEAR, FORWARD
from nav_fleet.stall_response import (BACK_OUT_M, BACK_OUT_SPEED_MPS, BACKING, IDLE,
                                      WAIT_MIN_S, WAITING, StallResponse)

DT = 0.1


def run(resp, t, seconds, blocked=CLEAR, lin=0.2, ang=0.0, volts=None, held=False):
    """Step the response at 10 Hz; returns (time, list of what it commanded)."""
    out = []
    for _ in range(int(round(seconds / DT))):
        t += DT
        out.append(resp.step(t, blocked, lin, ang, volts=volts, held=held))
    return t, out


def rested(volts=11.74):
    """A response that has seen the pack at rest."""
    resp = StallResponse()
    t, _ = run(resp, 0.0, 2.0, lin=0.0, volts=volts)
    return resp, t


def test_ordinary_driving_is_left_alone():
    resp, t = rested()
    t, out = run(resp, t, 5.0, lin=0.2, volts=11.5)
    t, out2 = run(resp, t, 5.0, lin=0.0, ang=0.5, volts=11.33)
    assert all(o is None for o in out + out2)
    assert resp.state == IDLE and resp.stalls == 0


def test_a_slip_block_stops_the_wheels_and_waits():
    resp = StallResponse()
    t, out = run(resp, 0.0, 1.0, blocked=FORWARD)
    assert out[0] == (0.0, 0.0)
    assert resp.state == WAITING and resp.stalls == 1 and resp.cause == 'slip'


def test_after_the_wait_it_backs_out_ten_centimeters_then_hands_back_to_nav2():
    resp = StallResponse()
    t, _ = run(resp, 0.0, WAIT_MIN_S, blocked=FORWARD)
    t, out = run(resp, t, 5.0, blocked=FORWARD)
    backing = [o for o in out if o is not None and o[0] != 0.0]
    assert all(o == (-BACK_OUT_SPEED_MPS, 0.0) for o in backing)
    assert len(backing) * DT * BACK_OUT_SPEED_MPS == pytest.approx(BACK_OUT_M, abs=0.02)
    assert out[-1] is None and resp.state == IDLE     # Nav2's commands pass again
    assert resp.stalls == 1


def test_a_block_against_backward_motion_is_backed_out_of_forward():
    resp = StallResponse()
    t, _ = run(resp, 0.0, WAIT_MIN_S, blocked=BACKWARD, lin=-0.1)
    t, out = run(resp, t, 0.5, blocked=BACKWARD, lin=-0.1)
    assert out[-1] == (BACK_OUT_SPEED_MPS, 0.0)


def test_a_voltage_sag_under_drive_is_a_stall_without_any_slip_verdict():
    resp, t = rested(11.74)
    t, out = run(resp, t, 0.8, lin=0.2, volts=9.9)       # not yet: one second is asked
    assert all(o is None for o in out)
    t, out = run(resp, t, 0.5, lin=0.2, volts=9.74)
    assert out[-1] == (0.0, 0.0)
    assert resp.state == WAITING and resp.cause == 'sag' and resp.stalls == 1


def test_a_sag_shorter_than_a_second_is_not_a_stall():
    resp, t = rested(11.74)
    t, _ = run(resp, t, 0.5, lin=0.2, volts=10.0)
    t, out = run(resp, t, 3.0, lin=0.2, volts=11.5)
    assert all(o is None for o in out) and resp.stalls == 0


def test_it_does_not_back_out_until_the_pack_has_come_back():
    resp, t = rested(11.74)
    t, _ = run(resp, t, 1.5, lin=0.2, volts=9.74)        # stall
    t, out = run(resp, t, 10.0, lin=0.2, volts=10.1)     # motors off, pack still low
    assert all(o == (0.0, 0.0) for o in out) and resp.state == WAITING
    t, out = run(resp, t, 0.3, lin=0.2, volts=11.49)     # recovered
    assert resp.state == BACKING and out[-1] == (-BACK_OUT_SPEED_MPS, 0.0)


def test_the_wait_is_never_shorter_than_its_minimum_even_with_a_good_pack():
    resp, t = rested(11.74)
    t, _ = run(resp, t, 0.1, blocked=FORWARD, volts=11.7)
    t, out = run(resp, t, WAIT_MIN_S - 0.5, blocked=FORWARD, volts=11.7)
    assert all(o == (0.0, 0.0) for o in out)


def test_a_sag_in_a_turn_on_the_spot_stops_and_waits_but_has_nothing_to_back_out_of():
    resp, t = rested(11.74)
    t, _ = run(resp, t, 1.5, lin=0.0, ang=0.5, volts=9.8)
    assert resp.state == WAITING
    t, out = run(resp, t, WAIT_MIN_S + 0.5, lin=0.0, ang=0.5, volts=11.5)
    assert resp.state == IDLE and all(o is None or o == (0.0, 0.0) for o in out)


def test_backing_out_stops_if_the_wheels_slip_that_way_too():
    resp = StallResponse()
    t, _ = run(resp, 0.0, WAIT_MIN_S + 0.3, blocked=FORWARD)
    assert resp.state == BACKING
    t, out = run(resp, t, 0.2, blocked=BACKWARD)
    assert out[0] == (0.0, 0.0) and resp.state == WAITING and resp.stalls == 2


def test_a_hold_pauses_the_back_out_and_the_distance_still_comes_to_ten_centimeters():
    resp = StallResponse()
    t, _ = run(resp, 0.0, WAIT_MIN_S + 0.3, blocked=FORWARD)
    t, held = run(resp, t, 1.0, blocked=FORWARD, held=True)
    assert all(o == (0.0, 0.0) for o in held) and resp.state == BACKING
    t, out = run(resp, t, 3.0, blocked=FORWARD)
    assert resp.state == IDLE


def test_a_back_out_that_stays_held_gives_up_after_its_time_limit():
    resp = StallResponse()
    t, _ = run(resp, 0.0, WAIT_MIN_S + 0.3, blocked=FORWARD)
    t, out = run(resp, t, 10.0, blocked=FORWARD, held=True)
    assert resp.state == IDLE and out[-1] is None


def test_the_same_block_is_answered_once_not_again_and_again():
    """After a back-out that did not lift the block, the driver's own refusal still
    holds; the response does not loop."""
    resp = StallResponse()
    t, _ = run(resp, 0.0, 12.0, blocked=FORWARD)
    assert resp.state == IDLE and resp.stalls == 1


def test_a_new_block_after_the_old_one_lifted_is_a_second_stall():
    resp = StallResponse()
    t, _ = run(resp, 0.0, 8.0, blocked=FORWARD)
    t, _ = run(resp, t, 1.0, blocked=CLEAR)
    t, _ = run(resp, t, 0.2, blocked=FORWARD)
    assert resp.stalls == 2 and resp.state == WAITING


def test_no_voltage_at_all_is_the_simulator_and_only_the_slip_side_works():
    resp = StallResponse()
    t, out = run(resp, 0.0, 5.0, lin=0.2, volts=None)
    assert all(o is None for o in out)
