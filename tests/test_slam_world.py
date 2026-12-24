# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The SLAM-only world (worlds/bedroom_slam.sdf) keeps what the rest of the simulator
relies on and has what it was made for. Plain XML, no ROS or Gazebo: runs in CI's
stage 1.
"""
import pathlib
import xml.etree.ElementTree as ET

WORLDS = pathlib.Path(__file__).resolve().parent.parent / 'src/nav_fleet/worlds'
LIDAR_SLICE_M = 0.18      # the scan plane above the floor on the real robot


def _world(name):
    return ET.parse(WORLDS / name).getroot().find('world')


def _models(name):
    return {m.get('name'): m for m in _world(name).findall('model')}


def test_world_is_still_named_bedroom():
    """The bridge and the harness address /world/bedroom/...: another name and the
    simulator starts but nothing reaches ROS."""
    assert _world('bedroom_slam.sdf').get('name') == 'bedroom'


def test_same_plugins_as_the_mission_world():
    """A missing system plugin gives a silent sensor (the IMU did exactly that once)."""
    def plugins(name):
        return sorted(p.get('filename') for p in _world(name).findall('plugin'))
    assert plugins('bedroom_slam.sdf') == plugins('bedroom_simple.sdf')


def test_made_for_mapping():
    models = _models('bedroom_slam.sdf')
    assert 'goal_marker' not in models                       # Mission 2's, not mapping's
    for name in ('Arch_Block', 'Bath_North_E', 'Bath_West', 'Bath_East', 'Bath_South',
                 'Bath_Tub', 'Bath_Toilet', 'Bath_Dresser', 'Nightstand', 'Chair'):
        assert name in models, name
    # The bedroom itself is untouched: same furniture, same places.
    mission = _models('bedroom_simple.sdf')
    for name in ('Dresser', 'Bed', 'Desk', 'PC_Tower', 'Wall_North', 'Wall_East',
                 'Wall_West', 'Wall_South_W', 'Wall_South_E', 'Hallway_South_W',
                 'Hallway_West', 'Hallway_East'):
        assert models[name].find('pose').text == mission[name].find('pose').text, name


def _span(models, name, axis):
    """(low, high) of a box model along x (axis 0) or y (axis 1)."""
    center = float(models[name].find('pose').text.split()[axis])
    size = float(models[name].find('.//collision/geometry/box/size').text.split()[axis])
    return center - size / 2, center + size / 2


def test_bathroom_door_is_wide_enough_and_the_arch_is_closed():
    models = _models('bedroom_slam.sdf')
    door = _span(models, 'Bath_North_E', 0)[0] - _span(models, 'Hallway_South_E', 0)[1]
    assert 0.60 <= door <= 0.80, door          # the robot is 0.25 m wide; the real door 0.75
    # No gap left into the living room: the block reaches both neighbors.
    block = _span(models, 'Arch_Block', 0)
    assert abs(block[0] - _span(models, 'Hallway_South_W', 0)[1]) < 0.02
    assert abs(block[1] - _span(models, 'Hallway_South_E', 0)[0]) < 0.02


def test_bathroom_matches_mikes_measurements():
    """Mike, 2026-12-24, of the real room: far wall 6 ft ahead of the door, toilet
    3 1/2 ft ahead, 8 ft wide the other way, a 2 1/2 ft tub at the far end."""
    models = _models('bedroom_slam.sdf')
    ft = 0.3048
    north_face = _span(models, 'Bath_North_E', 1)[0]
    south_face = _span(models, 'Bath_South', 1)[1]
    assert abs((north_face - south_face) - 6 * ft) < 0.03
    assert abs((north_face - _span(models, 'Bath_Toilet', 1)[1]) - 3.5 * ft) < 0.03
    width = _span(models, 'Bath_East', 0)[0] - _span(models, 'Bath_West', 0)[1]
    assert abs(width - 8 * ft) < 0.03
    tub = _span(models, 'Bath_Tub', 0)
    assert abs((tub[1] - tub[0]) - 2.5 * ft) < 0.03
    assert abs(tub[0] - _span(models, 'Bath_West', 0)[1]) < 0.01      # at the far, west end


def test_chair_shows_the_lidar_only_its_legs():
    """What the chair is for: at the lidar's height there are four thin legs and the
    seat is above the slice."""
    chair = _models('bedroom_slam.sdf')['Chair']
    at_slice = []
    for c in chair.findall('.//collision'):
        z = float(c.find('pose').text.split()[2])
        sx, sy, sz = (float(v) for v in c.find('geometry/box/size').text.split())
        if z - sz / 2 <= LIDAR_SLICE_M <= z + sz / 2:
            at_slice.append((c.get('name'), sx, sy))
    assert sorted(n for n, _, _ in at_slice) == ['leg0', 'leg1', 'leg2', 'leg3']
    assert all(sx <= 0.05 and sy <= 0.05 for _, sx, sy in at_slice)
