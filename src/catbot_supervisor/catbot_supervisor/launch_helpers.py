"""Declare launch arguments from a defaults dict, one implementation.

Every supervisor/policy launch file used to reimplement the same
defaults-dict -> DeclareLaunchArgument + ParameterValue loop.
Launch imports stay inside the functions so the shared core
remains importable without ROS (unit tests, tooling).
"""

from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from launch.actions import DeclareLaunchArgument
    from launch_ros.parameter_descriptions import ParameterValue


def declare_defaults(
    defaults: Mapping[str, object], exclude: Collection[str] = ()
) -> "list[DeclareLaunchArgument]":
    """DeclareLaunchArgument for each default, bool as true/false."""
    from launch.actions import DeclareLaunchArgument

    return [
        DeclareLaunchArgument(
            name,
            default_value=str(value).lower() if isinstance(value, bool) else str(value),
        )
        for name, value in defaults.items()
        if name not in exclude
    ]


def parameters_from(
    defaults: Mapping[str, object], exclude: Collection[str] = ()
) -> "dict[str, ParameterValue]":
    """Node parameters dict reading each default back as its own type."""
    from launch.substitutions import LaunchConfiguration
    from launch_ros.parameter_descriptions import ParameterValue

    return {
        name: ParameterValue(LaunchConfiguration(name), value_type=type(value))
        for name, value in defaults.items()
        if name not in exclude
    }
