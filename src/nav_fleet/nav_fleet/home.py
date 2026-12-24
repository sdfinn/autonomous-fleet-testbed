# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Where is home? One answer for a mapping run, and a file that carries it afterward.

Pure Python, no rclpy, so it runs in stage-1-quality.

Why this exists (Release 2 step 2.6, 2026-12-24). On a saved map, home has been a pair
of numbers written into code and settings for one house (`semantic_map.py`'s
`home_base`, AMCL's `initial_pose` in nav2_params.yaml). A mapping run has no saved map
and may be in a house nobody has measured, so those numbers mean nothing there.

While mapping, home is WHERE MAPPING STARTED. slam_toolbox starts its map at the
robot's own pose: the map's origin is the start spot and its x axis is the way the
robot faced. So home is (0, 0), facing 0, in the live map, in any house, with nothing
to configure. Five simulated runs on 2026-12-24 went "home" to (0, 0) and stood 2 to
12 cm from where they started, by Gazebo's truth (Nav2's arrival allowance is 15 cm).

When the map is saved, home is saved beside it: `<map>.home.yaml`. A later mission on
that saved map reads home from that file. Home then belongs to the map, as data, and
not to the code. A map saved from a mapping run has home (0, 0, 0) unless something
moved it.

What is NOT done yet (item 3 and item 4): the missions on a saved map still read
`home_base` from `semantic_map.py`, and AMCL still reads its start pose from
nav2_params.yaml. Both are this house's numbers in code and settings.
"""
import math
import pathlib

import yaml

MAPPING_HOME = (0.0, 0.0, 0.0)      # x, y (meters), yaw (radians) in a live map's own frame


def home_file(map_yaml):
    """`bedroom.yaml` -> `bedroom.home.yaml`, beside it."""
    map_yaml = pathlib.Path(map_yaml)
    return map_yaml.with_name(map_yaml.stem + '.home.yaml')


def save_home(map_yaml, pose=MAPPING_HOME, note=''):
    """Write home beside a saved map. Returns the file written."""
    x, y, yaw = (float(v) for v in pose)
    if not all(math.isfinite(v) for v in (x, y, yaw)):
        raise ValueError(f'home pose is not three finite numbers: {pose!r}')
    path = home_file(map_yaml)
    path.write_text(yaml.safe_dump(
        {'home': {'x': x, 'y': y, 'yaw': yaw}, 'frame': 'map', 'note': note},
        sort_keys=False))
    return path


def load_home(map_yaml):
    """Home for a saved map as (x, y, yaw). Raises FileNotFoundError when the map has
    no home file, and ValueError when the file does not say where home is: a mission
    must not guess a home."""
    path = home_file(map_yaml)
    data = yaml.safe_load(path.read_text())
    try:
        home = data['home']
        pose = (float(home['x']), float(home['y']), float(home['yaw']))
    except (TypeError, KeyError, ValueError) as error:
        raise ValueError(f'{path}: no usable home ({error!r})') from error
    if not all(math.isfinite(v) for v in pose):
        raise ValueError(f'{path}: home is not three finite numbers')
    return pose
