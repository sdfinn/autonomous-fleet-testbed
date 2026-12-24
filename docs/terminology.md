# Terminology and the goal

The words used in autonomous-fleet-testbed (AFT). Use the full wording; do not shorten
it. American spelling. Agreed with Mike on 2026-11-22 for AFT and wayfarer together;
since 2026-12-22 the two projects are separate (they share what they learn, not a
brain and not mission numbers), and this page is AFT's own. Revised 2026-12-23 for
this project's own brain and the re-planned Release 2.

## The goal

1. **The robot boots up and loads everything it needs.**
2. **From then on it can carry out any number of missions,** and more of them as its
   skills grow.
3. **A mission is given in one of two ways:** as a mission script with all the details,
   or, preferred, as a request in plain English to the brain.

Two example requests:

- "Take a sweep of our house and give me a rating on how much cleaning up is needed."
- "Contact the Arduino Uno Q robot, have it take a 360-degree set of photos from where
  it is, and tell me whether a skunk is visible."

In both, the robot makes the judgment, not the person.

What that takes, in this project:

- **The body and the senses made trustworthy:** reflexes, state estimation,
  navigation, the detector, the skills on real hardware, and the measured limits of
  that hardware.
- **A brain built here** and small enough for the robot's own computer (a Jetson Orin
  Nano with 8 GB), with the code around it that checks every answer.
- **A simulator of the same rooms,** so that every mission runs in CI before it runs
  on the floor.

The product is the brain and the pipeline that tests it more than the hardware.
Wayfarer is a separate, simulator-only project; neither depends on the other.

## The terms

