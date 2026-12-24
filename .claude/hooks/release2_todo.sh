#!/bin/bash
# Prints the Release 2 to-do table (19 items, with each item's status) as plain text.
# Called by session_start_status.sh, which shows it to Mike at the top of every
# session in this project (his request, 2026-12-23).
#
# The table is read from the plan itself, planning/Releases2Plus.md, section
# "Release 2, re-planned": rows of the form | number | item | status | what it
# delivers |. Status is "to do", "in progress" or "done" and is edited in the plan,
# nowhere else. planning/ is not in git: on a machine without the plan this prints one
# line saying so and still exits 0, so a session always starts.
set -euo pipefail

PLAN="${1:-${CLAUDE_PROJECT_DIR:-$HOME/autonomous-fleet-testbed}/planning/Releases2Plus.md}"
if [ ! -r "$PLAN" ]; then
  echo "Release 2 to-do: the plan is not on this machine ($PLAN)"
  exit 0
fi

awk -F'|' '
  function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
  /^### Release 2, re-planned/ { on = 1; next }
  on && /^### /                { exit }
  on && /^\*\*Part [0-9]+:/    { part = $0; gsub(/\*\*/, "", part); print ""; print part; next }
  on && $2 ~ /^ *[0-9]+ *$/ {
    status = trim($4)
    mark = (status == "done") ? "[x]" : (status == "in progress") ? "[>]" : "[ ]"
    printf "  %s %2d  %s%s\n", mark, trim($2), trim($3), (status == "in progress") ? "   <- in progress" : ""
    rows++; if (status == "done") done++
  }
  END {
    if (rows == 0) { print "Release 2 to-do: no table found in the plan (section \"Release 2, re-planned\")"; exit }
    printf "\n  %d of %d done. Sign-off is all %d. [x] done, [>] in progress, [ ] to do.\n", done, rows, rows
  }' "$PLAN" | sed '1{/^$/d}' | { echo "RELEASE 2 TO-DO (planning/Releases2Plus.md)"; cat; }
