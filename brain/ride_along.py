#!/usr/bin/env python3
# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Ride-along lite: ask the brain something during a run, and never depend on it.

Why this exists (Release 2 step 2.3.6, Mike, 2026-12-24): while the robot maps, the
brain has no decision to make (plain code chooses where to look). This only exercises
the plumbing: a scene goes to llama-server from inside a real run, an answer comes back
and is written to a log. One or two calls a run.

The promise to the caller, and the whole point of the file:
  - `fire` returns at once. The call runs on its own thread;
  - nothing is returned to the caller: the answer goes to the log and nowhere else, so
    a run cannot act on it;
  - nothing here raises into the caller: a brain that is absent, slow, or wrong, and a
    log that cannot be written, each cost one line at most;
  - the thread is a daemon: a run that ends does not wait for a brain that has not
    answered.

Plain Python, no packages, like the rest of brain/.
"""
import json
import threading
import time


def _ask_and_log(brain, scene, log_path, label):
    record = {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "label": label, "scene": scene}
    try:
        text, seconds, prompt_tokens, answer_tokens, error = brain.ask(scene)
        record.update(answer=text, seconds=round(seconds, 3), prompt_tokens=prompt_tokens,
                      answer_tokens=answer_tokens, error=error)
    except Exception as error:      # noqa: BLE001 - the promise above: nothing reaches the run
        record.update(answer=None, error=f"{type(error).__name__}: {error}")
    try:
        with open(log_path, "a") as log:
            log.write(json.dumps(record) + "\n")
    except OSError:
        pass


def fire(brain, scene, log_path, label=""):
    """Send one scene to the brain and forget it. Returns the thread (for tests; a run
    ignores it). `brain` is anything with brain_loop.Brain's `ask(scene)`."""
    thread = threading.Thread(target=_ask_and_log, args=(brain, scene, log_path, label),
                              daemon=True, name="brain-ride-along")
    try:
        thread.start()
    except RuntimeError:            # no thread to be had: the run goes on without the call
        pass
    return thread


def quiet_room_scene(scene_format, battery="ok"):
    """A scene the brain already understands, true of a mapping run with a clear floor:
    it is looking at a room and sees no objects. The expected order is "continue"."""
    return {"format": scene_format, "event": "inspecting",
            "room": {"id": "R1", "type": "unknown"}, "objects": [], "battery": battery}
