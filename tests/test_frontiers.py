# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The frontier lister (nav_fleet/frontiers.py) on small hand-drawn maps.

Each map is drawn as text, top line = highest y, so it reads like the picture:
  '.' seen and free    '#' seen and solid    '?' never seen
One character is one 10 cm square here, so widths read off directly.
"""
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'src/nav_fleet'))

from nav_fleet.frontiers import (  # noqa: E402
    find_frontiers, load_saved_map, main, next_place, robot_on_free_floor)

RES = 0.10


def _grid(picture):
    rows = [line.strip() for line in picture.strip().splitlines()]
    assert len({len(r) for r in rows}) == 1, 'ragged picture'
    values = {'.': 0, '#': 100, '?': -1}
    return np.array([[values[ch] for ch in row] for row in rows[::-1]])


def _at(col, row_from_bottom):
    """Map-frame center of a square, origin (0, 0)."""
    return ((col + 0.5) * RES, (row_from_bottom + 0.5) * RES)


def test_a_closed_room_has_no_frontiers():
    grid = _grid("""
        ########
        #......#
        #......#
        #......#
        ########
    """)
    assert find_frontiers(grid, RES, (0, 0), _at(3, 2)) == []
    assert robot_on_free_floor(grid, RES, (0, 0), _at(3, 2))


def test_an_open_doorway_is_one_frontier_with_a_place_to_stand_on_free_floor():
    grid = _grid("""
        ####????
        #..#????
        #......?
        #......?
        #......?
        #..#????
        ####????
    """)
    found = find_frontiers(grid, RES, (0, 0), _at(1, 3))
    assert len(found) == 1
    f = found[0]
    assert f.width_m >= 0.30
    row, col = int(f.stand_y / RES), int(f.stand_x / RES)
    assert grid[row, col] == 0                      # a goal stands on floor already seen
    assert f.stand_x > 0.5                          # on the open, east side
    assert abs(f.bearing_deg) < 30                  # east of the robot
    assert f.unseen_m2 > 0.1


def test_the_dresser_with_one_side_never_seen_is_a_frontier():
    """Mike's reading of the first live map: two sides of the dresser drawn, the rest
    never looked at. Free floor touches the never-seen inside along the open side."""
    grid = _grid("""
        ############
        #..........#
        #..###.....#
        #..#??.....#
        #..#??.....#
        #..#??.....#
        #..........#
        ############
    """)
    found = find_frontiers(grid, RES, (0, 0), _at(8, 1))
    assert len(found) == 1
    assert found[0].unseen_m2 < 0.1                 # a pocket, not a room
    assert 0.30 <= found[0].width_m <= 0.50


def test_a_closed_box_of_never_seen_squares_is_not_a_frontier():
    """Furniture seen from every side: its inside is never seen, and no free square
    touches it. The map is finished."""
    grid = _grid("""
        ##########
        #........#
        #..####..#
        #..#??#..#
        #..####..#
        #........#
        ##########
    """)
    assert find_frontiers(grid, RES, (0, 0), _at(1, 1)) == []


def test_a_frontier_the_robot_cannot_reach_is_not_listed():
    """Free floor beyond a wall, with never-seen squares beside it, seen through a
    gap the robot's side of the map does not connect to."""
    grid = _grid("""
        ##########
        #...#...??
        #...#...??
        #...#...??
        ##########
    """)
    assert find_frontiers(grid, RES, (0, 0), _at(2, 2)) == []
    assert len(find_frontiers(grid, RES, (0, 0), _at(6, 2))) == 1


def test_single_never_seen_squares_in_plain_view_are_not_frontiers():
    """slam_toolbox calls a square free after two rays have crossed it: a fresh map is
    speckled. A speck's edge is at most its 4 neighbors = 0.4 m here, so the test map
    uses one speck and a floor of 0.5 m to show the filter, not the default."""
    grid = _grid("""
        #########
        #.......#
        #...?...#
        #.......#
        #########
    """)
    assert find_frontiers(grid, RES, (0, 0), _at(1, 1), min_width_m=0.5) == []


def test_frontiers_come_nearest_first_by_travel_not_by_straight_line():
    """The frontier just the other side of a wall is close in a straight line and far
    to travel."""
    grid = _grid("""
        ###############
        #......#.....??
        #......#.....??
        #......#......#
        #......#......#
        #.............#
        ??............#
        ??............#
        ###############
    """)
    robot = _at(5, 6)                                # top left room, beside the wall
    found = find_frontiers(grid, RES, (0, 0), robot)
    assert len(found) == 2
    near, far = found
    assert near.path_m < far.path_m
    assert near.stand_x < 0.5                        # the west opening, down the room
    assert far.stand_x > 1.0                         # the east one, around the wall
    straight_to_far = np.hypot(far.stand_x - robot[0], far.stand_y - robot[1])
    assert far.path_m > straight_to_far + 0.3        # had to go around


