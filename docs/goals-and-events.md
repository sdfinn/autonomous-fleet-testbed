# Goals down, events up: the list (DRAFT)

**Status: revised 2026-12-23.** Written on 2026-11-22 as a draft for installing
wayfarer's mission's behavior tree and brain on this robot. That install is no longer
planned: this project builds its own brain, and the two projects are separate (Mike,
2026-12-22 and 2026-12-23). The list of goals and events is still the right idea, with
the brain loop and the code that carries out its orders as the thing on top. The
milestones below were redefined; the "Wayfarer" columns are kept as a record of what
the simulator project had on 2026-11-22. Words are used as defined in
`docs/terminology.md`.

## What this page is for

The goal (`docs/terminology.md`): the robot boots, loads everything, and can then
carry out any mission, given as a mission script or as a request in plain English to
the brain. That needs lower layers that do not care who gives the orders, which only
works if there is one agreed list of:

- **Goals:** what mission logic (a mission script, the mission's behavior tree, or
  later a brain) may ask the lower layers to do, including which skill to run. Never
  wheel speeds.
- **Events:** what the lower layers report upward.

Whatever sits on top uses this list and nothing else: a mission script today, and in
Release 2 the code that carries out the brain's orders. The scene builder reads the
events; the brain never sees a topic.

## Milestones

The "Needed by" column in the tables uses these.

| | Milestone | State |
|---|---|---|
| **M1** | RF-DETR is the detector on the robot, under the mission script | Done (Release 1) |
| **M2** | Load before go: everything is loaded and warmed before the mission starts, with a "ready" check. Was "the describer inside a real run"; the describer is removed, and the brain (`llama-server` and its quick self-test) takes that place | Release 2, item 1 |
| **M3** | An object the detector cannot name reaches the brain as "unidentified" and the brain orders a closer look or flags it. Was "the crop goes to the describer" | Release 2, the scene builder |
| **M4** | The moves and events the brain's orders need exist on the real robot: back up, turn, "stuck", battery, holds that something listens to. Was "wayfarer's mission's behavior tree runs here" | Partly done (back up ran on the floor 2026-12-23); the rest in Release 2 |
| **M5** | The brain is asked on named events (exploring, inspecting, stuck) and its order is carried out: in the simulator first, then on the robot | Release 2: the Map and Return mission, then the Are the Rooms Tidy mission |
| **M6** | A mission given in plain English: the brain turns the request into a plan and makes the final judgment | Release 3 at the earliest |

## Goals (down)

| Goal | What it asks for | How it is carried today | AFT (real robot) | Wayfarer (simulator) | Needed by |
|---|---|---|---|---|---|
| Go to a pose | Drive to x, y and heading on the map | Nav2 action `NavigateToPose` | Yes | Yes | Now |
| Cancel the current goal | Stop driving toward it | Cancel on the same action | Yes | Yes | Now |
| Take a picture | Save the current camera frame with a tag | Inside the mission process | Yes | Yes | Now |
| Clear the costmaps | Forget remembered obstacles | Nav2 service `ClearEntireCostmap` | Yes | Yes | Now |
| Turn on the spot by an angle | Rotate without driving | Nav2 action `Spin` | Enabled since 2026-11-23 (recoveries merged); not yet confirmed by eye on the floor | Yes | **M4** |
| Drive straight a distance | Short forward move without a plan | Nav2 action `DriveOnHeading` | **Not proven** (same Nav2 component as `Spin`) | Yes | **M4** |
| Back up a distance | Short reverse move | Nav2 action `BackUp` | Yes as a recovery (seen on the floor 2026-12-23); not yet as a goal mission logic sends | Yes | **M4** |
| Mark an obstacle the lidar cannot see | Tell navigation "something is at this spot" | A topic published by the mission process | No | Yes | M4 |
| Ask the describer about a crop | "Describe this image." with a time limit | Not built; the describer is removed (2026-12-23) | No | No | Dropped |
| Ask the brain for a decision | A named event, a scene, a short list of allowed orders | Built outside the robot (the brain loop, `docs/brain-handover.md`); not yet connected to events | No | No | M5 |
| Load and report ready | Load and warm everything, then say "ready" or say what is missing | Partly (`robot_boot.sh` checks IMU, battery, drivers) | Partly | No | M2 |
| Run a named skill | "Search for an object", "approach it", "go around it", "go home" | Inside the mission's behavior tree; not callable by name from outside | No | Yes, as parts of its mission's behavior tree | M4 (on the robot), M5 (by name) |
| Carry out a mission given in plain English | The request, turned into a plan of skills | Not built | No | No | M6 |
| Ask another robot to do something | A goal sent to a second robot, its events returned | Not built | No | No | After M6 |

