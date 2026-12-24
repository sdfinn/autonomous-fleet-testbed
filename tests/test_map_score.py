# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The map score (nav_fleet/map_score.py) on a small made-up world: a 3 m x 2 m room of
four walls with a cabinet in it. The "live map" is drawn from that world by the test,
then spoiled in known ways. No simulator."""
import math
import pathlib
import sys

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'src/nav_fleet'))

from nav_fleet.map_score import (  # noqa: E402
    _distance_to_boxes, boxes_at_height, main, score_map)

RES = 0.05


def _model(name, x, y, sx, sy, sz=1.0, z=None, yaw=0.0, link_pose=None):
    z = sz / 2 if z is None else z
    link = f'<pose>{link_pose}</pose>' if link_pose else ''
    return (f'<model name="{name}"><static>true</static><pose>{x} {y} {z} 0 0 {yaw}</pose>'
            f'<link name="l">{link}<collision name="c"><geometry><box><size>{sx} {sy} {sz}'
            f'</size></box></geometry></collision></link></model>')


ROOM = [
    _model('south', 1.5, -0.025, 3.1, 0.05), _model('north', 1.5, 2.025, 3.1, 0.05),
    _model('west', -0.025, 1.0, 0.05, 2.0), _model('east', 3.025, 1.0, 0.05, 2.0),
    _model('cabinet', 2.5, 1.7, 0.6, 0.4),
]


def _world(tmp_path, models=ROOM, extra=''):
    path = tmp_path / 'w.sdf'
    path.write_text('<sdf version="1.9"><world name="t"><model name="floor"><link name="l">'
                    '<collision name="c"><geometry><plane><normal>0 0 1</normal></plane>'
                    '</geometry></collision></link></model>' + ''.join(models) + extra
                    + '</world></sdf>')
    return path


def _map_of(boxes, start=(0.5, 0.5, 0.0), shift=(0.0, 0.0)):
    """Draw the map a perfect SLAM would: solid where a square's center is within 0.6 of
    a square of a surface, free elsewhere inside the room. The map's own frame starts
    at `start`; `shift` moves everything drawn, in meters."""
    origin = (-1.0, -1.0)
    rows, cols = np.mgrid[0:70, 0:90]
    mx, my = origin[0] + (cols + 0.5) * RES, origin[1] + (rows + 0.5) * RES
    wx, wy = start[0] + mx - shift[0], start[1] + my - shift[1]
    near = _distance_to_boxes(wx.ravel(), wy.ravel(), boxes).reshape(wx.shape) <= RES * 0.6
    inside = (wx > 0) & (wx < 3) & (wy > 0) & (wy < 2)
    grid = np.full(wx.shape, -1)
    grid[inside] = 0
    grid[near] = 100
    return grid, origin


START = (0.5, 0.5, 0.0)


def test_a_perfect_map_scores_within_one_square_and_passes(tmp_path):
    boxes, skipped = boxes_at_height(_world(tmp_path))
    assert len(boxes) == 5 and skipped == 0                # the floor plane is not a box
    grid, origin = _map_of(boxes)
    s = score_map(grid, RES, origin, boxes, START)
    assert s.passed and s.median_m <= 0.03 and s.worst_m <= 0.05
    assert s.share_within == 1.0 and s.coverage >= 0.95
    assert s.fit_shift_m == (0.0, 0.0)


def test_a_map_drawn_20_cm_off_fails_and_the_fit_says_it_is_only_shifted(tmp_path):
    boxes, _ = boxes_at_height(_world(tmp_path))
    grid, origin = _map_of(boxes, shift=(0.20, 0.0))
    s = score_map(grid, RES, origin, boxes, START)
    assert not s.passed and s.worst_m > 0.15
    assert s.fit_shift_m[0] == pytest.approx(-0.20, abs=0.041)
    assert s.fit_median_m <= 0.04                           # the map itself is right


def test_a_thing_the_map_did_not_draw_lowers_coverage_not_placement(tmp_path):
    boxes, _ = boxes_at_height(_world(tmp_path))
    grid, origin = _map_of(boxes)
    whole = score_map(grid, RES, origin, boxes, START)
    cabinet = _distance_to_boxes(
        *np.meshgrid(START[0] + origin[0] + (np.arange(90) + 0.5) * RES,
                     START[1] + origin[1] + (np.arange(70) + 0.5) * RES),
        [b for b in boxes if b[0] == 'cabinet'])
    grid[(cabinet <= RES * 0.6) & (grid == 100)] = 0         # the cabinet was never drawn
    s = score_map(grid, RES, origin, boxes, START)
    assert s.share_within == 1.0 and s.worst_m <= 0.05     # what IS drawn is well placed
    assert s.coverage < whole.coverage - 0.05


def test_coverage_under_90_percent_fails_a_well_placed_map(tmp_path):
    boxes, _ = boxes_at_height(_world(tmp_path))
    grid, origin = _map_of(boxes)
    grid[:, 60:][grid[:, 60:] == 100] = 0                   # the east third: floor, no walls
    s = score_map(grid, RES, origin, boxes, START)
    assert s.share_within == 1.0 and s.coverage < 0.90 and not s.passed


def test_a_solid_square_in_the_middle_of_the_floor_fails_the_map(tmp_path):
    """One square 15 cm or more from anything real: the mark is "none beyond 15 cm"."""
    boxes, _ = boxes_at_height(_world(tmp_path))
    grid, origin = _map_of(boxes)
    grid[40, 40] = 100                                      # world (1.5, 1.5): open floor
    s = score_map(grid, RES, origin, boxes, START)
    assert not s.passed and s.worst_m > 0.15 and s.share_within > 0.99


def test_only_what_the_lidar_slice_crosses_counts(tmp_path):
    low = _model('shoe', 1.0, 1.0, 0.3, 0.1, sz=0.10)                   # top at 10 cm
    high = _model('shelf', 1.0, 1.5, 0.3, 0.1, sz=0.2, z=1.5)           # 1.4 to 1.6 m
    boxes, _ = boxes_at_height(_world(tmp_path, ROOM + [low, high]))
    assert {b[0] for b in boxes} == {'south', 'north', 'west', 'east', 'cabinet'}


def test_a_turned_model_and_a_link_offset_land_where_gazebo_puts_them(tmp_path):
    """The chair in bedroom_slam.sdf: a model turned a quarter turn with legs on links
    offset from it."""
    leg = _model('chair', 2.0, 1.0, 0.04, 0.04, yaw=math.pi / 2, link_pose='0.2 0 0 0 0 0')
    boxes, _ = boxes_at_height(_world(tmp_path, [leg]), 0.2)
    (_, x, y, _, _, _), = boxes
    assert (x, y) == pytest.approx((2.0, 1.2), abs=1e-6)    # +x of the link is +y of the world


def test_a_shape_that_is_not_a_box_is_counted_as_skipped(tmp_path):
    ball = ('<model name="ball"><pose>1 1 0.2 0 0 0</pose><link name="l"><collision name="c">'
            '<geometry><sphere><radius>0.1</radius></sphere></geometry></collision></link>'
            '</model>')
    _, skipped = boxes_at_height(_world(tmp_path, extra=ball))
    assert skipped == 1


def test_an_empty_map_does_not_pass(tmp_path):
    boxes, _ = boxes_at_height(_world(tmp_path))
    assert not score_map(np.full((10, 10), -1), RES, (0, 0), boxes, START).passed


def test_command_line_passes_a_good_map_and_fails_a_shifted_one(tmp_path, capsys):
    world = _world(tmp_path)
    boxes, _ = boxes_at_height(world)
    for shift, expected in ((0.0, 0), (0.25, 1)):
        grid, origin = _map_of(boxes, shift=(shift, 0.0))
        shade = {0: 254, 100: 0, -1: 205}
        rows = [bytes(shade[int(v)] for v in row) for row in grid[::-1]]
        (tmp_path / 'm.pgm').write_bytes(
            b'P5\n%d %d\n255\n' % (grid.shape[1], grid.shape[0]) + b''.join(rows))
        (tmp_path / 'm.yaml').write_text(
            f'image: m.pgm\nresolution: {RES}\norigin: [{origin[0]}, {origin[1]}, 0]\n'
            'negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n')
        args = [str(tmp_path / 'm.yaml'), str(world), '--start', '0.5', '0.5', '0']
        assert main(args) == expected
        assert ('PASS' if expected == 0 else 'FAIL') in capsys.readouterr().out


def test_the_slam_world_itself_has_only_boxes_at_the_lidar_height():
    """If someone adds a cylinder to the world the score would silently ignore it."""
    repo = pathlib.Path(__file__).resolve().parent.parent
    world = repo / 'src/nav_fleet/worlds/bedroom_slam.sdf'
    boxes, skipped = boxes_at_height(world)
    assert skipped == 0 and len(boxes) >= 20
