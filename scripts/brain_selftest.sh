#!/bin/bash
# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
#
# Run a brain release package's own self-test on this machine (workstation or Jetson).
#
#   scripts/brain_selftest.sh --quick        every tenth event, about a minute on the Jetson
#   scripts/brain_selftest.sh                all 924 events (about ten minutes on the Jetson)
#   scripts/brain_selftest.sh --files-only   only the package's files against its manifest
#
# The self-test checks every file of the package against MANIFEST.json, starts
# llama-server with the package's own network file and options, sends the test events
# through the package's own brain loop, and compares every order with the answers
# recorded when the package was made. Exit 0 = the brain on this machine is the brain
# that was tested. Any other exit = it is not, or the test could not run.
#
# What it needs OUTSIDE the repo (the network file is private and never in git):
#   $BRAIN_HOME/<package>/        the package          (default ~/fleet-ci-data/brain/brain-r2.0)
#   $BRAIN_HOME/llama-b12870/     llama-server and its libraries, llama.cpp build b12870
#
# Switches, all optional:
#   BRAIN_HOME=<dir>          where packages and the engine live (default ~/fleet-ci-data/brain)
#   BRAIN_PACKAGE=<name>      which package (default brain-r2.0)
#   BRAIN_LLAMA_DIR=<dir>     the folder holding llama-server (default $BRAIN_HOME/llama-b12870)
#   BRAIN_EXTRA_LIBS=<dirs>   more library folders, colon-separated. The workstation's
#                             build finds CUDA in a Python environment, not in the system:
#                             without these it silently runs on the processor and
#                             reads a scene about four times slower (seen 2026-12-23:
#                             550 tokens a second against the Jetson GPU's 2,300).
#   BRAIN_PORT=<n>            port for llama-server (default 8089)
#   BRAIN_MIN_PROMPT_TPS=<n>  slowest acceptable speed at reading a scene, in tokens a
#                             second (default 1200; 0 switches the check off)
#
# The engine's own folder is always put first on the library path: the Jetson's build
# has the folder it was compiled in written into it, and a copy must not depend on that
# folder still being there.
set -euo pipefail

BRAIN_HOME="${BRAIN_HOME:-$HOME/fleet-ci-data/brain}"
PACKAGE="$BRAIN_HOME/${BRAIN_PACKAGE:-brain-r2.0}"
LLAMA_DIR="${BRAIN_LLAMA_DIR:-$BRAIN_HOME/llama-b12870}"
PORT="${BRAIN_PORT:-8089}"

if [ ! -f "$PACKAGE/selftest.py" ] || [ ! -f "$PACKAGE/MANIFEST.json" ]; then
  echo "FATAL: no brain release package at $PACKAGE (see docs/brain-handover.md)" >&2
  exit 2
fi

if [ "${1:-}" = "--files-only" ]; then
  exec python3 "$PACKAGE/selftest.py" --files-only
fi

if [ ! -x "$LLAMA_DIR/llama-server" ]; then
  echo "FATAL: no llama-server at $LLAMA_DIR" >&2
  exit 2
fi

# Two servers on one port would answer each other's test. Name the process, not a
# pattern: pgrep -f would match this script's own command line.
if ps -eo comm | grep -qx 'llama-server'; then
  echo "FATAL: a llama-server is already running on this machine; stop it first" >&2
  exit 2
fi

export LD_LIBRARY_PATH="$LLAMA_DIR${BRAIN_EXTRA_LIBS:+:$BRAIN_EXTRA_LIBS}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

echo "=== [brain-selftest] package $PACKAGE, engine $LLAMA_DIR ==="
status=0
python3 "$PACKAGE/selftest.py" --llama-server "$LLAMA_DIR/llama-server" \
  --url "http://127.0.0.1:$PORT" "$@" || status=$?

# A run on the processor gives the same answers and so passes the comparison, and is
# still a fault on the robot. llama-server's log names no device, so judge by what it
# did: the median speed at reading a scene (prompts of 100 tokens or more).
log="$PACKAGE/llama-server.log"
min_tps="${BRAIN_MIN_PROMPT_TPS:-1200}"
if [ "$status" -eq 0 ] && [ "$min_tps" != "0" ]; then
  tps=$(python3 - "$log" <<'PY'
import re, statistics, sys
speeds = []
for line in open(sys.argv[1], errors="replace"):
    found = re.search(r"prompt eval time =.*?/\s*(\d+) tokens.*?([\d.]+) tokens per second", line)
    if found and int(found.group(1)) >= 100:
        speeds.append(float(found.group(2)))
print(round(statistics.median(speeds)) if speeds else -1)
PY
  )
  echo "=== [brain-selftest] reading speed: ${tps} tokens a second (floor ${min_tps}) ==="
  if [ "$tps" -lt "$min_tps" ]; then
    echo "FATAL: the brain read scenes at ${tps} tokens a second, under ${min_tps}:" \
         "llama-server is not on the GPU, or the machine is starved; see $log" >&2
    exit 3
  fi
fi
exit "$status"