| Term | Meaning | Trained or hand-written | Makes decisions? |
|---|---|---|---|
| **Reflexes** | Safety behavior on the robot itself: the motor board stops when commands go silent; the wheels are held for an obstacle or a lost operator | Hand-written | Only stop or go |
| **State estimation** | "Where am I, and how am I moving?" The EKF blends wheel speeds and the gyro; AMCL compares the lidar scan with the map | Hand-written (standard packages) | No |
| **Navigation** | "How do I get to that pose?" Nav2's planner and controller | Hand-written (standard package) | Path and speed only |
| **Nav2's behavior tree** | The behavior tree inside Nav2: plan a path, follow it, try recoveries | Hand-written | Only how to reach one pose |
| **Detector** | Finds objects in every picture and outputs boxes with names | Trained (RF-DETR, on the Jetson's GPU) | No: it perceives |
| **Describer** | A small vision-language model (`moondream`, served by Ollama) that writes a sentence about one crop when asked. **Removed from the robot and from CI in Release 2** (Mike, 2026-12-23); never used in a real mission | Trained | No: it answers a question |
| **Skill** | One hard-coded ability the robot can be asked to perform: go to a place, search for an object, approach it, go around it, back away, go home, take a picture | Hand-written | Only how to do that one thing |
| **Plan** | Which skill comes next, and when | Written by a person today; chosen by the brain later | This is the deciding |
| **Mission logic** | The skills together with the plan. Today it takes one of two forms: a **mission script** or **the mission's behavior tree** | Hand-written | Yes, by rules someone wrote |
| **Mission script** | Mission logic as a fixed list of steps | Hand-written | Yes, in a fixed order |
| **The mission's behavior tree** | Mission logic as a behavior tree: checks and actions that can search, retry and give up. Wayfarer has one; **this project will not build one: the brain takes that place** (Mike, 2026-12-23) | Hand-written | Yes, by written rules |
| **Brain** | A small language model that makes decisions: it chooses the plan and makes judgments. Here: Llama 3.2 1B, trained by this project, served on the robot by llama.cpp's `llama-server` (`docs/brain-handover.md`) | Trained | Yes |
| **Scene** | What the brain is given for one decision, as JSON in words: the event, the room, the objects with their class and place, the house rules for that room, the battery | Written by code | No |
| **Scene builder** | The code between the sensors and the brain that turns detections, the map and the robot's status into a scene | Hand-written | No |
| **Order** | The brain's answer: one of a fixed list of words for that event, with what it is about and which rule it cites | Chosen by the brain | It is the decision |
| **Brain loop** | The code around the brain: fetch the rules for the room, build the scene, ask with a schema and limits, check the order, fall back to a safe default, log | Hand-written | Only the safe default |
| **Brain release** | Everything that decides the brain's answers, pinned together and tested as one: the network file, the system prompt, the schema, the engine build, the scene format. Named `brain-r2.0`, `brain-r2.1`, ... after the project release they are built in | | |

A **behavior tree** is the general technique: task logic written as a tree of small
checks and actions. It is hand-written, not trained. There can be two in one robot, at
different levels, which is why each is always named in full:

| | AFT | Wayfarer |
|---|---|---|
| Nav2's behavior tree | Yes | Yes |
| The mission's behavior tree | No, and none planned (a mission script today, the brain next) | Yes |

For the brain, two more distinctions:

- **Edge brain** (on the robot's own computer) and **mother-ship brain** (on a more
  capable computer, over a link).
- **Brain-assisted** (hand-written rules choose the plan and ask the brain only on
  named events, such as "unknown object" or "I am stuck"; the brain picks from a short
  fixed list of choices) and **brain-led** (the brain chooses the plan from a request
  in plain English).

## The missions (Mike, 2026-12-23)

Call a mission by its name wherever possible ("the Map and Return mission"). The
numbers are this project's own; wayfarer numbers its missions separately, so a note
passed between the projects must say whose mission it means. A mission keeps its
number for good. A release says which missions it delivers.

| Mission | Name | What the robot does | State |
|---|---|---|---|
| **Mission 1** | The doorway photo | Drives to the doorway, takes a picture, comes home | Done |
| **Mission 2** | Yellow and red balls | Drives toward the floor marker watching for balls: red, photo and stop; yellow, photo and home; no ball, photo of the marker and home. Judged in three parts: no ball, yellow, red | Done; the Release 1 floor run |
| **Mission 3** | **Map and Return** | Leaves the dock, maps rooms it has no map of, comes home | Release 2 |
| **Mission 4** | **Are the Rooms Tidy** | Goes through the mapped rooms and reports what breaks the house rules, by name, with a photo of each | Release 2 |
| Later | | For example an inventory of where the dog toys are in the whole house | Not numbered yet |

Say "Mission 2", never "Mission 2 day": "day" was this project's word for running the
three parts in one go, and it is dropped. The parts are "parts", not "legs".
Until 2026-12-23 the plan had "Mission 3" as wayfarer's green ball mission and
"Mission 4" and "Mission 5" as two tidy missions (presence only, then with names);
older notes use those numbers.

## Words to avoid

- **"Model" by itself.** The detector, the describer and the brain are all models. Say
  which one.
- **"Decision tree".** That is a machine-learning term for a trained classifier.
  Neither project has one.
- **"Behavior tree" or "the tree" by itself, and short forms such as "mission tree".**
  Say "the mission's behavior tree" or "Nav2's behavior tree".
- **"Brain" for mission logic.** Mission logic is hard-coded. A brain can decide
  something nobody wrote a rule for.
- **"Autonomous" without saying what.** Today: autonomous navigation with hard-coded
  mission logic and no brain in the loop.
- **"Retrain" without saying what.** The brain and the detector are trained
  separately. The rule lookup is plain code and never learns.

## How the layers stack

Bottom to top. Each layer relies on the ones under it, and a lower layer can always
refuse a higher one.

| Layer | Question it answers | How often |
|---|---|---|
| Reflexes | Must I stop right now? | Milliseconds |
| State estimation | Where am I, and how am I moving? | 10-50 times a second |
| Navigation, run by Nav2's behavior tree | How do I get to that pose? | 10-20 times a second |
| Perception: detector | What is in front of me? | About 10 times a second |
| Skills | How do I do this one thing? | While the skill runs |
| Plan | Which skill next? | On events |
| Scene builder | What do I tell the brain, in words? | On events |
| Brain | What should the plan be, and what do I make of what I found? | Rarely, in seconds |

## The rule that makes a brain installable

**Goals go down, events come up.**

- A higher layer sends a goal or a choice of skill. It never sends wheel speeds.
- A lower layer reports events upward: a goal was reached or failed, a hold started or
  ended, an object was detected, an object could not be named.
- **The lower layers do not care who sent the goal.** Navigation receives a pose the
  same way from a mission script or from the code that carries out the brain's orders.

The list itself, with milestones, is `docs/goals-and-events.md`.

## Why the brain does not replace the skills

- **Speed.** The brain on the robot takes about 0.6 s to answer, measured alone. A reaction to a
  ball has to happen within a fraction of a second.
- **Something has to carry out the decision.** "Go around the object" must become a
  series of goals, each waited for and each able to fail. That is a skill.
- **The brain will sometimes be wrong, slow or unavailable.** Hand-written rules are
  what the robot falls back on, and a lost link must not be fatal.

So the brain takes over the **plan**, not the skills.

| Stage | Who chooses the next skill | Where |
|---|---|---|
| Mission script | A person, in a fixed order | Missions 1 and 2 |
| Code-led with the brain watching | A written rule; the brain's order is logged beside it and not obeyed | The first form of each Release 2 mission |
| Brain-assisted | The rules, except on named events, where the brain picks from a short fixed list of orders | Release 2 |
| Brain-led | The brain, from a request in plain English | The goal; Release 3 at the earliest |

The brain learns from invented scenes whose right answers are computed by a written
policy, and later from scenes the robot really produced. A mission script stays useful
at every stage, because a repeatable mission is what tests and CI need.

## Where this project is going

The plan and its order are Release 2's (`docs/brain-handover.md` for the brain; the
release plan is kept in the internal planning docs). In short: the brain's plumbing
and self-test in CI; live SLAM from a dock beside the desktop; the Map and Return
mission, led by a code rule first and by the brain after a first retrain; a trained
detector; the scene builder; the Are the Rooms Tidy mission; then the same two
missions in rooms nothing was trained on.

## Still to settle

- **The list of goals (down) and events (up)** in `docs/goals-and-events.md` was a
  draft written for an install of wayfarer's mission logic here. Its milestones were
  redefined on 2026-12-23; its rows still need a pass once the scene builder's
  contract page exists.
- **The scene has no contract page yet,** and neither has the detection message.
