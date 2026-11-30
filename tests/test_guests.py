import numpy as np
import pytest
from ase.geometry import get_distances

from pqsetup.guests import MIN_SEPARATION, load_guests
from pqsetup.structures import parse_pq_restart

GUEST = b"2\nhydrogen\nH 0 0 0\nH 0.74 0 0\n"


@pytest.fixture(autouse=True)
def require_pqanalysis():
    pytest.importorskip("PQAnalysis")


def test_places_fixed_count_without_moving_framework(tmp_path):
    framework = parse_pq_restart("Box 20 21 22\nC 1 0 0 0 0\n")
    result = parse_pq_restart(load_guests(framework, GUEST, 2, tmp_path))

    assert result.cell == framework.cell
    assert result.atoms[0] == framework.atoms[0]
    assert [atom.symbol for atom in result.atoms] == ["C", "H", "H", "H", "H"]
    positions = [atom.position for atom in result.atoms]
    _, distances = get_distances(positions, cell=result.cell, pbc=True)
    assert distances[1, 2] == pytest.approx(0.74, abs=1e-5)
    assert distances[3, 4] == pytest.approx(0.74, abs=1e-5)
    assert np.min(distances[0, 1:]) >= MIN_SEPARATION - 1e-6
    assert np.min(distances[1:3, 3:]) >= MIN_SEPARATION - 1e-6


@pytest.mark.parametrize(("box", "guest", "count", "error"), [
    ("Box 10 10 10 90 90 75", GUEST, 1, "orthorhombic"),
    ("", GUEST, 1, "periodic"),
    ("Box 10 10 10", GUEST + GUEST, 1, "one XYZ frame"),
    ("Box 10 10 10", GUEST, 0, "between 1 and 50"),
    ("Box 2 2 2", GUEST, 1, "too large"),
])
def test_rejects_unsupported_inputs(tmp_path, box, guest, count, error):
    framework = parse_pq_restart(f"{box}\nC 1 0 0 0 0\n")
    with pytest.raises(ValueError, match=error):
        load_guests(framework, guest, count, tmp_path)


@pytest.mark.parametrize(("guest", "count", "error"), [
    (b"", 1, "single-molecule"),
    (b"2\nincomplete\nH 0 0 0\n", 1, "one XYZ frame"),
    (b"1\ninvalid\nH one 0 0\n", 1, "valid single-molecule"),
    (b"1\ninvalid\nH nan 0 0\n", 1, "finite"),
    (b'1\nLattice="10 0 0 0 10 0 0 0 10" pbc="T T T"\nH 0 0 0\n', 1, "nonperiodic"),
    (GUEST, 51, "between 1 and 50"),
])
def test_rejects_bad_xyz_and_counts(tmp_path, guest, count, error):
    framework = parse_pq_restart("Box 20 21 22\nC 1 0 0 0 0\n")
    with pytest.raises(ValueError, match=error):
        load_guests(framework, guest, count, tmp_path)


def test_rejects_cell_without_room_for_a_guest(tmp_path):
    sites = "\n".join(
        f"C {index} 0 {x} {y} {z}"
        for index, (x, y, z) in enumerate(np.ndindex(3, 3, 3), start=1)
    )
    framework = parse_pq_restart(f"Box 3 3 3\n{sites}\n")
    with pytest.raises(ValueError, match="Could not place all guests"):
        load_guests(framework, GUEST, 1, tmp_path)


def test_places_guests_from_restored_geometry():
    from fastapi.testclient import TestClient

    from pqsetup.api import create_app

    framework = parse_pq_restart("Box 20 21 22\nC 1 0 0 0 0\n", "source.rst")
    with TestClient(create_app()) as client:
        result = client.post(
            "/api/structure/guests",
            files={
                "framework": ("framework.json", framework.model_dump_json()),
                "guest": ("hydrogen.xyz", GUEST),
            },
            data={"count": "1"},
        )
    assert result.status_code == 200
    loaded = parse_pq_restart(result.text)
    assert loaded.cell == framework.cell
    assert [atom.symbol for atom in loaded.atoms] == ["C", "H", "H"]