def test_a_bigger_never_seen_area_reports_a_bigger_number():
    grid = _grid("""
        ####?????????
        #..#?????????
        #...?????????
        #...?????????
        #...?????????
        #..#?????????
        ####?????????
    """)
    room = find_frontiers(grid, RES, (0, 0), _at(1, 3))[0]
    pocket_grid = _grid("""
        ########
        #..#####
        #...??##
        #...??##
        #...??##
        #..#####
        ########
    """)
    pocket = find_frontiers(pocket_grid, RES, (0, 0), _at(1, 3))[0]
    assert room.unseen_m2 > 5 * pocket.unseen_m2


def test_a_slot_too_narrow_for_the_robot_is_not_a_place_to_go():
    """The desk stands 15 cm off the wall and the lidar looked up the slot: free
    squares run along it to never-seen squares at its end. A point robot would be sent
    in; a robot with a 19 cm planning circle has nowhere to stand within reach."""
    grid = _grid("""
        ##############
        #.......????##
        #.############
        #............#
        #............#
        #............#
        #............#
        ##############
    """)
    robot = _at(6, 2)
    point_robot = find_frontiers(grid, RES, (0, 0), robot, min_width_m=0.1)
    assert len(point_robot) == 1 and point_robot[0].stand_y > 0.6      # up in the slot
    assert find_frontiers(grid, RES, (0, 0), robot, min_width_m=0.1,
                          robot_radius_m=0.19) == []


def test_the_robot_stands_back_from_the_wall_to_look_at_a_frontier():
    """With a size, the standing place is not the edge square itself when that square
    is against a wall: it is the nearest place the robot fits with a clear line."""
    grid = _grid("""
        ##########????
        #.........????
        #.........????
        #.........????
        #.........????
        #.........????
        #.........????
        #.........????
        ##########????
    """)
    f = find_frontiers(grid, RES, (0, 0), _at(2, 4), robot_radius_m=0.19)
    assert len(f) == 1
    assert f[0].clearance_m >= 0.19
    assert np.hypot(f[0].stand_x - f[0].edge_x, f[0].stand_y - f[0].edge_y) <= 0.6


def test_robot_outside_the_map_is_cannot_tell_not_finished():
    grid = _grid("""
        #####
        #...#
        #####
    """)
    assert not robot_on_free_floor(grid, RES, (0, 0), (9.0, 9.0))
    assert find_frontiers(grid, RES, (0, 0), (9.0, 9.0)) == []


def _save(tmp_path, picture):
    """Write a map the way Nav2's map_saver does: trinary PGM, top row first."""
    grid = _grid(picture)
    shade = {0: 254, 100: 0, -1: 205}
    rows = [bytes(shade[int(v)] for v in row) for row in grid[::-1]]
    (tmp_path / 'm.pgm').write_bytes(
        b'P5\n# CREATOR: test\n%d %d\n255\n' % (grid.shape[1], grid.shape[0]) + b''.join(rows))
    (tmp_path / 'm.yaml').write_text(
        'image: m.pgm\nmode: trinary\nresolution: 0.1\norigin: [-0.2, -0.3, 0]\n'
        'negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n')
    return grid


def test_a_saved_map_file_reads_back_as_the_same_grid(tmp_path):
    grid = _save(tmp_path, """
        ####??
        #...??
        #....?
        ######
    """)
    loaded, resolution, origin = load_saved_map(tmp_path / 'm.yaml')
    assert resolution == 0.1 and origin == (-0.2, -0.3)
    assert (loaded == grid).all()


def test_command_line_says_finished_or_lists(tmp_path, capsys):
    _save(tmp_path, """
        #####
        #...#
        #...#
        #####
    """)
    assert main([str(tmp_path / 'm.yaml'), '--robot', '0.0', '-0.1']) == 0
    assert 'no frontiers' in capsys.readouterr().out
    _save(tmp_path, """
        ####???
        #...???
        #...???
        #...???
        #######
    """)
    assert main([str(tmp_path / 'm.yaml'), '--robot', '0.0', '0.0']) == 1
    assert '1 frontier' in capsys.readouterr().out
    assert main([str(tmp_path / 'm.yaml'), '--robot', '50', '50']) == 2


def test_next_place_is_the_nearest_until_it_has_failed_twice():
    grid = _grid("""
        ###############
        #......#.....??
        #......#.....??
        #......#......#
        #......#......#
        #.............#
        ??............#
        ??............#
        ###############
    """)
    found = find_frontiers(grid, RES, (0, 0), _at(5, 6))
    near, far = found
    assert next_place(found, []) == near
    one_failure = [(near.edge_x + 0.1, near.edge_y)]         # it moved a little
    assert next_place(found, one_failure) == near
    assert next_place(found, one_failure * 2) == far
    both = one_failure * 2 + [(far.edge_x, far.edge_y)] * 2
    assert next_place(found, both) is None                   # nothing left: go home
    assert next_place([], []) is None
