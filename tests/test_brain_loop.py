# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The brain loop without a brain: every step that is plain code, with a stand-in for
the server. Pins what the robot does when the brain is wrong, silent or unreachable.
No ROS, no GPU, no network file."""
import json
import sqlite3

import pytest

from brain import brain_loop

CONFIG = {
    "name": "test-brain", "system_prompt_file": "prompt.txt", "scene_format": 2, "memory": "off",
    "code_check": True, "schema_limits_ids": True, "house_db": "house.db",
    "orders": {"inspecting": ["continue", "record_finding", "look_closer", "flag", "return_home", "stop_here"],
               "stuck": ["wait", "retry", "skip", "replan", "return_home", "stop_here"]},
    "fields": ["order", "target", "cites", "reason"],
    "needs_object": ["flag", "look_closer", "record_finding"], "needs_room": ["retry", "skip"],
    "no_target": ["continue", "look_up", "replan", "return_home", "stop_here", "wait"],
    "max_order_tokens": 96,
    "order_schema": {"type": "object", "properties": {
        "order": {"type": "string"}, "target": {"type": "string"},
        "cites": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "reason": {"type": "string", "maxLength": 120}},
        "required": ["order", "target", "cites", "reason"], "additionalProperties": False},
}


def obj(n, cls, where, looked=False, confidence="high"):
    return {"id": f"o{n}", "class": cls, "kind": "known" if cls != "unidentified" else "unknown",
            "confidence": confidence, "where": where, "looked_closer": looked}


def inspecting(*objects, battery="ok", room="R1"):
    return {"id": "e1", "house": "h", "scene": {"format": 2, "event": "inspecting",
                                                "room": {"id": room, "type": "bedroom"}, "battery": battery,
                                                "objects": list(objects)}}


def stuck(room="R2"):
    return {"id": "e2", "house": "h", "scene": {"format": 2, "event": "stuck", "room": {"id": room, "type": "office"},
                                                "blocked_by": "closed_door", "failures_here": 1,
                                                "rooms_unreachable": 0, "plan_remaining": [room, "R3"],
                                                "battery": "ok"}}


@pytest.fixture
def package(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps(CONFIG))
    (tmp_path / "prompt.txt").write_text("You are the inspector.")
    db = sqlite3.connect(tmp_path / "house.db")
    db.executescript("""
    CREATE TABLE rules  (n INTEGER PRIMARY KEY, house TEXT, room TEXT, id TEXT, text TEXT, kind TEXT, place TEXT, members TEXT);
    CREATE TABLE memory (n INTEGER PRIMARY KEY, house TEXT, room TEXT, type TEXT, class TEXT, place TEXT, visits INTEGER, source TEXT, written TEXT);
    """)
    rows = [("h", "R1", "R1#1", "No shoes in a doorway.", "shoes", "doorway", "[]"),
            ("h", "house", "H#1", "No books on the floor.", "books", "floor", "[]"),
            ("h", "R9", "R9#1", "No cables in a walkway.", "cables", "walkway", "[]")]
    db.executemany("INSERT INTO rules (house, room, id, text, kind, place, members) VALUES (?,?,?,?,?,?,?)", rows)
    db.commit()
    db.close()
    return tmp_path


class FakeBrain(brain_loop.Brain):
    """Answers from a list instead of a server. An answer of None stands for 'nothing came back'."""
    def __init__(self, package, answers):
        super().__init__("http://unused", package, timeout=1)
        self.answers, self.scenes = list(answers), []

    def ask(self, scene):
        self.scenes.append(scene)
        answer = self.answers.pop(0)
        if answer is None:
            return None, 0.01, 0, 0, "URLError: refused"
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return text, 0.01, 100, 20, None


def order(name, target="", cites=(), reason="because"):
    return {"order": name, "target": target, "cites": list(cites), "reason": reason}


# ---------------------------------------------------------------- 1 and 2: fetch, build
def test_rules_are_this_rooms_then_the_whole_house_and_no_other_rooms(package):
    house = brain_loop.House(package / "house.db")
    assert [r["id"] for r in house.rules("h", "R1")] == ["R1#1", "H#1"]
    assert [r["id"] for r in house.rules("h", "R7")] == ["H#1"]
    assert house.rules("other house", "R1") == []


def test_scene_puts_rules_after_objects_and_gives_the_brain_only_id_and_text(package):
    house = brain_loop.House(package / "house.db")
    event = inspecting(obj(1, "boot", "doorway"))
    scene = brain_loop.build_scene(event, house.rules("h", "R1"), None, 2)
    assert list(scene) == ["format", "event", "room", "battery", "objects", "rules"]
    assert scene["rules"] == [{"id": "R1#1", "text": "No shoes in a doorway."},
                              {"id": "H#1", "text": "No books on the floor."}]
    assert "memory" not in scene


def test_schema_allows_only_this_events_orders_and_ids_in_the_scene(package):
    brain = FakeBrain(package, [])
    house = brain_loop.House(package / "house.db")
    scene = brain_loop.build_scene(inspecting(obj(1, "boot", "doorway")), house.rules("h", "R1"), None, 2)
    schema = brain.schema(scene)
    assert schema["properties"]["order"]["enum"] == CONFIG["orders"]["inspecting"]
    assert schema["properties"]["target"]["enum"] == ["", "o1", "R1"]
    assert schema["properties"]["cites"]["items"]["enum"] == ["R1#1", "H#1"]
    assert "enum" not in brain.config["order_schema"]["properties"]["order"]   # the package's copy is untouched


# ---------------------------------------------------------------- 4: check
@pytest.mark.parametrize("answer, why", [
    (order("retry", "R1"), "not allowed for a inspecting event"),
    (order("record_finding", "o9", ["R1#1"]), "not an object in the scene"),
    (order("record_finding", "o1", ["R9#9"]), "must cite a rule that was in the scene"),
    (order("record_finding", "o1", []), "must cite a rule"),
    (order("continue", "o1"), "takes no target"),
    ({"order": "continue", "target": "", "cites": []}, "missing field: reason"),
    ("continue", "not a JSON object"),
])
def test_checker_refuses(package, answer, why):
    house = brain_loop.House(package / "house.db")
    scene = brain_loop.build_scene(inspecting(obj(1, "boot", "doorway")), house.rules("h", "R1"), None, 2)
    ok, said = brain_loop.check(answer, scene, CONFIG)
    assert not ok and why in said


def test_checker_accepts_a_right_finding_and_a_skip_of_a_room_in_the_plan(package):
    house = brain_loop.House(package / "house.db")
    scene = brain_loop.build_scene(inspecting(obj(1, "boot", "doorway")), house.rules("h", "R1"), None, 2)
    assert brain_loop.check(order("record_finding", "o1", ["R1#1"]), scene, CONFIG) == (True, "ok")
    assert brain_loop.check(order("skip", "R3"), stuck()["scene"], CONFIG) == (True, "ok")


# ---------------------------------------------------------------- one decision
def test_a_good_answer_is_handed_over_as_the_brains(package):
    brain = FakeBrain(package, [order("record_finding", "o1", ["R1#1"])])
    got, record, scene = brain_loop.decide(inspecting(obj(1, "boot", "doorway")),
                                           brain_loop.House(package / "house.db"), brain)
    assert got["order"] == "record_finding" and record["source"] == "brain" and record["calls"] == 1


def test_no_answer_is_tried_once_more_then_becomes_the_safe_default(package):
    house = brain_loop.House(package / "house.db")
    brain = FakeBrain(package, [None, None])
    got, record, _ = brain_loop.decide(inspecting(obj(1, "plant", "on_furniture")), house, brain)
    assert got["order"] == "continue" and got["target"] == "" and record["source"] == "safe default"
    assert record["calls"] == 2 and record["verdict"].startswith("no answer")

    brain = FakeBrain(package, [None, None])
    got, record, _ = brain_loop.decide(stuck("R2"), house, brain)
    assert (got["order"], got["target"]) == ("skip", "R2") and record["source"] == "safe default"


def test_one_missing_answer_then_a_good_one_is_used(package):
    brain = FakeBrain(package, [None, order("continue")])
    got, record, _ = brain_loop.decide(inspecting(obj(1, "plant", "on_furniture")),
                                       brain_loop.House(package / "house.db"), brain)
    assert got["order"] == "continue" and record["source"] == "brain" and record["calls"] == 2


@pytest.mark.parametrize("answer", ['{"order": "contin', order("record_finding", "o1", ["R9#9"])])
def test_a_cut_off_or_refused_answer_is_not_asked_again(package, answer):
    """At temperature 0 the brain would say the same thing: one call, then the safe default."""
    brain = FakeBrain(package, [answer])
    got, record, _ = brain_loop.decide(inspecting(obj(1, "plant", "on_furniture")),
                                       brain_loop.House(package / "house.db"), brain)
    assert got["order"] == "continue" and record["source"] == "safe default" and record["calls"] == 1


def test_a_stuck_event_is_given_no_rules(package):
    brain = FakeBrain(package, [order("retry", "R2")])
    brain_loop.decide(stuck("R2"), brain_loop.House(package / "house.db"), brain)
    assert "rules" not in brain.scenes[0]


# ---------------------------------------------------------------- 5: code check
def test_code_check_reports_what_a_rule_names_outright_when_the_brain_did_not(package):
    """The books-and-bags gap: the brain learned a book as harmless; the whole-house rule names books."""
    brain = FakeBrain(package, [order("continue")])
    got, record, _ = brain_loop.decide(inspecting(obj(1, "chair", "on_furniture"), obj(2, "book", "floor")),
                                       brain_loop.House(package / "house.db"), brain)
    assert (got["order"], got["target"], got["cites"]) == ("record_finding", "o2", ["H#1"])
    assert record["source"] == "code check" and record["brain_said"] == "continue"


def test_code_check_leaves_alone_a_group_member_a_wrong_place_and_an_unidentified_thing(package):
    house = brain_loop.House(package / "house.db")
    for thing in (obj(1, "boot", "doorway"),            # a boot is a shoe: that is the brain's knowledge, not code's
                  obj(1, "book", "on_furniture"),       # the rule's thing, not in the rule's place
                  obj(1, "book", "floor", confidence="low")):
        brain = FakeBrain(package, [order("continue")])
        got, record, _ = brain_loop.decide(inspecting(thing), house, brain)
        assert got["order"] == "continue" and record["source"] == "brain", thing


def test_code_check_never_overrides_a_battery_order_and_can_be_switched_off(package):
    house = brain_loop.House(package / "house.db")
    brain = FakeBrain(package, [order("return_home")])
    got, _, _ = brain_loop.decide(inspecting(obj(1, "book", "floor"), battery="low"), house, brain)
    assert got["order"] == "return_home"
    brain = FakeBrain(package, [order("continue")])
    got, record, _ = brain_loop.decide(inspecting(obj(1, "book", "floor")), house, brain, code_check=False)
    assert got["order"] == "continue" and record["source"] == "brain"


# ---------------------------------------------------------------- memory
def test_memory_lines_come_back_by_room_and_a_skip_when_stuck_is_counted(package):
    house = brain_loop.House(package / "house.db")
    assert house.memory("h", "R2") == [] and not house.has_memory("h", "R2")
    event = stuck("R2")
    for visits in (1, 2):
        brain_loop.remember(house, event, order("skip", "R2"), event["scene"])
        assert house.memory("h", "R2") == [{"type": "blocked_before", "visits": visits}]
    assert house.memory("h", "R3") == []


def test_same_compares_order_target_and_cited_rules_not_the_reason():
    assert brain_loop.same(order("record_finding", "o1", ["a", "b"], "x"), order("record_finding", "o1", ["b", "a"], "y"))
    assert not brain_loop.same(order("record_finding", "o1", ["a"]), order("record_finding", "o2", ["a"]))
