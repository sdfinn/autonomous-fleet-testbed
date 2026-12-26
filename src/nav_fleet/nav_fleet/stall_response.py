# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""What the robot does about a stall: stop, wait, back out, carry on.

slip_stop.py refuses to push on once the wheels have slipped. That alone leaves the
robot touching the thing, with Nav2 deciding what comes next. This file adds the
robot's own answer (agreed with Mike, 2026-12-26):

  1. STOP at once and WAIT a few seconds. A stalled motor draws several times its
     running current and the pack voltage falls while it does (against the desk chair
     on 2026-12-25: 11.75 V down to 9.74 V); with the load gone it rises again.
  2. When the pack has come back, BACK OUT about 10 cm by our own command.
  3. Hand the wheels back to Nav2.

Two things start it:

  a slip block   slip_monitor says the wheels turn and the walls do not move.
  a voltage sag  the pack is well under its resting voltage for a second while a drive
                 is commanded. This needs no lidar, so it also works in a plain
                 corridor where the slip check has nothing to measure. Measured on the
                 robot: driving straight costs about 0.2 V, turning about 0.4 V, the
                 chair stall 2.0 V.

Pure logic, no ROS: esp32_driver and the simulator's sim_wheel_hold both step it. The
simulator has no pack, so there only the slip side works.

Each stall is counted (`stalls`); the goal sender gives a goal up after two stalls at
one spot (stall_spots.py).
"""
from nav_fleet.slip_stop import CLEAR

# A pack this far under its resting voltage, for this long, with a drive commanded.
SAG_V = 1.0
SAG_HOLD_S = 1.0
# Under this voltage with a drive commanded counts as a sag whatever the resting
# voltage was (the driver's critical line; an empty pack is judged at rest).
SAG_FLOOR_V = 9.9
# The pack counts as "at rest" once no motion has been commanded for this long.
REST_SETTLE_S = 1.0
# The wait: never shorter than this, and until the pack is back above the line the
# driver needs to start a mission.
WAIT_MIN_S = 3.0
RECOVERED_V = 10.5
# The back-out. Distance is commanded speed times time (speed is true to ~5% on this
# robot); if the wheels slip backward too, slip_monitor says so and the back-out ends.
BACK_OUT_M = 0.10
BACK_OUT_SPEED_MPS = 0.10
BACK_OUT_LIMIT_S = 6.0          # total, holds included
# Below these a command is not a drive.
DRIVE_MIN_MPS = 0.02
TURN_MIN_RADPS = 0.05

IDLE, WAITING, BACKING = 'idle', 'waiting', 'backing'
STOP = (0.0, 0.0)


class StallResponse:
    """Step it about ten times a second. `step` returns None while Nav2's own commands
    may pass, or the (linear, angular) command to send in their place."""

    def __init__(self):
        self.state = IDLE
        self.stalls = 0             # how many stalls were answered
        self.cause = None           # 'slip' or 'sag', of the latest stall
        self.direction = CLEAR      # the direction the robot was pushing in
        self.rest_volts = None      # the pack's voltage when last at rest
        self._last_blocked = CLEAR
        self._rest_since = None
        self._sag_since = None
        self._state_since = 0.0
        self._last_step = None
        self._backed_m = 0.0

    @property
    def active(self):
        """True while the response, not Nav2, commands the wheels."""
        return self.state != IDLE

    def _begin(self, now, direction, cause):
        self.state = WAITING
        self.direction = direction
        self.cause = cause
        self.stalls += 1
        self._state_since = now
        self._sag_since = None

    def _sagging(self, now, driving, volts):
        """True once the pack has been in a sag for SAG_HOLD_S with a drive commanded."""
        if volts is None or not driving:
            self._sag_since = None
            return False
        low = volts < SAG_FLOOR_V or (
            self.rest_volts is not None and volts < self.rest_volts - SAG_V)
        if not low:
            self._sag_since = None
            return False
        if self._sag_since is None:
            self._sag_since = now
        return now - self._sag_since >= SAG_HOLD_S

    def step(self, now, blocked, linear_x, angular_z, volts=None, held=False):
        """`blocked`: slip_monitor's blocked direction (+1, -1, 0). `linear_x`,
        `angular_z`: what Nav2 is asking for. `volts`: the pack right now, None where
        there is no pack. `held`: something else holds the wheels (obstacle guard)."""
        dt = 0.0 if self._last_step is None else max(0.0, now - self._last_step)
        self._last_step = now
        new_block = blocked != CLEAR and blocked != self._last_blocked
        self._last_blocked = blocked
        driving = abs(linear_x) > DRIVE_MIN_MPS or abs(angular_z) > TURN_MIN_RADPS

        if self.state == IDLE:
            if driving:
                self._rest_since = None
            else:
                if self._rest_since is None:
                    self._rest_since = now
                if volts is not None and now - self._rest_since >= REST_SETTLE_S:
                    self.rest_volts = volts
            if new_block:
                self._begin(now, blocked, 'slip')
                return STOP
            if self._sagging(now, driving, volts):
                direction = 1 if linear_x > DRIVE_MIN_MPS else \
                    -1 if linear_x < -DRIVE_MIN_MPS else CLEAR
                self._begin(now, direction, 'sag')
                return STOP
            return None

        if self.state == WAITING:
            waited = now - self._state_since >= WAIT_MIN_S
            recovered = volts is None or volts >= RECOVERED_V
            if waited and recovered:
                if self.direction == CLEAR:      # a turn on the spot: nothing to leave
                    self.state = IDLE
                    return STOP
                self.state = BACKING
                self._state_since = now
                self._backed_m = 0.0
                return (-self.direction * BACK_OUT_SPEED_MPS, 0.0)
            return STOP

        # BACKING
        if new_block and blocked == -self.direction:
            # Stuck that way too: a stall of its own. Stop and wait again.
            self._begin(now, blocked, 'slip')
            return STOP
        if now - self._state_since >= BACK_OUT_LIMIT_S:
            self.state = IDLE
            return None
        if held:
            return STOP
        self._backed_m += BACK_OUT_SPEED_MPS * dt
        if self._backed_m >= BACK_OUT_M:
            self.state = IDLE
            return None
        return (-self.direction * BACK_OUT_SPEED_MPS, 0.0)
