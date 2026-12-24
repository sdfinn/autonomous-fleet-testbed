# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Where has the robot not looked yet? A list of the map's frontiers.

Pure numpy, no rclpy (same split as scan_motion.py), so it runs in stage-1-quality and
on a saved map file.

Why this exists (Release 2 item 2, 2026-12-24). A live map from slam_toolbox has three
kinds of square: seen and free, seen and solid, never seen. SLAM draws the map; it does
not know where to go next or when the map is finished. The first live maps were driven
by hand-picked goals and one of them left a dresser with two sides drawn and the rest
never looked at: nobody had asked. The honest test of "finished" is that there is no
place left where free floor touches never-seen squares.

A FRONTIER is such a place: a run of free squares, each next to at least one never-seen
square. It is a fact about the map, not about the floor: the lidar sees nothing below
its slice (18 cm on this robot), so a carpet edge or a line of tape is not one.

This module LISTS frontiers. It does not choose one and it does not drive: choosing is
the exploring rule's job (the Map and Return mission's nearest-frontier rule) and later
the brain's. Three users of the same list:
  - "is the map finished?"  -> the list is empty;
  - the brain riding along   -> the candidates in its scene;
  - the Map and Return mission -> go to the nearest.

Nothing here knows the house: no room names, no coordinates, no home pose.

What counts, and why:
  - only free squares the robot can REACH across free squares count. Never-seen squares
    are a wall to the planner (nav2_params.yaml, allow_unknown: false), so a frontier
    behind a wall or inside a closed box is not one the robot can act on;
  - a frontier shorter than MIN_WIDTH_M is dropped. slam_toolbox calls a square free
    only after two lidar rays have crossed it, so a fresh map is speckled with single
    never-seen squares in plain view; those are not places to go and look;
  - each frontier is reported with a place to STAND and look at it: free floor the
    robot can reach, within LOOK_M of the frontier's middle, with nothing solid on the
    straight line between. A goal must stand on floor already seen;
  - the robot has a size. Given `robot_radius_m` (Nav2's planning circle, 0.19 m in
    nav2_params.yaml), it can stand only on free squares at least that far from every
    solid square, and travels only across such squares. So the 15 cm slot between a
    desk and the wall is not a place to go, and a frontier that can be seen from no
    place the robot fits is not listed: no drive would ever close it, and a map could
    never be called finished. With the default 0 the robot is a point (the tests).

Limits to stay honest about:
  - seeing is judged by distance and a straight line on the map, not by the lidar's
    real field of view (its mast hides part of the circle) or the two-ray rule
    slam_toolbox uses before it calls a square free. Standing at the listed place may
    not close a frontier completely;
  - distance is counted along squares in 8 directions, so it is a little longer than
    the path Nav2 would drive, never shorter than the straight line.