## Events (up)

| Event | What it tells mission logic | How it is carried today | AFT (real robot) | Wayfarer (simulator) | Needed by |
|---|---|---|---|---|---|
| Pose | Where the robot believes it is | TF and AMCL | Yes | Yes | Now |
| Goal result | Reached, rejected, or timed out | Action result; reasons `goal_rejected`, `nav_timeout` | Yes | Yes | Now |
| Detections | Boxes with a name, a score and a distance | `/robot_001/detections` (`vision_msgs/Detection2DArray`) | Yes: names `yellow_ball`, `red_ball` only | Yes; its mission's behavior tree reads a `color` field | Now; changes at M1 |
| Detection with a real name and confidence | Any class the detector knows, with its score | Same topic | No | No | M1 |
| Unknown object | Something is there and no trustworthy name covers it | Not built. A detector never reports this by itself | No | No | M3 |
| Describer answer | A sentence, or "no answer" (timeout, empty, useless) | Not built; the describer is removed | No | No | Dropped |
| Free space around the robot | Clearance in a direction, whether a corridor is clear | Read from the lidar scan | The scan exists; the helper functions do not | Yes | M4 |
| Obstacle hold started / ended | The reflex is holding the wheels for something in the path | `/robot_001/obstacle_hold` (true/false) | Yes, but **nothing above the reflex listens** | No | **M4** |
| Operator hold started / ended | The reflex is holding the wheels because the operator's link went quiet | `/robot_001/operator_hold` (true/false) | Yes, but nothing above the reflex listens | No | M4 |
| Stuck | A hold has not ended, or no progress, for too long | Not built (only Nav2's timeout, 60-74 s) | No | No | M4 |
| Wheel slip | The wheels turn and the robot does not move | `/robot_001/slip/status` | Yes, observe-only | No | M4 or later |
| Battery | Pack voltage; too low to start or continue | `/robot_001/battery_voltage` | Yes | No | M4 |
| Sensor unhealthy | A sensor is streaming but dead (frozen IMU), or no camera frame | The driver refuses motion; no event is sent upward. `no_camera_frame` ends the mission | Partly | No | M4 |
| Link to the mother ship lost / restored | Whether a remote computer can be reached | Not built (the operator watch is the nearest thing) | No | No | M5 |
| Ready / not ready | The result of the load phase, with what is missing | Not built as an event | No | No | M2 |
| Skill result | A named skill finished, failed, or gave up, with a reason | Inside the mission's behavior tree and its decision log | No | Yes | M4 |
| Findings | What was found and where (an object, its name or description, its place on the map, a photo) | Photos are saved; nothing is placed on the map | No | No | M6 |

## What the draft showed, and where each point stands (2026-12-23)

1. **Turning, short drives and backing up failed on the real robot** ("Pose Goes Off
   Grid"). Since 2026-11-23 Nav2's behavior tree here has recoveries again, and
   backing up was seen on the floor on 2026-12-23. Still to show: a turn and a short
   drive sent as goals by mission logic.
2. **The reflexes report nothing upward that anyone hears.** Still true. The holds are
   published as topics and nothing above listens; a hold that never ends has no
   "stuck" event. The brain's "stuck" event needs exactly this.
3. **The detection message changed** (real names and confidence since RF-DETR).
   `nav_fleet/detection.py` is the one reader. It still has no contract page.

## Open questions (this project's own now)

- Which events does the scene builder need that are not in the table (frontiers for
  the Map and Return mission; the room the robot is in; zones)?
- For each event marked "nothing listens": does the code above receive it as a
  message, or ask for it when it wants it?
- The kinds of a detection (known, unknown, hazard) and how "unidentified" is decided.
