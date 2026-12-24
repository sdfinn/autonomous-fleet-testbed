# The brain: what this project inherits from the slm project

Written 2026-12-23 from a full read of Mike's small-language-model study project
(`~/slm`, outside this repo, read-only for this project). That project worked through
the book *Domain-Specific Small Language Models* and ended in a set of notebooks that
train, shrink, test and package a brain "loosely based on what we need". It is close
to closing; **this project takes over building, serving, testing and retraining the
brain** (Mike, 2026-12-22/23). This page is this project's own digest: what exists,
what was measured, what was decided, what must not be learned twice, and what is
still to build here. Nothing from `~/slm` has been copied into this repo (Mike: keep
the slm code local for now).

Vocabulary used there and its match here (to be merged into `docs/terminology.md`):
"rover" = the robot; "order" = one answer of the brain; "scene" = the brain's input;
"world summary" (design document) = "scene builder" (later files) = the code between
the sensors and the brain; "brain loop" = the plain program that calls the brain;
"inspector" = the invented house-tidiness task the brain was trained on; "executive" =
an always-awake node that checks orders and keeps the reflexes (today
`mission_runner`, started per mission).

## 1. In one paragraph

Llama 3.2 1B Instruct, LoRA-trained, merged, converted to GGUF and shrunk to 4 bits
(`Q4_K_M`, a 0.75 GB file), served by llama.cpp's `llama-server` (build b12870) on
127.0.0.1. It receives one **scene** as JSON (event, room, the objects the detector
reported, the room's rules, battery) and answers one **order** as JSON (order, target,
cited rule, reason), forced into a JSON schema. A plain-Python **brain loop** fetches
the rules by room from SQLite, builds the scene, asks with a token and a time limit,
checks the order, applies a safe default if nothing usable came back, and runs a code
check. Measured on the Jetson with the robot's own software STOPPED: about 0.6 s a
decision, 0.55 to 0.7 GB of memory, every answer identical to the PC's.

## 2. Where things are (all under `~/slm`)

| What | Where |
|---|---|
| Start file of the hand-over | `work/robot_summary/START_HERE_FLEET_PROJECT.md` |
| Everything measured, section by section | `work/robot_summary/FINDINGS_FOR_FLEET_PROJECT.md` (section 8: robot-side work, 30 items) |
| The design document (release 1 in ten stages, future releases) | `robot_model_and_ci_cd.md` |
| The program around the brain | `work/robot_summary/brain_loop/brain_loop.py` (about 300 lines, standard library only), `selftest.py` |
| The release | `work/robot_summary/release_package/brain-r1/` (model, `system_prompt_v2.txt`, `config.json`, `house.db`, self-test events with right and recorded answers, `MANIFEST.json` with a checksum per file); `brain-r2-candidate/` is the brain with memory |
| Contract, policy, checker, generators, recipes, training chain | `work/robot_summary/inspector/` (`contract.py`, `rules.py`, `checker.py`, `codecheck.py`, `scenes.py`, `faults.py`, `labels.py`, `hard.py`, `recipes.py`, `train.py`, `shrink.py`, `pipeline.py`, `package.py`); 75 tests in `tests/`, no GPU needed |
| Lessons per chapter and per notebook | `NOTES.md` |
| Two unattended sessions, step by step | `work/robot_summary/OVERNIGHT_2026-12-22.md`, `WHILE_OUT_2026-12-23.md` |
| On the Jetson | `~/slm-test/` (llama.cpp b12870 built there, model files, packages; about 13 GB). Made so tests did not touch the robot's software; may be deleted, copied or moved when the brain is installed |

## 3. The contract (scene format 2)

- **Events and their orders.** `inspecting`: continue, record_finding, look_closer,
  flag, return_home, stop_here. `stuck`: wait, retry, skip, replan, return_home,
  stop_here. Only the event's own orders can be written at all (schema).
- **An order:** `{"order", "target", "cites", "reason"}`; `target` and `cites` are
  limited by the schema to ids present in the scene; `reason` at most 120 characters;
  token limit 96.