"""
import argparse
import heapq
import math
import pathlib
import sys
from collections import deque
from dataclasses import dataclass

import numpy as np
import yaml

UNSEEN = -1               # nav_msgs/OccupancyGrid: never seen
FREE_BELOW = 25           # 0..100: below this a square is free (slam_toolbox writes 0)
SOLID_FROM = 65           # from this up a square is solid (slam_toolbox writes 100)
MIN_WIDTH_M = 0.30        # drop frontiers narrower than this; the robot is 0.25 m wide
LOOK_M = 0.60             # a standing place must be this near the frontier's middle

_EIGHT = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
_FOUR = [(-1, 0), (1, 0), (0, -1), (0, 1)]


@dataclass(frozen=True)
class Frontier:
    """One place where reachable free floor meets never-seen squares."""
    stand_x: float        # where to stand to look: map frame, meters, free floor the
    stand_y: float        # robot fits on and can reach
    width_m: float        # how long the edge is (squares x resolution)
    path_m: float         # how far the robot must travel across free squares to stand there
    bearing_deg: float    # direction of the standing place from the robot, 0 = map +x,
    #                       counterclockwise; on a north-up map 0 = east, 90 = north
    unseen_m2: float      # never-seen area joined to this edge, capped at the map's size:
    #                       small = a pocket (behind a dresser), large = a room
    clearance_m: float    # from the standing place to the nearest solid square
    edge_x: float         # the middle of the edge itself (the thing to look at)
    edge_y: float


def _cell(x, y, origin_x, origin_y, resolution):
    return (int(math.floor((y - origin_y) / resolution)),
            int(math.floor((x - origin_x) / resolution)))


def _center(row, col, origin_x, origin_y, resolution):
    return origin_x + (col + 0.5) * resolution, origin_y + (row + 0.5) * resolution


def _travel(free, starts):
    """Steps (in squares, diagonal = 1.414) from the nearest of `starts` to every
    square reachable across True squares of `free`; inf elsewhere. A plain
    breadth-first sweep with two step costs would be wrong, so this is Dijkstra on a
    small grid."""
    rows, cols = free.shape
    dist = np.full(free.shape, np.inf)
    heap = []
    for start in starts:
        dist[start] = 0.0
        heap.append((0.0, start))
    heapq.heapify(heap)
    while heap:
        d, (r, c) = heapq.heappop(heap)
        if d > dist[r, c]:
            continue
        for dr, dc in _EIGHT:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < rows and 0 <= nc < cols) or not free[nr, nc]:
                continue
            # No cutting a corner between two squares that are not free.
            if dr and dc and not (free[r, nc] and free[nr, c]):
                continue
            nd = d + (1.41421356 if dr and dc else 1.0)
            if nd < dist[nr, nc]:
                dist[nr, nc] = nd
                heapq.heappush(heap, (nd, (nr, nc)))
    return dist


def _groups(mask, neighbors):
    """Connected groups of True squares; yields lists of (row, col)."""
    rows, cols = mask.shape
    seen = np.zeros(mask.shape, dtype=bool)
    for r0, c0 in zip(*np.nonzero(mask)):
        if seen[r0, c0]:
            continue
        seen[r0, c0] = True
        group, queue = [], deque([(int(r0), int(c0))])
        while queue:
            r, c = queue.popleft()
            group.append((r, c))
            for dr, dc in neighbors:
                nr, nc = r + dr, c + dc
                if 0 <= nr < rows and 0 <= nc < cols and mask[nr, nc] and not seen[nr, nc]:
                    seen[nr, nc] = True
                    queue.append((nr, nc))
        yield group


def _clear_line(solid, a, b):
    """True when no solid square lies on the straight line between two squares."""
    (r0, c0), (r1, c1) = a, b
    steps = max(abs(r1 - r0), abs(c1 - c0))
    for i in range(1, steps):
        r = int(round(r0 + (r1 - r0) * i / steps))
        c = int(round(c0 + (c1 - c0) * i / steps))
        if solid[r, c]:
            return False
    return True


def _standable(grid, resolution, robot_radius_m):
    """(squares the robot fits on, distance in meters from each square to the nearest
    solid one). The distance runs across every square, so it is a little long around
    corners, which errs toward keeping the robot clear."""
    free = (grid >= 0) & (grid < FREE_BELOW)
    solid = grid >= SOLID_FROM
    if solid.any():
        starts = [(int(r), int(c)) for r, c in np.argwhere(solid)]
        clearance = _travel(np.ones(grid.shape, dtype=bool), starts) * resolution
    else:
        clearance = np.full(grid.shape, np.inf)
    return free & (clearance >= robot_radius_m), clearance


def find_frontiers(grid, resolution, origin_xy, robot_xy, min_width_m=MIN_WIDTH_M,
                   robot_radius_m=0.0, look_m=LOOK_M):
    """List the frontiers of a map, nearest (by travel) first.

    grid       2D array, row 0 = the map's lowest y (as nav_msgs/OccupancyGrid data
               reshaped to height x width): -1 never seen, 0..100 how solid.
    resolution meters a square.
    origin_xy  map-frame position of the corner of grid[0][0].
    robot_xy   where the robot is, map frame.

    robot_radius_m  Nav2's planning circle; 0 = a point robot.
    look_m     how near its frontier a standing place must be.

    Returns [] when the robot stands outside the map or not on reachable floor at all,
    as well as when the map has no frontier: use `robot_on_free_floor` to tell the two
    apart before calling a map finished.
    """
    grid = np.asarray(grid)
    free = (grid >= 0) & (grid < FREE_BELOW)
    unseen = grid == UNSEEN
    solid = grid >= SOLID_FROM
    ox, oy = origin_xy
    standable, clearance = _standable(grid, resolution, robot_radius_m)
    start = _nearest_free(standable, _cell(robot_xy[0], robot_xy[1], ox, oy, resolution))
    if start is None:
        return []
    dist = _travel(standable, [start])
    reachable = np.isfinite(dist)
    reach_cells = np.argwhere(reachable)
    look_cells = look_m / resolution

    # A free square with a never-seen square beside it (4 directions).
    beside_unseen = np.zeros(grid.shape, dtype=bool)
    beside_unseen[1:, :] |= unseen[:-1, :]
    beside_unseen[:-1, :] |= unseen[1:, :]
    beside_unseen[:, 1:] |= unseen[:, :-1]
    beside_unseen[:, :-1] |= unseen[:, 1:]
    edge = free & beside_unseen

    # Which never-seen region each never-seen square belongs to, and how big it is.
    region = np.full(grid.shape, -1, dtype=int)
    region_m2 = []
    for index, group in enumerate(_groups(unseen, _FOUR)):
        rr, cc = zip(*group)
        region[rr, cc] = index
        region_m2.append(len(group) * resolution * resolution)

    found = []
    for group in _groups(edge, _EIGHT):
        width = len(group) * resolution
        if width < min_width_m:
            continue
        mid_r = sum(r for r, _ in group) / len(group)
        mid_c = sum(c for _, c in group) / len(group)
        er, ec = min(group, key=lambda rc: (rc[0] - mid_r) ** 2 + (rc[1] - mid_c) ** 2)
        # Where to stand: the nearest reachable square the robot fits on, within
        # look_m of the edge's middle and with a clear straight line to it.
        away = np.hypot(reach_cells[:, 0] - er, reach_cells[:, 1] - ec)
        stand = None
        for index in np.argsort(away, kind='stable'):
            if away[index] > look_cells:
                break
            candidate = (int(reach_cells[index, 0]), int(reach_cells[index, 1]))
            if _clear_line(solid, candidate, (er, ec)):
                stand = candidate
                break
        if stand is None:
            continue
        r, c = stand
        x, y = _center(r, c, ox, oy, resolution)
        edge_x, edge_y = _center(er, ec, ox, oy, resolution)
        regions = set()
        for gr, gc in group:
            for dr, dc in _FOUR:
                nr, nc = gr + dr, gc + dc
                if 0 <= nr < grid.shape[0] and 0 <= nc < grid.shape[1] and region[nr, nc] >= 0:
                    regions.add(int(region[nr, nc]))
        found.append(Frontier(
            stand_x=round(x, 3), stand_y=round(y, 3),
            width_m=round(width, 2),
            path_m=round(float(dist[r, c]) * resolution, 2),
            bearing_deg=round(math.degrees(math.atan2(y - robot_xy[1], x - robot_xy[0])), 1),
            unseen_m2=round(sum(region_m2[i] for i in regions), 2),
            clearance_m=round(float(clearance[r, c]), 2),
            edge_x=round(edge_x, 3), edge_y=round(edge_y, 3)))
    return sorted(found, key=lambda f: f.path_m)


def next_place(frontiers, failed_edges, give_up_after=2, same_within_m=0.40):
    """The plain rule for where to look next: the nearest frontier that has not already
    failed `give_up_after` times. None = nothing left to try (go home).

    failed_edges  (edge_x, edge_y) of every frontier already gone to, one entry per
                  visit, WHETHER OR NOT the drive arrived. A frontier moves a little as
                  the map grows, so "the same one" means its edge is within
                  `same_within_m` of a visited one.
    A frontier that is still listed after a visit was not closed by it. Without this
    count the nearest frontier stays nearest forever: the first run that chose its own
    goals (2026-12-24) arrived at its fourth place, could not see into the gap from
    there, and chose the same place 26 more times, each "succeeding" in 0 s.
    """
    for frontier in frontiers:                       # already nearest first
        failures = sum(
            1 for x, y in failed_edges
            if math.hypot(frontier.edge_x - x, frontier.edge_y - y) <= same_within_m)
        if failures < give_up_after:
            return frontier
    return None


def _nearest_free(free, cell, reach=6):
    """The robot's own square, or the nearest free one within a few squares: the
    robot's position is known to centimeters and its own square can be marked solid
    or never seen by a stray reading."""
    rows, cols = free.shape
    r0, c0 = cell
    best = None
    for r in range(max(0, r0 - reach), min(rows, r0 + reach + 1)):
        for c in range(max(0, c0 - reach), min(cols, c0 + reach + 1)):
            if free[r, c]:
                d = (r - r0) ** 2 + (c - c0) ** 2
                if best is None or d < best[0]:
                    best = (d, (r, c))
    return None if best is None else best[1]


def robot_on_free_floor(grid, resolution, origin_xy, robot_xy):
    """False when the robot's position is outside the map or nowhere near free floor:
    then an empty frontier list means "cannot tell", not "finished"."""
    grid = np.asarray(grid)
    free = (grid >= 0) & (grid < FREE_BELOW)
    return _nearest_free(
        free, _cell(robot_xy[0], robot_xy[1], origin_xy[0], origin_xy[1], resolution)) is not None


def load_saved_map(yaml_path):
    """Read a map saved by Nav2's map_saver (the .yaml and its .pgm) as
    (grid, resolution, (origin_x, origin_y)) in OccupancyGrid values."""
    yaml_path = pathlib.Path(yaml_path)
    meta = yaml.safe_load(yaml_path.read_text())
    raw = (yaml_path.parent / meta['image']).read_bytes()
    fields, pos = [], 0
    while len(fields) < 4:                       # P5, width, height, maxval; '#' comments
        while raw[pos:pos + 1].isspace():
            pos += 1
        if raw[pos:pos + 1] == b'#':
            pos = raw.index(b'\n', pos) + 1
            continue
        end = pos
        while not raw[end:end + 1].isspace():
            end += 1
        fields.append(raw[pos:end])
        pos = end
    if fields[0] != b'P5':
        raise ValueError(f'{meta["image"]}: not a binary PGM')
    width, height, maxval = int(fields[1]), int(fields[2]), int(fields[3])
    pixels = np.frombuffer(raw, dtype=np.uint8, count=width * height, offset=pos + 1)
    pixels = pixels.reshape(height, width)[::-1]            # image row 0 is the TOP
    shade = pixels / maxval if meta.get('negate', 0) else (maxval - pixels) / maxval
    grid = np.full(pixels.shape, UNSEEN, dtype=int)
    grid[shade >= meta['occupied_thresh']] = 100
    grid[shade <= meta['free_thresh']] = 0
    return grid, float(meta['resolution']), (float(meta['origin'][0]), float(meta['origin'][1]))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='List the frontiers of a saved map: the places where reachable free '
                    'floor meets squares the lidar never saw. None = the map is finished.')
    parser.add_argument('map_yaml', help='the .yaml written by map_saver')
    parser.add_argument('--robot', nargs=2, type=float, default=[0.0, 0.0],
                        metavar=('X', 'Y'),
                        help='where the robot is, map frame (default 0 0: a live map '
                             'starts where the robot started)')
    parser.add_argument('--robot-radius', type=float, default=0.19,
                        help='the planning circle Nav2 uses, meters (default 0.19, as '
                             'nav2_params.yaml); 0 = a point robot')
    parser.add_argument('--min-width', type=float, default=MIN_WIDTH_M,
                        help=f'drop frontiers narrower than this, meters (default {MIN_WIDTH_M})')
    args = parser.parse_args(argv)
    grid, resolution, origin = load_saved_map(args.map_yaml)
    if not robot_on_free_floor(grid, resolution, origin, args.robot):
        print(f'the robot position {tuple(args.robot)} is not on or near free floor in '
              f'this map: cannot tell whether the map is finished', file=sys.stderr)
        return 2
    frontiers = find_frontiers(grid, resolution, origin, args.robot, args.min_width,
                               robot_radius_m=args.robot_radius)
    if not frontiers:
        print('no frontiers: nothing never seen is left that the robot could go and '
              'look at')
        return 0
    print(f'{len(frontiers)} frontier(s), nearest first:')
    for f in frontiers:
        print(f'  stand at ({f.stand_x:+.2f}, {f.stand_y:+.2f})  {f.path_m:5.2f} m away, '
              f'bearing {f.bearing_deg:+6.1f} deg, edge {f.width_m:.2f} m wide, '
              f'{f.unseen_m2:6.2f} m2 never seen behind it, '
              f'{f.clearance_m:.2f} m from the nearest solid square')
    return 1


if __name__ == '__main__':
    sys.exit(main())
