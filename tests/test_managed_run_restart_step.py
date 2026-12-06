from __future__ import annotations

import pytest

from pqsetup.managed_run import _restart_step

ATOMS = "O 1 1 0.0 0.0 0.0 0.0 0.0 0.0 0.0 0.0 0.0\n"


@pytest.mark.parametrize(
    "text, step",
    [
        ("Step 50000\nBox 20.0 20.0 20.0\n" + ATOMS, 50000),
        ("Step 50010 Simulation_Time 100.02\nBox 20.0 20.0 20.0\n" + ATOMS, 50010),
        (
            "!META_DATA Version v1.2.0+4dcbcd54\nStep 50010 Simulation_Time 100.02\n"
            "Box 20.0 20.0 20.0\n" + ATOMS,
            50010,
        ),
        ("# a comment\n!META_DATA Version v1.2.0\n\nStep 7\n" + ATOMS, 7),
        ("!META_DATA key " + "x" * 500 + "\n" * 3 + "Step 9\n" + ATOMS, 9),
        ("!META_DATA Version v1.2.0\n" * 100 + "Step 11\n" + ATOMS, 11),
    ],
    ids=[
        "step",
        "step_with_time",
        "metadata_first",
        "comment_blank_and_metadata",
        "long_metadata_line",
        "many_metadata_lines",
    ],
)
def test_the_step_of_a_restart_file(tmp_path, text, step):
    path = tmp_path / "restart.rst"
    path.write_text(text)

    assert _restart_step(path) == step


@pytest.mark.parametrize(
    "text",
    ["", "\n\n", "Box 20.0 20.0 20.0\nStep 5\n", "Step\n", "Step many\n", "!META_DATA Version v1.2.0\n"],
    ids=["empty", "blank", "box_first", "no_number", "not_a_number", "only_metadata"],
)
def test_a_file_without_a_step_has_none(tmp_path, text):
    path = tmp_path / "restart.rst"
    path.write_text(text)

    assert _restart_step(path) is None


def test_a_missing_file_has_no_step(tmp_path):
    assert _restart_step(tmp_path / "missing.rst") is None
