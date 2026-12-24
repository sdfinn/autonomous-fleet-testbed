# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Ride-along lite (brain/ride_along.py): the run never waits for the brain, never sees
its answer and never fails because of it. A stand-in for the server; no network."""
import json
import threading
import time

from brain import ride_along

SCENE = ride_along.quiet_room_scene(2)


class StubBrain:
    def __init__(self, answer='{"order": "continue"}', wait=None, error=None):
        self.answer, self.wait, self.error = answer, wait, error

    def ask(self, scene):
        if self.wait:
            self.wait.wait(5)
        if self.error:
            raise self.error
        return self.answer, 0.5, 300, 20, None


def _lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_the_answer_goes_to_the_log_and_fire_returns_nothing_to_act_on(tmp_path):
    log = tmp_path / "ride.jsonl"
    thread = ride_along.fire(StubBrain(), SCENE, log, label="start")
    thread.join(2)
    (record,) = _lines(log)
    assert record["label"] == "start" and record["answer"] == '{"order": "continue"}'
    assert record["scene"] == SCENE and record["error"] is None
    assert isinstance(thread, threading.Thread)          # no order comes back


def test_fire_returns_at_once_while_the_brain_is_still_thinking(tmp_path):
    release = threading.Event()
    started = time.perf_counter()
    thread = ride_along.fire(StubBrain(wait=release), SCENE, tmp_path / "ride.jsonl")
    assert time.perf_counter() - started < 0.2
    assert thread.is_alive() and thread.daemon           # a run that ends does not wait
    release.set()
    thread.join(2)


def test_a_brain_that_blows_up_costs_one_log_line(tmp_path):
    log = tmp_path / "ride.jsonl"
    ride_along.fire(StubBrain(error=ValueError("boom")), SCENE, log).join(2)
    (record,) = _lines(log)
    assert record["answer"] is None and "boom" in record["error"]


def test_a_brain_that_is_not_there_is_logged_not_raised(tmp_path):
    from brain import brain_loop
    brain = brain_loop.Brain.__new__(brain_loop.Brain)
    brain.url, brain.timeout, brain.system = "http://127.0.0.1:9", 1, "x"
    brain.config = {"max_order_tokens": 8, "orders": {"inspecting": ["continue"]},
                    "order_schema": {"type": "object", "properties": {
                        "order": {"type": "string"}, "target": {"type": "string"},
                        "cites": {"type": "array", "items": {"type": "string"}}}}}
    log = tmp_path / "ride.jsonl"
    ride_along.fire(brain, SCENE, log).join(5)
    (record,) = _lines(log)
    assert record["answer"] is None and record["error"]


def test_a_log_that_cannot_be_written_is_silent(tmp_path):
    ride_along.fire(StubBrain(), SCENE, tmp_path / "no_such_folder" / "ride.jsonl").join(2)


def test_the_quiet_room_scene_is_one_the_brain_was_trained_on():
    assert SCENE == {"format": 2, "event": "inspecting", "room": {"id": "R1", "type": "unknown"},
                     "objects": [], "battery": "ok"}
