# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""How good is a live map? A saved map against the simulated world it was made in.

Pure numpy, no rclpy (same split as frontiers.py): it reads the map files Nav2's
map_saver writes and the world's .sdf file, so it runs in stage-1-quality.

Why this exists (Release 2 step 2.4, 2026-12-24). Until now a live map was judged by
Mike looking at the picture. In the simulator the right answer is known: the world
file says where every wall and piece of furniture stands. Two numbers and a verdict:

  placement  every solid square on the map, how far it is from the nearest real
             surface the lidar's slice crosses. "Is what the map drew in the right
             place?"
  coverage   every stretch of real surface that the map's seen floor comes up to: is
             it drawn? "Where the robot saw floor reach a wall, is the wall there?"

Pass mark (Mike, 2026-12-24): 90% of the solid squares within 10 cm, none more than
15 cm off, and coverage of 90% or more. A map square is 5 cm, so about
2 cm typical and 5 cm at the 90% line is as good as the grid allows (four maps of
`bedroom_slam.sdf`, 2026-12-24: 1.5 to 2.2 cm, and 5.0 to 7.6 cm).

What it does not judge, to stay honest:
  - a room never entered. Nothing of it is on the map, so both numbers are silent;
    that is the frontier lister's question (frontiers.py);
  - anything outside a simulator: a real house has no world file;
  - shapes other than boxes (the worlds here have none; others are skipped and
    counted in `skipped_shapes`).

It also fits the map to the world (a small shift and turn) and reports the fit. A
large fit with a good fitted score says the map is right and only its starting pose
is off; a poor fitted score says the map itself is bent.

Nothing here knows the house: the world file and the start pose are arguments.
"""
import argparse
import math
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import numpy as np

from nav_fleet.frontiers import FREE_BELOW, SOLID_FROM, load_saved_map

LIDAR_HEIGHT_M = 0.225        # the simulated robot's lidar slice (urdf); the real one is 0.18
WITHIN_M = 0.10               # pass mark: 90% of solid squares within this of a real surface
WITHIN_SHARE = 0.90
NONE_BEYOND_M = 0.15          # pass mark: no solid square farther than this
COVERAGE_SHARE = 0.90         # pass mark: this much of the real surface beside seen floor is drawn
SAMPLE_M = 0.025              # spacing of the points laid along real surfaces


@dataclass(frozen=True)
class MapScore:
    solid_squares: int
    median_m: float            # typical distance of a solid square from a real surface
    p90_m: float               # 90% of solid squares are within this
    worst_m: float
    share_within: float        # share within WITHIN_M
    coverage: float            # share of real surface beside seen floor that is drawn
    fit_shift_m: tuple         # (x, y) that best lays the map on the world
    fit_turn_deg: float
    fit_median_m: float        # the typical distance after that fit
    skipped_shapes: int
    passed: bool


def _pose(element):
    return [float(v) for v in element.text.split()] if element is not None else [0.0] * 6


def boxes_at_height(sdf_path, height_m=LIDAR_HEIGHT_M):
    """Every box the lidar's slice crosses, as (name, cx, cy, size_x, size_y, yaw) in
    world coordinates, and how many other shapes were skipped. Model, link and
    collision poses are chained (yaw only: the worlds here tilt nothing)."""
    boxes, skipped = [], 0
    for model in ET.parse(sdf_path).getroot().iter('model'):
        mx, my, mz, _, _, myaw = _pose(model.find('pose'))
        for link in model.findall('link'):
            lx, ly, lz, _, _, lyaw = _pose(link.find('pose'))
            for collision in link.findall('collision'):
                size = collision.find('geometry/box/size')
                if size is None:
                    if collision.find('geometry/plane') is None:
                        skipped += 1
                    continue
                cx, cy, cz, _, _, cyaw = _pose(collision.find('pose'))
                sx, sy, sz = (float(v) for v in size.text.split())
                x1 = lx + cx * math.cos(lyaw) - cy * math.sin(lyaw)
                y1 = ly + cx * math.sin(lyaw) + cy * math.cos(lyaw)
                wx = mx + x1 * math.cos(myaw) - y1 * math.sin(myaw)
                wy = my + x1 * math.sin(myaw) + y1 * math.cos(myaw)
                z = mz + lz + cz
                if z - sz / 2 <= height_m <= z + sz / 2:
                    boxes.append((model.get('name'), wx, wy, sx, sy, myaw + lyaw + cyaw))
    return boxes, skipped


def _distance_to_boxes(px, py, boxes):
    """From each point to the nearest box surface; a point inside a box is as far as
    its depth below the surface."""
    px, py = np.asarray(px, dtype=float), np.asarray(py, dtype=float)
    best = np.full(px.shape, np.inf)
    for _, cx, cy, sx, sy, yaw in boxes:
        dx, dy = px - cx, py - cy
        u = dx * math.cos(yaw) + dy * math.sin(yaw)
        v = -dx * math.sin(yaw) + dy * math.cos(yaw)
        qx, qy = np.abs(u) - sx / 2, np.abs(v) - sy / 2
        outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
        inside = -np.minimum(np.maximum(qx, qy), 0)
        best = np.minimum(best, np.where(outside > 0, outside, inside))
    return best


def _surface_points(boxes):
    """Points every SAMPLE_M along each box's four faces, world coordinates."""
    xs, ys = [], []
    for _, cx, cy, sx, sy, yaw in boxes:
        for u0, v0, u1, v1 in ((-sx, -sy, sx, -sy), (sx, -sy, sx, sy),
                               (sx, sy, -sx, sy), (-sx, sy, -sx, -sy)):
            n = max(2, int(math.hypot(u1 - u0, v1 - v0) / 2 / SAMPLE_M) + 1)
            u = np.linspace(u0, u1, n) / 2
            v = np.linspace(v0, v1, n) / 2
            xs.append(cx + u * math.cos(yaw) - v * math.sin(yaw))
            ys.append(cy + u * math.sin(yaw) + v * math.cos(yaw))
    return np.concatenate(xs), np.concatenate(ys)


