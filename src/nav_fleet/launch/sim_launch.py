# Copyright 2026 Mike
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Launch the full single-machine stack: Gazebo sim + Nav2 (Session 10 behavior).

Since Session 15 this is a thin composition of sim_only_launch.py (Gazebo, spawn, bridge,
RSP, lidar frame bridge) and nav2_only_launch.py (Nav2 bringup, delayed 13 s) so the two
halves can also run on separate machines for hardware-in-the-loop testing. Behavior and
timing of the single-machine run are unchanged.
"""
import pathlib

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration

LAUNCH_DIR = pathlib.Path(__file__).parent


def generate_launch_description():
    log_level_arg = DeclareLaunchArgument(
        'log_level', default_value='info',
        description='Forwarded to nav2_only_launch.py (e.g. debug, for stall diagnosis)',
    )

    obstacle_guard_arg = DeclareLaunchArgument(
        'obstacle_guard', default_value='false',
        description='Forwarded to sim_only_launch.py: true = the real robot\'s obstacle '
                    'guard and a stand-in for the driver\'s wheel hold run in the sim',
    )

    slam_arg = DeclareLaunchArgument(
        'slam', default_value='false',
        description='Forwarded to nav2_only_launch.py: true = SLAM mode (slam_toolbox '
                    'builds the map live, in place of the saved map and AMCL)',
    )

    # World and start spot, forwarded to sim_only_launch.py. Defaults = Mission 2's.
    world_args = [
        DeclareLaunchArgument('world', default_value='bedroom_simple.sdf',
                              description='World file in src/nav_fleet/worlds/'),
        DeclareLaunchArgument('spawn_x', default_value='-1.276',
                              description='Start spot, world x (m)'),
        DeclareLaunchArgument('spawn_y', default_value='1.2',
                              description='Start spot, world y (m)'),
        DeclareLaunchArgument('spawn_yaw', default_value='1.5708',
                              description='Start heading (rad)'),
    ]

    sim = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(str(LAUNCH_DIR / 'sim_only_launch.py')),
        launch_arguments={
            'obstacle_guard': LaunchConfiguration('obstacle_guard'),
            'world': LaunchConfiguration('world'),
            'spawn_x': LaunchConfiguration('spawn_x'),
            'spawn_y': LaunchConfiguration('spawn_y'),
            'spawn_yaw': LaunchConfiguration('spawn_yaw'),
        }.items(),
    )
    nav2 = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(str(LAUNCH_DIR / 'nav2_only_launch.py')),
        launch_arguments={
            'start_delay': '13.0',
            'log_level': LaunchConfiguration('log_level'),
            # On one machine the detector (RF-DETR) runs here too, on the processor.
            'object_detector': 'true',
            'slam': LaunchConfiguration('slam'),
        }.items(),
    )

    return LaunchDescription([
        log_level_arg,
        obstacle_guard_arg,
        slam_arg,
        *world_args,
        sim,
        nav2,
    ])
