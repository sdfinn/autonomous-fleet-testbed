# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Pure logic for masking a LaserScan's self-occluded bearing sectors — no ROS2, no
pyserial, same treatment this project already gives esp32_protocol.py's pure
encode/parse functions vs. esp32_driver.py's thin rclpy wrapper (scan_masker.py).

Built for RealRobotStartup.md A2's real-hardware lidar FOV mask, confirmed live
2026-08-10 against the real Waveshare UGV-PT + ldlidar_ros2 (D500/STL-19P): the
pan-tilt mast occludes ~46-123deg and the WiFi antenna occludes ~268-277deg (both in
the lidar's own 0-360deg bearing convention, angle_min=0). ldlidar_ros2's own
built-in angle_crop_min/angle_crop_max (src/demo.cpp) masks only ONE contiguous arc —
this project needs two non-contiguous sectors, hence this standalone filter.
"""
import math

import numpy as np


def mask_scan_values(values, angle_min, angle_increment, mask_sectors_deg):
    """Returns a NEW list, same length as `values`, with every entry whose bearing
    (degrees, wrapped to [0, 360)) falls inside any (lo, hi) pair in
    mask_sectors_deg replaced with NaN. Works on either a LaserScan's `ranges` or
    `intensities` array (both float lists of the same length) — ldlidar_ros2's own
    angle_crop masks both together on a real crop, so this is called for each.
    Boundaries are inclusive (a reading sitting exactly on `lo`/`hi` counts as
    inside — the mast/antenna's own edge must not leak through as if just outside).
    Does not mutate `values`. A (lo, hi) pair with lo > hi wraps across the 0/360
    seam (e.g. (350, 10) covers dead-ahead)."""
    masked = []
    angle = angle_min
    for v in values:
        deg = math.degrees(angle) % 360.0
        if any(_in_sector(deg, lo, hi) for lo, hi in mask_sectors_deg):
            masked.append(float('nan'))
        else:
            masked.append(v)
        angle += angle_increment
    return masked


def _in_sector(deg, lo, hi):
    if lo <= hi:
        return lo <= deg <= hi
    return deg >= lo or deg <= hi  # wraps across the 0/360 seam


def parse_mask_sectors(flat_degrees):
    """Converts a flat [lo1, hi1, lo2, hi2, ...] list — the wire format a ROS2
    double-array parameter can actually carry, since there's no list-of-tuples
    param type — into the [(lo1, hi1), (lo2, hi2), ...] form mask_scan_values
    expects. Raises ValueError on an odd-length list (a misconfigured param should
    fail loudly, not silently drop the trailing value)."""
    if len(flat_degrees) % 2 != 0:
        raise ValueError(
            f'mask_sectors_deg must have an even number of values (lo,hi pairs), '
            f'got {len(flat_degrees)}: {flat_degrees}')
    return [(flat_degrees[i], flat_degrees[i + 1]) for i in range(0, len(flat_degrees), 2)]


def rotate_scan_frame(angle_min, angle_max, forward_bearing_deg):
    """Returns (new_angle_min, new_angle_max) such that the reading at RAW bearing
    `forward_bearing_deg` is published at angle 0 — i.e. the scan's angle 0 becomes
    the ROBOT's forward, which is what its frame (lidar_link, zero rotation in the
    URDF) already claims. Only the two header angles change; ranges keep their order.

    Why: this unit's lidar is mounted rotated — true forward is raw bearing ~285deg
    (measured 2026-08-10, object placed dead ahead). Publishing raw angles in a
    zero-rotation frame made Nav2/AMCL/the costmaps see every wall 75deg away from
    where it really was (found 2026-11-16 on a real run).

    new_angle_min is wrapped into (-pi, pi]; the span is preserved exactly, so
    new_angle_max may exceed pi (consumers compute angle_min + i*increment)."""
    shifted = angle_min - math.radians(forward_bearing_deg)
    new_min = math.atan2(math.sin(shifted), math.cos(shifted))
    return new_min, new_min + (angle_max - angle_min)


# The LD19 delivers 500 to 505 readings a turn, and the count changes from scan to scan.
# slam_toolbox's front end refuses any scan whose count differs from the first one it
# saw, so a live map on the real robot got only the scans that happened to match
# (Release 2 step 3.4, 2026-12-25; the offline map build has resampled since 2026-11-18).
FIXED_BEAMS = 500


def nearest_beam_index(n_in, angle_min, angle_increment, n_beams=FIXED_BEAMS):
    """For a fixed grid of n_beams bearings from -pi, one full turn: which reading of an
    n_in-reading scan lies nearest each one. Returns an integer array of length n_beams.

    Nearest, not blended: averaging a wall with the gap beside it would invent points in
    mid-air.
    """
    src = angle_min + np.arange(n_in) * angle_increment
    src = (src + math.pi) % (2 * math.pi) - math.pi
    order = np.argsort(src)
    src = src[order]
    grid = -math.pi + np.arange(n_beams) * (2 * math.pi / n_beams)
    hi = np.clip(np.searchsorted(src, grid), 0, n_in - 1)
    lo = np.clip(hi - 1, 0, n_in - 1)
    # also consider the wrap-around neighbors at the two ends of the turn
    cands = np.stack([lo, hi, np.zeros_like(hi), np.full_like(hi, n_in - 1)])
    diff = np.abs((src[cands] - grid[None, :] + math.pi) % (2 * math.pi) - math.pi)
    return order[cands[diff.argmin(axis=0), np.arange(n_beams)]]


def resample_scan(ranges, angle_min, angle_increment, n_beams=FIXED_BEAMS):
    """One scan -> exactly n_beams ranges on a fixed grid from -pi, one full turn.

    NaN/inf readings become +inf ("no return"), which slam_toolbox skips and Nav2's
    costmaps ignore. Returns (ranges list, angle_min, angle_increment, angle_max) for
    the new scan.
    """
    r = np.asarray(ranges, dtype=float).copy()
    r[~np.isfinite(r)] = np.inf
    pick = nearest_beam_index(len(r), angle_min, angle_increment, n_beams)
    out_inc = 2 * math.pi / n_beams
    return ([float(x) for x in r[pick]], -math.pi, out_inc, -math.pi + (n_beams - 1) * out_inc)
