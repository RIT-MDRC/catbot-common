"""Reader for the build stamp both machine build scripts write.

Format is key=value lines (head, common, built_at, scope, jobs) at
install/.catbot-build-stamp, written only after a successful full
build. Supervisor status uses the head to prove both machines run
the same common commit; a missing or malformed stamp is reported
as unknown, never guessed.
"""

from pathlib import Path

STAMP_RELATIVE_PATH = Path("install/.catbot-build-stamp")


def read_build_stamp(workspace: str | Path) -> dict[str, str]:
    """Return the stamp fields for a workspace, or {} if unreadable."""
    try:
        text = (Path(workspace) / STAMP_RELATIVE_PATH).read_text()
    except OSError:
        return {}
    fields = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip():
            fields[key.strip()] = value.strip()
    return fields


def stamp_head(workspace: str | Path) -> str | None:
    """The git head the last successful full build recorded, or None."""
    return read_build_stamp(workspace).get("head") or None
