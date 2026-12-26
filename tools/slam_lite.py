# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""SLAM lite: one short self-mapping run in the simulator, judged. For CI's Gazebo stage.

Release 2 step 2.7 (2026-12-24). The simulator must already be up in SLAM mode
(`sim_launch.py slam:=true world:=<world>`); this tool does not start or stop it.

What it does:
  1. maps by itself: asks the frontier lister (nav_fleet/frontiers.py) where the robot
     has not looked, drives to the nearest such place, until none is left or a limit
     is hit; then drives home (nav_fleet/home.py: where mapping started);
  2. saves the map with Nav2's map_saver, and home beside it;
  3. judges the run (`judge`, below) and prints one line per check and PASS or FAIL.

A run passes when ALL of these hold:
  - it stopped because nothing was left to look at, not because a limit ran out;
  - Nav2 reported arriving home;
  - the saved map passes the map score against the world file (nav_fleet/map_score.py:
    90% of solid squares within 10 cm, none beyond 15 cm, coverage 90% or more);
  - at least `--min-floor-m2` of floor was seen. The score is silent about a room never
    entered; this number is the guard for that, and it belongs to the world, so it is
    an argument and not a constant.

Optional ride-along lite (step 2.3.6): with `--brain-url` and `--brain-package`, one
scene is fired at the brain when mapping starts and one when it ends
(brain/ride_along.py). The run never waits for the answers or reads them; they go to
`ride_along.jsonl` in the output folder.

This is a test harness, not the Map and Return mission: that is mission code (Release 2
item 4) and will share the lister and `next_place`, not this file.

The ROS part (`main`) imports rclpy inside the function, so this module can be imported
and `judge` tested in stage-1-quality.
"""
import argparse
import json
import math
import pathlib
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'src' / 'nav_fleet'))

from nav_fleet.frontiers import find_frontiers, load_saved_map, next_place  # noqa: E402
from nav_fleet.home import MAPPING_HOME, save_home  # noqa: E402
from nav_fleet.map_score import boxes_at_height, score_map  # noqa: E402
from nav_fleet.stall_spots import GAVE_UP, StallSpots  # noqa: E402
from tools.log_setup import configure, get_logger  # noqa: E402

log = get_logger(__name__)

ROBOT_RADIUS_M = 0.19         # Nav2's planning circle (nav2_params.yaml)
SETTLE_S = 2.5                # after a drive, let SLAM add what it saw before listing again
GOAL_TIMEOUT_S = 120.0


def judge(ended, home_result, score, floor_m2, min_floor_m2):
    """The verdict as a list of (check, passed, detail). Pure: no ROS, no files."""
    return [
        ('stopped because nothing was left to look at', ended == 'nothing left',
         f'ended: {ended}'),
        ('arrived home', home_result == 'SUCCEEDED', f'Nav2 said: {home_result}'),
        ('the map is in the right place', score.passed,
         f'typical {score.median_m * 100:.1f} cm, 90% within {score.p90_m * 100:.1f} cm, '
         f'worst {score.worst_m * 100:.1f} cm, coverage {score.coverage * 100:.0f}%'),
        ('enough floor was seen', floor_m2 >= min_floor_m2,
         f'{floor_m2:.1f} m2 seen, at least {min_floor_m2:.1f} needed'),
    ]


def passed(checks):
    return all(ok for _, ok, _ in checks)


def _ride_along(brain_url, brain_package, log_path):
    """A function that fires one scene at the brain and forgets it, or one that does
    nothing: no brain asked for, or the brain's package cannot be read."""
    if not (brain_url and brain_package):
        return lambda label: None
    try:
        from brain import brain_loop, ride_along
        brain = brain_loop.Brain(brain_url, pathlib.Path(brain_package), timeout=20)
        scene = ride_along.quiet_room_scene(brain.config['scene_format'])
    except Exception as error:      # noqa: BLE001 - the ride-along may never stop a run
        log.warning(f'ride-along off: {type(error).__name__}: {error}')
        return lambda label: None
    return lambda label: ride_along.fire(brain, scene, log_path, label)


