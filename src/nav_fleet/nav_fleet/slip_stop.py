# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Acting on a wheel-slip verdict: stop pushing against something nobody can see.

The lidar looks at one slice about 18 cm above the floor. On 2026-12-25 the robot drove
into the star base of an office chair (only the thin center post is at that height),
the lidar reported 0.96 m of clear floor ahead, and the wheels pushed on a rug for
about 10 s until the pack sagged to 9.74 V. slip_monitor said "slip" after 2 s and
nothing used it. This file is the use.

Two parts, both pure logic with no ROS, so the robot, the simulator's stand-in for the
motor driver, and a bag replay all apply the same rule:

  SlipStop        lives in slip_monitor. A confirmed slip BLOCKS the direction the
                  wheels were pushing in (+1 forward, -1 backward). The block lasts
                  until the robot has moved away: it backed off a little, or it turned
                  far enough that "that direction" is a different one. A stop that
                  lifted as soon as the wheels stopped would let Nav2 push again two
                  seconds later, for ever.
  DirectionBlock  lives in whatever turns the wheels (esp32_driver, sim_wheel_hold).
                  It refuses a command that drives in the blocked direction and lets
                  everything else through, so Nav2's own "back up" recovery still works.

This is a safety net that reacts AFTER contact. It does not make the robot see low
things; that needs a second sensor (the front camera's depth).
"""
from nav_fleet.scan_motion import VERDICT_SLIP

# Wheel travel away from the thing, in meters, that lifts the block. Nav2's back-up
# recovery asks for 0.15 m.
BACK_OFF_M = 0.08
# Or this much turning (radians, either way, added up): the robot now faces elsewhere.
TURN_AWAY_RAD = 0.8
# A command slower than this is not "driving in that direction" (Nav2 sends tiny
# linear speeds during a turn on the spot).
BLOCK_MIN_SPEED_MPS = 0.02
# The block topic arrives at 10 Hz; a value older than this says nothing any more
# (slip_monitor has died: the robot is as it was before this file existed).
BLOCK_STALE_S = 1.0

FORWARD, BACKWARD, CLEAR = 1, -1, 0


class SlipStop:
    """Feed it every slip_monitor window; `blocked` is the direction not to drive in."""

    def __init__(self, back_off_m=BACK_OFF_M, turn_away_rad=TURN_AWAY_RAD):
        self.back_off_m = back_off_m
        self.turn_away_rad = turn_away_rad
        self.blocked = CLEAR
        self.stops = 0              # how many separate slips blocked a direction
        self._backed_off_m = 0.0
        self._turned_rad = 0.0

    def update(self, verdict, wheel_speed, yaw_rate, window_s):
        """One window: the verdict, wheel speed (m/s, forward positive), gyro rate
        (rad/s) and the window's length. Returns the blocked direction."""
        if verdict == VERDICT_SLIP:
            direction = FORWARD if wheel_speed > 0 else BACKWARD
            if direction != self.blocked:
                self.stops += 1
            self.blocked = direction
            self._backed_off_m = 0.0
            self._turned_rad = 0.0
            return self.blocked
        if self.blocked == CLEAR:
            return CLEAR
        # Travel opposite to the blocked direction counts; travel toward it does not
        # (it is being refused anyway).
        self._backed_off_m += max(0.0, -self.blocked * wheel_speed) * window_s
        self._turned_rad += abs(yaw_rate) * window_s
        if self._backed_off_m >= self.back_off_m or self._turned_rad >= self.turn_away_rad:
            self.blocked = CLEAR
        return self.blocked


def refuses(blocked, linear_x):
    """True when a command with this forward speed drives in the blocked direction."""
    return blocked != CLEAR and linear_x * blocked > BLOCK_MIN_SPEED_MPS


class DirectionBlock:
    """The wheel side: remembers the last blocked direction heard and how old it is."""

    def __init__(self):
        self.value = CLEAR
        self.time = None        # time.time() of the last message
        self.refusing = False   # last state reported, for one log line per change

    def update(self, value, now):
        self.value = FORWARD if value > 0 else BACKWARD if value < 0 else CLEAR
        self.time = now

    def blocked(self, now):
        """The direction blocked right now; CLEAR when nothing fresh has been heard."""
        if self.time is None or now - self.time >= BLOCK_STALE_S:
            return CLEAR
        return self.value

    def refuses(self, linear_x, now):
        return refuses(self.blocked(now), linear_x)
