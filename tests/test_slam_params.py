# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""SLAM mode's settings (config/slam_online_params.yaml) must agree with the rest of
the robot's software. In SLAM mode slam_toolbox takes the place of the saved map and
AMCL, so it has to listen to the same lidar topic and use the same frame names as
Nav2 does; a mismatch does not crash, it leaves Nav2 waiting for a map that never
comes. Plain YAML, no ROS: runs in CI's stage 1.
"""
import pathlib

import yaml

CONFIG = pathlib.Path(__file__).resolve().parent.parent / 'src/nav_fleet/config'


def _load(name):
    with open(CONFIG / name) as f:
        return yaml.safe_load(f)


def _slam():
    return _load('slam_online_params.yaml')['slam_toolbox']['ros__parameters']


def test_slam_file_has_only_the_slam_toolbox_section():
    """nav2_only_launch.py merges this file into nav2_params.yaml with dict.update:
    any other top-level section here would silently replace Nav2's own."""
    assert list(_load('slam_online_params.yaml')) == ['slam_toolbox']
    assert 'slam_toolbox' not in _load('nav2_params.yaml')


def test_slam_listens_to_the_lidar_topic_nav2_uses():
    nav2 = _load('nav2_params.yaml')
    assert _slam()['scan_topic'] == nav2['amcl']['ros__parameters']['scan_topic']


def test_slam_uses_the_frames_amcl_uses():
    """slam_toolbox publishes the map -> odom transform AMCL would have published."""
    amcl = _load('nav2_params.yaml')['amcl']['ros__parameters']
    slam = _slam()
    assert slam['map_frame'] == amcl['global_frame_id']
    assert slam['odom_frame'] == amcl['odom_frame_id']
    assert slam['base_frame'] == amcl['base_frame_id']


def test_slam_is_building_a_map_at_the_saved_maps_resolution():
    slam = _slam()
    assert slam['mode'] == 'mapping'
    assert slam['resolution'] == 0.05


def test_live_and_offline_slam_differ_only_in_the_scan_topic():
    """The offline build (tools/map_from_bag.py) made the real map with these values;
    the live file starts from the same ones so a difference in the maps is not a
    difference in settings. Change one on purpose and this test names it."""
    offline = _load('slam_offline_params.yaml')['slam_toolbox']['ros__parameters']
    live = _slam()
    different = {k for k in set(offline) | set(live) if offline.get(k) != live.get(k)}
    assert different == {'scan_topic'}
