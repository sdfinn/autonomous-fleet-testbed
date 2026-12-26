# autonomous-fleet-testbed — Claude Code Context

## Project
Open-source CI/CD-native fleet simulation testing framework for autonomous robots.
Session plans and the release roadmap are tracked in internal planning docs
(`planning/`, gitignored — not part of this public snapshot); this file captures the
durable technical context and gotchas that survive across sessions.

**Goal and vocabulary: `docs/terminology.md` (this project's own page since
2026-12-23), in full, no short forms.** Goal: the robot boots and loads everything, can
then carry out any mission, given as a mission script or (preferred, later) as a
request in plain English to the brain; the robot makes the judgment. Terms: reflexes;
state estimation; navigation; **Nav2's behavior tree**; detector (RF-DETR); **skills**
and the **plan**; **mission script**; **brain = a small language model trained by THIS
project (Llama 3.2 1B on llama.cpp's `llama-server`) that chooses the plan and makes
judgments**; scene, scene builder, order, brain loop, brain release (`brain-r2.0`,
`r2.1`, ...). No mission's behavior tree here (the brain takes that place); the
describer is removed. Never bare "model", "decision tree", "the tree", "retrain"
without saying what; never "brain" for hard-coded mission logic. Call missions by
name: **the Map and Return mission** (Mission 3), **the Are the Rooms Tidy mission**
(Mission 4); numbers are this project's own, not shared with wayfarer.

**History lives in `docs/claude-history.md`** (216k chars; a contents table at its top
lists the sections): a verbatim snapshot of this file as of 2026-11-14 (full session
narratives, superseded "NEXT SESSION" blocks, long-form gotcha write-ups with the
evidence behind them), plus what was moved out since ("Moved from CLAUDE.md
2026-11-22", "... 2026-11-23", "... 2026-12-23" and its second pass). This file keeps
the current status, undated durable facts, one open-items list and the rules. When a
rule below says "see history," grep that file for its keyword. Keep this file under
~40k chars: when a session's write-up is done, append the long version to the history
file and leave the fact, not the story, here.

**Session notes (since 2026-11-14, Mike — mirrors wayfarer):** every session
closes with `docs/sessions/YYYY-MM-DD.md` — each item written as issue → how found →
fix (code excerpt + file:line) → verified → lesson, plus an "Open at close" / "Next"
list and a "Learning — guided reading" section (file + line ranges, what to notice, a
small exercise). **At the START of a session, read the latest one back without being
asked (Mike, 2026-11-19):** what we did last time, what the issues were, what is next.
The SessionStart hook (`.claude/hooks/session_start_status.sh`) shows him the notes'
Outcome, "Open at close" and "Next (in order)" and hands them to Claude for that first
reply, so keep those three headings exactly as they are in every notes file.
**At close, also PRINT it in the chat (Mike, 2026-11-18):** per problem — the problem,
what was learned, and the code before/after (real lines, file:line). The file alone is
not the close-out.

**Releases** (source of truth: `planning/Releases2Plus.md`): R1 Foundation (done,
`r1-complete`, branch `release-1`) -> R2 The Brain, Real SLAM and two missions -> R3
Fleet & Input Expansion. Docs older than 2026-07-17 saying
"R4" mean today's R2. Drone CUT (revivable with a written reason).

**Sister project:** `~/wayfarer` (private, sim-only, Isaac Sim, "Project Luna";
named `synthetic-fleet` until 2026-11 — older docs/notes use that name)
— a deliberate split from this repo with a two-way lessons-learned relationship. As of
2026-09-09 it switched `bt_navigator` to `navigate_to_pose_recovery.xml` and tuned
AMCL recovery params — directly relevant to this repo's open collision/recovery gap
below; read those commits before designing that fix.
**`~/wayfarer/docs/transfer/`** holds notes written there FOR this repo (sim findings
that may apply to the Rover). `ls` it when debugging a nav/doorway/costmap/harness
issue here; treat each as a sim-only hypothesis to verify against this repo's code.
First note (2026-11-15, doorway): this repo's `tools/mission2_run.py`
`_judge_and_log_leg` ignores the mission's own `ok` flag, so a failed navigate leg
can still be judged PASS (verified true here 2026-11-16; not fixed).

## Current status — START HERE (last real work 2026-12-25)

**Release 1 is signed off (Mike, 2026-12-23): tag `r1-complete`.** Two floor runs on
`8a80c0c` (`docs/sessions/2026-12-23.md`): a plain Mission 2 passed all three parts;
with the doorway closed before the start the planner refused from home and the goal
gave up in 21-23 s, robot clear. Carry-on proven on the floor (the WiFi address
changed three times; both missions finished alone). NOT shown on the floor: the
obstacle guard holding at a box (the home spot is too near the door for that test).
New open items: a left-right dither at the home spot on arrival and departure (about
20 s a visit); `robot-mission.service` is not installed (runs are launched over SSH).
**The brain:** this project owns it now; read `docs/brain-handover.md` first.
**NEXT = Release 2, re-planned with Mike 2026-12-23** (`planning/Releases2Plus.md`,
"Release 2, re-planned": 17 items since 2026-12-24 (19 before; notes of 2026-12-23
use the old numbers), each with a Status the session-start hook shows: update it there
when an item starts or finishes; summary in `docs/sessions/2026-12-23.md` section
7). Part 1 (bedroom, hallway, bathroom; the bathroom replaced the half living room
on 2026-12-24), in order: 1 brain
plumbing (code into this repo, describer out, `brain-r2.0`, quick self-test in CI,
log-only, first memory reading); 2-3 live SLAM, simulator then robot (home = beside
the desktop computer, which stands on the floor; item 3 includes the dither on
arrival and departure and the existing-solution check for exploration); 4 the Map and
Return mission, code-led; 5 the real map as the Gazebo world; 6 retrain A
(`brain-r2.1` leads mapping); 7 rooms, zones, house rules; 8 detector training; 9
scene builder; 10 retrain B (`brain-r2.2`); 11 the Are the Rooms Tidy mission; 12
report page; 13 narrow simulator-to-real alignment; 14 agentic test and heal. Part 2
(the living room and the kitchen; starts when 14 is done): 15-17, the same
two missions with NOTHING retrained, then what broke and why. Sign-off is all 17, then a release video posted to GitHub and YouTube (Mike, 2026-12-25). Removed: joystick, describer. To Release 3: start anywhere, world
builder, WiFi camera, plain English. The house is one story, no steps.

**Live SLAM in the simulator (Release 2 item 2, done: Mike, 2026-12-25).** Detail:
`docs/sessions/2026-12-24.md` sections 6 to 18; the longer block this replaces is in
`docs/claude-history.md`, "Moved from CLAUDE.md 2026-12-25".
- **SLAM mode:** `sim_launch.py slam:=true world:=bedroom_slam.sdf spawn_x:=-0.45
  spawn_y:=4.2 spawn_yaw:=0.0`. `slam_toolbox` only draws the map; where to drive is
  OUR code.
- **Never-seen squares are a wall to the planner:** `allow_unknown: false` AND the
  global costmap's `track_unknown_space: true` (both needed; pinned by a test).
- **`nav_fleet/frontiers.py`** lists reachable places next to never-seen squares (empty
  = map finished). **`nav_fleet/map_score.py`** scores a saved map against the world's
  `.sdf` (pass, Mike: 90% within 10 cm, none beyond 15 cm, coverage 90%).
  **`nav_fleet/home.py`:** while mapping, home is where mapping started; a saved map
  carries its home in `<map>.home.yaml`. Home must stay flexible (Mike).
- **`tools/slam_lite.py`** = one self-mapping run, judged; CI's stage-2 "SLAM lite".
  CI's stage 4 does not start SLAM mode.
- **The brain does not choose where to map, for now (Mike, 2026-12-24):** plain code
  does. Item 6 as written is delayed; do not re-argue.
- **Numbering (Mike):** item.step.part (2.3.4), the full number every time. **Steps are
  numbered in the order they are done (2026-12-26):** if the order has to change,
  discuss it with Mike first, then renumber the item's step table in
  `planning/Releases2Plus.md` in the same sitting. The session-start hook prints the
  item in progress as its step table plus the steps not yet done in detail; the first
  reply shows both after the item table.
- **Not a one-off (Mike):** three rooms, then the next rooms unchanged, then someone
  else's house. This house's particulars live in data, never in code or training.

**Live SLAM on the robot (Release 2 item 3, in progress; steps 3.1 to 3.13 in
`planning/Releases2Plus.md`, RENUMBERED 2026-12-26 into the order they are done: the
table there gives each step's old number, which `docs/sessions/2026-12-25.md` uses).**
- **Every scan leaves `scan_masker` with 500 readings** (`fixed_beams`; step 3.1):
  the LD19 sends 499 to 508 and `slam_toolbox` refuses a varying count. Masked and
  invalid readings leave as +inf, not NaN (Mission 2 and AMCL on the real robot have
  not run with that yet).
- **A mapping drive on the robot:** `ROBOT_BOOT_SLAM=1 scripts/robot_boot.sh` (step
  3.2), goals by hand: `ROBOT_BOOT_SLAM_GOALS='x,y,deg;...'`, meters from the start
  spot; none = the robot does not move. Map: `~/fleet-ci-data/maps/live_<ts>/`.
  Ran on the robot 2026-12-25, bedroom, door closed: stood still PASS; 0.8 m and
  home PASS (clean map; 8 ft on the map was 7 ft 6 in by tape).
- **The lidar cannot see low things, and the map calls that floor clear** (third run:
  the robot drove into a desk chair's star base; only its thin post is at the lidar's
  18 cm). Before a drive over unchecked floor: block or remove such things (steps 3.4 and 3.5).
- **Slip stop** (`slip_stop.py`, 2026-12-25): after a confirmed wheel slip,
  `slip_monitor` publishes `/robot_001/slip/blocked` and `esp32_driver` (and the
  simulator's `sim_wheel_hold`) refuse that direction until the robot backs off 8 cm
  or turns 0.8 rad; backing up and turning pass. Stand-checked on the robot
  2026-12-26 (seven stops in seven tries, half a second each). `stop_on_slip: false`
  = observe only.
- **Stall response** (`stall_response.py`, 2026-12-26, step 3.3): on a slip block, or
  the pack 1.0 V under its resting voltage for 1 s while a drive is commanded
  (driving costs 0.2 V, turning 0.4 V, the chair stall 2.0 V), the wheel side stops,
  waits 3 s and until the pack is over 10.5 V, backs out 10 cm, then hands back to
  Nav2. It counts stalls on `/robot_001/stall/count`; the goal sender
  (`slam_lite.nav_tools`) gives a goal up after two within 30 cm (`stall_spots.py`).
  Nothing is marked on the map (Mike). Works in the simulator against a 10 cm box;
  NOT yet run on the robot. `nav_runner.py` (missions) does not use the count yet.
- **SLAM does not correct in a turn on the spot because `slam_toolbox` uses a scan
  only after the robot has TRAVELED** (step 3.12). `check_min_dist_and_heading_precisely`
  with a 0.5 rad heading step cut the turn error from 12.8 to under 5 cm but lost one
  full simulator run badly: it stays OFF. On the floor SLAM was about 18 cm off after
  one out-and-back. Do not "fix" the simulator's pivot.
- **Battery lines:** start 10.5 V, critical 9.9 V (3 s middle value; motion refused).
  A stall pulled the pack from 11.75 to 9.74 V and it read 11.49 V with the motors
  off: a sag under load is not an empty pack.
- **Maps shown to Mike are in feet and inches.**
- `robot_boot.sh` does not start the brain's `llama-server` (needed for step 3.9).
- A Jetson boot can leave the GPU unstarted (`nvgpu ... ACR bootstrap failed`): the
  brain then runs on the processor and CI's speed floor fails. Cure: reboot.

**The brain in this repo (Release 2 item 1, done 2026-12-24).** Detail:
`docs/sessions/2026-12-23.md` section 8, `brain/README.md`; the longer block is in
`docs/claude-history.md`, "Moved from CLAUDE.md 2026-12-25".
- **Code:** `brain/brain_loop.py` and `brain/selftest.py` (plain Python; a copy travels
  inside every brain release package), `tools/brain_package.py` (`rebuild`, `check`),
  `scripts/brain_selftest.sh`.
- **Outside the repo, never in git:** `~/fleet-ci-data/brain/brain-r2.0/` on both
  machines and, on the Jetson, `~/fleet-ci-data/brain/llama-b12870/`.
- **`brain-r2.0` is the inherited `brain-r1` rebuilt:** 924 of 924 orders the same;
  on the Jetson about 0.55 s a decision, scenes read at about 2,200 tokens a second.
- **CI's Jetson stage runs the quick self-test before the HIL stack comes up** and
  fails a run slower than 1,200 tokens a second (on the processor the answers are the
  same and only the speed tells). The workstation's `llama-server` finds CUDA only
  with `BRAIN_EXTRA_LIBS`.
- **The describer canary is gone** (last commit that has it: `b73f1ce`). Ollama on the
  Jetson is stopped and disabled; `tools/agentic_loop.py` uses it on the workstation.
- **The brain fits beside the detector and a driving mission on the Jetson** (HIL
  stack): 3.1 GB used of 7.5, a decision about 17% slower with the GPU shared. Not
  measured: with the real driver layer and SLAM (step 3.9).
- **The brain decides nothing in a mission yet.**
- **A second simulated Mission 2 needs the simulator restarted** (the red part ends
  2.57 m from home and the start-pose check refuses the next run).

**Durable facts from the 2026-11-22 and 2026-11-23 sessions** (the full paragraphs are
in `docs/claude-history.md`, "Moved from CLAUDE.md 2026-12-23"; per-session detail in
`docs/sessions/2026-11-22.md`, `2026-11-23.md`, `docs/detection-history.md`):
- **A lost link does not stop a mission:** `ROBOT_BOOT_LINK_LOSS=carry_on` is the
  default (console in `console_<ts>.log`); `pause` is the rule of 2026-11-19. While the
  link is down NOTHING remote can stop the robot.
- **Every run records mast video** (`tools/mast_record.py`). **A floor "go" means with
  video and monitoring.**
- **Start-pose check** (`start_pose.py`): share of lidar points on the map from the
  believed pose, pass mark 75% (home 0.90/0.98; 30 cm sideways 0.26/0.44); blind to a
  shift ALONG the hallway. A stand run needs the stand ON THE HOME SPOT or
  `ROBOT_BOOT_NO_START_POSE_CHECK=1`.
- **Reaction rule in seconds:** in range 0.3 s of picture time, 2+ messages
  (`missions.ReactionRule`). The mission script reacts only to a HAZARD with a trusted
  distance (`nav_fleet/detection.py`; `OBJECTS` is the table of classes missions act on).
- **`python -m tools.pull_robot_runs`** brings the Jetson's `real_robot` rows here;
  `sim_vs_real_comparison` compares by `runner_type`. A new kind of row needs
  `tools/validate_telemetry.py` to know it.
- **Obstacle guard** (`path_guard.py`): a hold lasts until the zone that caused it is
  clear; a turn on the spot is held for anything inside the circle the corners sweep
  + 3 cm, ignoring returns inside the robot's own outline (the real lidar sees the
  robot 0.03 m from its center; the simulated one never does). Not shown on the floor
  against a box that truly blocks.
- **Going around things (merged PR #6):** lidar marking in the planner's costmap
  (`max_obstacle_height` set; Nav2's default 0.0 discards every point),
  `navigate_to_pose_recovery.xml` (re-plan every second; back up, wait, spin; 6
  tries), 38 cm planning circle, 10 s stand-still limit with `PoseProgressChecker`.
- **The robot's own messaging is on loopback** (`CYCLONEDDS_SCOPE=local`, set by
  `robot_boot.sh`; CI's Jetson stage stays on the network): the Jetson's WiFi address
  changes mid-mission.
- **RF-DETR small (`object_detector`) is the only detector,** everywhere (Mike,
  2026-11-22: RF-DETR for production, YOLO for comparison only; Ultralytics is
  AGPL-3.0: keep it out of tracked code, the image and CI, `~/detect-exp-env`). On the
  Jetson it runs OUTSIDE the container on the GPU (TensorRT, engine built on the
  Jetson from ONNX; 96 pictures a second, the camera's 10 is the limit), started by
  `robot_boot.sh` (not ready in 60 s = no mission) and `hil_stage.sh run`. On the
  workstation: ONNX Runtime on the processor, 8 threads, about 80 ms a picture
  (`rfdetr_backends.ONNX_THREADS`), started by `sim_launch.py` /
  `sensors_only_launch.py object_detector:=true`. `ROBOT_BOOT_RFDETR=<file>` names
  another model file. The hand-written color detector is deleted (last commit that
  has it: `7996135`).
- **Needed outside the repo on the workstation (CI runner):**
  `~/fleet-ci-data/models/rfdetr-small.onnx`, and ONNX Runtime for the SYSTEM Python:
  `/usr/bin/python3 -m pip install --user --break-system-packages --no-deps onnxruntime`
  (`--no-deps` so it cannot shadow ROS's protobuf). CI's simulator stage checks both.
- **Confidence is not correctness, and a detector never says "unknown object"** (a
  yellow ball was "orange" at 0.92). Class names stay the detector's own labels
  ("sports ball"); `yellow_ball`/`red_ball` keep the underscore. A pretrained network
  finds Gazebo's plain spheres; only the distance constant differs
  (`config/detector_rfdetr_gazebo.yaml`). Detections are about 0.9 s behind the
  picture during a real mission: unexplained.
- **`FollowPath.stateful: false`** fixed the first-drive stall in CI (the follower
  latched "position reached" 6 mm inside its tolerance and waited forever); pinned by
  `tests/test_nav2_params.py`.
- **To make a local run behave like CI, run it WITHOUT A DISPLAY:**
  `env -u DISPLAY -u XAUTHORITY -u WAYLAND_DISPLAY <command>` (CI renders in software).
- **`nav_runner.py` logs where the robot stood on any goal Nav2 does not complete**
  (`describe_failed_goal`): read that line first, in CI or on the floor.
- **The smoke test's lidar check compares like with like** (`expected_lidar_range`);
  the bench prompt gives the distance from the robot's FRONT EDGE (24.5 inches).
- **Simulator harness:** attaching the Gazebo GUI PAUSES the simulation (un-pause
  command in `src/nav_fleet/CLAUDE.md`); the mission tool clears leftover balls at the
  start (Gazebo's remove call answers "true" for a model that is not there).
- CI stage 1 has `--timeout=180` per test and `timeout-minutes: 20`.

**Standing rules and directions (Mike):**
- **The practical target (2026-11-20):** "rove around the whole house and give me an
  inventory of where all the dog toys are." And: "if this is supposed to be an
  autonomous vehicle, loss of wifi should not be fatal."
- **US spelling in all new text (2026-11-20).**
- **Before a floor run, ask Mike to leave Claude Code's auto mode** if it refuses the
  launch.
- **Two projects, one workstation (2026-11-22).** This repo runs on ROS domain 0,
  wayfarer on 42. Every by-name kill on the workstation goes through
  `tools/proc_sweep.py` (`ci.yml` x3, `hil_stage.sh` teardown,
  `mission2_run.sweep_orphans`): it signals only processes started on our own domain
  and never its own shell. Use it instead of `pkill -f`.

**What the robot can do today** (Waveshare UGV + Jetson Orin Nano): the production
path (`scripts/robot_boot.sh`: driver layer, detector and the brain's `llama-server`
bare-metal; Nav2/EKF/`mission_runner` in the arm64 container) boots, localizes on its
own map, completes Mission 2 with a home error of a few centimeters, holds for an
obstacle, re-plans around one, carries on without the operator's link, and has a
proven stop when the Jetson dies. It only observes wheel slip.

**Durable facts from 2026-11-16 to 2026-11-20** (per-session detail in
`docs/sessions/`; the paragraphs these replace are in `docs/claude-history.md`,
"Moved from CLAUDE.md 2026-12-23, second pass"):
- **Stop-on-silence is proven on the real robot, wheels up**
  (`tools/bench_stop_on_silence.py` PASS 0.45 s; `kill -9` on `esp32_driver` in a real
  mission stopped the wheels in 0.33 s). Repeat after any firmware update or change to
  how motion is sent.
- **Holds live in `esp32_driver`** (`hold_input.py`: `/robot_001/operator_hold`,
  `/robot_001/obstacle_hold`). The operator watch (pause after 2 s without the
  operator, give up after 10 s more) applies only under `ROBOT_BOOT_LINK_LOSS=pause`;
  its give-up has never been seen in a real mission.
- **`robot_boot.sh` records a bag on every run**
  (`~/fleet-ci-data/robot_boot_logs/bag_<ts>/`; `ROBOT_BOOT_NO_BAG=1` skips) and stops
  on Ctrl+C / SIGTERM; a DROPPED link sends no SIGHUP. `ROBOT_BOOT_NAV2_PARAMS=<file>`
  names another Nav2 parameter file.
- **The map is NOT in git** (`~/fleet-ci-data/maps/bedroom_real.{yaml,pgm}` on the
  Jetson, copy in `reports/maps/`). Mapping drive = `scripts/robot_map_drive.sh`,
  built offline with `scripts/build_map_from_bag.sh`.
- **Wheel-slip detection is observe-only** (`scan_motion.py`, `slip_monitor`,
  `tools/slip_replay.py`).
- **Battery:** start line 10.5 V, read and enforced; log in
  `~/fleet-ci-data/battery_log.csv`.
- **Frozen-IMU check** (`ImuHealth`) in the driver and `robot_boot.sh`.
- **The WiFi adapter roams by itself** (about 2.4 s of silence) and the Jetson's
  address changes off Ethernet.
- **`FollowPath.max_angular_accel: 10.0`** (still peaks 1.3-1.5 rad/s for 0.5
  commanded). `FollowPath.use_collision_detection: false` and `collision_monitor`'s
  2 cm no-op polygon are deliberate: each, when enabled, caused a permanent deadlock.
  Root-cause before re-enabling, one capability at a time.

**Open items (one list; newest first in `docs/sessions/2026-12-25.md`, then `2026-12-24.md`, then
`2026-12-23.md`):**
- The obstacle guard holding at a box that truly blocks: not shown on the floor.
- Low things under the lidar's slice: the front camera's depth as a second obstacle
  source (existing-solution check owed); that camera's driver logs about ten
  `cv_bridge` errors a second (`16UC1`), not looked into.
- The dither at the home spot (part of Release 2 item 3: checked at the new home).
- Nothing follows an obstacle hold that does not clear (the dresser stall, three times).
- `robot_boot.sh` leaves the driver layer orphaned when DDS dies and exits 0 when
  every part fails; `robot-mission.service` is not installed; the driver-readiness
  60 s timeout was never timed on a real cold boot.
- Still owed from the slip work: the slip stop on the real robot (stand check first)
  and Nav2 retrying into what it cannot see, guard spins, closed-loop turn
  rate. Gyro and lidar heading are 9-13 deg apart after several spins.
- Battery "critical" does not latch. `tests/test_esp32_driver.py` runs in no CI stage.
  `test_nav_runner.py` rclpy-teardown ordering bug (see Gotchas).
- Lidar: whether to restrict it to the forward 180 deg; the mast-edge leak (returns
  clustering at 45.7-46.0 and 123.3-124.1 deg raw); no live lidar readout before a
  goal is dispatched. It cannot see a downward step (none on this floor).
- Whether the Jetson's ad-hoc scripts (`~/robot_boot_debug/`) belong in `scripts/`.
- CI's `stage-4-hil` runs `use_sim_time=true`: a push proves nothing about the
  bare-metal driver path. Self-hosted-runner CI docs are not written.

## Development workflow — tier 1 first

**Primary dev loop (x86 bare metal — flush bugs here before touching CI):**
```bash
colcon build --symlink-install          # ~1s
source install/setup.bash
python -m pytest tests/ -v \
  --ignore=tests/test_ros2_contracts.py \
  --ignore=tests/test_navigation.py \
  --ignore=tests/test_mission_run.py \
  --ignore=tests/test_nav_runner.py
ros2 launch nav_fleet sim_launch.py     # Gazebo + Nav2 locally
```
x86 isn't the robot's target OS but finds 90% of bugs at ~1s build vs 23 min QEMU.
Commit to CI only when the x86 pipeline is clean.

## Environment
- Ubuntu 24.04 bare metal (dual boot with Windows 11)
- ROS2 Jazzy + Gazebo Harmonic + CycloneDDS
- Python virtualenv: `~/fleet-env`; colcon workspace: `~/autonomous-fleet-testbed/`
- `ros-jazzy-robot-localization` and `ros-jazzy-vision-msgs` required on BOTH the
  workstation and the Jetson.
- Jetson: JetPack 7.2, CUDA 13.2; llama.cpp build b12870 for the brain
  (`~/fleet-ci-data/brain/llama-b12870/`).

## Key Commands
```bash
# New terminal — .bashrc auto-sources ROS2, CycloneDDS, fleet-env, workspace overlay.
colcon build --symlink-install
ros2 launch src/nav_fleet/launch/sim_launch.py

# Unit tests
python -m pytest tests/ -v --ignore=tests/test_ros2_contracts.py \
  --ignore=tests/test_navigation.py --ignore=tests/test_mission_run.py \
  --ignore=tests/test_nav_runner.py

# Run a mission (sim must be up)
python -m nav_fleet.mission_runner mission1

# Traceability gate
python tools/check_traceability.py requirements/traceability.yaml tests/ \
  --profile robot_profiles/jetson_ugv_pt.yaml

# Coverage — stage-1 subset (no Gazebo). .coveragerc scopes to tools/ +
# src/nav_fleet/nav_fleet/. Combined stage-1+2 only exists in CI's coverage-report
# job (pure-local `coverage combine`, no third-party site); trend on dashboard's
# Coverage tab, browsable HTML in the coverage-html-<run> artifact.
python -m pytest tests/ --ignore=tests/test_ros2_contracts.py \
  --ignore=tests/test_navigation.py --ignore=tests/test_mission_run.py \
  --ignore=tests/test_nav_runner.py -k "not integration" \
  --cov=tools --cov=src/nav_fleet/nav_fleet --cov-report=term-missing

# Dashboard
streamlit run dashboard/app.py

# arm64 Docker build (Tier 2 — only after Tier 1 is clean)
docker buildx build --platform linux/arm64 \
  --tag ghcr.io/sdfinn/autonomous-fleet-testbed:latest --load .

# HIL / real robot
scripts/hil_stage.sh smoke <sha>     # attended bench smoke test (Mike places ball)
scripts/robot_boot.sh                # real production mission path
```

## Architecture (durable facts)
- **One container, two consumers.** Nav2/EKF/`mission_runner` run in
  the arm64 image via `scripts/container_entrypoint.sh`, identically on HIL and the
  real robot, differing only by env vars (`use_sim_time`/`map`/
  self-report vs judged). Driver layer (`drivers_only_launch.py`: esp32_driver,
  lidar, camera, scan_masker, camera_relay, robot_state_publisher), the detector
  (`object_detector`, needs the GPU) and the brain's `llama-server` run bare-metal on
  the Jetson. HIL judging/ball placement (`tools/mission2_harness.py`,
  Gazebo transport) stays workstation-side; the real robot self-reports PASS/FAIL.
- **HIL always runs `use_sim_time=true`** — it is structurally blind to the
  real-driver code path (frames, RSP, IMU scaling, sign conventions). Only a real
  `robot_boot.sh` / `hil_stage.sh smoke` run validates that path.
- **Physical calibration facts for this unit** (bench-measured 2026-11-16 unless dated):
  ESP32 firmware `ugv_base_ros` 0.96; chassis type MUST be `main:2` (UGV Rover) —
  `esp32_driver` checks it at start (`T:602`) and refuses to drive otherwise; fix with
  `{"T":900,"main":2,"module":0}` (persists in flash). With that set, +X is forward
  and +Z is left: NO sign flips in the driver. Speed and odometry are true to ~5%.
  Skid-steer scrub: real turn rate ~1/2.8 of wheel-implied (`angular_cmd_gain: 2.8`,
  spins on the spot only, one floor). Gyro: 16 LSB/dps verified (364 deg for a 360 deg
  hand turn), negative = right turn, resting offset ~0.26 deg/s removed in the driver.
  Lidar true forward = raw bearing 269 deg (`scan_masker` `forward_bearing_deg`); mast
  occludes 46-123 deg raw; nothing occludes dead ahead. Lidar scan plane is about 18 cm
  above the floor (tape, 2026-11-19; the URDF says 22.5): a 7.8 cm croquet ball is under it. The OAK camera the stack uses
  is fixed to the chassis front (not on the pan-tilt). Vendor lidar frame `base_laser`
  is rewritten to `lidar_link` by `scan_masker`. Real footprint 0.253 x 0.231 m;
  `robot_radius: 0.24`. Gimbal T:133: pan -=left/+=right, tilt -=down/+=up (seen
  2026-11-17); the serial port is exclusive, so not while `esp32_driver` runs. Drive:
  front and rear wheel pairs are motorized, the center pair rolls free; the board
  reports ONE speed per side. A second, USB camera sits on the pan-tilt (`docs/cameras.md`).
  Motion commands MUST be T:1 (left/right wheel speeds), never T:13: only T:1/T:11
  re-arm the firmware's stop-on-silence timer (`uart_ctrl.h`; source at
  `waveshareteam/ugv_base_ros`, folder `ROS_Driver/`). The timer (T:136) is not kept
  in flash; the driver sets 500 ms at start-up. Pack voltage is `"v"` in T:1001, in
  hundredths of a volt (3-cell pack: 12.6 V full; 9.17 V read flat on 2026-11-18).
  IMU: the board's accel/gyro chip can fail to start at power-on and repeat one
  frozen sample (seen 2026-11-20; gravity read 3.87 g); the driver and `robot_boot.sh`
  check for it; cure = power-cycle. OAK ball geometry: a croquet ball on the floor has
  `bottom_row = 325 + 1.32 * width_px` (1280x720, robot still); the detector delivers
  about 3.6 frames a second.
  Real map and home: `~/fleet-ci-data/maps/bedroom_real.yaml`, home spot = configured
  home pose (-1.276, 1.2, 90 deg); bedroom door 0.75 m wide, dresser just right of it.
  A mirror stands at the west end of the hallway (Mike, 2026-12-24).
- **Per-robot TF is namespaced:** subscribe to `/robot_001/tf`, not `/tf`.
- `local_costmap.global_frame: "odom"` is explicit; `nav2_only_launch.py` uses an
  `OpaqueFunction` to inject `use_sim_time` into the params YAML because
  `nav2_bringup`'s `bringup_launch.py` passes `param_rewrites={}`.

## Directory Layout
- `src/nav_fleet/` — ROS2 package; Nav2 launch gotchas in `src/nav_fleet/CLAUDE.md`.
- `brain/` — the brain loop and the package self-test (no ROS, no packages).
- `tools/` — telemetry DB, reports, harness, coverage log, `brain_package.py`; see
  `tools/CLAUDE.md`.
- `dashboard/app.py` — Streamlit dashboard; see `dashboard/CLAUDE.md`.
- `scripts/` — `hil_stage.sh`, `robot_boot.sh`, `container_entrypoint.sh`,
  `regen_cyclonedds_config.sh`, install scripts, Isaac Sim scripts
  (`scripts/CLAUDE.md`).
- `requirements/` — traceability matrix and specs. `docs/` — architecture notes,
  `detection-history.md` (ball detection: what broke, what fixed it, why YOLO is next),
  `claude-history.md`, runbooks, plans/specs under `docs/superpowers/`.
- `.github/workflows/ci.yml` — stages: 0 traceability, 1 quality, 2 gazebo, 3 arm64,
  4 hil (Jetson), 5 reports, coverage-report. (`stage-4-isaac` retired Session 16;
  pre-2026-07-10 docs use old stage numbering.)
- `RealRobotStartup.md` — real-robot bring-up runbook (Part A one-time, Part B daily).
- `reports/` (gitignored, whole directory) — run bags, logs, photos, analysis scratch;
  `reports/maps/` holds the workstation copy of the real map.
- `planning/` (gitignored) — Release1Todo.md, Releases2Plus.md.
- `/home/mike/BC/isaac_project` (outside repo) — reference: real HSV detector
  (`src/behavior_controller.py`). Its `MasterBrief.md` describes a YOLO+ArUco design
  that was never built — trust the code over it.

## Gotchas (rules; evidence and full stories in `docs/claude-history.md`)

**Process / workflow**
- **Existing-solution check before designing our own (Mike, 2026-11-22).** Before
  building or hand-fixing a capability (perception, recovery, localization, a tool),
  spend ~15 minutes and tell Mike: (1) what the standard solution is and who maintains
  it; (2) whether it fits this hardware and license (repo is Apache-2.0); (3) the
  cheapest experiment that would show it working here; (4) what we would learn or lose
  by building our own instead. Then he chooses. Also applies when a standard component
  FAILS here: root-cause it or ask upstream before building around it. Two cases behind
  the rule: the hand-built HSV ball detector (three sessions of fixes before a trained
  detector was tried) and Nav2's `collision_monitor` / `behavior_server`, switched off
  after deadlocks and replaced by a hand-built guard instead of being root-caused.
- **Shared machine.** This workstation is the self-hosted CI runner AND a dev box
  that may run `wayfarer`'s Gazebo on the same `/robot_001` namespace. Before
  any local Gazebo/Nav2 run: `gh run list` (a push auto-starts CI here, whose sweep
  step pkills local sims) and `pgrep -fa "gz sim|robot_state_publisher"` checking
  the PROJECT PATH. Never kill another project's session unasked.
- **Orphan processes poison later runs** — Gazebo, bare-metal driver/Nav2 stack, and
  likely container/CI HIL too. Sweep (`ekf_node`, `static_transform_publisher`,
  `component_container_isolated`, `parameter_bridge`, …) before trusting a "clean"
  test. Standing TODO: add a pre-flight sweep to the container/CI HIL path.
- **Code inside the container runs from the image's installed copy**
  (`/ros2_ws/install/.../site-packages/`, plain non-symlink build). Scp to the
  Jetson's native checkout only reaches bare-metal (driver layer). For container
  code, bind-mount over the installed path and verify inside a container first.
- **A stop mechanism that has never been seen to work is an assumption.** Test "the
  computer is gone" by taking the computer away, wheels up, before floor runs — and
  after any firmware update or change to how motion commands are sent (2026-11-18).
- **The Jetson's bare-metal install is a `--symlink-install` build and sync does not
  rebuild.** Edited files arrive via symlinks; a NEW console script needs a build
  (`scripts/ensure_nav_fleet_built.sh`, called by the robot scripts).
- **`ros2 launch x.py arg:=''` is a malformed argument** and exits at once — omit the
  argument to get an empty default.
- **slam_toolbox rejects scans whose reading count varies** (the LD19 gives 500-505);
  `tools/map_from_bag.py` resamples. Its `map_start_pose` does nothing in mapping mode.
- **A hard power-off leaves the bag unfinalized:** `ros2 bag reindex -s mcap <dir>`
  recovers all but the last ~15 s.
- **A pipe into a file is not live.** `ssh ... | tr -d '\r' > log` block-buffers: a
  script timing actions from that log acts tens of seconds late (2026-11-19, every
  deliberate ping cut missed its leg). Use `stdbuf -oL` or no filter.
- **When a watchdog trips, run an independent observer beside it** before deciding
  which of the two is wrong (2026-11-19: one false stop was the watch, the next was a
  real 2.4 s WiFi outage). And check behavior, not configuration: a stored setting is
  not an obeyed one.
- **A test passes here and hangs in CI: starve it.** Pin it to one core beside four
  busy loops (`taskset -c 0`) and run it a dozen times; durations in two clumps (3 s or
  never) mean a race, not slowness. `tests/test_robot_boot_script.py`'s `_finish()`
  prints the process tree of a stuck script; a per-process shell trace
  (`BASH_ENV` + `BASH_XTRACEFD`) names the line (2026-11-23).
- **`pkill -f` / `pgrep -f` match the shell that runs them** when the pattern (or an
  `echo` containing it) is in the same command line: four self-kills on 2026-11-20. Pick
  the PID with `ps -eo pid,comm,args | awk` on the process NAME, then kill that PID.
- **Create a log folder, check it exists, then launch.** A redirect into a missing
  folder kills only the logging: the robot still starts, unlogged (2026-11-20).
- **`cut` buffers like `tr`.** A live watcher ends in `grep --line-buffered`, nothing
  after it.
- **Prefer SIGINT teardown over `docker stop`** when a rosbag may be recording —
  `docker stop` leaves an empty, unfinalized mcap.
- **`hil_stage.sh sync` self-heals** (`git reset --hard FETCH_HEAD && git clean -fd`)
  — anything uncommitted in the Jetson's `~/autonomous-fleet-testbed` will be wiped.
  `.gitignore` covers `reports/*_container_*.log`; before trusting "it's gitignored,"
  grep what filenames scripts actually write.
- **Verify behaviorally, not textually.** A function whose own diff is clean can
  still change behavior via a shared branch it dispatches into (2026-08-11 C1).
- **Prefer a large, direct visual result over telemetry interpretation** for any
  hardware sign/convention finding. Don't over-read camera CONTENT as camera POSITION.
- **Read vendor source/launch files completely at bring-up**, not after hours of
  debugging (frame_ids, transforms it publishes, param defaults). Trust physics over
  vendor docs when they disagree.
- **When a live observation contradicts a computed number, re-measure the exact
  boundary the observer describes** before arguing.
- **When a symptom recurs after a verified fix, pull the full system journal** around
  the failure — two causes can produce identical log lines.
- **Spot-check bucketed live-topic summaries against raw samples.**
- **Grep DEBUG Nav2 logs, never read them** (hundreds of thousands of lines); use
  Python, not `mawk`, for timestamp-windowed extraction.

**Testing / CI**
- Any test file importing `rclpy` at module level must be `--ignore`d in
  `stage-1-quality` (bare ubuntu, no ROS2). Has bitten repeatedly.
- **`test_nav_runner.py`'s `_ros` fixture shuts down rclpy unconditionally** — if it
  runs before `test_navigation.py`/`test_mission_run.py` (alphabetical discovery
  does this), they error with `NotInitializedException`. CI orders the files
  explicitly; locally pass them in that order. Not fixed.
- Under pytest here, new `logging.getLogger()` loggers default to `propagate=False`
  (launch-testing plugin import side effect) — set `.propagate = True` explicitly
  (see `tools/log_setup.get_logger()`).
- Drift tests seeded with identical baseline values pass vacuously
  (`check_run()` skips zero-variance metrics) — seed real variance.
- `ci.yml` is **CRLF** — edit only with the Edit tool or GNU `sed -i`, never a Python
  read/write round-trip. `scripts/**` must stay in the `dorny/paths-filter` list.
- `actions/upload-artifact@v4` silently skips dotfiles; coverage data files record
  absolute paths — `.coveragerc`'s `[paths]` remaps hosted vs self-hosted prefixes.
  When a CI step fails opaquely, `gh run download` the real artifacts and reproduce.
- GitHub's Summary tab mis-caches job summaries (platform bug, not ours) — real
  fleet status goes to console logs. The stage-1 "Canary summary line" step is kept
  deliberately.
- Public repo with self-hosted runners: fork PRs require approval for all outside
  collaborators; `pull_request` (not `_target`), read-only `GITHUB_TOKEN`.

**ROS2 / DDS / networking**
- Gazebo Harmonic is `gz sim`; URDF topics use `/robot_001/`; OGRE2 needs `<diffuse>`.
- Launch files use `pathlib.Path(__file__)...` instead of `get_package_share_directory`
  (no `colcon-ament-python`) — intentional.
- Every `DeclareLaunchArgument` must be in the returned `LaunchDescription`.
- CycloneDDS: `scripts/regen_cyclonedds_config.sh` regenerates the interface list from
  real link state (`/sys/class/net/*/operstate`, physical NICs only via `/device`,
  Ethernet priority over WiFi) before every launch on both machines — CycloneDDS
  hard-fails on a listed-but-down interface and auto-select can pick `docker0` or the
  wrong ifindex. Large uncompressed `Image` messages need `SocketReceiveBufferSize`
  10MB + `net.core.rmem_max` raised on BOTH machines.
- Cross-machine DDS over the AT&T WiFi doesn't work (likely AP isolation / multicast
  filtering) — HIL uses Ethernet. The deployed robot doesn't need networking at all.
- Non-interactive SSH/systemd doesn't source `.bashrc` — export
  `RMW_IMPLEMENTATION`/`CYCLONEDDS_URI` explicitly for the bare-metal driver layer.
  Test interactive-shell setup with `bash -ic`, not plain `ssh host cmd`.
- Bash `&`-backgrounded jobs in non-interactive scripts ignore SIGINT/SIGQUIT — wrap
  the one backgrounding line in `set -m`/`set +m`.
- `ros2 run tf2_ros tf2_echo` hangs here — use a small rclpy `tf2_ros.Buffer` script.
- XML comments can't contain `--`; unquoted heredocs execute backticks/`$()`.

**Jetson / hardware** (more in the `jetson-hardware-notes` skill)
- `~/fleet-ci-data` can go root-owned after container runs (image has no `USER`) →
  bare-metal `PermissionError`/"readonly database". Fix with chown + setgid.
- `nvpmodel -m` can demand an interactive reboot confirmation; CI no longer calls it
  (always 25W). If needed: `echo yes | ssh ... "sudo -n nvpmodel -m <id>"` — a plain
  reboot doesn't clear its pending state.
- `jetson.local` mDNS conflicts: fixed via avahi `use-ipv6=no` and avahi waiting on
  `systemd-time-wait-sync.service` (OS config, not in git — redo on re-provision).
- Ollama: "Unsupported JetPack" install warning is a false alarm (check
  `journalctl -u ollama` for GPU offload); first inference ~45s cold — pre-warm;
  bare-metal needs `pip3 install --break-system-packages ollama`; `nvcc` needs
  `/usr/local/cuda/bin` on PATH.
- In-mission delays on Jetson are not Docker-exec latency — reproduce bare-metal
  first. `jetson_clocks` null results only rule out DVFS if clocks weren't already
  at max.

**Environment / tooling**
- `requirements.txt` is a full pip freeze — CI uses `requirements-ci.txt`.
- DB path env var `FLEET_DB` (default `~/fleet-ci-data/fleet_runs.db`, owned by
  `tools/telemetry_logger.DB_PATH`); `FLEET_TELEMETRY=off` skips writes.
- `.bashrc` exports don't reach Claude Code's non-interactive Bash (early-return
  guard). For `ANTHROPIC_API_KEY`: `eval "$(grep '^export ANTHROPIC_API_KEY'
  ~/.bashrc)"` — never print it. `AGENTIC_BACKEND=ollama`, `OLLAMA_MODEL` switch
  `tools/agentic_loop.py` to a local model.
- Claude Code's Bash `/tmp` is isolated from Mike's real filesystem — hand-off files
  go inside the repo (e.g. `reports/`).
- `SessionStart` hook plain stdout reaches only Claude; user-visible output needs a
  JSON `systemMessage` (`.claude/hooks/session_start_status.sh`).
- When a path constant flips relative↔absolute, grep every consumer of it
  (photo pull-back regression, 2026-07-22).

## See also
- Full history: `docs/claude-history.md`
- Nav2 launch gotchas — `src/nav_fleet/CLAUDE.md`
- Isaac Sim gotchas — `scripts/CLAUDE.md`
- Isaac GUI nav-test procedure — `isaac-gui-nav-test` skill
- Jetson hardware gotchas — `jetson-hardware-notes` skill
- Bringing up ANY physical robot (the portable lessons from this one) —
  `bringing-up-a-robot` skill, user-level (`~/.claude/skills/`), not in this repo
