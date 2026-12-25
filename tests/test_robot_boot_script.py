# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Behavioural tests for scripts/robot_boot.sh — the real robot's mission entry point.

Runs the REAL script against fake `git`, `docker` and `ros2` commands, so the things
that matter on the robot are proven without one:

* a bag recording starts on every run and is finalized (SIGINT) on every exit path;
* Ctrl+C / SIGTERM actually stops the mission. The fake `docker run` IGNORES SIGINT
  and SIGTERM on purpose: that is what the real container does (its PID 1 is a plain
  bash script with no signal handler — found live 2026-11-16, session notes item 2),
  so a test with a well-behaved fake would pass vacuously.

No ROS 2 needed (stage-1 safe): the script's ROS setup file is overridden through
ROBOT_BOOT_ROS_SETUP, and the fake workspace overlay puts the stubs on PATH.
"""
import os
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / 'robot_boot.sh'

FAKE_GIT = """#!/bin/bash
echo deadbeefdeadbeefdeadbeefdeadbeefdeadbeef
"""

# `docker run` ignores SIGINT/SIGTERM like the real container; only `docker rm -f`
# (SIGKILL) ends it — unless FAKE_MISSION_SECONDS is set, when it ends by itself.
FAKE_DOCKER = """#!/bin/bash
case "$1" in
  image) exit 0 ;;
  rm)
    echo "docker_rm" >> "$EVENTS"
    if [ -f "$STATE/docker_run.pid" ]; then
      kill -KILL "$(cat "$STATE/docker_run.pid")" 2>/dev/null
      rm -f "$STATE/docker_run.pid"
    fi
    exit 0 ;;
  run)
    trap '' INT TERM
    echo $$ > "$STATE/docker_run.pid"
    echo "docker_run $*" >> "$EVENTS"
    echo "fake mission output"
    if [ -n "${FAKE_MISSION_SECONDS:-}" ]; then
      sleep "$FAKE_MISSION_SECONDS"
      rm -f "$STATE/docker_run.pid"
      echo "docker_run_finished" >> "$EVENTS"
      exit "${FAKE_MISSION_RC:-0}"
    fi
    while true; do sleep 0.2; done ;;
esac
"""

# `colcon build`: records the call and creates a launcher for every node named in
# FAKE_COLCON_BUILDS (space separated), like a real build of a newer setup.py would.
FAKE_COLCON = """#!/bin/bash
echo "colcon $*" >> "$EVENTS"
for n in ${FAKE_COLCON_BUILDS:-}; do
  printf '#!/bin/bash\n' > "$HOME/autonomous-fleet-testbed/install/nav_fleet/lib/nav_fleet/$n"
  chmod +x "$HOME/autonomous-fleet-testbed/install/nav_fleet/lib/nav_fleet/$n"
