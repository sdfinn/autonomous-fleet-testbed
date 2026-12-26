# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""sim_wheel_hold: the simulator's stand-in for the real driver's wheel hold.

Needs rclpy (a bare context, no Gazebo); skipped where ROS 2 is not installed.
"""
import time

import pytest
pytest.importorskip('rclpy', reason='live-ROS tier: needs a ROS2 environment')
import rclpy  # noqa: E402
from geometry_msgs.msg import Twist  # noqa: E402
from std_msgs.msg import Bool, Int8  # noqa: E402

from nav_fleet import hold_input  # noqa: E402
from nav_fleet.sim_wheel_hold import SimWheelHold  # noqa: E402


@pytest.fixture(scope='module', autouse=True)
def ros_context():
    if not rclpy.ok():
        rclpy.init()
    yield
    rclpy.try_shutdown()


@pytest.fixture
def gate():
    node = SimWheelHold()
    sent = []
    node._pub.publish = sent.append          # what would reach Gazebo
    yield node, sent
    node.destroy_node()


def _forward(speed=0.3):
    msg = Twist()
    msg.linear.x = speed
    return msg


def test_commands_pass_straight_through_while_the_guard_says_clear(gate):
    node, sent = gate
    node._hold_cb(Bool(data=False))
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == pytest.approx(0.3)


def test_a_hold_stops_the_wheels_at_once_and_zeroes_every_later_command(gate):
    node, sent = gate
    node._hold_cb(Bool(data=False))
    node._cmd_cb(_forward())
    node._hold_cb(Bool(data=True))
    assert sent[-1].linear.x == 0.0              # stopped by the hold message itself
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == 0.0 and sent[-1].angular.z == 0.0


def test_releasing_the_hold_lets_nav2_carry_on(gate):
    """Nav2 is never told about the hold: the same commands simply get through again."""
    node, sent = gate
    node._hold_cb(Bool(data=True))
    node._cmd_cb(_forward())
    node._hold_cb(Bool(data=False))
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == pytest.approx(0.3)


def test_no_word_from_the_guard_means_no_motion(gate):
    """A mission does not drive blind: a guard that never started holds the robot."""
    node, sent = gate
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == 0.0


def test_a_guard_that_goes_silent_holds_the_robot(gate, monkeypatch):
    node, sent = gate
    node._hold_cb(Bool(data=False))
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == pytest.approx(0.3)
    real_time = time.time
    monkeypatch.setattr('nav_fleet.sim_wheel_hold.time.time',
                        lambda: real_time() + 2 * hold_input.HOLD_STALE_S)
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == 0.0


def test_with_the_guard_optional_silence_means_nothing(gate):
    node, sent = gate
    node.set_parameters([rclpy.parameter.Parameter('obstacle_guard_required', value=False)])
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == pytest.approx(0.3)


def test_a_slip_block_refuses_that_direction_and_lets_backing_up_through(gate):
    """The real driver's other rule (slip_stop.py), applied the same way here."""
    node, sent = gate
    node._hold_cb(Bool(data=False))
    node._slip_block_cb(Int8(data=1))
    assert sent[-1].linear.x == 0.0              # stopped by the message itself
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == 0.0
    node._cmd_cb(_forward(-0.15))
    assert sent[-1].linear.x == pytest.approx(-0.15)
    assert node.slip_refusals == 1
    node._slip_block_cb(Int8(data=0))
    node._cmd_cb(_forward())
    assert sent[-1].linear.x == pytest.approx(0.3)


def test_a_slip_block_makes_the_stand_in_wait_then_back_out_like_the_driver(gate, monkeypatch):
    node, sent = gate
    clock = [5000.0]
    monkeypatch.setattr('nav_fleet.sim_wheel_hold.time.time', lambda: clock[0])
    node._hold_cb(Bool(data=False))
    node._cmd_cb(_forward())
    node._slip_block_cb(Int8(data=1))
    backing = None
    for _ in range(45):
        clock[0] += 0.1
        node._hold_cb(Bool(data=False))
        node._slip_block_cb(Int8(data=1))
        node._cmd_cb(_forward())
        before = len(sent)
        node._stall_tick()
        if len(sent) > before and sent[-1].linear.x < 0:
            backing = sent[-1]
            break
        assert all(m.linear.x == 0.0 for m in sent[before:])   # waiting: nothing moves
    assert backing is not None and backing.linear.x == pytest.approx(-0.10)
    assert node._stall.stalls == 1
