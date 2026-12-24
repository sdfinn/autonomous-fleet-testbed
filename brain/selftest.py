#!/usr/bin/env python3
# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""The self-test of a brain release package. Python 3.8 or later, nothing else.

    python3 selftest.py --llama-server /path/to/llama-server        checks the files, starts the server, runs
                                                                    every test event through the brain loop,
                                                                    compares with the recorded answers, stops
                                                                    the server, prints PASS or FAIL
    python3 selftest.py --url http://127.0.0.1:8089                 the same against a server already running
    python3 selftest.py --files-only                                only checks the files against MANIFEST.json
    python3 selftest.py --llama-server ... --quick                  the same test on every tenth event (about a
                                                                    minute on the Jetson); --every N picks the step

Exit code 0 means PASS. With --record (used once, when the package is built) the answers are written as the
recorded answers instead of being compared."""
import argparse, hashlib, json, os, pathlib, subprocess, sys, time, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brain_loop


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_files():
    """Every file named in MANIFEST.json must be there with the recorded checksum."""
    manifest = json.loads((HERE / "MANIFEST.json").read_text())
    bad = [name for name, want in manifest["files"].items()
           if not (HERE / name).exists() or sha256(HERE / name) != want["sha256"]]
    return manifest, bad


def wait_ready(url, seconds=300):
    started = time.time()
    while time.time() - started < seconds:
        try:
            with urllib.request.urlopen(url + "/health", timeout=2) as reply:
                if reply.status == 200:
                    return round(time.time() - started, 1)
        except OSError:
            pass
        time.sleep(0.5)
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--llama-server", help="path of the llama-server program; it is started and stopped here")
    parser.add_argument("--url", default="http://127.0.0.1:8089")
    parser.add_argument("--files-only", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--quick", action="store_true", help="every tenth event of each test")
    parser.add_argument("--only", help="run one test only, by name (for example rulebook)")
    parser.add_argument("--every", type=int, default=1, help="every Nth event of each test (1 = all)")
    parser.add_argument("--out", default=str(HERE / "selftest_result.json"))
    args = parser.parse_args()
    config = json.loads((HERE / "config.json").read_text())
    step = max(1, 10 if args.quick and args.every == 1 else args.every)
    if args.record and step > 1:
        parser.error("recorded answers are always made from every event: --record does not go with --quick or --every")
    result = {"package": config["name"], "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "mode": "full" if step == 1 else f"every {step}th event", "tests": {}}

    if not args.record:
        manifest, bad = check_files()
        result["files_checked"], result["files_wrong"] = len(manifest["files"]), bad
        print(f"files: {len(manifest['files'])} checked, {len(bad)} wrong", *bad)
        if bad or args.files_only:
            result["verdict"] = "FAIL" if bad else "PASS (files only)"
            print(result["verdict"])
            return 1 if bad else 0

    server = None
    if args.llama_server:
        port = args.url.rsplit(":", 1)[1]
        command = [args.llama_server, "-m", str(HERE / config["model_file"]), "-c", str(config["server"]["context"]), "-ngl", "99",
                   *config["server"]["options"].split(), "--host", "127.0.0.1", "--port", port]
        server = subprocess.Popen(command, stdout=open(HERE / "llama-server.log", "w"), stderr=subprocess.STDOUT)
    try:
        result["load_seconds"] = wait_ready(args.url)
        if result["load_seconds"] is None:
            print("FAIL: the server did not come up; read llama-server.log")
            return 1
        brain = brain_loop.Brain(args.url, HERE, timeout=30)
        house = brain_loop.House(HERE / config["house_db"])
        brain_loop.run_events([json.loads(line) for line in open(HERE / "selftest" / config["selftest"][0]["events"])][:3],
                              house, brain, config["selftest"][0]["memory"])                          # warm-up
        all_same = True
        for test in config["selftest"]:
            if args.only and test["name"] != args.only:
                continue
            events = [json.loads(line) for line in open(HERE / "selftest" / test["events"])][::step]
            expected = {e["id"]: e for e in map(json.loads, open(HERE / "selftest" / test["expected"]))}
            records = brain_loop.run_events(events, house, brain, test["memory"], config["code_check"])
            right = sum(brain_loop.same(r["order"], expected[r["id"]]["order"]) for r in records)
            seconds = sorted(r["seconds"] for r in records)
            line = {"events": len(records), "right": right, "seconds_median": seconds[len(seconds) // 2], "seconds_slowest": seconds[-1],
                    "safe_defaults": sum(r["source"] == "safe default" for r in records),
                    "code_checks": sum(r["source"] == "code check" for r in records)}
            recorded = HERE / "selftest" / test["recorded"]
            if args.record:
                with open(recorded, "w") as f:
                    for r in records:
                        f.write(json.dumps({"id": r["id"], "order": {k: r["order"][k] for k in ("order", "target", "cites")}, "source": r["source"]}) + "\n")
            else:
                was = {e["id"]: e["order"] for e in map(json.loads, open(recorded))}
                line["same_as_recorded"] = sum(brain_loop.same(r["order"], was[r["id"]]) for r in records)
                all_same = all_same and line["same_as_recorded"] == len(records)
                line["different"] = [{"id": r["id"], "now": {k: r["order"][k] for k in ("order", "target", "cites")}, "recorded": was[r["id"]],
                                      "source": r["source"]} for r in records if not brain_loop.same(r["order"], was[r["id"]])][:20]
            result["tests"][test["name"]] = line
            print(f"{test['name']:12s}", json.dumps(line))
        result["verdict"] = "RECORDED" if args.record else ("PASS" if all_same else "FAIL") + ("" if step == 1 else f" ({result['mode']})")
    finally:
        if server:
            server.terminate()
            server.wait(timeout=30)
    pathlib.Path(args.out).write_text(json.dumps(result, indent=1))
    print(result["verdict"])
    return 0 if result["verdict"].startswith(("PASS", "RECORDED")) else 1


if __name__ == "__main__":
    sys.exit(main())
