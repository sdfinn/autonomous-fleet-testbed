# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The hand-goals mapping drive (tools/slam_drive.py): reading the goals a person
typed, and the verdict. No ROS: the driving itself is exercised in the simulator."""
import math

import pytest

from tools import slam_drive


def test_no_goals_means_the_robot_does_not_move():
    assert slam_drive.parse_goals('') == []
    assert slam_drive.parse_goals(None) == []
    assert slam_drive.parse_goals(' ; ') == []


def test_goals_are_meters_from_the_start_spot_and_a_heading_in_degrees():
    goals = slam_drive.parse_goals('1.0,0,0; 1.0, 0.8, 90 ;-0.5,0,-180')
    assert goals[0] == (1.0, 0.0, 0.0)
    assert goals[1][:2] == (1.0, 0.8)
    assert goals[1][2] == pytest.approx(math.pi / 2)
    assert goals[2][2] == pytest.approx(-math.pi)


@pytest.mark.parametrize('text, says', [
    ('1.0,0', 'expected x,y,heading'),
    ('1.0,0,0,0', 'expected x,y,heading'),
    ('1.0,zero,0', 'not three numbers'),
    ('nan,0,0', 'not three finite numbers'),
    ('1.0,0,inf', 'not three finite numbers'),
])
def test_a_goal_that_is_not_three_finite_numbers_is_refused_and_named(text, says):
    with pytest.raises(ValueError, match=says):
        slam_drive.parse_goals('0.5,0,0;' + text)
    with pytest.raises(ValueError, match='goal 2'):
        slam_drive.parse_goals('0.5,0,0;' + text)


def test_a_slipped_decimal_point_is_refused_before_anything_moves():
    """10 typed for 1.0 must not send the robot across the house."""
    with pytest.raises(ValueError, match=r'10\.0 m from the start spot, the limit is 4\.0 m'):
        slam_drive.parse_goals('10,0,0')
    assert slam_drive.parse_goals('3.9,0,0')
    with pytest.raises(ValueError, match='the limit is 1.5 m'):
        slam_drive.parse_goals('1.2,1.2,0', max_reach_m=1.5)


def test_a_run_passes_when_every_drive_arrived_and_the_map_was_saved():
    checks = slam_drive.judge(['SUCCEEDED', 'SUCCEEDED'], 'SUCCEEDED', True)
    assert slam_drive.passed(checks)
    assert [name for name, _, _ in checks] == [
        'goal 1 reached', 'goal 2 reached', 'arrived home', 'the map was saved']


def test_standing_still_passes_on_a_saved_map_alone():
    checks = slam_drive.judge([], None, True)
    assert slam_drive.passed(checks)
    assert [name for name, _, _ in checks] == ['the map was saved']


@pytest.mark.parametrize('goal_results, home, saved, failing', [
    (['SUCCEEDED', 'ABORTED'], 'SUCCEEDED', True, 'goal 2 reached'),
    (['REJECTED'], 'SUCCEEDED', True, 'goal 1 reached'),
    (['SUCCEEDED'], 'TIMED OUT', True, 'arrived home'),
    (['SUCCEEDED'], 'SUCCEEDED', False, 'the map was saved'),
    ([], None, False, 'the map was saved'),
])
def test_one_failed_drive_or_a_missing_map_fails_the_run_and_says_which(
        goal_results, home, saved, failing):
    checks = slam_drive.judge(goal_results, home, saved)
    assert not slam_drive.passed(checks)
    assert [name for name, ok, _ in checks if not ok] == [failing]
