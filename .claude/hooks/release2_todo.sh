#!/bin/bash
# Prints the Release 2 to-do table (every item, with its status) as plain text.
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

# --- The steps of the item in progress (Mike, 2026-12-26: "also create a step table
# for the current item at start up ... and an even more detailed table of the remaining
# steps") --- read from the same section: rows | item.step | what | status | under
# "**Item N in steps". A step's status starts with "done", "in progress" or "to do";
# whatever follows on the row is the detail, printed for the steps not yet done. Steps
# are numbered in the order they are done (Mike, 2026-12-26), so the table reads top to
# bottom; a fourth column (a step'"'"'s old number) is not printed.
awk -F'|' '
  function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
  function mark(st) { return (st ~ /^done/) ? "[x]" : (st ~ /^in progress/) ? "[>]" : "[ ]" }
  function short(s) { sub(/ \(.*/, "", s); sub(/\. .*/, "", s); return s }
  /^### Release 2, re-planned/ { on = 1; next }
  on && /^### /                { exit }
  on && !item && $2 ~ /^ *[0-9]+ *$/ && trim($4) == "in progress" { item = trim($2); name = trim($3) }
  on && item && $2 ~ ("^ *" item "\\.[0-9]+ *$") {
    n++; num[n] = trim($2); what[n] = trim($3); st[n] = trim($4)
  }
  END {
    if (!item || n == 0) exit
    printf "\nITEM %s IN STEPS: %s\n", item, name
    for (i = 1; i <= n; i++) {
      printf "  %s %-5s %s\n", mark(st[i]), num[i], short(what[i])
      if (st[i] ~ /^done/) done++
    }
    printf "\n  %d of %d steps done. Steps are numbered in the order they are done; a change of order is discussed with Mike first, then renumbered in the plan.\n", done, n
    printf "\nITEM %s, THE STEPS NOT YET DONE, IN DETAIL\n", item
    for (i = 1; i <= n; i++) {
      if (st[i] ~ /^done/) continue
      printf "\n  %s %s  %s\n", mark(st[i]), num[i], what[i]
      detail = st[i]; sub(/^(in progress|to do)[.: ]*/, "", detail)
      if (detail != "") printf "      So far: %s\n", detail
    }
  }' "$PLAN"