def nav_tools(node, nav, tf_buffer):
    """(spin, pose, go) for a running Nav2: wait while handling messages, where SLAM
    believes the robot is, and drive to a pose and say how it ended. Shared with
    tools/slam_drive.py (hand-given goals on the real robot)."""
    import rclpy
    from nav2_msgs.action import NavigateToPose

    # The wheel side counts the stalls it answered (stall_response.py).
    from std_msgs.msg import Int32
    stall, spots = {'count': 0}, StallSpots()
    first = []

    def on_stall_count(msg):
        if not first:                       # stalls before this tool started are not ours
            first.append(msg.data)
        stall['count'] = msg.data - first[0]

    node.create_subscription(Int32, '/robot_001/stall/count', on_stall_count, 10)

    def spin(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.1)

    def pose():
        t = tf_buffer.lookup_transform('map', 'base_footprint', rclpy.time.Time())
        return t.transform.translation.x, t.transform.translation.y

    def go(x, y, yaw):
        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = 'map'
        goal.pose.pose.position.x, goal.pose.pose.position.y = float(x), float(y)
        goal.pose.pose.orientation.z = math.sin(yaw / 2)
        goal.pose.pose.orientation.w = math.cos(yaw / 2)
        sent = nav.send_goal_async(goal)
        rclpy.spin_until_future_complete(node, sent, timeout_sec=10)
        handle = sent.result() if sent.done() else None
        if handle is None or not handle.accepted:
            return 'REJECTED'
        result = handle.get_result_async()
        # Two stalls at one spot give this goal up (stall_spots.py): the map shows
        # clear floor where the unseen thing stands, so Nav2 would drive back in.
        spots.new_goal()
        seen = stall['count']
        deadline = time.monotonic() + GOAL_TIMEOUT_S
        while not result.done() and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            if stall['count'] > seen:
                seen = stall['count']
                try:
                    here = pose()
                except Exception:           # noqa: BLE001 - no transform: cannot place it
                    continue
                log.info(f'stall {seen} at ({here[0]:+.2f},{here[1]:+.2f})')
                if spots.stalled(here):
                    handle.cancel_goal_async()
                    spin(3)
                    return GAVE_UP
        if not result.done():
            handle.cancel_goal_async()
            spin(3)
            return 'TIMED OUT'
        return {4: 'SUCCEEDED', 5: 'CANCELED', 6: 'ABORTED'}.get(
            result.result().status, str(result.result().status))

    return spin, pose, go


def save_map(map_base, use_sim_time=True):
    """Save the live map with Nav2's map_saver as <map_base>.yaml and .pgm. Returns the
    yaml's path, or None with the reason logged."""
    map_base = pathlib.Path(map_base)
    saved = subprocess.run(
        ['ros2', 'run', 'nav2_map_server', 'map_saver_cli', '-f', str(map_base), '--ros-args',
         '-r', 'map:=/robot_001/map', '-p',
         f'use_sim_time:={"true" if use_sim_time else "false"}'],
        capture_output=True, text=True, timeout=60)
    map_yaml = map_base.with_suffix('.yaml')
    if saved.returncode != 0 or not map_yaml.exists():
        log.error(f'the map was not saved: {saved.stdout[-400:]} {saved.stderr[-400:]}')
        return None
    return map_yaml


