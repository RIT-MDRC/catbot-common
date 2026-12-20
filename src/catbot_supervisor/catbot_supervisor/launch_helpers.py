"""Declare launch arguments from a defaults dict, one implementation.

Every supervisor/policy launch file used to reimplement the same
defaults-dict -> DeclareLaunchArgument + ParameterValue loop.
Launch imports stay inside the functions so the shared core
remains importable without ROS (unit tests, tooling).
"""

import importlib
from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from launch.actions import DeclareLaunchArgument
    from launch_ros.parameter_descriptions import ParameterValue


def declare_defaults(
    defaults: Mapping[str, object], exclude: Collection[str] = ()
) -> "list[DeclareLaunchArgument]":
    """DeclareLaunchArgument for each default, bool as true/false."""
    declare_launch_argument = importlib.import_module(
        "launch.actions"
    ).DeclareLaunchArgument

    return [
        declare_launch_argument(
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
    launch_configuration = importlib.import_module(
        "launch.substitutions"
    ).LaunchConfiguration
    parameter_value = importlib.import_module(
        "launch_ros.parameter_descriptions"
    ).ParameterValue

    return {
        name: parameter_value(launch_configuration(name), value_type=type(value))
        for name, value in defaults.items()
        if name not in exclude
    }
