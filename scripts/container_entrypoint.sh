#!/bin/bash
# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
#
# Unified "brain" entrypoint (docs/superpowers/specs/2026-08-03-docker-brain-
# real-robot-hil-unification-design.md) — the ONE thing this container does,
# identically whether it's HIL (workstation Gazebo simulates the robot's body)
# or the real robot (vendor drivers on bare metal ARE the body): launch
# nav2_only_launch.py (EKF + Nav2 bringup) with context-
# appropriate launch arguments, wait for it to report ready, run one mission2
# day, exit. One-shot — no long-lived container, no docker exec.
#
# Env vars the CALLER (tools/mission2_run.py's JetsonExecutor for HIL,
# scripts/robot_boot.sh for the real robot, scripts/hil_stage.sh smoke/smoke-ci for
# the bench smoke test) must set via `docker run -e`:
#   ROBOT_MODE          'mission', 'slam' or 'smoke_test' — REQUIRED, no implicit default
#                        (design spec §ROBOT_MODE branching: standalone power-on can
#                        never run a smoke test — robot_boot.sh hardcodes 'mission').
#   USE_SIM_TIME        'true' (HIL) or 'false' (real robot) — both modes
#   NAV2_MAP_FILE       filename under src/nav_fleet/maps/
#                       (living_room.yaml or bedroom_real.yaml) — mission mode only
# Optional (mission mode):
#   MISSION2_SELF_REPORT=1   real-robot only — mission_runner.py --mission2 logs its
#                            own self-reported PASS/FAIL per leg (no ground
#                            truth, no judging — that harness never runs in this
#                            container). HIL must NOT set this: the
#                            workstation's JetsonExecutor judges from the
#                            printed MISSION2_RESULT line instead.
#   RUNNER_TYPE, POWER_MODE  passed through to telemetry (unchanged convention)
# slam mode (Release 2 step 3.5, 2026-12-25): Nav2 in SLAM mode (slam_toolbox in place
# of the saved map and AMCL), then one mapping drive with goals given by hand
# (tools/slam_drive.py), then the map and its home file are saved. No mission runs.
#   SLAM_OUT            REQUIRED: folder for the map, home file and summary (a path
#                        inside the container that the caller has mounted)
#   SLAM_GOALS          'x,y,heading_deg;...' in the live map's own frame (start spot =
#                        0,0, x = the way the robot faced). Empty/unset: the robot does
#                        not move; the map is what the lidar sees from where it stands.
#   SLAM_DWELL_S        seconds to stand still before the first goal (default 10)
#   SLAM_MAX_REACH_M    refuse a goal farther than this from the start spot (default 4)
# Optional (smoke_test mode only):
#   Branches on USE_SIM_TIME (final-review C1, 2026-08-11):
#   - USE_SIM_TIME=true  (smoke_ci() -- CI's sim-regression path): the ORIGINAL
#     pre-Task-4 in-container tools.smoke_test invocation, restored verbatim,
#     since smoke_ci() runs this container in the FOREGROUND (no -d) with no
#     external teardown -- Task 4's idle-forever behavior would hang it.
#       SERIAL_DEVICE       ESP32 sub-controller serial device (default /dev/ttyUSB0)
#       SERIAL_BAUD          (default 115200)
#       LIDAR_LAUNCH_FILE    absolute path to ldlidar_ros2's launch file (default '' —
#                            skipped even in real-hardware mode until wired in)
#       CAMERA_LAUNCH_FILE   absolute path to depthai-ros's launch file (default '' —
#                            skipped even in real-hardware mode until wired in)
#       SMOKE_BALL_OPS       'operator' (default, real bench) or 'gz' (sim/CI regression)
#       RUNNER_TYPE          forwarded to tools.smoke_test --runner-type (default 'local')
#       COMMIT_SHA, CI_RUN_NUMBER   forwarded to tools.smoke_test when set (CI only)
#   - USE_SIM_TIME=false (smoke() -- the real bench, attended): launches
#     nav2_only_launch.py skip_nav2:=true, idles until torn down externally by
#     hil_stage.sh smoke(). Reads no optional env vars at all -- the driver
#     layer and tools.smoke_test itself both run bare-metal, outside this
#     container, orchestrated directly by hil_stage.sh smoke().
#
# Must be run with `docker run --network host --ipc host` — shares the host's
# network namespace, which is what lets regen_cyclonedds_config.sh see the
# SAME real interfaces the host sees, and what lets Nav2 talk DDS to whatever
# peer this context needs (the workstation's Gazebo bridge for HIL, or nothing
# external at all for the real robot).
set -euo pipefail