def _explore(node, nav, tf_buffer, latest_map, max_goals, max_seconds,
             ride=lambda label: None):
    """The self-mapping loop. Returns (ended, goals, home_result)."""
    import numpy as np

    spin, pose, go = nav_tools(node, nav, tf_buffer)

    started, visited, goals, ended = time.monotonic(), [], 0, 'the goal limit'
    spin(3)
    ride('mapping started')
    while goals < max_goals:
        if time.monotonic() - started > max_seconds:
            ended = 'the time limit'
            break
        spin(SETTLE_S)
        if 'map' not in latest_map:
            ended = 'no map arrived'
            break
        info = latest_map['map'].info
        grid = np.array(latest_map['map'].data, dtype=int).reshape(info.height, info.width)
        found = find_frontiers(grid, info.resolution,
                               (info.origin.position.x, info.origin.position.y), pose(),
                               robot_radius_m=ROBOT_RADIUS_M)
        place = next_place(found, visited)
        if place is None:
            ended = 'nothing left'
            log.info(f'nothing left to look at ({len(found)} listed, given up on)')
            break
        goals += 1
        result = go(place.stand_x, place.stand_y,
                    math.atan2(place.edge_y - place.stand_y, place.edge_x - place.stand_x))
        visited.append((place.edge_x, place.edge_y))     # every visit counts (frontiers.py)
        log.info(f'goal {goals}: {len(found)} listed; nearest {place.path_m:.1f} m, edge '
                 f'{place.width_m:.2f} m; stand ({place.stand_x:+.2f},{place.stand_y:+.2f}) '
                 f'{result}')
    ride(f'mapping ended: {ended}')
    home_result = go(*MAPPING_HOME)
    log.info(f'home: {home_result}; {goals} goals in {time.monotonic() - started:.0f} s')
    return ended, goals, home_result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--world-sdf', required=True, help='the world the simulator is running')
    parser.add_argument('--start', nargs=3, type=float, required=True, metavar=('X', 'Y', 'YAW'),
                        help='where the robot was spawned in that world (yaw in radians)')
    parser.add_argument('--out', required=True, help='folder for the map, home file and summary')
    parser.add_argument('--min-floor-m2', type=float, default=0.0,
                        help='least floor a finished map of this world shows')
    parser.add_argument('--brain-url', help='ride-along lite: llama-server address')
    parser.add_argument('--brain-package', help='ride-along lite: the brain package folder')
    parser.add_argument('--max-goals', type=int, default=30)
    parser.add_argument('--max-seconds', type=float, default=600.0)
    args = parser.parse_args(argv)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    configure(log_file=str(out / 'slam_lite.log'))

    import rclpy
    import tf2_ros
    from nav2_msgs.action import NavigateToPose
    from nav_msgs.msg import OccupancyGrid
    from rclpy.action import ActionClient
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

    rclpy.init(args=['--ros-args', '-r', '/tf:=/robot_001/tf', '-r',
                     '/tf_static:=/robot_001/tf_static', '-p', 'use_sim_time:=true'])
    node = rclpy.create_node('slam_lite')
    latest_map = {}
    node.create_subscription(
        OccupancyGrid, '/robot_001/map', lambda m: latest_map.__setitem__('map', m),
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                   reliability=ReliabilityPolicy.RELIABLE))
    tf_buffer = tf2_ros.Buffer()
    tf2_ros.TransformListener(tf_buffer, node)
    nav = ActionClient(node, NavigateToPose, '/robot_001/navigate_to_pose')
    try:
        if not nav.wait_for_server(timeout_sec=60):
            log.error('Nav2 is not up: no /robot_001/navigate_to_pose in 60 s')
            return 2
        ride = _ride_along(args.brain_url, args.brain_package, out / 'ride_along.jsonl')
        ended, goals, home_result = _explore(node, nav, tf_buffer, latest_map,
                                             args.max_goals, args.max_seconds, ride)
    finally:
        node.destroy_node()
        rclpy.shutdown()

    map_yaml = save_map(out / 'slam_lite_map')
    if map_yaml is None:
        return 2
    save_home(map_yaml, MAPPING_HOME, note='where this mapping run started')

    grid, resolution, origin = load_saved_map(map_yaml)
    boxes, skipped = boxes_at_height(args.world_sdf)
    score = score_map(grid, resolution, origin, boxes, tuple(args.start), skipped)
    floor_m2 = float((grid == 0).sum()) * resolution * resolution
    checks = judge(ended, home_result, score, floor_m2, args.min_floor_m2)
    for name, ok, detail in checks:
        log.info(f'  {"ok  " if ok else "FAIL"} {name}: {detail}')
    verdict = passed(checks)
    (out / 'slam_lite_summary.json').write_text(json.dumps({
        'passed': verdict, 'ended': ended, 'goals': goals, 'home': home_result,
        'floor_m2': round(floor_m2, 2), 'median_cm': round(score.median_m * 100, 1),
        'p90_cm': round(score.p90_m * 100, 1), 'worst_cm': round(score.worst_m * 100, 1),
        'coverage': score.coverage, 'checks': [[n, ok, d] for n, ok, d in checks]}, indent=1))
    log.info('SLAM lite: PASS' if verdict else 'SLAM lite: FAIL')
    return 0 if verdict else 1


if __name__ == '__main__':
    sys.exit(main())
