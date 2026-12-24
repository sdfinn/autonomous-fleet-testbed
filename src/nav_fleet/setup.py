import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'nav_fleet'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
         ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/config',
         ['config/nav2_params.yaml', 'config/ekf.yaml',
          'config/detector_rfdetr.yaml',
          'config/detector_rfdetr_gazebo.yaml',
          # SLAM mode (nav2_only_launch.py slam:=true) reads this beside nav2_params.yaml.
          'config/slam_online_params.yaml']),
        (os.path.join('share', package_name, 'launch'),
         glob('launch/*.py')),
        (os.path.join('share', package_name, 'urdf'),
         glob('urdf/*.xacro') + glob('urdf/*.urdf')),
        (os.path.join('share', package_name, 'worlds'),
         glob('worlds/*.sdf')),
        (os.path.join('share', package_name, 'maps'),
         glob('maps/*.pgm') + glob('maps/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Mike',
    maintainer_email='sdfinn70@gmail.com',
    description='Fleet navigation test harness',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'nav_runner = nav_fleet.nav_runner:main',
            'metrics_collector = nav_fleet.metrics_collector:main',
            'esp32_driver = nav_fleet.esp32_driver:main',
            'scan_masker = nav_fleet.scan_masker:main',
            'slip_monitor = nav_fleet.slip_monitor:main',
            'key_teleop = nav_fleet.key_teleop:main',
            'operator_watch = nav_fleet.operator_watch:main',
            'obstacle_guard = nav_fleet.obstacle_guard:main',
            'sim_wheel_hold = nav_fleet.sim_wheel_hold:main',
            'camera_relay = nav_fleet.camera_relay:main',
            'object_detector = nav_fleet.object_detector:main',
        ],
    },
)
