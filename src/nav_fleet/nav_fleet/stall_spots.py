# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Two stalls at one spot: give that goal up.

The stall response (stall_response.py) backs the robot out and hands the wheels back
to Nav2, whose map still shows clear floor where the unseen thing stands, so Nav2
drives straight back in. Whoever sends the goals keeps one of these per goal and tells
it where the robot stood at each stall; the second stall near an earlier one means
this goal is not reachable today (agreed with Mike, 2026-12-26). Nothing is marked on
the map: a mapping run takes its next goal, a mission decides for itself.

Pure logic, no ROS.
"""
import math

SAME_SPOT_M = 0.30
STALLS_AT_ONE_SPOT = 2

GAVE_UP = 'GAVE UP (stalled twice at one spot)'


class StallSpots:

    def __init__(self, same_spot_m=SAME_SPOT_M, limit=STALLS_AT_ONE_SPOT):
        self.same_spot_m = same_spot_m
        self.limit = limit
        self.spots = []

    def new_goal(self):
        self.spots = []

    def stalled(self, xy):
        """Record a stall at xy. True when the goal should now be given up."""
        near = sum(1 for spot in self.spots if math.dist(spot, xy) <= self.same_spot_m)
        self.spots.append(tuple(xy))
        return near + 1 >= self.limit
