#!/usr/bin/env python3
# =============================================================================
# warehouse_cleaning.launch.py - Warehouse AMR stack (feat/warehouse-amr-rfid)
# =============================================================================
# Same proven stack as house_cleaning.launch.py (Gazebo + SLAM + Nav2 +
# battery_sim + docking_controller), with three swaps:
#
#   * world  warehouse_room.world (12x8 m hall, two shelf rows, NE dock)
#   * mission mission_supervisor (coverage cleaning)
#        -> warehouse_inspector (station tour + RFID scan-to-inventory)
#   * adds warehouse_rfid_sim (/rfid/readings, /scan_station)
#
# Everything else -- lifecycle bringup retry loops, cmd_vel chain,
# TF/bridge wiring, Foxglove -- is identical to the house stack by
# construction: this file includes the same nodes with the same
# parameters.  Keep the two launch files in sync when changing the
# shared stack; only the swaps above should differ.
#
# Usage:
#   ros2 launch house_cleaner_bringup warehouse_cleaning.launch.py
#   ros2 launch house_cleaner_bringup warehouse_cleaning.launch.py headless:=true
# =============================================================================

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    ExecuteProcess,
    IncludeLaunchDescription,
)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import (
    AndSubstitution,
    EqualsSubstitution,
    LaunchConfiguration,
    NotSubstitution,
)
from launch_ros.actions import Node

BRINGUP = get_package_share_directory('house_cleaner_bringup')
NAV2_PARAMS = os.path.join(BRINGUP, 'config', 'nav2_params.yaml')
SLAM_PARAMS = os.path.join(BRINGUP, 'config', 'slam_toolbox_gazebo_params.yaml')


def _is(mode):
    return EqualsSubstitution(LaunchConfiguration('mode'), mode)


