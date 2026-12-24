#!/usr/bin/env python3
# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The brain loop: the plain program around the brain.

Brought into this repo on 2026-12-23 from Mike's small-language-model study project, unchanged but for this
paragraph and the license lines (docs/brain-handover.md). A copy of this file travels inside every brain
release package and is covered by the package's checksums.

For every event the rover reports it does, in order:

    1. FETCH     the rules for this room, and what is remembered about it, from one SQLite file
    2. BUILD     the scene: the event plus those rules and memory lines
    3. ASK       the brain (llama.cpp's server) for one order, with a JSON schema, a token limit and a time limit
    4. CHECK     the order against the scene; a refused or missing answer becomes a safe default
    5. CODE CHECK  report a thing that a rule names outright, if the brain did not (optional)
    6. HAND OVER the order, and write it to a log
    7. REMEMBER  write to memory what later visits need (optional)

Only steps 1 to 5 are the real thing. Events come from a file here and would come from the rover's detector
and navigation; orders go to a log here and would go to the mission code. Those two ends are where ROS connects.

It needs Python 3.8 or later and nothing else: no package is imported that Python does not bring.
It does not start the server. Start llama-server first (brain/README.md), then:

    python3 brain_loop.py --package demo --events demo/events_rulebook.jsonl --expect demo/expected_rulebook.jsonl
"""
import argparse, json, pathlib, sqlite3, statistics, sys, time, urllib.error, urllib.request


# ------------------------------------------------------------------ 1. fetch
class House:
    """The rule book and the memory: two tables in one SQLite file. Both are looked up by room."""
    def __init__(self, path):
        self.db = sqlite3.connect(str(path))

    def rules(self, house, room):
        """This room's rules, then the whole-house rules (room = 'house'), in the order they were written."""
        found = self.db.execute(
            "SELECT id, text, kind, place, members FROM rules WHERE house = ? AND room IN (?, 'house') "
            "ORDER BY room = 'house', n", (house, room)).fetchall()
        return [{"id": i, "text": t, "group": k, "place": p, "members": json.loads(m or "[]")} for i, t, k, p, m in found]

    def memory(self, house, room):
        lines = []
        for kind, cls, place, visits in self.db.execute(
                "SELECT type, class, place, visits FROM memory WHERE house = ? AND room = ? ORDER BY n", (house, room)):
            lines.append({"type": "allowed", "class": cls, "where": place} if kind == "allowed" else
                         {"type": "flagged_before", "where": place} if kind == "flagged_before" else
                         {"type": "blocked_before", "visits": visits})
        return lines

    def has_memory(self, house, room):
        return self.db.execute("SELECT 1 FROM memory WHERE house = ? AND room = ? LIMIT 1", (house, room)).fetchone() is not None

    # what the loop itself writes (step 7). The owner's "that is fine there" is written by the report page.
    def remember_flag(self, house, room, place):
        self.db.execute("INSERT INTO memory (house, room, type, class, place, source, written) VALUES (?,?,?,?,?,?,?)",
                        (house, room, "flagged_before", "unidentified", place, "rover", time.strftime("%Y-%m-%d")))
        self.db.commit()

    def remember_blocked(self, house, room):
        row = self.db.execute("SELECT n, visits FROM memory WHERE house = ? AND room = ? AND type = 'blocked_before'", (house, room)).fetchone()
        if row:
            self.db.execute("UPDATE memory SET visits = ? WHERE n = ?", (row[1] + 1, row[0]))
        else:
            self.db.execute("INSERT INTO memory (house, room, type, visits, source, written) VALUES (?,?,?,?,?,?)",
                            (house, room, "blocked_before", 1, "rover", time.strftime("%Y-%m-%d")))
        self.db.commit()


# ------------------------------------------------------------------ 2. build
def build_scene(event, rules, memory, scene_format):
    """The event's own fields in their order, the rules after the objects, the memory last.
    memory: a list of lines, the word "ask", or None for a brain that does not know about memory."""
    scene = {}
    for key, value in event["scene"].items():
        scene[key] = scene_format if key == "format" else value
        if key == "objects":
            scene["rules"] = [{"id": r["id"], "text": r["text"]} for r in rules]
    if memory is not None:
        scene["memory"] = memory
    return scene


# ------------------------------------------------------------------ 3. ask
class Brain:
    def __init__(self, url, package, timeout):
        self.url, self.timeout = url.rstrip("/"), timeout
        self.config = json.loads((package / "config.json").read_text())
        self.system = (package / self.config["system_prompt_file"]).read_text()

    def schema(self, scene):
        """Only this event's orders can be written at all; look_up only when memory was not loaded."""
        orders = list(self.config["orders"][scene["event"]])
        if scene.get("memory") == "ask":
            orders.append("look_up")
        schema = json.loads(json.dumps(self.config["order_schema"]))
        schema["properties"]["order"]["enum"] = orders
        if self.config.get("schema_limits_ids"):        # the brain can then only name things that are in the scene
            ids = [o["id"] for o in scene.get("objects", [])] + [scene["room"]["id"], *scene.get("plan_remaining", [])]
            schema["properties"]["target"] = {"type": "string", "enum": [""] + list(dict.fromkeys(ids))}
            rule_ids = [r["id"] for r in scene.get("rules", [])]
            if rule_ids:
                schema["properties"]["cites"]["items"] = {"type": "string", "enum": rule_ids}
        return schema

    def ask(self, scene):
        """One request. Returns (text or None, seconds, prompt tokens, answer tokens, error or None)."""
        body = {"messages": [{"role": "system", "content": self.system}, {"role": "user", "content": json.dumps(scene)}],
                "max_tokens": self.config["max_order_tokens"], "temperature": 0,
                "response_format": {"type": "json_schema", "json_schema": {"name": "order", "schema": self.schema(scene)}}}
        request = urllib.request.Request(self.url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as reply:
                data = json.loads(reply.read())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            return None, time.perf_counter() - started, 0, 0, f"{type(error).__name__}: {error}"
        usage = data.get("usage", {})
        return (data["choices"][0]["message"]["content"], time.perf_counter() - started,
                usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), None)


# ------------------------------------------------------------------ 4. check
def check(order, scene, config):
    """Is this order one the rover may act on? The same tests as inspector/checker.py, without its deeper check
    of the cited rule (that needs to know which things are kinds of which, which is the brain's knowledge)."""
    if not isinstance(order, dict):
        return False, "not a JSON object"
    for field in config["fields"]:
        if field not in order:
            return False, f"missing field: {field}"
    name, target = order["order"], order["target"]
    if name == "look_up":
        if scene.get("memory") != "ask":
            return False, "look_up is allowed only when the scene's memory was not loaded"
    elif name not in config["orders"][scene["event"]]:
        return False, f"order {name} is not allowed for a {scene['event']} event"
    object_ids = {o["id"] for o in scene.get("objects", [])}
    room_ids = {scene["room"]["id"], *scene.get("plan_remaining", [])}
    if name in config["needs_object"] and target not in object_ids:
        return False, f"target {target!r} is not an object in the scene"
    if name in config["needs_room"] and target not in room_ids:
        return False, f"target {target!r} is not a room in the scene"
    if name == "record_finding":
        shown = {r["id"] for r in scene.get("rules", [])}
        if not order["cites"] or any(c not in shown for c in order["cites"]):
            return False, "a finding must cite a rule that was in the scene"
    if name in config["no_target"] and (target != "" or order["cites"]):
        return False, f"{name} takes no target and cites no rule"
    return True, "ok"


def safe_default(scene, why):
    """What the rover does when the brain gave nothing usable. Suggestions, for the fleet project to decide:
    while inspecting, carry on (nothing is reported, the miss is in the log); when stuck, skip this room."""
    if scene["event"] == "stuck":
        return {"order": "skip", "target": scene["room"]["id"], "cites": [], "reason": f"safe default: {why}"}
    return {"order": "continue", "target": "", "cites": [], "reason": f"safe default: {why}"}


# ------------------------------------------------------------------ 5. code check
def unidentified(obj):
    return obj["class"] == "unidentified" or obj.get("confidence") == "low"


def named_by_a_rule(scene, rules):
    """A thing that a rule of this room names outright, lying in the place the rule names: its class is the
    rule's kind in the singular ("books" -> book), or is in the rule's own list of members. No judgement."""
    if scene["event"] != "inspecting" or scene.get("battery") != "ok":
        return None
    memory = scene.get("memory") if isinstance(scene.get("memory"), list) else []
    allowed = {(line["class"], line["where"]) for line in memory if line["type"] == "allowed"}
    for obj in scene.get("objects", []):
        if unidentified(obj) or (obj["class"], obj["where"]) in allowed:
            continue
        for rule in rules:
            kind = rule["group"].replace(" ", "_")
            if obj["class"] in {kind, kind[:-1], kind[:-2], *rule["members"]} and obj["where"] == rule["place"]:
                return {"order": "record_finding", "target": obj["id"], "cites": [rule["id"]],
                        "reason": f"code check: the rule names a {obj['class']}"}
    return None


# ------------------------------------------------------------------ one decision
def decide(event, house, brain, memory_mode="off", code_check=True):
    """Steps 1 to 5 for one event. Returns the order and a record of how it was reached."""
    config = brain.config
    house_id, room = str(event["house"]), event["scene"]["room"]["id"]
    rules = house.rules(house_id, room) if event["scene"]["event"] == "inspecting" else []
    memory = None
    if memory_mode == "given":
        memory = house.memory(house_id, room)
    elif memory_mode == "ask":
        memory = "ask" if house.has_memory(house_id, room) else []
    record = {"id": event.get("id"), "calls": 0, "seconds": 0.0, "prompt_tokens": 0, "answer_tokens": 0, "source": "brain"}

    def one_call(scene):
        text, error = None, None
        for attempt in (1, 2):                         # a second try only when nothing came back at all
            text, seconds, prompt_tokens, answer_tokens, error = brain.ask(scene)
            record["calls"] += 1
            record["seconds"] += seconds
            record["prompt_tokens"] += prompt_tokens
            record["answer_tokens"] += answer_tokens
            if error is None:
                break
        if error:
            return None, f"no answer: {error}"
        try:
            order = json.loads(text)
        except ValueError:
            return None, "the answer is not JSON"
        ok, why = check(order, scene, config)
        return (order, "ok") if ok else (None, f"refused: {why}")

    scene = build_scene(event, rules, memory, config["scene_format"])
    order, verdict = one_call(scene)
    if order and order["order"] == "look_up":          # the brain asked: load the memory and ask once more
        scene = build_scene(event, rules, house.memory(house_id, room), config["scene_format"])
        order, verdict = one_call(scene)
        record["looked_up"] = True
    if order is None:
        order, record["source"] = safe_default(scene, verdict), "safe default"
    if code_check and order["order"] not in ("record_finding", "return_home", "stop_here"):
        found = named_by_a_rule(scene, rules)
        if found:
            record["brain_said"], order, record["source"] = order["order"], found, "code check"
    record.update(order=order, verdict=verdict, seconds=round(record["seconds"], 3))
    return order, record, scene


def remember(house, event, order, scene):
    """Step 7: what this decision leaves behind for later visits."""
    house_id, room = str(event["house"]), scene["room"]["id"]
    if order["order"] == "flag":
        obj = next(o for o in scene["objects"] if o["id"] == order["target"])
        if unidentified(obj):
            house.remember_flag(house_id, room, obj["where"])
    if order["order"] == "skip" and scene["event"] == "stuck":
        house.remember_blocked(house_id, room)


# ------------------------------------------------------------------ the loop
def same(got, want):
    return got["order"] == want["order"] and got["target"] == want["target"] and sorted(got["cites"]) == sorted(want["cites"])


def run_events(events, house, brain, memory_mode, code_check=True, do_remember=False):
    """The loop itself: every event through decide(). Returns one record per event."""
    records = []
    for event in events:
        order, record, scene = decide(event, house, brain, memory_mode, code_check)
        if do_remember:
            remember(house, event, order, scene)
        records.append(record)
    return records


def main():
    parser = argparse.ArgumentParser(description="Run events through the brain loop and log the orders.")
    parser.add_argument("--package", default="demo", help="folder with config.json, the system prompt and house.db")
    parser.add_argument("--events", required=True, help="one event per line: {id, house, scene without rules or memory}")
    parser.add_argument("--url", default="http://127.0.0.1:8089", help="where llama-server listens")
    parser.add_argument("--memory", choices=["off", "given", "ask"], default=None, help="default: what config.json says")
    parser.add_argument("--no-code-check", action="store_true")
    parser.add_argument("--remember", action="store_true", help="write flags and blocked rooms to memory (not in a self-test)")
    parser.add_argument("--timeout", type=float, default=15.0, help="seconds to wait for one answer")
    parser.add_argument("--expect", help="expected orders, one per line {id, order}: makes this a self-test")
    parser.add_argument("--log", default="orders.jsonl")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    package = pathlib.Path(args.package)
    brain = Brain(args.url, package, args.timeout)
    house = House(package / brain.config["house_db"])
    memory_mode = args.memory or brain.config["memory"]
    events = [json.loads(line) for line in open(args.events)]
    events = events[:args.limit] if args.limit else events
    expected = {e["id"]: e for e in map(json.loads, open(args.expect))} if args.expect else {}

    records, right, by_source = [], 0, {}
    with open(args.log, "w") as log:
        for event in events:
            order, record, scene = decide(event, house, brain, memory_mode, not args.no_code_check)
            if args.remember:
                remember(house, event, order, scene)
            if expected:
                record["right"] = same(order, expected[event["id"]]["order"])
                right += record["right"]
            by_source[record["source"]] = by_source.get(record["source"], 0) + 1
            records.append(record)
            log.write(json.dumps(record) + "\n")

    seconds = sorted(r["seconds"] for r in records)
    summary = {"events": len(records), "memory": memory_mode, "code_check": not args.no_code_check, "by_source": by_source,
               "calls_per_decision": round(sum(r["calls"] for r in records) / len(records), 2),
               "seconds_median": seconds[len(seconds) // 2], "seconds_slowest": seconds[-1],
               "prompt_tokens_mean": round(statistics.mean(r["prompt_tokens"] for r in records)),
               "answer_tokens_mean": round(statistics.mean(r["answer_tokens"] for r in records))}
    if expected:
        summary["right"] = right
        pc = [same(r["order"], expected[r["id"]]["pc_order"]) for r in records if expected[r["id"]].get("pc_order")]
        if pc:
            summary["same_as_pc"] = f"{sum(pc)} of {len(pc)}"
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