- **A scene:** `format`, `event`, `room` (`id`, `type`), `battery` (ok / low /
  critical), `objects[]` each with `id`, `class`, `kind` (known / hazard / unknown),
  `confidence` (high / low), `where`, `looked_closer`; `rules[]` (`id`, `text`) placed
  after the objects. A stuck scene needs `blocked_by`, `failures_here`,
  `rooms_unreachable`, `plan_remaining`. Format 3 adds `memory`.
- **`where` values:** doorway, walkway, floor, on_furniture, shoe_rack,
  laundry_basket, toy_basket, unknown.
- **`contract.validate_scene` is the acceptance test for this project's scene builder.**
- **The policy the brain was trained on** (`inspector/rules.py`, also spelled out in
  the system prompt): battery first (critical: stop_here; low: return_home); then a
  rule broken (kind matches and place matches: record_finding citing the rule); then
  an unidentified or low-confidence object (look_closer, or flag once looked at); then
  an object of a kind a rule names whose place is unknown (same); else continue. Stuck:
  two or more rooms unreachable: replan; two or more failures here: skip; blocked by a
  person or dog: wait; else retry.
- The design document's wider contract (not built): a room-level **plan** as a second
  kind of answer, and more orders (`go_to`, `take_picture`, `write_summary`, `refuse`;
  reserved: `look_up`, `alert`, `explore`, `label_room`, `ask_person`).

## 4. What was measured

| | Result |
|---|---|
| Release 1 brain (`e-open`, seed 2) | standard test 510 of 510; rule book 254 of 264; hard test 149 of 150 with the code check (141 without); no false finding on four tests |
| Stock Llama 3.2 1B, same tests | 43 of 510: it answered `continue` to everything. Valid JSON every time |
| Jetson, brain alone | 0.61 to 0.63 s median, 1.2 s slowest; 819 prompt tokens/s, 60 answer tokens/s; load 2.1 s; 549 to 712 MB; 5.2 to 5.3 GB still available |
| PC against Jetson | identical order, target and cited rule on every scene (same llama.cpp build) |
| Shrinking | 8-bit gives the 16-bit answers exactly; 4-bit differs on 4 of 510 scenes. Free for this network |
| Other networks on the Jetson | Qwen 3.5 2B 1.0 s, 1.3 GB; Llama 3.2 3B 1.4 s, 2.1 GB; Gemma 4 E2B 1.7 to 2.1 s, 3.0 to 3.4 GB (one stall past 120 s, one answer of 31 s) |
| Self-test | full: 924 events, about ten minutes on the Jetson; `--quick`: every tenth event, 7 s on the PC, about a minute expected on the Jetson (not yet run there) |
| Heat | twenty minutes of continuous decisions raised a cooling alert on the Jetson |

On heat (Mike, 2026-12-23): a mission will never have long stretches of solid brain
activity, and the robot may not stay up for 30 minutes on its pack anyway. So no
separate heat test: the temperature is simply read during the first real runs with
everything loaded (the detector runs on the GPU the whole time; the brain only at
events).

**Never measured:** anything with the robot's software running. The brain's seconds
per decision and memory beside the detector, the Nav2 container and the recorders, and
the detector's rate while the brain answers, are this project's first measurement.

## 5. How the brain was made (the recipe to rebuild as scripts)

1. Scenes and right answers are written by code (`scenes.py` with `rules.py` as the
   answer key); recipe `e-open`: 2,280 examples from 40 invented houses, 31% findings,
   near misses, an eighth of the examples with a detector fault, 48 object classes,
   rules about kinds the prompt does not list.
2. LoRA (rank 16, 3 epochs, learning rate 2e-4, batch 4) on the full-precision
   network, 16-bit. About 15 minutes with scoring on the RTX 5080; about 15 GB of GPU
   memory as `train.py` is written.
3. Merge the adapter, convert to GGUF with llama.cpp's script, `llama-quantize` to
   `Q4_K_M`. The stock network goes through the same steps, so "before" and "after"
   differ only by training.