def generate_launch_description():
    use_sim_time = LaunchConfiguration('use_sim_time')
    headless = LaunchConfiguration('headless')
    gui = LaunchConfiguration('gui')
    drain = LaunchConfiguration('battery_drain_rate')
    charge = LaunchConfiguration('battery_charge_rate')
    low = LaunchConfiguration('battery_low_threshold')
    target = LaunchConfiguration('battery_charge_target')
    mission_loop = LaunchConfiguration('mission_loop')
    dock_x = LaunchConfiguration('dock_x')
    dock_y = LaunchConfiguration('dock_y')
    dock_yaw = LaunchConfiguration('dock_yaw')

    # 1. Simulation (warehouse world, spawn on the centreline aisle)
    gazebo_include = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(BRINGUP, 'launch', 'gazebo_house_cleaning.launch.py')
        ),
        launch_arguments={
            'use_sim_time': use_sim_time,
            'world': 'warehouse_room.world',
            'x_pose': '0.0',
            'y_pose': '0.0',
            'headless': headless,
        }.items(),
        condition=IfCondition(_is('sim')),
    )

    # 2. SLAM (sim-only) + retry-loop activation (identical to house stack)
    slam_toolbox = Node(
        package='slam_toolbox',
        executable='async_slam_toolbox_node',
        name='slam_toolbox',
        output='screen',
        parameters=[SLAM_PARAMS],
        condition=IfCondition(_is('sim')),
    )
    slam_activate = ExecuteProcess(
        cmd=['bash', '-c',
             'for i in $(seq 1 120); do '
             'timeout 10 ros2 lifecycle set /slam_toolbox configure '
             '>/dev/null 2>&1 && break; sleep 1; done; '
             'for j in $(seq 1 120); do '
             'timeout 10 ros2 lifecycle set /slam_toolbox activate '
             '>/dev/null 2>&1 && break; sleep 1; done'],
        output='screen',
        condition=IfCondition(_is('sim')),
    )

    # 3. Nav2 (mode-independent) -- identical wiring to the house stack
    controller = Node(
        package='nav2_controller', executable='controller_server',
        name='controller_server', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
        remappings=[('cmd_vel', 'cmd_vel_nav')],
    )
    smoother = Node(
        package='nav2_smoother', executable='smoother_server',
        name='smoother_server', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
    )
    planner = Node(
        package='nav2_planner', executable='planner_server',
        name='planner_server', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
    )
    behavior = Node(
        package='nav2_behaviors', executable='behavior_server',
        name='behavior_server', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
        remappings=[('cmd_vel', 'cmd_vel_nav')],
    )
    bt_navigator = Node(
        package='nav2_bt_navigator', executable='bt_navigator',
        name='bt_navigator', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
    )
    waypoint = Node(
        package='nav2_waypoint_follower', executable='waypoint_follower',
        name='waypoint_follower', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
    )
    vel_smoother = Node(
        package='nav2_velocity_smoother', executable='velocity_smoother',
        name='velocity_smoother', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
        remappings=[('cmd_vel', 'cmd_vel_nav')],
    )
    collision_monitor = Node(
        package='nav2_collision_monitor', executable='collision_monitor',
        name='collision_monitor', output='screen',
        parameters=[NAV2_PARAMS, {'use_sim_time': use_sim_time}],
    )
    nav2_nodes = [
        'controller_server', 'smoother_server', 'planner_server',
        'behavior_server', 'bt_navigator', 'waypoint_follower',
        'velocity_smoother', 'collision_monitor',
    ]
    nav2_bringup_cmds = []
    for n in nav2_nodes:
        nav2_bringup_cmds.append(
            f'for i in $(seq 1 120); do '
            f'timeout 10 ros2 lifecycle set /{n} configure >/dev/null 2>&1 '
            f'&& break; sleep 1; done; '
            f'for j in $(seq 1 120); do '
            f'timeout 10 ros2 lifecycle set /{n} activate >/dev/null 2>&1 '
            f'&& break; sleep 1; done; '
        )
    nav2_bringup_cmds.append('echo "Nav2 lifecycle bringup complete"')
    nav2_activate = ExecuteProcess(
        cmd=['bash', '-c', ' '.join(nav2_bringup_cmds)],
        output='screen',
    )

    # 4. Battery (sim vs real, same as house stack)
    battery_sim = Node(
        package='house_cleaner_battery',
        executable='battery_sim',
        name='battery',
        output='screen',
        parameters=[{
            'use_sim_time': use_sim_time,
            'drain_rate': drain,
            'charge_rate': charge,
            'low_threshold': low,
            'charge_target': target,
        }],
        condition=IfCondition(_is('sim')),
    )
    battery_hw = Node(
        package='house_cleaner_battery',
        executable='battery_hw',
        name='battery',
        output='screen',
        parameters=[{'use_sim_time': use_sim_time}],
        condition=IfCondition(_is('real')),
    )

    # 5. Docking controller (unchanged -- same creep/undock contract)
    docking = Node(
        package='house_cleaner_docking',
        executable='docking_controller',
        name='docking_controller',
        output='screen',
        parameters=[{
            'use_sim_time': use_sim_time,
            'velocity_topic': '/cmd_vel_nav',
            # Warehouse hall is 12x8 m: the creep starts further from the
            # dock face after a long tour and SLAM drift, so allow more
            # travel + one extra attempt vs the house defaults (0.04 m/s
            # x 45 s = 1.8 m range; verified 2026-12-08 a 30 s creep timed
            # out at front=0.44 m from a drifted pose).
            'creep.timeout': 45.0,
            'creep.max_attempts': 3,
        }],
    )

    # 6. Warehouse mission: inspector + RFID reader sim (the swap)
    inspector = Node(
        package='house_cleaner_warehouse',
        executable='warehouse_inspector',
        name='warehouse_inspector',
        output='screen',
        parameters=[{
            'use_sim_time': use_sim_time,
            'battery.low_threshold': low,
            'battery.charge_target': target,
            'mission.return_budget': LaunchConfiguration('mission_return_budget'),
            'inspector.loop': mission_loop,
            'dock.x': dock_x,
            'dock.y': dock_y,
            'dock.yaw': dock_yaw,
        }],
    )
    rfid_sim = Node(
        package='house_cleaner_warehouse',
        executable='warehouse_rfid_sim',
        name='warehouse_rfid_sim',
        output='screen',
        parameters=[{'use_sim_time': use_sim_time}],
        condition=IfCondition(_is('sim')),
    )

    # 7. GUI (same as house stack)
    rviz2 = ExecuteProcess(
        cmd=['rviz2', '-d', os.path.join(BRINGUP, 'config', 'house_cleaning.rviz'),
             '--ros-args', '-p', 'use_sim_time:=true'],
        output='screen',
        condition=IfCondition(AndSubstitution(
            LaunchConfiguration('gui'), NotSubstitution(headless))),
    )
    foxglove = Node(
        package='foxglove_bridge', executable='foxglove_bridge',
        name='foxglove_bridge', output='screen',
        parameters=[{
            'port': 8765, 'address': '0.0.0.0',
            'num_threads': 2, 'max_qos_depth': 10,
            # Read-only remote access (see house_cleaning.launch.py).
            'capabilities': ['connectionGraph', 'assets'],
            'service_whitelist': ['(?!)'], 'param_whitelist': ['(?!)'],
            'client_topic_whitelist': ['(?!)'],
        }],
        condition=IfCondition(gui),
    )

    ld = LaunchDescription()
    for arg in _declare_args():
        ld.add_action(arg)
    for act in (gazebo_include, slam_toolbox, slam_activate, controller,
                smoother, planner, behavior, bt_navigator, waypoint,
                vel_smoother, collision_monitor, nav2_activate,
                battery_sim, battery_hw, docking, inspector, rfid_sim,
                rviz2, foxglove):
        ld.add_action(act)
    return ld


def _declare_args():
    return [
        DeclareLaunchArgument('mode', default_value='sim',
                              description='sim (Gazebo) or real (hardware)'),
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        DeclareLaunchArgument('headless', default_value='false'),
        DeclareLaunchArgument('gui', default_value='true'),
        DeclareLaunchArgument('battery_drain_rate', default_value='0.20'),
        DeclareLaunchArgument('battery_charge_rate', default_value='0.80'),
        DeclareLaunchArgument('battery_low_threshold', default_value='40.0'),
        DeclareLaunchArgument('battery_charge_target', default_value='95.0'),
        DeclareLaunchArgument(
            'mission_loop', default_value='false',
            description='true: after final dock, undock and run the tour again'),
        DeclareLaunchArgument(
            'mission_return_budget', default_value='180.0',
            description='Wall-clock seconds for the whole RETURNING nav phase'),
        # Warehouse dock: centre (5.0, 3.75) on the north-east wall.
        DeclareLaunchArgument('dock_x', default_value='5.0'),
        DeclareLaunchArgument('dock_y', default_value='3.75'),
        DeclareLaunchArgument('dock_yaw', default_value='1.57079632679'),
    ]
