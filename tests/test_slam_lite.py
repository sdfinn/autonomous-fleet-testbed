# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""SLAM lite's verdict (tools/slam_lite.py, `judge`): what makes a self-mapping run
pass. No ROS: the module imports rclpy only inside main()."""
from nav_fleet.map_score import MapScore
from tools import slam_lite


def _score(passed=True):
    return MapScore(solid_squares=900, median_m=0.02, p90_m=0.05, worst_m=0.08,
                    share_within=1.0, coverage=0.98, fit_shift_m=(0.0, 0.0), fit_turn_deg=0.0,
                    fit_median_m=0.02, skipped_shapes=0, passed=passed)


def _verdict(**changes):
    args = dict(ended='nothing left', home_result='SUCCEEDED', score=_score(), floor_m2=12.3,
                min_floor_m2=11.0)
    args.update(changes)
    return slam_lite.passed(slam_lite.judge(**args))


def test_a_finished_run_that_came_home_with_a_good_map_passes():
    assert _verdict()


def test_a_run_that_ran_out_of_goals_fails_even_with_a_good_map():
    """The first self-mapping run (2026-12-24): stuck on one place for 26 goals, and its
    map still scored well."""
    assert not _verdict(ended='the goal limit')
    assert not _verdict(ended='the time limit')


def test_not_arriving_home_fails():
    assert not _verdict(home_result='ABORTED')


def test_a_map_that_fails_its_score_fails():
    assert not _verdict(score=_score(passed=False))


def test_too_little_floor_fails():
    """The score is silent about a room never entered; the floor seen is the guard."""
    assert not _verdict(floor_m2=10.8)


def test_every_check_is_named_and_explained():
    checks = slam_lite.judge('the goal limit', 'ABORTED', _score(False), 3.0, 11.0)
    assert len(checks) == 4 and not any(ok for _, ok, _ in checks)
    assert all(name and detail for name, _, detail in checks)


def test_no_brain_asked_for_means_a_ride_along_that_does_nothing(tmp_path):
    ride = slam_lite._ride_along(None, None, tmp_path / 'r.jsonl')
    assert ride('mapping started') is None and not (tmp_path / 'r.jsonl').exists()


def test_a_brain_package_that_cannot_be_read_does_not_stop_the_run(tmp_path):
    ride = slam_lite._ride_along('http://127.0.0.1:9', tmp_path / 'no_such_package',
                                 tmp_path / 'r.jsonl')
    assert ride('mapping started') is None