# ROS2's setup.bash references unbound vars internally (e.g. AMENT_TRACE_SETUP_FILES) —
# incompatible with this script's `set -u` (same known issue hil_stage.sh's sim_up()/
# nav2_up()-successor already work around). Relax it only around the sourcing.
set +u
source /opt/ros/jazzy/setup.bash
source /ros2_ws/install/setup.bash
set -u
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export ROS_DOMAIN_ID=0
# GraphicsMagick (nav2 map_server's image loader) SIGSEGVs on the Jetson's ARM build
# under threading — killed Nav2 twice on 2026-07-18 (see hil_stage.sh's own comment
# near its JENV for the full story — that copy still exists there; it was only
# tools/mission2_run.py's now-dead copy that got deleted). Carried over here since map_server
# now runs inside this container instead of nav2_up()'s old bare host process — this
# is the ONLY place that workaround needs to live now.
export MAGICK_THREAD_LIMIT=1 OMP_NUM_THREADS=1

# Fixed, non-$HOME path (the design's DDS-fix gap): a container's default $HOME
# is /root, not /home/mike — pinning this explicitly means the regenerated
# config always lands somewhere predictable regardless of which user the image
# runs as, and regen_cyclonedds_config.sh already supports this override
# (CYCLONEDDS_CONFIG_PATH env var).
# CYCLONEDDS_SCOPE (optional, from `docker run -e`): 'local' on the real robot
# (robot_boot.sh), so this container and the bare-metal driver layer talk over loopback
# and a WiFi address change cannot separate them. Unset for HIL, where Gazebo is on
# the workstation and the Ethernet interface is needed. Both halves must agree, which
# is why robot_boot.sh sets it once and passes the same value here.
export CYCLONEDDS_CONFIG_PATH=/ros2_ws/cyclonedds-container.xml
export CYCLONEDDS_URI="file://${CYCLONEDDS_CONFIG_PATH}"
bash /ros2_ws/scripts/regen_cyclonedds_config.sh

mkdir -p /ros2_ws/reports

# ROBOT_MODE is required, no implicit default — fail loudly if unset (design spec
# §ROBOT_MODE branching: "Standalone power-on can never run a smoke test";
# robot_boot.sh hardcodes ROBOT_MODE=mission, never a variable that could be left
# set wrong).
: "${ROBOT_MODE:?ROBOT_MODE must be set to 'mission', 'slam' or 'smoke_test' — no implicit default}"

