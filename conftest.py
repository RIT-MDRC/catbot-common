"""Keep ROS collection explicit; selecting ROS requires working bindings."""

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


def pytest_ignore_collect(collection_path: Path, config: "pytest.Config") -> bool:
    return collection_path.name.startswith(
        "test_ros_"
    ) and "ros" not in config.option.markexpr.replace("not ros", "")