def _near_any(px, py, qx, qy, within):
    """For each point p: is some point q within `within`? Done in slices to keep the
    arrays small."""
    out = np.zeros(len(px), dtype=bool)
    for start in range(0, len(px), 2000):
        end = start + 2000
        d = np.hypot(px[start:end, None] - qx[None, :], py[start:end, None] - qy[None, :])
        out[start:end] = d.min(axis=1) <= within
    return out


def score_map(grid, resolution, origin_xy, boxes, start_pose, skipped=0):
    """Score a map (OccupancyGrid values, row 0 = lowest y) against the world's boxes.
    start_pose = (x, y, yaw) of the robot in the world when mapping began: a live
    map's own frame starts there."""
    grid = np.asarray(grid)
    ox, oy = origin_xy

    def centers(mask):
        rows, cols = np.nonzero(mask)
        return ox + (cols + 0.5) * resolution, oy + (rows + 0.5) * resolution

    def to_world(mx, my, dx=0.0, dy=0.0, dth=0.0):
        th = start_pose[2] + dth
        return (start_pose[0] + dx + mx * math.cos(th) - my * math.sin(th),
                start_pose[1] + dy + mx * math.sin(th) + my * math.cos(th))

    solid_x, solid_y = centers(grid >= SOLID_FROM)
    if len(solid_x) == 0 or not boxes:
        return MapScore(len(solid_x), math.inf, math.inf, math.inf, 0.0, 0.0, (0.0, 0.0),
                        0.0, math.inf, skipped, False)
    off = _distance_to_boxes(*to_world(solid_x, solid_y), boxes)

    # Coverage: real surface that seen floor comes up to, and is it drawn there.
    free_x, free_y = to_world(*centers((grid >= 0) & (grid < FREE_BELOW)))
    world_solid_x, world_solid_y = to_world(solid_x, solid_y)
    surface_x, surface_y = _surface_points(boxes)
    beside_floor = _near_any(surface_x, surface_y, free_x, free_y, WITHIN_M)
    if beside_floor.any():
        drawn = _near_any(surface_x[beside_floor], surface_y[beside_floor],
                          world_solid_x, world_solid_y, WITHIN_M)
        coverage = float(drawn.mean())
    else:
        coverage = 0.0

    # The fit: coarse on purpose, it is a diagnosis and not part of the verdict.
    best = (float(np.mean(np.minimum(off, 0.3))), 0.0, 0.0, 0.0)
    for dth in np.radians(np.arange(-3.0, 3.01, 1.0)):
        for dx in np.arange(-0.20, 0.2001, 0.04):
            for dy in np.arange(-0.20, 0.2001, 0.04):
                err = _distance_to_boxes(*to_world(solid_x, solid_y, dx, dy, dth), boxes)
                mean = float(np.mean(np.minimum(err, 0.3)))
                if mean < best[0] - 1e-9:
                    best = (mean, float(dx), float(dy), float(dth))
    fitted = _distance_to_boxes(*to_world(solid_x, solid_y, *best[1:]), boxes)

    share = float(np.mean(off <= WITHIN_M))
    worst = float(off.max())
    return MapScore(
        solid_squares=len(solid_x),
        median_m=round(float(np.median(off)), 3), p90_m=round(float(np.percentile(off, 90)), 3),
        worst_m=round(worst, 3), share_within=round(share, 3), coverage=round(coverage, 3),
        fit_shift_m=(round(best[1], 2), round(best[2], 2)),
        fit_turn_deg=round(math.degrees(best[3]), 1),
        fit_median_m=round(float(np.median(fitted)), 3), skipped_shapes=skipped,
        passed=(share >= WITHIN_SHARE and worst <= NONE_BEYOND_M
                and coverage >= COVERAGE_SHARE))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Score a saved live map against the simulated world it was made in.')
    parser.add_argument('map_yaml', help='the .yaml written by map_saver')
    parser.add_argument('world_sdf', help='the world file the map was made in')
    parser.add_argument('--start', nargs=3, type=float, required=True, metavar=('X', 'Y', 'YAW'),
                        help='where the robot stood in the world when mapping began '
                             '(the spawn pose; yaw in radians)')
    parser.add_argument('--lidar-height', type=float, default=LIDAR_HEIGHT_M)
    args = parser.parse_args(argv)
    grid, resolution, origin = load_saved_map(args.map_yaml)
    boxes, skipped = boxes_at_height(args.world_sdf, args.lidar_height)
    s = score_map(grid, resolution, origin, boxes, tuple(args.start), skipped)
    print(f'{s.solid_squares} solid squares against {len(boxes)} boxes at the lidar\'s height')
    print(f'  placement: typical {s.median_m * 100:.1f} cm, 90% within {s.p90_m * 100:.1f} cm, '
          f'worst {s.worst_m * 100:.1f} cm, {s.share_within * 100:.0f}% within '
          f'{WITHIN_M * 100:.0f} cm')
    print(f'  coverage:  {s.coverage * 100:.0f}% of the real surface beside seen floor is drawn')
    print(f'  best fit:  shift ({s.fit_shift_m[0] * 100:+.0f}, {s.fit_shift_m[1] * 100:+.0f}) cm, '
          f'turn {s.fit_turn_deg:+.1f} deg, then typical {s.fit_median_m * 100:.1f} cm')
    if s.skipped_shapes:
        print(f'  {s.skipped_shapes} shape(s) that are not boxes were skipped')
    print('PASS' if s.passed else
          f'FAIL (mark: {WITHIN_SHARE * 100:.0f}% within {WITHIN_M * 100:.0f} cm and none '
          f'beyond {NONE_BEYOND_M * 100:.0f} cm, coverage {COVERAGE_SHARE * 100:.0f}% or more)')
    return 0 if s.passed else 1


if __name__ == '__main__':
    sys.exit(main())