case "$ROBOT_MODE" in
  mission)
    NAV2_LOG="/ros2_ws/reports/nav2_container_$(date +%Y%m%dT%H%M%S).log"
    rm -f "$NAV2_LOG"
    # Same (subshell) + < /dev/null pattern robot_boot.sh already uses and documents:
    # without the parens the backgrounded job inherits this script's own stdout/stderr
    # and holds the shell open forever; < /dev/null stops it inheriting stdin.
    (nohup ros2 launch nav_fleet nav2_only_launch.py \
       use_sim_time:="${USE_SIM_TIME}" \
       map:="/ros2_ws/src/nav_fleet/maps/${NAV2_MAP_FILE}" \
       > "$NAV2_LOG" 2>&1 < /dev/null &)

    echo "=== [container-entrypoint] waiting up to 120s for Nav2 to report active ==="
    deadline=$((SECONDS + 120))
    until [ "${count:-0}" -ge 2 ]; do
      if (( SECONDS >= deadline )); then
        echo "FATAL: Nav2 not active within 120s — see $NAV2_LOG" >&2
        tail -n 40 "$NAV2_LOG" >&2 || true
        exit 1
      fi
      sleep 3
      count=$(grep -c 'Managed nodes are active' "$NAV2_LOG" 2>/dev/null || true)
      count="${count:-0}"
    done
    echo "=== [container-entrypoint] Nav2 active — starting Mission 2 ==="
    python3 -m nav_fleet.mission_runner --mission2
    ;;

  slam)
    : "${SLAM_OUT:?SLAM_OUT must name the folder for the map (slam mode)}"
    mkdir -p "$SLAM_OUT"
    NAV2_LOG="/ros2_ws/reports/nav2_container_$(date +%Y%m%dT%H%M%S).log"
    rm -f "$NAV2_LOG"
    (nohup ros2 launch nav_fleet nav2_only_launch.py \
       use_sim_time:="${USE_SIM_TIME}" \
       slam:=true \
       > "$NAV2_LOG" 2>&1 < /dev/null &)

    # In SLAM mode there is no localization manager (no map_server, no AMCL): wait for
    # the navigation one by name.
    echo "=== [container-entrypoint] waiting up to 120s for Nav2 (SLAM mode) to report active ==="
    deadline=$((SECONDS + 120))
    until grep -q 'lifecycle_manager_navigation.*Managed nodes are active' "$NAV2_LOG" 2>/dev/null; do
      if (( SECONDS >= deadline )); then
        echo "FATAL: Nav2 (SLAM mode) not active within 120s — see $NAV2_LOG" >&2
        tail -n 40 "$NAV2_LOG" >&2 || true
        exit 1
      fi
      sleep 3
    done
    echo "=== [container-entrypoint] Nav2 active in SLAM mode — starting the mapping drive ==="
    SLAM_ARGS=(--out "$SLAM_OUT" --goals "${SLAM_GOALS:-}" --dwell-s "${SLAM_DWELL_S:-10}")
    [ -n "${SLAM_MAX_REACH_M:-}" ] && SLAM_ARGS+=(--max-reach-m "$SLAM_MAX_REACH_M")
    [ "${USE_SIM_TIME}" = "true" ] && SLAM_ARGS+=(--sim-time)
    SLAM_RC=0
    python3 -m tools.slam_drive "${SLAM_ARGS[@]}" || SLAM_RC=$?
    # This container runs as root; hand the map to whoever owns the folder it was asked
    # to write into, so the robot's own user can read, copy and remove it.
    chown -R --reference="$SLAM_OUT" "$SLAM_OUT" 2>/dev/null || true
    # slam_toolbox's own warnings (a refused scan, a dropped message) belong beside the map.
    grep -iE 'slam_toolbox.*(warn|error)|LaserRangeScan contains' "$NAV2_LOG" > "$SLAM_OUT/slam_warnings.log" 2>/dev/null || true
    cp "$NAV2_LOG" "$SLAM_OUT/nav2_slam.log" 2>/dev/null || true
    exit "$SLAM_RC"
    ;;

  smoke_test)
    # Branches on USE_SIM_TIME (final-review C1, 2026-08-11) -- see the
    # top-of-file "Optional (smoke_test mode only)" comment block for the
    # full story of why this split exists.
    if [ "${USE_SIM_TIME}" = "true" ]; then
    # Real-robot driver + bench smoke-test design spec (2026-08-05/06): the THIRD
    # ROBOT_MODE, no Nav2/map — proves the driver layer works before Nav2 ever
    # trusts it. Never reached from robot_boot.sh (power-on) — only from
    # scripts/hil_stage.sh's smoke/smoke-ci subcommands, deliberately.
    SENSORS_LOG="/ros2_ws/reports/sensors_container_$(date +%Y%m%dT%H%M%S).log"
    rm -f "$SENSORS_LOG"
    # ros2 launch's own CLI arg parser hard-rejects any argument ending in ':=' (an
    # empty value) — "malformed launch argument '...', expected format
    # '<name>:=<value>'" (confirmed against /opt/ros/jazzy/.../ros2launch/api/api.py's
    # parse_launch_arguments: count == 1 and argument.endswith(':=') raises). Since
    # LIDAR_LAUNCH_FILE/CAMERA_LAUNCH_FILE are unset by design as of 2026-08-06
    # (neither driver is wired in yet), passing them unconditionally would crash
    # every smoke_test run in the current default configuration. Omit the arg
    # entirely when empty instead — sensors_only_launch.py's own
    # DeclareLaunchArgument(default_value='') already gives the same effect.
    SENSORS_LAUNCH_ARGS=(
      use_sim_time:="${USE_SIM_TIME}"
      serial_device:="${SERIAL_DEVICE:-/dev/ttyUSB0}"
      serial_baud:="${SERIAL_BAUD:-115200}"
    )
    [ -n "${LIDAR_LAUNCH_FILE:-}" ] && SENSORS_LAUNCH_ARGS+=( lidar_launch_file:="${LIDAR_LAUNCH_FILE}" )
    [ -n "${CAMERA_LAUNCH_FILE:-}" ] && SENSORS_LAUNCH_ARGS+=( camera_launch_file:="${CAMERA_LAUNCH_FILE}" )
    (nohup ros2 launch nav_fleet sensors_only_launch.py \
       "${SENSORS_LAUNCH_ARGS[@]}" \
       > "$SENSORS_LOG" 2>&1 < /dev/null &)

    echo "=== [container-entrypoint] waiting up to 60s for the sensors stack to report up ==="
    deadline=$((SECONDS + 60))
    until [ "${count:-0}" -ge 1 ]; do
      if (( SECONDS >= deadline )); then
        echo "FATAL: sensors_only_launch.py not up within 60s — see $SENSORS_LOG" >&2
        tail -n 40 "$SENSORS_LOG" >&2 || true
        exit 1
      fi
      sleep 2
      count=$(grep -cE 'ekf_node-[0-9]+\]: process started' "$SENSORS_LOG" 2>/dev/null || true)
      count="${count:-0}"
    done
    echo "=== [container-entrypoint] sensors up — running smoke test ==="
    python3 -m tools.smoke_test --runner-type "${RUNNER_TYPE:-local}" \
      --ball-ops "${SMOKE_BALL_OPS:-operator}" \
      ${COMMIT_SHA:+--commit-sha "$COMMIT_SHA"} \
      ${CI_RUN_NUMBER:+--ci-run-number "$CI_RUN_NUMBER"}
    else
    # EKF ONLY, no Nav2 (skip_nav2:=true) -- proves EKF
    # actually works THROUGH the real container boundary (the
    # same interface a real mission depends on), not a bare-metal stand-in.
    # Redesigned 2026-08-10 (see docs/superpowers/plans/2026-08-10-drivers-
    # bare-metal-boot-fix.md): the real driver layer runs bare-metal OUTSIDE
    # this container now -- scripts/hil_stage.sh smoke starts it before this
    # container, and starts this container DETACHED (docker run -d), polling
    # this branch's own log for readiness rather than waiting on this script
    # to exit. tools.smoke_test.py itself runs bare-metal too, from
    # hil_stage.sh's own SSH session -- its operator ball-placement prompt
    # needs a real terminal, which this detached container doesn't have.
    NAV2_LOG="/ros2_ws/reports/nav2_container_$(date +%Y%m%dT%H%M%S).log"
    rm -f "$NAV2_LOG"
    ros2 launch nav_fleet nav2_only_launch.py \
      use_sim_time:="${USE_SIM_TIME}" \
      skip_nav2:=true \
      > "$NAV2_LOG" 2>&1 < /dev/null &
    NAV2_PID=$!

    echo "=== [container-entrypoint] waiting up to 60s for EKF to start ==="
    deadline=$((SECONDS + 60))
    until [ "${count:-0}" -ge 1 ]; do
      if (( SECONDS >= deadline )); then
        echo "FATAL: EKF not started within 60s -- see $NAV2_LOG" >&2
        tail -n 40 "$NAV2_LOG" >&2 || true
        exit 1
      fi
      sleep 2
      count=$(grep -cE 'ekf_node-[0-9]+\]: process started' "$NAV2_LOG" 2>/dev/null || true)
      count="${count:-0}"
    done
    echo "=== [container-entrypoint] EKF up -- idling until torn down externally ==="
    wait "$NAV2_PID"
    fi
    ;;

  *)
    echo "FATAL: ROBOT_MODE must be 'mission', 'slam' or 'smoke_test', got '${ROBOT_MODE}'" >&2
    exit 1
    ;;
esac
