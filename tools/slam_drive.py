# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""A mapping drive in SLAM mode with goals given by hand: for the real robot.

Release 2 step 3.5 (2026-12-25). Nav2 must already be up in SLAM mode
(`nav2_only_launch.py slam:=true`); on the robot that is the container's `slam` mode
(scripts/container_entrypoint.sh), started by `ROBOT_BOOT_SLAM=1 scripts/robot_boot.sh`.

What it does:
  1. stands still for `--dwell-s` so slam_toolbox draws what the lidar sees from the
     start spot;
  2. drives to each goal in turn (Nav2 plans and drives on the live map), then home;
  3. saves the map with Nav2's map_saver, and home beside it (nav_fleet/home.py);
  4. says how each drive ended, how much floor was seen and how many places are still
     unseen (nav_fleet/frontiers.py), and prints PASS or FAIL.

With no goals the robot does not move at all: the map is what can be seen from where
it stands.

Goals are in the live map's own frame: the start spot is (0, 0), x is the way the robot
faced when it started, y is to its left, in meters; the heading is in degrees, 0 = the
way it faced at the start. Written `x,y,heading;x,y,heading`, e.g. `1.0,0,0;1.0,0.8,90`.
A goal farther than `--max-reach-m` from the start is refused before anything moves: a
slipped decimal point must not send the robot across the house.

The planner treats never-seen squares as a wall (nav2_params.yaml), so a goal behind
something the lidar has not seen past is refused by Nav2; that drive is reported and
the run goes on to the next goal.

A run passes when every goal and the drive home ended SUCCEEDED and the map was saved.
Who chooses the goals: a person. The robot choosing its own places is the Map and
Return mission (Release 2 item 4); `tools/slam_lite.py` does it in the simulator.

