#!/usr/bin/env python3
# =============================================================================
# gazebo_house_cleaning.launch.py
# =============================================================================
# Launches Gazebo Harmonic with the house room world and the TurtleBot3
# Burger (URDF TF, spawn, gz-ROS bridge).  The Gazebo GUI client is launched
# UNLESS ``headless:=true``.
#
# Usage:
#   ros2 launch house_cleaner_bringup gazebo_house_cleaning.launch.py
#   ros2 launch house_cleaner_bringup gazebo_house_cleaning.launch.py headless:=true
# =============================================================================

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.actions import IncludeLaunchDescription
from launch.actions import OpaqueFunction
from launch.actions import SetEnvironmentVariable
from launch.conditions import IfCondition
from launch.conditions import UnlessCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node


def generate_launch_description():
    tbg = get_package_share_directory('turtlebot3_gazebo')
    ros_gz_sim = get_package_share_directory('ros_gz_sim')
    BRINGUP = get_package_share_directory('house_cleaner_bringup')

    use_sim_time = LaunchConfiguration('use_sim_time', default='true')
    headless = LaunchConfiguration('headless', default='false')
    world = LaunchConfiguration('world', default='house_room.world')
    x_pose = LaunchConfiguration('x_pose', default='0.0')
    y_pose = LaunchConfiguration('y_pose', default='0.0')

    world_path = PathJoinSubstitution([BRINGUP, 'worlds', world])

    # Gazebo: server-only (-s) when headless; otherwise launch server + GUI
    # *in the same process* (no separate -g client).  A detached `gz sim -g`
    # client does not attach to the -s server (different transport/RESOURCE
    # URI), leaving the world stalled with 0 iterations on /world/.../clock.
    # Running a single `gz sim -r` instance gives both server and GUI window.
    gzserver_cmd = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(ros_gz_sim, 'launch', 'gz_sim.launch.py')
        ),
        launch_arguments={
            'gz_args': ['-r -v2 ', world_path],
            'on_exit_shutdown': 'true',
        }.items(),
        condition=UnlessCondition(LaunchConfiguration('headless', default='false')),
    )
    gzheadless_cmd = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(ros_gz_sim, 'launch', 'gz_sim.launch.py')
        ),
        launch_arguments={
            'gz_args': ['-r -s -v2 ', world_path],
            'on_exit_shutdown': 'true',
        }.items(),
        condition=IfCondition(LaunchConfiguration('headless', default='false')),
    )

    # URDF -> TF
    robot_state_publisher_cmd = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(tbg, 'launch', 'robot_state_publisher.launch.py')
        ),
        launch_arguments={'use_sim_time': use_sim_time}.items(),
    )

    # Spawn burger
    spawn_turtlebot_cmd = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=[
            '-name', 'turtlebot3_burger',
            '-file', os.path.join(tbg, 'models', 'turtlebot3_burger', 'model.sdf'),
            '-x', x_pose,
            '-y', y_pose,
            '-z', '0.01',
        ],
        output='screen',
    )

    # gz <-> ROS bridge (clock, tf, odom, scan, imu, cmd_vel)
    bridge_cmd = Node(
        package='ros_gz_bridge',
        executable='parameter_bridge',
        arguments=[
            '--ros-args',
            '-p',
            f'config_file:={os.path.join(BRINGUP, "config", "burger_bridge.yaml")}',
        ],
        output='screen',
    )

    # Resource paths so Gazebo can find the burger and custom dock models.
    set_env_resources = SetEnvironmentVariable(
        'GZ_SIM_RESOURCE_PATH',
        os.path.join(tbg, 'models')
    )
    set_env_model = SetEnvironmentVariable(
        'GZ_SIM_SYSTEM_RESOURCE_PATH',
        os.path.join(tbg, 'models')
    )
    # Software-rendering fallback (llvmpipe). run_docker.sh decides this at
    # launch time (GPU present -> 0, absent -> 1) and bakes it into the
    # container env; a launch-argument default would clobber that decision.
    # Verified 2026-12-08: forcing LIBGL_ALWAYS_SOFTWARE=0 in a GPU-less
    # container wedges ogre2's headless render thread (Sensors "Waiting for
    # init") -- /clock never flows, `create` never spawns, Nav2 waits on TF
    # forever. So: inherit the environment's value verbatim, and only let
    # libgl_software:=0/1 override when explicitly passed (non-empty).
    libgl_arg = LaunchConfiguration('libgl_software', default='')
    set_env_libgl = OpaqueFunction(
        function=lambda ctx: [
            SetEnvironmentVariable(
                'LIBGL_ALWAYS_SOFTWARE',
                ctx.launch_configurations.get('libgl_software', '')
                or os.environ.get('LIBGL_ALWAYS_SOFTWARE', ''),
            )
        ] if libgl_arg.perform(ctx) else [],
    )

    # gz-transport isolation. With --network host, gz-transport's multicast
    # discovery can livelock the server (ruby wrapper spinning ~50% CPU,
    # world names never served, `create` polling forever) -- verified twice
    # on CachyOS/Docker 29.  Pinning discovery to loopback and giving the
    # stack its own partition makes `gz sim`, the bridge, and `create`
    # agree on one vantage point. Only set when unset, so an operator's
    # explicit GZ_IP/GZ_PARTITION always wins.
    def _gz_env(ctx):
        actions = []
        if not os.environ.get('GZ_IP'):
            actions.append(SetEnvironmentVariable('GZ_IP', '127.0.0.1'))
        if not os.environ.get('GZ_PARTITION'):
            actions.append(
                SetEnvironmentVariable('GZ_PARTITION', 'house_cleaner'))
        return actions

    set_env_gz_transport = OpaqueFunction(function=_gz_env)

    ld = LaunchDescription()
    ld.add_action(DeclareLaunchArgument(
        'use_sim_time', default_value='true',
        description='Use Gazebo /clock for all nodes'))
    ld.add_action(DeclareLaunchArgument(
        'headless', default_value='false',
        description='Run without Gazebo GUI (server only)'))
    ld.add_action(DeclareLaunchArgument(
        'world', default_value='house_room.world',
        description='World file under house_cleaner_bringup/worlds'))
    ld.add_action(DeclareLaunchArgument(
        'x_pose', default_value='0.0', description='Spawn x (m)'))
    ld.add_action(DeclareLaunchArgument(
        'y_pose', default_value='0.0', description='Spawn y (m)'))
    ld.add_action(DeclareLaunchArgument(
        'libgl_software', default_value='',
        description='Force Mesa llvmpipe (1=yes, 0=no); empty = inherit env (run_docker.sh auto-detect)'))

    ld.add_action(set_env_resources)
    ld.add_action(set_env_model)
    ld.add_action(set_env_libgl)
    ld.add_action(set_env_gz_transport)
    ld.add_action(gzserver_cmd)
    ld.add_action(gzheadless_cmd)
    ld.add_action(robot_state_publisher_cmd)
    ld.add_action(spawn_turtlebot_cmd)
    ld.add_action(bridge_cmd)

    return ld