4. Score on four test sets (standard, faulty, today's labels, hard) through
   `llama-server` at temperature 0, by kind of scene.
5. Train three seeds, choose by a written rule (`pipeline.rank`), record the seed.
6. Package with a manifest; record the answers; the self-test compares against them.

Versions that worked together: Python 3.12, torch 2.11.0+cu128, transformers 5.24,
peft 0.22, llama.cpp b12870 on both machines.

## 6. Lessons that must not be learned twice

**About the brain as a release**
- A brain is a package, not a file: network file, system prompt, schema and limits,
  engine build and options, scene format, rule fetch, checker, code check. Change any
  one and answers change without an error.
- The engine is part of the result: one file gave different decisions on three
  engines. An engine upgrade passes the same test as a new network.
- Two kinds of test answer: the RIGHT answers (how good is it) and the RECORDED answers
  (is it still the same brain). CI gates on the second.
- A network file's chat template can drop the system message without any error. Keep a
  test that proves the instructions reach the brain.
- Forced JSON guarantees the shape, not the sense. A token limit below the longest
  valid order cuts answers in half; a parse failure must lead to the safe default.
- Every call needs a token limit and a time limit. A reply can stall for minutes.
- `llama-server` returns a `timings` block with every reply and reuses the fixed start
  of a prompt: fixed text first, the changing scene last.
- "Thinking off" is not one switch for every network (Gemma 4 needs
  `--reasoning-budget 0` with a schema).

**About training**
- Training is not repeatable: the same recipe and seed gave 86 and 71 of 90; about one
  training in three is clearly worse. Never judge a change from one run.
- The training loss shows none of this. A held-back probe in the validation set (words
  and a rule wording used nowhere else) told good trainings from narrow ones.
- The share and variety of examples is the lever, not the amount: findings must be
  about a third of the examples; many houses; many words per kind.
- Every lesson needs its "nothing is wrong" half, or the brain learns to flag.
- 16-bit LoRA, not 4-bit, on a 1B network.
- A brain trained on few words learns the words: the first skeleton recipe recognized
  0 of 11 class names it had not seen. The release brain (`e-open`, seed 2) got 11 of
  11 (its two sister trainings 10 of 11), so a new detector class is NOT by itself a
  reason to retrain: score the brain on the detector's real class names first, about
  two minutes (corrected 2026-12-23 after the slm project pointed out the stale line).
  Still weak: an unseen word at `where: unknown` (section 12).
- Unsolved: a rule about a thing training always showed as harmless (books, bags) is
  ignored. More "reasoning" text did not help; the data fix caused false findings; the
  code check covers rules that name the thing outright.
- A small brain's written reason is not a reliable account of how it decided. Do not
  show it to the owner as an explanation.
- Memory of earlier visits must be trained; given always, never asked for.

**About scoring**
- Read scores by kind of scene and count missed findings on their own: a brain that
  never reported anything scored 87%.
- The order checker caught no wrong decision in any test. It stops impossible orders;
  only a scored test set finds wrong ones.
- A faulty scene has two right answers: what the brain should say given what it was
  shown, and what was really there. The first scores the brain; the second scores
  brain and detector together.
- General leaderboards did not predict this task; newer beat bigger; one prompt
  wording does not rank networks.

**About the robot around the brain**
- The detector limits the system more than the brain does: with today's 80 pretrained
  labels only 6 of 60 invented violations can be reported at all.
- Rules are fetched by room (69 of 69 needed rules delivered); ranking by words or by
  meaning missed 14 to 20; the whole rule book in the prompt fails. No embedding
  network on the robot.
- A refused scene or order must never cause a resend loop: fixed safe action, count
  refusals, end the mission after about three in a row.

## 7. Decisions (Mike)

- The goal is autonomy and the pipeline that supports it; "a script could do this" is
  a baseline and a safe default, never a veto (2026-12-01, repeated 2026-12-23).
- Llama 3.2 1B is the base, chosen after many tests (fastest, least memory, accurate).
  The repo stays public; the network file stays private on the PC's or Jetson's disk.
- Networks of Chinese origin are acceptable when fully offline.
- The engine is llama.cpp's server, directly on the Jetson, outside the Nav2 container.
- The brain trains on the PC, never on the robot. No Wi-Fi once a mission starts.
- Rules by room from SQLite. Release 1 has no memory of earlier visits.
- The answer format stays order, target, cites, reason.
- New detector classes first: `shoe` and one `dog_toy`.
- `look_closer` = a second picture with the other camera, analyzed again (his idea;
  the mast camera has no detector today, so the first version may be "drive nearer").
- The robot stands still while the brain thinks: kept for now, to be dropped quickly
  once the robot is cruising.
- Which mission the brain serves first is revisited after the hand-over.
- Not decided: the brain log-only beside a code baseline at first (the design
  document's first rung, "shadow").

## 8. What this project has to build, in order

1. The owed floor run and `r1-complete` (unchanged; none of this comes before it).
2. **The measurement with everything running:** the quick self-test beside the
   detector, the Nav2 container and the recorders; memory, seconds, detector rate,
   temperature.
3. The whole-house map; rooms as areas on it; viewpoints.
4. Zones on the map (doorway, walkway, the allowed places).
5. Detector classes the rules are about (`shoe`, `dog_toy`): pictures from the robot's
   own camera, labeling, a fine-tune. No detector training set-up exists.
6. **The scene builder:** detections over several frames into one object, a map
   position, a zone word with "unknown" when it cannot be trusted, bands for confidence
   and battery, failure counts; valid by `validate_scene`. Simulator first, scored
   against Gazebo's true positions.
7. Real scenes recorded and compared with the invented ones. How far the training
   transfers is decided here.
8. The two ends of the brain loop connected to ROS: events in, orders out; the safe
   default; a skill for every order (`look_closer`, wait, retry, skip and replan have
   nothing behind them today).
9. `llama-server` as a provisioned, pinned step on the Jetson, started by
   `robot_boot.sh` with a readiness check; the self-test in CI (quick on every push,
   full when a package changes).
10. The real house's rules in the `rules` table.
11. The recipe as scripts in its own environment (never in the arm64 image); retrain on
    scenes shaped like the robot's; three seeds; the new package's self-test becomes
    its regression test.
12. A log of every scene, order, verdict and timing from the first run on: the replay
    test and the later training data.

## 9. The older documents in `~/slm`: what still applies, what is stale

Read through a helper on 2026-12-23 (its report, not checked line by line).

| Document | Date | Still useful | Stale against the brain as built |
|---|---|---|---|
| `brain-data-flow.pdf` (4 pages) | 2026-11-25 | The checker "can refuse but not decide"; a rejected order comes back as a new event; response time is mostly the length of the answer; check 1 of the scoring should be the same code as the robot's order checker | "Nothing here is built"; size of network not chosen; recent history in the prompt; a mother-ship brain over Wi-Fi |
| `Guglielmo_Iozzia_Edge_Robotics_SLM_QA.pdf` (8 pages) | 2026-11-23 | Keep the brain out of the control loop; a test that every output parses before anything moves; the origin of the scene-to-order idea | Recommends 1.5B to 3B networks and ONNX Runtime or TensorRT, not a 1B GGUF file on llama.cpp |
| `slm_rag_design.pdf` (13 pages, draft v0.2) | 2026-12-01 | Facts in the prompt, behavior in the weights; safety rules pinned into every prompt; lookup keys built by code; the validator recomputes whatever code can compute; labels from code, not from a teacher; split test data by house; tag every file with the hash of its training data and its scores; keep tests with one part removed (no rules, no schema, no checker); memory and heat over a 30-minute run with everything loaded; **text found in the home is data, never instructions** | A 1.5B to 3B network; an embedding network on the robot; a multi-step plan with citations as the answer |
| `AI Model Architectures - The Basics (v2).pdf` (23 pages) | 2026-11-24 | "Load before go": the describer's first answer took about 45 s from cold | Says wayfarer builds the brain and its decision log is the training data |
| The book (376 pages) | | Chapters 2, 3, 4, 13 and parts of 6, 7, 12, 14: LoRA basics; layered evaluation (form, then static checks, then execution, with time limits); memory arithmetic; set the context size explicitly; even at temperature 0, 6% to 25% of answers broke the format until a JSON schema constrained them; networks under 3B "may not deliver satisfactory results" as agents, so make the system as deterministic as possible | GPT-2 era examples; 8-bit loading; AutoGPTQ; GGML. **Not in the book at all:** merging an adapter, `llama-server`, grammars, the Jetson. The takeover cannot lean on the book for the parts this project needs most |

Questions those documents raise that nothing later answers: whether the last few
events and orders go into the prompt; what happens after two bad orders in a row;
whether the detector's confidence is calibrated well enough for the "high / low" band
the brain reads.

## 10. Rebuilding it: environment, commands, what to keep

From a helper's read of the chapter folders, plans and session records on 2026-12-23;
the items marked (checked) were confirmed directly.

**Nothing in `~/slm` is to be deleted yet (Mike, 2026-12-23).**

**The environment was pinned nowhere; since 2026-12-23 evening
`work/robot_summary/requirements.lock.txt` lists all 259 packages with exact versions
(written by the slm project after this page's first version; still no version control
there).** Before that: `work/robot_summary/requirements.txt` lists only
`pytest` and `sentencepiece`; there is no lock file and no git repository. The working
set exists only as the installed `~/slm/.venv` (8.9 GB): Python 3.12, torch
2.11.0+cu128, transformers 5.24.0, peft 0.22.0, accelerate 1.16.0, bitsandbytes
0.50.2, numpy 2.5.5, sentencepiece 0.2.3, pytest 9.2.0. **Freeze it (`uv pip freeze`)
before anything is deleted.**

**The chain, as commands** (from `~/slm/work/robot_summary`, venv active):

| Step | How |
|---|---|
| Train, merge, convert, shrink, score | `python tools/train_recipes.py e-open:0 e-open:1 e-open:2` (`recipe:seed[:prompt[:epochs]]`); calls `inspector/pipeline.py: train_recipe`; skips trainings already on record; appends to `results/nb05_runs.jsonl` |
| Training settings | base `meta-llama/Llama-3.2-1B-Instruct` from the Hugging Face cache (gated); bfloat16 LoRA, rank 16, alpha 32, dropout 0.05, all linear layers, AdamW at a constant 2e-4, batch 4, 3 epochs, loss on the answer only |
| Merge | `train.merge`, on the processor; copies `chat_template.jinja` into the merged folder |
| Convert | `tools/llama.cpp-b12870/convert_hf_to_gguf.py <dir> --outfile x --outtype f16` (needs `sentencepiece` installed even for Llama; `gguf` comes from `PYTHONPATH=<source>/gguf-py`) |
| Shrink | `work/ch12/llama-b12870/llama-quantize <f16 file> <out> Q4_K_M` |
| Serve | `llama-server -m <file> -ngl 99 -c 2048 --host 127.0.0.1 --port 8089 --reasoning off`; requests to `/v1/chat/completions`, temperature 0, `max_tokens` 96, `response_format` json_schema |
| Choose | `pipeline.rank` over three seeds |
| Package | notebook 10 (`tools/build_nb10.py`, `inspector/package.py`) |

Time: 13 to 14 minutes of training for 2,280 examples, about 16 with scoring. GPU
memory: 10 to 15 GB reserved while training (5.3 to 6.7 GB really used); serving 1,204
MiB at context 2,048. Notebooks 01 to 10 are GENERATED: edit `tools/build_nbNN.py`, not
the `.ipynb`.

**Traps**
- `inspector/engine.py` and `shrink.py` reach outside their folder to
  `../ch12/llama-b12870` (the PC's engine and `llama-quantize`). Moving
  `robot_summary` alone breaks them. The PC engine also needs `LD_LIBRARY_PATH` set to
  the venv's CUDA libraries (`engine.llama_env`); there is no system CUDA toolkit.
- ROS 2 on `PYTHONPATH` crashes pytest 9 through its plugins; `pytest.ini` there blocks
  them by name. The same will happen inside this repo.
- The ready-made CUDA wheels of `llama-cpp-python` die with "Illegal instruction" on
  this workstation's processor. Use `llama-server`, as the brain loop does.
- Batch scoring with padding silently changes results: score one scene at a time.
- Test the scorer on known-right and deliberately wrong answers first.
- Engines fall back to the processor without saying so: log the device at start-up.
- Never call the brain with an empty scene or empty rules: it invents an answer.

**The Jetson's llama.cpp build (checked 2026-12-23, `~/slm-test/build/CMakeCache.txt`):**
b12870 from source, `CMAKE_BUILD_TYPE=Release`, `GGML_CUDA=ON`, `GGML_NATIVE=ON`,
shared libraries on, compiler `/usr/local/cuda/bin/nvcc` (CUDA 13.2); about 50 minutes
to compile. The command that gives those settings (the slm start file, section 9):
`cmake -S llama.cpp-b12870 -B build -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DLLAMA_CURL=OFF`
then `cmake --build build -j`. Because of `GGML_NATIVE` the build belongs to that
processor: it is built on the Jetson, not copied to it. `~/slm-test` is
17 GB.

**Self-tests on the Jetson (checked, `results/jetson_selftest_*.json`):**
- `brain-r1`: **PASS**, 924 of 924 answers as recorded, 15 files checked, load 2.1 s,
  median 0.53 to 0.63 s, slowest 0.87 s. Quick mode also run there: PASS, 93 of 93.
- `brain-r2-candidate` (the brain with memory): **FAIL, twice, on the same scene.**
  1,319 of 1,320 as recorded: scene `retr-00144` gives the same order and target and
  cites rule `H#2` where the PC recorded `H#4`. So "identical to the PC" holds for
  release 1 and does not hold for the candidate.
  **Cause, measured by the slm project** (`tools/probe_one_event.py`, which asks the
  server for the probability of each token the brain wrote): at the digit of the cited
  rule the brain was nearly undecided. PC: `H#4` (dishes, correct) 0.438 against `H#2`
  (clothes) 0.409. Jetson: 0.388 against 0.457. A shift of about 0.05 between the two
  machines' arithmetic swapped them; every other token was above 0.87 on both. The
  Jetson is not at fault: the memory brain is unsure whether a mug is "dishes" or
  "clothes", a training weakness.
- **Two rules for CI that follow.** (1) The recorded answers that gate the Jetson
  stage are recorded ON the Jetson. (2) An extra gate: count the answers whose deciding
  token wins by less than about 0.1; those are the answers not to rely on from one
  machine to the next, and a rising count is a warning about a new training.

**Unexplained on the Jetson:** memory "used" at rest reads 1.7 GB after the tests
against 0.8 GB before them, with no test process left running (seen again 2026-12-23:
5.8 GB available against 6.8 GB the day before). This moves the baseline of the memory
estimate in `docs/sessions/2026-12-22.md`; a restart before the measurement in section
8 item 2 would settle which is the true idle figure.

**Stale or misleading in `~/slm`:** `PLAN.md` and `README.md` (old counts, "08 to 10
planned"); the three `BUILD_PLAN_*.md` files (superseded by the code); notebooks 04 and
05 without the `_run1` suffix have no outputs; `CHANGES_FOR_DETAILED_NOTEBOOKS.md` (46
items) was never reviewed item by item, and two of its items are still open: constant
learning rate with no warm-up or clipping and no test of determinism, and a leaner
training loop.

**What must be kept to rebuild a release** (of 55 GB): `work/robot_summary/inspector/`,
`brain_loop/`, `tools/` (with the llama.cpp b12870 source, 204 MB), `tests/`, `data/`
(84 MB), `results/` (57 MB), `release_package/brain-r1` and `brain-r2-candidate`,
`models/batch1` entries `e-open` seed 2, `h-memory@v3` seed 1, `release/`,
`chosen.json`, `models/batch2`; `work/ch12/llama-b12870` (278 MB); the frozen list of
the venv; and the Llama 3.2 1B base in the Hugging Face cache (2.4 GB). Disposable:
`models/skeleton` (22 GB), `models/thin` (8.5 GB), `models/exp_findings`,
`release_package/_cold_check`, the chapter folders' network files.

## 11. Open, parked or unknown

- Every scene so far is invented. No real detection has been through the brain.
- Memory lines have no expiry or review rule.
- The books-and-bags gap (section 6) is parked with a code check in place.
- Stock scores differ between our own 4-bit conversions and third-party files, in both
  directions; cause not found.
- Training larger networks needs a leaner loop (out of memory on 16 GB for the 4B ones).
- One GPU driver stall (Xid 8) killed one training of thirteen: unattended training
  should run each training as its own process and retry.
- Llama 3.2 comes under Meta's community license, not an open source one: its terms
  apply if the file is ever given to anyone.
- `docs/terminology.md` (brain "served by Ollama") and `docs/goals-and-events.md`
  (M4 to M6 install wayfarer's brain here) predate all of this.

## 12. What the ten saved notebooks add (`0x_run1.ipynb`, read 2026-12-23)

The notebooks are Mike's own runs with outputs. Most of their numbers are already in
sections 4 to 6. What they add, with the notebook to open for the evidence:

**The system prompt is part of the weights now (06, section 5).** The trained brain
with the two-sentence prompt instead of the full policy: 279 of 510 (from 496), 13 of
60 findings, the checker refuses 75 answers. The 1,720 characters of
`system_prompt_v2.txt` cannot be shortened or reworded to save time without a
retrain. Since `llama-server` keeps the fixed start of the prompt, the long prompt
costs start-up time only: per decision the Jetson reads the scene (about 110 tokens).

**Time per decision is the answer's length (07, sections 2 and 8).** Estimate that
matched the Jetson's reading: `scene tokens / 839 + answer tokens / 62` seconds.
Writing dominates: 18 answer tokens = 0.48 s, 31 = 0.69 s, 52 to 186 = 1.0 to 3.2 s.
Dropping the `reason` field saves 0.2 s and cost nothing in accuracy on its best
seed, but its three seeds spread wider (435 to 510). Kept: `reason`.

**Writing the checks before the order did not help (07, sections 5 to 7).** Three
trainings: 455 to 507 on the standard test, books and bags 0 of 12 on every seed,
and in 5 to 42 scenes per test the order was right while the written checks were
wrong: the checks are not what decides. With section 6's "written reason is not an account",
this closes "make it reason first" for a 1B network. A fix has to be in the data.

**What the order checker is for (01, section 6; 06, section 6).** For the stock
network the schema took parsing from 111 to 510 of 510 and the checker still refused
292 (a target on `continue`). For the trained brain the checker refused 0 of 510 and
the stricter schema (ids limited to the scene) changed no answer. So both are
guards against a broken or wrong brain file, not accuracy tools. Keep both: they are
what makes a bad release fail loudly.

**How much the detector and the scene builder cost, in numbers (02, sections 6, 7).**
Of 60 invented violations, the four faults applied to the scenes hid 44 from any
brain (wrong class, missed object and wrong zone each turn `record_finding` into
`continue` or `look_closer`). With today's 80 labels, 54 of 60 become
`look_closer` on an unidentified object. These two numbers are the size of the
scene builder's and the detector's share of the job. The fleet project's
measurement plan should report the same two scores: brain score (right for the
scene shown) and system score (right for what was really there).

**Shrinking is free down to 5 bits; 4-bit moves a few answers both ways (06, 3-4).**
8-bit: 0 answers differ from 16-bit. 5-bit: 1. 4-bit: 4 (3 better, 1 worse) on the
standard test and 3 fewer hard-test findings in that run. If a later brain sits on
near-ties (the `brain-r2-candidate` case), `Q5_K_M` (0.85 GB, 100 MB more GPU
memory) is the cheap thing to try before retraining.

**Rule fetch (08).** By room: 69 of 69 needed rules, 7.8 rules per scene, none from
another room. The brain's own embeddings rank worse than the 88 MB embedding
network (49 against 55 of 69 at k = 5), so "use the brain to embed" is no shortcut.
A vector database index found only 32 of 250 true nearest rows at 20,000 rows;
below that size plain SQLite is exact and fast enough. Training on rule-book scenes
(`f-open`) made one seed much better at `by_room` (66 of 69 findings) and cost up
to 6 false findings on the old tests: not adopted. A brain shown all 40 rows cites
the right object under another room's rule (51 of 72 mistakes): the fetch by room
is an accuracy measure, not only a speed one. The release brain's 10 rule-book
misses under the fetch by room are all missed violations (59 of 69 found; 63 with
only the rules that matter shown, so four are lost to distraction by five to nine
rules). The trained `f-open` seed 1 instead missed `look_closer` on a rule-named
thing at `where: unknown` when the word was never trained (`tug_rope`, `charger`):
7 of its 10 misses, and the first chosen training (06) made the same mistake with
`extension_cord`. The scene builder will produce `where: unknown` often, so this
kind needs real examples, with the detector's real class names, in the first
retrain.

**Memory (09).** A paragraph in the prompt with no training made things worse (279
of 396 against 306 with memory left out). Trained (`h-memory`): 90 of 90 where
memory decides and 86 to 89 of 90 look-alikes on the two good seeds; seed 0 made 46
false findings on the old tests. "Ask" costs 1.44 to 1.55 calls per decision (about
1.0 to 1.1 s against 0.72 s) and one seed failed to ask 43 times: memory is given,
never asked for. Memory lines carry no dates and no free text; who and when stay in
the table. Remaining mistakes are of the dangerous kind (a line that nearly applies
excuses a real violation: 1 to 4 of 36), so an `allowed` line should be checked by
code as well: same class, same place, exactly.

**Training practice (04, 05, 07).** One example is 639 tokens read and about 41
graded (the loss is on the answer only). The probe loss on unseen words and
wordings picked the release training before any test (0.0004 for `e-open` seed 2).
Losses of different answer formats cannot be compared with each other. Peak GPU
memory 11 to 15 GB of 16 on the RTX 5080, 13 to 26 minutes a training. One CUDA
failure in thirteen trainings: finished trainings are recorded in
`results/nb05_runs.jsonl` and never repeated, so restart and run again.

**Never done in the slm project:** `data/scenes_to_review.txt` (51 scenes with the
answer key's answers, three per kind) was written for a person to check by hand.
Every score depends on that answer key. Worth twenty minutes of Mike's time before
the first retrain here. And the "What was learned" tables at the end of all ten
notebooks are empty.

## 13. Release 2 decisions that touch the brain (Mike, 2026-12-23)

- **Names.** The inherited `brain-r1` package is rebuilt in this repo as `brain-r2.0`
  (the name is inside the package and under its checksums, so it is a rebuild that
  must give the same 924 recorded answers, not a file rename). `brain-r2.1` is retrain
  round A, `brain-r2.2` round B; `r3.x` in Release 3. The inherited memory candidate
  is `brain-r2.0-memory` until round B replaces it: the same network trained with
  memory lines, not a different kind of thing.
- **The code comes into this repo** (brain loop, checker, code check, self-test); the
  network file stays on the workstation's and the Jetson's disk. This replaces "keep
  slm code local" of earlier the same day.
- **The describer is removed** from the robot and from CI.
- **Two retrains, each after measuring.** Round A adds an "exploring" event so the
  brain leads the Map and Return mission (the prompt-only attempt is measured first;
  a nearest-frontier code rule is the baseline and the safe default). Round B follows
  the scene builder's log-only phase in real rooms: real scene shape and memory.
  The slm project advised one batched retrain; two were chosen because the two rounds
  need different preparation anyway, real exploring scenes exist much earlier, and
  round A is a low-stakes first retrain.
- **The lookup never learns.** Rules and memory are two tables in one SQLite file,
  fetched by room; house rules change by editing the table.
- **Held-out rooms.** Part 2 of Release 2 (bathroom, kitchen, rest of the living room)
  runs with no retraining and with no photos from those rooms in the detector's
  training.