`parse_goals` and `judge` are pure, so they are tested in stage-1-quality; the ROS part
imports rclpy inside `main`.
"""
import argparse
import json
import math
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'src' / 'nav_fleet'))

from nav_fleet.frontiers import find_frontiers, load_saved_map  # noqa: E402
from nav_fleet.home import MAPPING_HOME, save_home  # noqa: E402
from tools.log_setup import configure, get_logger  # noqa: E402
from tools.slam_lite import ROBOT_RADIUS_M, nav_tools, save_map  # noqa: E402

log = get_logger(__name__)

DEFAULT_MAX_REACH_M = 4.0
FIRST_MAP_TIMEOUT_S = 30.0


def parse_goals(text, max_reach_m=DEFAULT_MAX_REACH_M):
    """'x,y,heading_deg;...' -> [(x, y, yaw_rad)]. Empty text = no goals.

    Raises ValueError, naming the goal, for anything that is not three finite numbers
    or lies farther than max_reach_m from the start spot.
    """
    goals = []
    for number, part in enumerate((text or '').split(';'), start=1):
        part = part.strip()
        if not part:
            continue
        fields = [f.strip() for f in part.split(',')]
        if len(fields) != 3:
            raise ValueError(f"goal {number} '{part}': expected x,y,heading")
        try:
            x, y, heading_deg = (float(f) for f in fields)
        except ValueError:
            raise ValueError(f"goal {number} '{part}': not three numbers") from None
        if not all(math.isfinite(v) for v in (x, y, heading_deg)):
            raise ValueError(f"goal {number} '{part}': not three finite numbers")
        reach = math.hypot(x, y)
        if reach > max_reach_m:
            raise ValueError(f"goal {number} '{part}': {reach:.1f} m from the start spot, "
                             f'the limit is {max_reach_m:.1f} m')
        goals.append((x, y, math.radians(heading_deg)))
    return goals


def judge(goal_results, home_result, map_saved):
    """The verdict as a list of (check, passed, detail). Pure: no ROS, no files.

    home_result is None when the robot never left the start spot (no goals).
    """
    checks = [(f'goal {n} reached', result == 'SUCCEEDED', f'Nav2 said: {result}')
              for n, result in enumerate(goal_results, start=1)]
    if home_result is not None:
        checks.append(('arrived home', home_result == 'SUCCEEDED', f'Nav2 said: {home_result}'))
    checks.append(('the map was saved', bool(map_saved), 'saved' if map_saved else 'NOT saved'))
    return checks


def passed(checks):
    return all(ok for _, ok, _ in checks)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', required=True, help='folder for the map, home file and summary')
    parser.add_argument('--goals', default='',
                        help="'x,y,heading_deg;...' in the live map's frame")
    parser.add_argument('--max-reach-m', type=float, default=DEFAULT_MAX_REACH_M,
                        help='refuse a goal farther than this from the start spot')
    parser.add_argument('--dwell-s', type=float, default=10.0,
                        help='stand still this long before the first goal')
    parser.add_argument('--sim-time', action='store_true',
                        help='the simulator or the HIL stack (default: the real robot)')
    args = parser.parse_args(argv)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    configure(log_file=str(out / 'slam_drive.log'))
    try:
        goals = parse_goals(args.goals, args.max_reach_m)
    except ValueError as error:
        log.error(f'not starting: {error}')
        return 2
    log.info(f'{len(goals)} goal(s); standing still {args.dwell_s:.0f} s first')

    import numpy as np
    import rclpy
    import tf2_ros
    from nav2_msgs.action import NavigateToPose
    from nav_msgs.msg import OccupancyGrid
    from rclpy.action import ActionClient
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

    rclpy.init(args=['--ros-args', '-r', '/tf:=/robot_001/tf', '-r',
                     '/tf_static:=/robot_001/tf_static', '-p',
                     f'use_sim_time:={"true" if args.sim_time else "false"}'])
    node = rclpy.create_node('slam_drive')
    latest_map = {}
    node.create_subscription(
        OccupancyGrid, '/robot_001/map', lambda m: latest_map.__setitem__('map', m),
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                   reliability=ReliabilityPolicy.RELIABLE))
    tf_buffer = tf2_ros.Buffer()
    tf2_ros.TransformListener(tf_buffer, node)
    nav = ActionClient(node, NavigateToPose, '/robot_001/navigate_to_pose')
    goal_results, home_result, frontiers_left, believed = [], None, None, None
    try:
        if not nav.wait_for_server(timeout_sec=60):
            log.error('Nav2 is not up: no /robot_001/navigate_to_pose in 60 s')
            return 2
        spin, pose, go = nav_tools(node, nav, tf_buffer)
        waited = 0.0
        while 'map' not in latest_map and waited < FIRST_MAP_TIMEOUT_S:
            spin(1.0)
            waited += 1.0
        if 'map' not in latest_map:
            log.error(f'no map from slam_toolbox in {FIRST_MAP_TIMEOUT_S:.0f} s: are scans '
                      'arriving on /robot_001/scan?')
            return 2
        spin(args.dwell_s)
        for number, (x, y, yaw) in enumerate(goals, start=1):
            result = go(x, y, yaw)
            goal_results.append(result)
            spin(2.5)                   # let SLAM add what it saw from there
            try:
                bx, by = pose()
                where = f'believes it stands at ({bx:+.2f},{by:+.2f})'
            except Exception as error:      # noqa: BLE001 - a missing transform is a detail
                where = f'position not known ({type(error).__name__})'
            log.info(f'goal {number} ({x:+.2f},{y:+.2f}, {math.degrees(yaw):+.0f} deg): '
                     f'{result}; {where}')
        if goals:
            home_result = go(*MAPPING_HOME)
            spin(2.5)
            log.info(f'home: {home_result}')
        try:
            believed = pose()
            info = latest_map['map'].info
            grid = np.array(latest_map['map'].data, dtype=int).reshape(info.height, info.width)
            frontiers_left = len(find_frontiers(
                grid, info.resolution, (info.origin.position.x, info.origin.position.y),
                believed, robot_radius_m=ROBOT_RADIUS_M))
        except Exception as error:          # noqa: BLE001 - the count is information only
            log.warning(f'unseen places not counted: {type(error).__name__}: {error}')
    finally:
        node.destroy_node()
        rclpy.shutdown()

    map_yaml = save_map(out / 'live_map', use_sim_time=args.sim_time)
    floor_m2 = None
    if map_yaml is not None:
        save_home(map_yaml, MAPPING_HOME, note='where this mapping run started')
        grid, resolution, _ = load_saved_map(map_yaml)
        floor_m2 = float((grid == 0).sum()) * resolution * resolution
        log.info(f'map: {map_yaml}; {floor_m2:.1f} m2 of floor seen; '
                 f'{frontiers_left if frontiers_left is not None else "?"} place(s) still unseen')
    checks = judge(goal_results, home_result, map_yaml is not None)
    for name, ok, detail in checks:
        log.info(f'  {"ok  " if ok else "FAIL"} {name}: {detail}')
    verdict = passed(checks)
    (out / 'slam_drive_summary.json').write_text(json.dumps({
        'passed': verdict, 'goals': [[x, y, round(math.degrees(yaw), 1)] for x, y, yaw in goals],
        'goal_results': goal_results, 'home': home_result,
        'floor_m2': None if floor_m2 is None else round(floor_m2, 2),
        'unseen_places_left': frontiers_left,
        'believed_pose_at_end': None if believed is None else [round(v, 3) for v in believed],
        'checks': [[n, ok, d] for n, ok, d in checks]}, indent=1))
    log.info('SLAM drive: PASS' if verdict else 'SLAM drive: FAIL')
    return 0 if verdict else 1


if __name__ == '__main__':
    sys.exit(main())
