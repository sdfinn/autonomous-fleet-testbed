# brain/ — the brain loop and the package self-test

The **brain** is this project's own small language model (Llama 3.2 1B, trained for
this robot, served by llama.cpp's `llama-server`). It chooses the plan and makes
judgments. This folder holds the plain program around it. Vocabulary:
`docs/terminology.md`. Where it came from and what was measured:
`docs/brain-handover.md`.

| File | What it is |
|---|---|
| `brain_loop.py` | For one event: fetch the room's rules (and memory) from `house.db`, build the scene, ask the brain for one order under a JSON schema, a token limit and a time limit, check the order, fall back to a safe default, apply the code check, hand over and log |
| `selftest.py` | Checks a brain release package's files against its manifest, starts `llama-server`, sends the packaged events through the loop and compares every order with the one recorded when the package was made |
| `../tools/brain_package.py` | `rebuild` a package under a new name with this folder's two files; `check` a package's files |
| `../scripts/brain_selftest.sh` | Runs a package's self-test on this machine; CI's Jetson stage calls it with `--quick` |
| `../tests/test_brain_loop.py`, `../tests/test_brain_package.py` | The loop without a brain (a stand-in answers), and packaging on a stand-in package |

Both Python files need Python 3.8 or later and nothing else. They import no ROS and no
package, because a copy of each travels **inside every brain release package** and is
covered by its checksums: the loop that was tested is the loop that runs. Change a file
here and the packages on disk still carry the old copy until one is rebuilt, and a
rebuilt package must pass its full self-test again.

## What is NOT in the repo

The network file is private and stays on disk (Mike, 2026-12-22). On both machines:

```
~/fleet-ci-data/brain/brain-r2.0/      the package: MANIFEST.json, config.json, house.db,
                                       system_prompt_v2.txt, brain_loop.py, selftest.py,
                                       model/*.gguf (0.75 GB), selftest/*.jsonl
~/fleet-ci-data/brain/llama-b12870/    Jetson only: llama-server and its libraries
```

A package's name is written in `config.json` and checksummed. It is never renamed by
renaming its folder:

```bash
python -m tools.brain_package rebuild <old package> ~/fleet-ci-data/brain/<new name> --name <new name>
scripts/brain_selftest.sh            # all 924 events; must end in PASS
```

## Running the self-test

```bash
scripts/brain_selftest.sh --quick        # every tenth event (93); about a minute on the Jetson
scripts/brain_selftest.sh                # all 924 events
scripts/brain_selftest.sh --files-only   # files against the manifest, no server
```

PASS means every order equals the recorded one. It does not mean every order is right:
the recorded answers of `brain-r2.0` are right on 254 of 264 rule-book events, 510 of
510 standard and 149 of 150 hard ones, and the self-test proves the brain on this
machine is that same brain.

The script also fails a run in which scenes were read at under 1,200 tokens a second.
On the processor the brain gives the same answers, so only the speed shows that the GPU
was not used (Jetson GPU: about 2,200; workstation processor: about 550). On the
workstation `llama-server` finds CUDA only through the Python libraries of the study
project; name their folders in `BRAIN_EXTRA_LIBS`, or set `BRAIN_MIN_PROMPT_TPS=0` to
accept a processor run.

## Names

`brain-r2.0` is the inherited brain rebuilt under this project's name (2026-12-23: 924
of 924 the same as recorded). `brain-r2.1` and `brain-r2.2` follow the two retrains of
the brain planned in Release 2. A brain trained with memory lines carries `-memory`.

## State (2026-12-23)

The brain decides nothing in a mission yet. Its events come from a file and its orders
go to a log. The two ends that connect it to the robot (the scene builder in, the
mission code out) are Release 2 items 11 and 13.
