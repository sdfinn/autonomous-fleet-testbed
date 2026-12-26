# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""sim_wheel_hold — the simulator's stand-in for the real motor driver's wheel hold.

On the real robot, obstacle_guard publishes /robot_001/obstacle_hold and esp32_driver
obeys it: while the hold is True (or, on a mission, silent) every command becomes a
stop. Gazebo replaces esp32_driver, so in the simulator nothing applied that hold and
no test could put anything in the robot's way.

This node is that one behaviour and nothing else. It sits between Nav2 and Gazebo:

    Nav2 -> /robot_001/cmd_vel -> [sim_wheel_hold] -> /robot_001/cmd_vel_wheels -> Gazebo

and uses the same HoldInput rule as the real driver (nav_fleet.hold_input), so "held",
"released" and "the guard went silent" mean exactly what they mean on the robot. As on
the robot, Nav2 is not told: it keeps commanding and carries on when the hold lifts.

Started by sim_only_launch.py with obstacle_guard:=true, which also points the Gazebo
bridge at /robot_001/cmd_vel_wheels.
"""
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from std_msgs.msg import Bool, Int8, Int32

from nav_fleet.hold_input import HoldInput
from nav_fleet.slip_stop import DirectionBlock
from nav_fleet.stall_response import StallResponse

# Nav2's last command counts as "still asked for" this long (it sends 20 a second).
CMD_FRESH_S = 0.5
STALL_TICK_S = 0.1


class SimWheelHold(Node):

    def __init__(self):
        super().__init__('sim_wheel_hold')
        # True (the default, as on a real mission): no word from the guard = no motion.
        self.declare_parameter('obstacle_guard_required', True)
        self._hold = HoldInput('/robot_001/obstacle_hold', 'obstacle in the path',
                               'no obstacle guard running')
        self.holds = 0
        # The driver's other rule: slip_monitor's blocked direction (slip_stop.py).
        self._slip_block = DirectionBlock()
        self.slip_refusals = 0
        # The driver's answer to a stall: stop, wait, back out, hand back to Nav2
        # (stall_response.py). No pack in the simulator, so only the slip side acts.
        self._stall = StallResponse()
        self._stall_state = self._stall.state
        self._last_cmd = (0.0, 0.0, 0.0)        # linear, angular, time.time()
        self._stall_pub = self.create_publisher(Int32, '/robot_001/stall/count', 10)
        self.create_timer(STALL_TICK_S, self._stall_tick)
        self.create_subscription(Int8, '/robot_001/slip/blocked', self._slip_block_cb, 10)
        self._pub = self.create_publisher(Twist, '/robot_001/cmd_vel_wheels', 10)
        self.create_subscription(Twist, '/robot_001/cmd_vel', self._cmd_cb, 10)
        self.create_subscription(Bool, self._hold.topic, self._hold_cb, 10)
        self.get_logger().info(
            'sim_wheel_hold up — /robot_001/cmd_vel -> /robot_001/cmd_vel_wheels, '
            'zeroed while /robot_001/obstacle_hold says so')

    def _holding(self):
        """True while the wheels are held. Logs each change, like the real driver."""
        held, reason = self._hold.state(
            time.time(), self.get_parameter('obstacle_guard_required').value)
        if held != self._hold.held:
            self._hold.held = held
            if held:
                self.holds += 1
                self.get_logger().warn(f'sim_wheel_hold: wheels HELD — {reason}')
            else:
                self.get_logger().info(
                    f'sim_wheel_hold: hold released — not ({self._hold.when_true})')
        return held

    def _hold_cb(self, msg):
        was_holding = self._holding()
        self._hold.update(msg.data, time.time())
        if not was_holding and self._holding():
            # Do not wait for the next cmd_vel to stop the wheels (the driver's rule).
            self._pub.publish(Twist())

    def _slip_block_cb(self, msg):
        was = self._slip_block.blocked(time.time())
        self._slip_block.update(msg.data, time.time())
        if msg.data != 0 and was == 0:
            self._pub.publish(Twist())

    def _stall_tick(self):
        """Step the stall response; while it is active it, not Nav2, drives."""
        now = time.time()
        linear, angular, when = self._last_cmd
        if now - when > CMD_FRESH_S:
            linear = angular = 0.0
        held = self._holding()
        command = self._stall.step(now, self._slip_block.blocked(now), linear, angular,
                                   volts=None, held=held)
        self._stall_pub.publish(Int32(data=self._stall.stalls))
        if self._stall.state != self._stall_state:
            self._stall_state = self._stall.state
            self.get_logger().warn(
                f'sim_wheel_hold: stall response {self._stall.state} '
                f'(stall {self._stall.stalls}, {self._stall.cause})')
        if command is not None:
            out = Twist()
            if not held:
                out.linear.x, out.angular.z = command
            self._pub.publish(out)

    def _cmd_cb(self, msg):
        self._last_cmd = (msg.linear.x, msg.angular.z, time.time())
        if self._stall.active:
            return                      # _stall_tick commands the wheels for now
        if self._holding():
            self._pub.publish(Twist())
            return
        refusing = self._slip_block.refuses(msg.linear.x, time.time())
        if refusing != self._slip_block.refusing:
            self._slip_block.refusing = refusing
            if refusing:
                self.slip_refusals += 1
                self.get_logger().warn(
                    'sim_wheel_hold: command REFUSED — wheels slipped against something '
                    'in that direction')
        self._pub.publish(Twist() if refusing else msg)


def main(args=None):
    rclpy.init(args=args)
    node = SimWheelHold()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