done
exit "${FAKE_COLCON_RC:-0}"
"""

FAKE_ROS2 = """#!/bin/bash
case "$1" in
  launch)
    trap 'echo drivers_sigint >> "$EVENTS"; exit 0' INT
    echo "drivers_start $*" >> "$EVENTS"
    echo "esp32_driver up"
    echo "ldlidar communication is normal"
    echo "Camera with MXID 123 opened"
    echo "camera_relay up"
    # FAKE_BATTERY_LINE: what esp32_driver logs about the pack ("none" = nothing).
    if [ "${FAKE_BATTERY_LINE:-}" != "none" ]; then
      line="${FAKE_BATTERY_LINE:-esp32_driver: battery 11.82 V (ok)}"
      echo "[esp32_driver-2] [INFO] [1.0] [esp32_driver]: $line"
    fi
    # FAKE_IMU_LINE: what esp32_driver logs about its IMU ("none" = nothing).
    if [ "${FAKE_IMU_LINE:-}" != "none" ]; then
      line="${FAKE_IMU_LINE:-esp32_driver: imu ok (gravity reads 1.04 g)}"
      echo "[esp32_driver-2] [INFO] [1.0] [esp32_driver]: $line"
    fi
    while true; do sleep 0.2; done ;;
  run)
    # `ros2 run nav_fleet object_detector ...`: the RF-DETR node. Says "detector ready"
    # like the real one (FAKE_DETECTOR_NEVER_READY: stays silent; FAKE_DETECTOR_DIES:
    # exits like a node whose model cannot be loaded).
    if [ "$3" = "object_detector" ]; then
      trap 'echo detector_sigint >> "$EVENTS"; exit 0' INT
      echo "detector_start $*" >> "$EVENTS"
      if [ -n "${FAKE_DETECTOR_DIES:-}" ]; then
        echo "RuntimeError: model file could not be loaded"
        exit 1
      fi
      if [ -z "${FAKE_DETECTOR_NEVER_READY:-}" ]; then
        echo "[INFO] [object_detector]: detector ready: rfdetr-small.engine on TensorRTBackend, input 512x512; loaded in 1.8 s, first picture 40 ms; publishing on /robot_001/detections"
      fi
      while true; do sleep 0.2; done
    fi
    # `ros2 run nav_fleet operator_watch ...`: "watches" while $STATE/operator_up
    # exists, then gives up (exit 3) like the real node. FAKE_WATCH_CRASHES: dies.
    trap 'echo watch_sigint >> "$EVENTS"; exit 0' INT
    echo "watch_start $*" >> "$EVENTS"
    echo "[INFO] [operator_watch]: operator_watch up"
    if [ -n "${FAKE_WATCH_CRASHES:-}" ]; then
      sleep 1
      echo "Traceback (most recent call last): boom"
      exit 1
    fi
    while [ -f "$STATE/operator_up" ]; do sleep 0.1; done
    echo "[ERROR] [operator_watch]: operator_watch: operator still silent — GIVING UP"
    exit 3 ;;
  bag)
    echo "bag_start $*" >> "$EVENTS"
    [ -n "${FAKE_BAG_DIES:-}" ] && exit 1
    out=""
    while [ $# -gt 0 ]; do
      [ "$1" = "-o" ] && out="$2"
      shift
    done
    trap 'echo bag_sigint >> "$EVENTS"; touch "$out/metadata.yaml"; exit 0' INT
    mkdir -p "$out"
    while true; do sleep 0.2; done ;;
esac
"""


def _write_exec(path, text):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def boot_env(tmp_path):
    """A fake $HOME holding a fake checkout, plus stub commands on PATH."""
    home = tmp_path / 'home'
    repo = home / 'autonomous-fleet-testbed'
    stubs = tmp_path / 'stubs'
    state = tmp_path / 'state'
    for d in (repo / 'install', repo / 'scripts', stubs, state):
        d.mkdir(parents=True)
    (repo / 'install' / 'setup.bash').write_text('')
    (repo / 'scripts' / 'regen_cyclonedds_config.sh').write_text(
        'echo "regen scope=${CYCLONEDDS_SCOPE:-unset}" >> "$EVENTS"\nexit 0\n')
    # The real launcher check, against a fake package with one node already built.
    shutil.copy(SCRIPT.parent / 'ensure_nav_fleet_built.sh', repo / 'scripts')
    (repo / 'src' / 'nav_fleet').mkdir(parents=True)
    (repo / 'src' / 'nav_fleet' / 'setup.py').write_text(
        "entry_points={'console_scripts': ['esp32_driver = nav_fleet.esp32_driver:main']}\n")
    (repo / 'install' / 'nav_fleet' / 'lib' / 'nav_fleet').mkdir(parents=True)
    _write_exec(repo / 'install' / 'nav_fleet' / 'lib' / 'nav_fleet' / 'esp32_driver', '')
    _write_exec(stubs / 'colcon', FAKE_COLCON)
    ros_setup = tmp_path / 'ros_setup.bash'
    ros_setup.write_text('')
    _write_exec(stubs / 'git', FAKE_GIT)
    _write_exec(stubs / 'docker', FAKE_DOCKER)
    _write_exec(stubs / 'ros2', FAKE_ROS2)
    # The RF-DETR engine file robot_boot.sh insists on before anything moves.
    (home / 'fleet-ci-data' / 'models').mkdir(parents=True)
    (home / 'fleet-ci-data' / 'models' / 'rfdetr-small.engine').write_text('')
    events = state / 'events.log'
    events.write_text('')
    env = {
        'HOME': str(home),
        'PATH': f"{stubs}:{os.environ['PATH']}",
        'EVENTS': str(events),
        'STATE': str(state),
        'ROBOT_BOOT_ROS_SETUP': str(ros_setup),
    }
    return env, events, home


def _events(events):
    return [line.split()[0] for line in events.read_text().splitlines() if line.strip()]


def _wait_for_event(events, name, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if name in _events(events):
            return
        time.sleep(0.1)
    raise AssertionError(f"'{name}' never happened; events: {_events(events)}")


def _start(env):
    # Own session = own process group, so the test can signal the group exactly the
    # way a terminal's Ctrl+C does (to every process in the foreground group).
    return subprocess.Popen(
        ['bash', str(SCRIPT)], env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        start_new_session=True)


def _kill_session(sid):
    """SIGKILL every process whose session is `sid`. The script puts its long-running
    jobs in their OWN process groups (set -m), so killing the script's group leaves
    them alive, still holding the output pipe; they all share the session _start() made."""
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if os.getsid(int(entry.name)) == sid:
                os.kill(int(entry.name), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            continue


def _finish(proc, timeout=40.0):
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # Fail, never hang (2026-11-23): killing only the script's own process group left
        # its background jobs alive with the pipe open, and the unbounded read that
        # followed blocked CI's unit-test stage until someone cancelled it.
        # What was still running, and in what state, BEFORE anything is killed: the only
        # evidence of where a stuck shutdown is stuck.
        tree = subprocess.run(
            ['ps', '-s', str(proc.pid), '-o', 'pid,ppid,pgid,stat,etimes,args', '--forest'],
            capture_output=True, text=True).stdout
        _kill_session(proc.pid)
        try:
            out, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out = '(output could not be collected: something still holds the pipe)'
        raise AssertionError(f'robot_boot.sh did not exit within {timeout}s:\n{out}\n'
                             f'--- processes still running at the timeout ---\n{tree}')
    return out


@pytest.mark.parametrize('sig, expected_rc', [
    (signal.SIGINT, 130),    # Ctrl+C in the terminal
    (signal.SIGTERM, 143),   # systemctl stop robot-mission.service
    (signal.SIGHUP, 129),    # the SSH session / terminal went away (rule "pause")
])
def test_signal_stops_the_mission_and_finalizes_the_bag(boot_env, sig, expected_rc):
    env, events, _home = boot_env
    if sig == signal.SIGHUP:
        env['ROBOT_BOOT_LINK_LOSS'] = 'pause'    # under "carry on" a lost terminal stops nothing
    proc = _start(env)
    _wait_for_event(events, 'docker_run')

    os.killpg(proc.pid, sig)
    out = _finish(proc, timeout=20.0)

    ev = _events(events)
    assert proc.returncode == expected_rc, out
    # The mission container is force-removed AFTER it started (the script's own
    # stale-container `docker rm -f` before `docker run` does not count).
    assert 'docker_rm' in ev[ev.index('docker_run'):], out
    assert 'docker_run_finished' not in ev
    # Order: stop the brain first, then finalize the evidence, then the drivers
    # (so the bag still sees the wheels stop).
    stop_order = [e for e in ev[ev.index('docker_run'):]
                  if e in ('docker_rm', 'bag_sigint', 'drivers_sigint')]
    assert stop_order == ['docker_rm', 'bag_sigint', 'drivers_sigint'], out


def test_bag_starts_before_the_drivers_and_is_finalized_on_a_normal_run(boot_env):
    env, events, home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    proc = _start(env)
    out = _finish(proc)

    ev = _events(events)
    assert proc.returncode == 0, out
    assert ev.index('bag_start') < ev.index('drivers_start') < ev.index('docker_run')
    assert ev.index('docker_run_finished') < ev.index('bag_sigint') < ev.index('drivers_sigint')
    bags = [p for p in (home / 'fleet-ci-data' / 'robot_boot_logs').glob('bag_*')
            if p.is_dir()]
    assert len(bags) == 1 and (bags[0] / 'metadata.yaml').exists(), out
    # The mission's own output still reaches the terminal and the log file.
    assert 'fake mission output' in out
    logs = list((home / 'fleet-ci-data' / 'robot_boot_logs').glob('robot_boot_*.log'))
    assert len(logs) == 1 and 'fake mission output' in logs[0].read_text()


def test_bag_recorder_arguments(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))

    bag_line = next(line for line in events.read_text().splitlines()
                    if line.startswith('bag_start'))
    assert ' record ' in bag_line and '--all-topics' in bag_line
    # Raw camera frames are megabytes each; the theora streams are kept instead.
    assert '--exclude-regex .*/image_(raw|rect)' in bag_line
    # A second node called rosbag2_recorder would also answer the failure-bag
    # snapshot service that nav_fleet.failure_bag calls inside the container.
    assert '--node-name robot_boot_recorder' in bag_line


def test_mission_failure_exit_code_is_passed_through(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    env['FAKE_MISSION_RC'] = '3'
    proc = _start(env)
    out = _finish(proc)

    assert proc.returncode == 3, out
    assert 'bag_sigint' in _events(events)


def test_no_mission_without_a_running_bag_recorder(boot_env):
    env, events, _home = boot_env
    env['FAKE_BAG_DIES'] = '1'
    proc = _start(env)
    out = _finish(proc)

    ev = _events(events)
    assert proc.returncode != 0
    assert 'bag recorder' in out
    assert 'docker_run' not in ev and 'drivers_start' not in ev


def test_no_bag_opt_out_still_runs_the_mission(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    env['ROBOT_BOOT_NO_BAG'] = '1'
    proc = _start(env)
    out = _finish(proc)

    ev = _events(events)
    assert proc.returncode == 0, out
    assert 'bag_start' not in ev and 'docker_run_finished' in ev


def _docker_run_line(events):
    return next(line for line in events.read_text().splitlines()
                if line.startswith('docker_run '))


def test_real_map_is_mounted_and_selected_when_present(boot_env):
    """The robot's own map is kept out of git (a floor plan of a real home) in
    ~/fleet-ci-data/maps; when it is there the container must use it."""
    env, events, home = boot_env
    maps = home / 'fleet-ci-data' / 'maps'
    maps.mkdir(parents=True)
    (maps / 'bedroom_real.yaml').write_text('image: bedroom_real.pgm\n')
    (maps / 'bedroom_real.pgm').write_bytes(b'P5 1 1 255 \x00')
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))

    line = _docker_run_line(events)
    assert '-e NAV2_MAP_FILE=bedroom_real.yaml' in line
    assert 'NAV2_MAP_FILE=living_room.yaml' not in line
    for ext in ('yaml', 'pgm'):
        assert (f'-v {maps}/bedroom_real.{ext}:'
                f'/ros2_ws/src/nav_fleet/maps/bedroom_real.{ext}:ro') in line
    assert "the robot's own map" in out
    assert 'WARNING' not in out


@pytest.mark.parametrize('present', [(), ('bedroom_real.yaml',), ('bedroom_real.pgm',)])
def test_borrowed_map_fallback_is_loud_when_the_real_map_is_missing_or_incomplete(
        boot_env, present):
    env, events, home = boot_env
    maps = home / 'fleet-ci-data' / 'maps'
    maps.mkdir(parents=True)
    for name in present:
        (maps / name).write_text('x')
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))

    line = _docker_run_line(events)
    assert '-e NAV2_MAP_FILE=living_room.yaml' in line
    assert 'bedroom_real' not in line            # half a map must never be mounted
    assert 'WARNING: no real map' in out


def _add_new_node_to_setup_py(home):
    setup_py = home / 'autonomous-fleet-testbed' / 'src' / 'nav_fleet' / 'setup.py'
    setup_py.write_text(
        "entry_points={'console_scripts': ['esp32_driver = nav_fleet.esp32_driver:main',\n"
        "    'slip_monitor = nav_fleet.slip_monitor:main']}\n")


def test_no_rebuild_when_every_node_already_has_a_launcher(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    assert 'colcon' not in _events(events)


def test_a_node_added_since_the_last_build_triggers_a_rebuild_before_the_drivers(boot_env):
    """2026-11-18: the Jetson's install/ dated from August and sync no longer builds;
    a new node in drivers_only_launch.py would have killed the driver layer."""
    env, events, home = boot_env
    _add_new_node_to_setup_py(home)
    env['FAKE_COLCON_BUILDS'] = 'slip_monitor'
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))

    lines = events.read_text().splitlines()
    build = next(i for i, line in enumerate(lines) if line.startswith('colcon '))
    assert 'build --symlink-install --packages-select nav_fleet' in lines[build]
    assert build < _events(events).index('drivers_start')
    assert 'no launcher for: slip_monitor' in out
    assert 'docker_run' in _events(events)           # and the mission still runs


@pytest.mark.parametrize('colcon_env', [
    {'FAKE_COLCON_RC': '1'},                         # the build itself fails
    {},                                              # build "succeeds", launcher still absent
])
def test_no_mission_when_the_rebuild_does_not_produce_the_launcher(boot_env, colcon_env):
    env, events, home = boot_env
    _add_new_node_to_setup_py(home)
    env.update(colcon_env)
    env['FAKE_MISSION_SECONDS'] = '1'
    proc = _start(env)
    out = _finish(proc)
    assert proc.returncode == 1
    assert 'FATAL' in out
    assert 'drivers_start' not in _events(events)
    assert 'docker_run' not in _events(events)


def test_healthy_battery_is_reported_and_the_mission_runs(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'battery 11.82 V (ok)' in out
    assert 'docker_run' in _events(events)


@pytest.mark.parametrize('line', [
    'esp32_driver: battery 10.31 V (low) -- charge before the next mission',
    'esp32_driver: battery 9.17 V (critical) -- motion REFUSED until the pack is charged',
    'none',                                   # no reading at all: fail closed
])
def test_no_mission_on_a_low_critical_or_unknown_battery(boot_env, line):
    """2026-11-17 and 2026-11-18 both ended on a flat pack; the second time the
    Jetson lost power mid-spin and the robot could not be stopped."""
    env, events, _home = boot_env
    env['FAKE_BATTERY_LINE'] = line
    env['FAKE_MISSION_SECONDS'] = '1'
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1
    assert 'FATAL: battery is not OK' in out
    assert 'docker_run' not in _events(events)
    assert 'drivers_sigint' in _events(events)       # and the drivers were shut down


def test_battery_check_can_be_overridden_for_bench_work(boot_env):
    env, events, _home = boot_env
    env['FAKE_BATTERY_LINE'] = 'esp32_driver: battery 10.31 V (low)'
    env['ROBOT_BOOT_IGNORE_BATTERY'] = '1'
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'ROBOT_BOOT_IGNORE_BATTERY set' in out
    assert 'docker_run' in _events(events)


# --- Operator watch: an attended run pauses, then ends, when its operator goes away ---
# The pause/resume decisions are tests/test_operator_link.py and the hold itself is
# tests/test_esp32_driver.py; here: does the script start the watch for the right runs,
# make it mandatory for the driver, and end the run when the watch ends?
# `ping` here is only the pre-flight check (exit status).
FAKE_PING = """#!/bin/bash
echo "ping $*" >> "$EVENTS"
[ -f "$STATE/operator_up" ]
"""


@pytest.fixture
def attended_env(boot_env, tmp_path):
    """boot_env as an operator's SSH session would see it, with a reachable operator."""
    env, events, home = boot_env
    _write_exec(tmp_path / 'stubs' / 'ping', FAKE_PING)
    (tmp_path / 'state' / 'operator_up').write_text('')
    env['SSH_CLIENT'] = '192.168.1.119 51234 22'
    # The operator watch belongs to the "pause" rule; the default is "carry on".
    env['ROBOT_BOOT_LINK_LOSS'] = 'pause'
    return env, events, home, tmp_path / 'state'


def _event_line(events, name):
    return next(line for line in events.read_text().splitlines() if line.startswith(name))


def test_attended_run_starts_the_watch_and_makes_it_mandatory_for_the_driver(attended_env):
    env, events, _home, _state = attended_env
    env['FAKE_MISSION_SECONDS'] = '1'
    proc = _start(env)
    out = _finish(proc)
    assert proc.returncode == 0, out
    ev = _events(events)
    # The driver holds the wheels unless the watch says the operator is reachable...
    assert 'operator_watch_required:=true' in _event_line(events, 'drivers_start')
    # ...and the watch is running before the mission can command anything.
    assert ev.index('watch_start') < ev.index('docker_run')
    watch = _event_line(events, 'watch_start')
    assert 'operator_ip:=192.168.1.119' in watch
    # Typed ROS parameters: floats, not the integers a bare "2" would be.
    assert 'pause_after_s:=2.0' in watch and 'give_up_after_s:=10.0' in watch
    assert 'beep:=true' in watch
    # A normal finish stops the watch and is NOT reported as losing the operator.
    assert 'watch_sigint' in ev
    assert 'operator watch ended' not in out


def test_attended_run_ends_when_the_watch_gives_up(attended_env):
    """2026-11-18/19: a dropped WiFi link sends no SIGHUP -- the SSH session just hangs
    open, the mission carries on and Ctrl+C cannot reach it."""
    env, events, _home, state = attended_env
    proc = _start(env)
    _wait_for_event(events, 'docker_run')
    assert proc.poll() is None

    (state / 'operator_up').unlink()                  # the fake watch gives up
    out = _finish(proc, timeout=20.0)

    ev = _events(events)
    assert proc.returncode == 131, out
    assert 'the operator watch ended' in out and 'GIVING UP' in out
    assert 'docker_rm' in ev[ev.index('docker_run'):], out
    stop_order = [e for e in ev[ev.index('docker_run'):]
                  if e in ('docker_rm', 'bag_sigint', 'drivers_sigint')]
    assert stop_order == ['docker_rm', 'bag_sigint', 'drivers_sigint'], out


def test_attended_run_ends_if_the_watch_itself_dies(attended_env):
    """No watch = nobody would notice the operator going away: fail closed."""
    env, events, _home, _state = attended_env
    env['FAKE_WATCH_CRASHES'] = '1'
    proc = _start(env)
    out = _finish(proc, timeout=30.0)
    assert proc.returncode == 131, out
    assert 'the operator watch ended' in out
    assert 'docker_run_finished' not in _events(events)


def test_no_mission_when_the_operator_cannot_be_reached_at_the_start(attended_env):
    env, events, _home, state = attended_env
    (state / 'operator_up').unlink()
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1, out
    assert 'FATAL: operator 192.168.1.119 does not answer' in out
    assert 'docker_run' not in _events(events)
    assert 'watch_start' not in _events(events)
    assert 'drivers_sigint' in _events(events)


def test_timings_and_beeps_are_switchable(attended_env):
    env, events, _home, _state = attended_env
    env.update(ROBOT_BOOT_OPERATOR_TIMEOUT_S='3', ROBOT_BOOT_OPERATOR_GIVE_UP_S='20',
               ROBOT_BOOT_NO_BEEP='1', FAKE_MISSION_SECONDS='1')
    _finish(_start(env))
    watch = _event_line(events, 'watch_start')
    assert 'pause_after_s:=3.0' in watch and 'give_up_after_s:=20.0' in watch
    assert 'beep:=false' in watch


def test_operator_watch_can_be_switched_off(attended_env):
    env, events, _home, state = attended_env
    (state / 'operator_up').unlink()                  # would be fatal if anyone looked
    env['ROBOT_BOOT_NO_OPERATOR_WATCH'] = '1'
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'ROBOT_BOOT_NO_OPERATOR_WATCH set' in out
    assert 'docker_run_finished' in _events(events)
    assert 'ping' not in _events(events) and 'watch_start' not in _events(events)
    assert 'operator_watch_required' not in _event_line(events, 'drivers_start')


def test_a_run_not_started_over_ssh_watches_nobody(attended_env):
    """The boot-time service has no operator: a robot that works without WiFi must
    keep working without WiFi."""
    env, events, _home, state = attended_env
    del env['SSH_CLIENT']
    (state / 'operator_up').unlink()
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'docker_run_finished' in _events(events), out
    assert 'ping' not in _events(events) and 'watch_start' not in _events(events)
    assert 'operator_watch_required' not in _event_line(events, 'drivers_start')


# --- ROBOT_BOOT_NAV2_PARAMS: try a Nav2 setting on the robot without a new image ---
def test_nav2_params_override_is_mounted_over_the_images_copies_and_is_loud(boot_env):
    env, events, home = boot_env
    params = home / 'tuning.yaml'
    params.write_text('controller_server: {}\n')
    env['ROBOT_BOOT_NAV2_PARAMS'] = str(params)
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    line = _docker_run_line(events)
    installed = '/ros2_ws/install/nav_fleet/share/nav_fleet/config/nav2_params.yaml'
    assert f'{params}:{installed}:ro' in line
    assert f'{params}:/ros2_ws/src/nav_fleet/config/nav2_params.yaml:ro' in line
    assert 'NOT from the image' in out


def test_no_mission_when_the_nav2_params_override_is_missing(boot_env):
    env, events, home = boot_env
    env['ROBOT_BOOT_NAV2_PARAMS'] = str(home / 'no_such.yaml')
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1, out
    assert 'is not a file' in out
    assert 'docker_run' not in _events(events)


def test_no_params_mount_without_the_override(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    assert 'nav2_params.yaml' not in _docker_run_line(events)


# --- The detector: RF-DETR beside the drivers, the container starts none ---
def test_the_rfdetr_detector_is_ready_before_the_mission_and_publishes_the_real_topic(boot_env):
    env, events, home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    ev = _events(events)
    assert ev.index('detector_start') < ev.index('docker_run'), out
    start = _event_line(events, 'detector_start')
    assert f'model_path:={home}/fleet-ci-data/models/rfdetr-small.engine' in start
    assert 'output_topic:=/robot_001/detections' in start
    assert 'detections_shadow' not in start
    assert 'RF-DETR detector ready' in out
    assert 'detector_sigint' in ev                    # stopped again on the way out


def test_the_container_is_given_no_detector_settings(boot_env):
    """The hand-written detector and its color profiles are gone (2026-11-23)."""
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    line = _docker_run_line(events)
    assert 'HSV_CONFIG_FILE' not in line and 'BALL_DETECTOR' not in line
    assert 'hsv_detect.py' not in line


def test_no_mission_without_the_model_file(boot_env):
    env, events, home = boot_env
    (home / 'fleet-ci-data' / 'models' / 'rfdetr-small.engine').unlink()
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1, out
    assert 'is not a file' in out
    assert 'docker_run' not in _events(events)


def test_no_mission_when_the_detector_dies_at_start(boot_env):
    env, events, _home = boot_env
    env['FAKE_DETECTOR_DIES'] = '1'
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1, out
    assert 'did not become ready' in out and 'could not be loaded' in out
    assert 'docker_run' not in _events(events)


def test_another_model_file_can_be_named_for_one_run(boot_env):
    env, events, home = boot_env
    other = home / 'trial.onnx'
    other.write_text('')
    env['ROBOT_BOOT_RFDETR'] = str(other)
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    assert f'model_path:={other}' in _event_line(events, 'detector_start')


@pytest.mark.parametrize('gone', ['ROBOT_BOOT_SHADOW_DETECTOR', 'ROBOT_BOOT_DETECTOR'])
def test_a_removed_detector_switch_is_refused_not_ignored(boot_env, gone):
    env, events, _home = boot_env
    env[gone] = '1'
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1, out
    assert f'{gone} was removed' in out
    assert 'docker_run' not in _events(events)


# --- Obstacle guard: on for every mission, attended or not ---
def _drivers_line(events):
    return next(line for line in events.read_text().splitlines()
                if line.startswith('drivers_start'))


def test_every_mission_runs_the_obstacle_guard(boot_env):
    """Unlike the operator watch this is not only for attended runs: a robot started
    by the boot-time service drives into a dresser just as well."""
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    line = _drivers_line(events)
    assert 'obstacle_guard:=true' in line and 'obstacle_guard_beep' not in line


def test_obstacle_guard_can_be_switched_off_loudly(boot_env):
    env, events, _home = boot_env
    env['ROBOT_BOOT_NO_OBSTACLE_GUARD'] = '1'
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'obstacle_guard:=false' in _drivers_line(events)
    assert 'ROBOT_BOOT_NO_OBSTACLE_GUARD set' in out


def test_no_beep_also_silences_the_obstacle_guard(boot_env):
    env, events, _home = boot_env
    env['ROBOT_BOOT_NO_BEEP'] = '1'
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    assert 'obstacle_guard_beep:=false' in _drivers_line(events)


def test_healthy_imu_is_reported_and_the_mission_runs(boot_env):
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'imu ok (gravity reads 1.04 g)' in out
    assert 'docker_run' in _events(events)


@pytest.mark.parametrize('line, says', [
    ('esp32_driver: imu frozen (no accel or gyro axis changed in 40 samples; raw gz '
     'stuck at 11305) -- motion REFUSED; switch the robot off and on again',
     'FATAL: imu frozen'),
    ('esp32_driver: imu implausible (gravity reads 3.87 g, expected about 1)',
     'FATAL: imu implausible'),
    ('none', 'FATAL: no IMU verdict'),             # no verdict at all: fail closed
])
def test_no_mission_on_a_frozen_implausible_or_unjudged_imu(boot_env, line, says):
    """2026-11-20: the board's IMU chip did not start at power-on and reported 706
    deg/s from a robot standing still. Nav2 came up believing the robot was 2.2 m from
    where it stood, and the robot spun on the home spot."""
    env, events, _home = boot_env
    env['FAKE_IMU_LINE'] = line
    env['FAKE_MISSION_SECONDS'] = '1'
    proc = _start(env)
    out = _finish(proc, timeout=60.0)
    assert proc.returncode == 1
    assert says in out
    assert 'docker_run' not in _events(events)
    assert 'drivers_sigint' in _events(events)       # and the drivers were shut down


# --- The shutdown must not wait for the watch's waiter (2026-11-23) ---
def test_cleanup_does_not_wait_for_the_watch_waiter():
    """A tripwire, not a behavior test, and here is why. When the operator watch ends,
    a small waiter process signals the script and exits by itself. If cleanup then
    `wait`s for it after it is already gone, bash never returns from that `wait` and
    nothing is shut down. Whether the waiter is gone first is a race the test cannot
    force: on an idle machine it never is (test_attended_run_ends_when_the_watch_gives_up
    passed for days); with four busy loops on the same core it was, 6 times in 8. So
    this pins the line that caused it, and the two attended-run tests above cover the
    behavior on a machine that wins the race."""
    text = SCRIPT.read_text()
    assert 'wait "$WATCH_WAITER_PID"' not in text
    assert 'kill "$WATCH_WAITER_PID"' in text          # it is still stopped


# --- The robot's own messaging does not depend on WiFi (2026-11-23) ---
def test_the_robots_messaging_is_kept_on_this_machine_in_both_halves(boot_env):
    """Twice a new WiFi address mid-mission left the robot's processes unable to hear
    each other. Both halves, the bare-metal drivers and the container, must be told
    'local', and told the same thing."""
    env, events, _home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    _finish(_start(env))
    assert _event_line(events, 'regen') == 'regen scope=local'          # bare-metal half
    assert '-e CYCLONEDDS_SCOPE=local' in _docker_run_line(events)      # container half


def test_the_old_network_messaging_can_be_asked_for_and_is_announced(boot_env):
    env, events, _home = boot_env
    env['ROBOT_BOOT_DDS_SCOPE'] = 'network'
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert _event_line(events, 'regen') == 'regen scope=network'
    assert '-e CYCLONEDDS_SCOPE=network' in _docker_run_line(events)
    assert "messaging scope 'network'" in out


# --- What a lost link does to a run: carry on by default (Mike, 2026-11-23) ---
def test_by_default_a_lost_terminal_does_not_stop_the_mission(boot_env):
    """A WiFi hiccup ended two missions a few meters from home. With the robot's own
    messaging on loopback, the mission can finish without the link, so by default it
    does: SIGHUP (the terminal went away) is not a stop. Ctrl+C still is."""
    env, events, _home = boot_env
    proc = _start(env)
    _wait_for_event(events, 'docker_run')
    os.killpg(proc.pid, signal.SIGHUP)
    time.sleep(3.0)
    assert proc.poll() is None, 'the script ended on SIGHUP under the default rule'
    ev = _events(events)
    assert 'docker_rm' not in ev[ev.index('docker_run'):]       # mission not removed
    assert 'bag_sigint' not in ev                                # still recording
    os.killpg(proc.pid, signal.SIGINT)
    out = _finish(proc, timeout=30.0)
    assert proc.returncode == 130, out
    assert 'CARRY ON' in out


def test_by_default_no_operator_watch_is_started_even_over_ssh(boot_env):
    env, events, _home = boot_env
    env['SSH_CLIENT'] = '192.168.1.119 51234 22'
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'watch_start' not in _events(events)
    assert 'operator_watch_required' not in _event_line(events, 'drivers_start')
    assert 'link-loss rule: CARRY ON' in out


def test_everything_the_script_says_is_also_kept_in_a_file(boot_env):
    """Under "carry on" the terminal may be gone, so the script writes to a file and a
    separate tail shows it; the file is the record."""
    env, _events_file, home = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    logs = list((home / 'fleet-ci-data' / 'robot_boot_logs').glob('console_*.log'))
    assert len(logs) == 1
    text = logs[0].read_text()
    assert 'driver layer up' in text and 'mission exited with 0' in text
    assert 'mission exited with 0' in out                      # and the terminal saw it


def test_an_unknown_link_loss_rule_is_refused(boot_env):
    env, events, _home = boot_env
    env['ROBOT_BOOT_LINK_LOSS'] = 'ignore'
    proc = _start(env)
    out = _finish(proc, timeout=30.0)
    assert proc.returncode == 1 and 'must be carry_on or pause' in out
    assert 'drivers_start' not in _events(events)


# --- Mast camera video on every run (2026-11-23) ---
FAKE_MAST_RECORDER = """import signal, sys, time, os
open(os.environ['EVENTS'], 'a').write('mast_start ' + ' '.join(sys.argv[1:]) + '\\n')
if os.environ.get('FAKE_MAST_DIES'):
    sys.exit('mast_record: cannot open the camera')
def stop(*_):
    open(os.environ['EVENTS'], 'a').write('mast_sigint\\n'); sys.exit(0)
signal.signal(signal.SIGINT, stop)
print('mast_record: recording', flush=True)
while True:
    time.sleep(0.1)
"""


def _with_mast_camera(boot_env):
    env, events, home = boot_env
    tools = home / 'autonomous-fleet-testbed' / 'tools'
    tools.mkdir()
    (tools / 'mast_record.py').write_text(FAKE_MAST_RECORDER)
    device = home / 'fake_mast_camera'
    device.write_text('')
    env['ROBOT_BOOT_MAST_DEVICE'] = str(device)
    return env, events, home


def test_the_mast_camera_records_every_run_and_is_stopped_last(boot_env):
    env, events, home = _with_mast_camera(boot_env)
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    ev = _events(events)
    assert ev.index('mast_start') < ev.index('docker_run'), out
    start = _event_line(events, 'mast_start')
    assert str(home / 'fleet-ci-data' / 'robot_boot_logs' / 'mast_') in start
    assert f"--device {env['ROBOT_BOOT_MAST_DEVICE']}" in start
    # stopped by SIGINT (which finalizes the file), after the drivers, so it shows the stop
    assert ev.index('mast_sigint') > ev.index('drivers_sigint'), out
    assert 'mast camera video:' in out


def test_a_recorder_that_cannot_start_does_not_stop_the_mission(boot_env):
    env, events, _home = _with_mast_camera(boot_env)
    env['FAKE_MAST_DIES'] = '1'
    env['FAKE_MISSION_SECONDS'] = '1'
    proc = _start(env)
    out = _finish(proc)
    assert proc.returncode == 0, out
    assert 'did not start' in out and 'carrying on without video' in out
    assert 'docker_run' in _events(events)


def test_no_camera_means_no_video_and_says_so(boot_env):
    env, events, _home = boot_env                       # no camera, no recorder script
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    assert 'no mast camera video' in out
    assert 'mast_start' not in _events(events)


# --- ROBOT_BOOT_SLAM: a mapping drive in SLAM mode in place of a mission (step 3.5) ---
def test_a_normal_run_is_still_a_mission(boot_env):
    env, events, _ = boot_env
    env['FAKE_MISSION_SECONDS'] = '1'
    out = _finish(_start(env))
    line = _docker_run_line(events)
    assert '-e ROBOT_MODE=mission' in line
    assert '-e MISSION2_SELF_REPORT=1' in line
    assert 'ROBOT_MODE=slam' not in line and 'SLAM_' not in line
    assert 'SLAM mode' not in out


def test_diagnostic_switches_still_reach_a_mission(boot_env):
    env, events, _ = boot_env
    env.update(FAKE_MISSION_SECONDS='1', MISSION2_IGNORE_REACTIONS='1',
               ROBOT_BOOT_NO_START_POSE_CHECK='1')
    _finish(_start(env))
    line = _docker_run_line(events)
    assert '-e MISSION2_IGNORE_REACTIONS=1' in line
    assert '-e MISSION_START_POSE_CHECK=off' in line


def test_slam_mode_runs_a_mapping_drive_with_the_goals_given_and_no_saved_map(boot_env):
    env, events, home = boot_env
    maps = home / 'fleet-ci-data' / 'maps'
    maps.mkdir(parents=True)
    (maps / 'bedroom_real.yaml').write_text('image: bedroom_real.pgm\n')
    (maps / 'bedroom_real.pgm').write_bytes(b'P5 1 1 255 \x00')
    env.update(FAKE_MISSION_SECONDS='1', ROBOT_BOOT_SLAM='1',
               ROBOT_BOOT_SLAM_GOALS='1.0,0,0;1.0,0.8,90')
    out = _finish(_start(env))

    line = _docker_run_line(events)
    assert '-e ROBOT_MODE=slam' in line
    assert '-e SLAM_GOALS=1.0,0,0;1.0,0.8,90' in line
    assert 'ROBOT_MODE=mission' not in line and 'MISSION2_SELF_REPORT' not in line
    assert 'NAV2_MAP_FILE' not in line and 'bedroom_real' not in line   # no saved map
    live = [d for d in maps.iterdir() if d.name.startswith('live_')]
    assert len(live) == 1 and live[0].is_dir()           # made here, so it is ours
    assert f'-e SLAM_OUT=/root/fleet-ci-data/maps/{live[0].name}' in line
    assert 'a MAPPING drive, not a mission' in out
    assert f'map: {live[0]}/live_map.yaml' in out
    # Everything that protects a mission still runs for a mapping drive.
    assert 'obstacle_guard:=true' in _drivers_line(events)
    assert any(e.startswith('bag_start') for e in _events(events))
    assert any(e.startswith('detector_start') for e in _events(events))


def test_slam_mode_without_goals_says_the_robot_will_not_move(boot_env):
    env, events, _ = boot_env
    env.update(FAKE_MISSION_SECONDS='1', ROBOT_BOOT_SLAM='1')
    out = _finish(_start(env))
    line = _docker_run_line(events)
    assert '-e ROBOT_MODE=slam' in line
    assert line.split('SLAM_GOALS=', 1)[1][:1] in ('', ' ')      # empty: no goals
    assert 'the robot will NOT move' in out


def test_slam_mode_passes_the_dwell_and_the_reach_limit_when_set(boot_env):
    env, events, _ = boot_env
    env.update(FAKE_MISSION_SECONDS='1', ROBOT_BOOT_SLAM='1', ROBOT_BOOT_SLAM_DWELL_S='30',
               ROBOT_BOOT_SLAM_MAX_REACH_M='1.5')
    _finish(_start(env))
    line = _docker_run_line(events)
    assert '-e SLAM_DWELL_S=30' in line
    assert '-e SLAM_MAX_REACH_M=1.5' in line
