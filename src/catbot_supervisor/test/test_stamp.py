"""Build stamp reader: exact format both build scripts write."""

from catbot_supervisor.stamp import read_build_stamp, stamp_head


def _write_stamp(workspace, text):
    stamp = workspace / "install/.catbot-build-stamp"
    stamp.parent.mkdir(parents=True)
    stamp.write_text(text)


def test_reads_written_stamp(tmp_path):
    _write_stamp(
        tmp_path,
        "head=dec0100\nbuilt_at=2026-12-15T00:00:00Z\nscope=full\njobs=4\n",
    )
    assert read_build_stamp(tmp_path) == {
        "head": "dec0100",
        "built_at": "2026-12-15T00:00:00Z",
        "scope": "full",
        "jobs": "4",
    }
    assert stamp_head(tmp_path) == "dec0100"


def test_missing_stamp_is_unknown_not_guessed(tmp_path):
    assert read_build_stamp(tmp_path) == {}
    assert stamp_head(tmp_path) is None


def test_malformed_lines_are_ignored(tmp_path):
    _write_stamp(tmp_path, "not a stamp line\nhead=\n=orphan\n")
    assert stamp_head(tmp_path) is None
