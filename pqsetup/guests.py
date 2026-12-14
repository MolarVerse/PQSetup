"""Fixed-count guest placement for orthorhombic periodic structures."""

from functools import cache
from io import StringIO
from pathlib import Path

import numpy as np
from ase.io import read

from .models import Atom, Structure
from .structures import format_pq_restart

MAX_GUESTS = 50
MIN_SEPARATION = 1.5


@cache
def guests_available() -> bool:
    try:
        from PQAnalysis.atomic_system import AtomicSystem
    except ImportError:
        return False
    return callable(getattr(AtomicSystem, "fit_atomic_system", None))


def load_guests(
    framework: Structure, guest_data: bytes, count: int, workdir: Path,
) -> str:
    from PQAnalysis.atomic_system.exceptions import AtomicSystemError
    from PQAnalysis.exceptions import PQException
    from PQAnalysis.io import read_restart_file

    if not 1 <= count <= MAX_GUESTS:
        raise ValueError(f"Choose between 1 and {MAX_GUESTS} guest molecules.")
    if not framework.cell or not all(framework.periodic) or framework.cell_generated:
        raise ValueError("Load a periodic framework first.")
    cell = np.asarray(framework.cell)
    if not np.isfinite(cell).all() or np.any(np.diag(cell) <= 0):
        raise ValueError("The framework cell must have finite, positive lengths.")
    if not np.allclose(cell, np.diag(np.diag(cell)), atol=1e-6, rtol=0):
        raise ValueError("Guest placement currently requires an orthorhombic cell.")
    if not 1 <= len(framework.atoms) <= 20000:
        raise ValueError("The framework must contain 1–20,000 atoms.")

    lines = guest_data.decode("utf-8").splitlines()
    try:
        size = int(lines[0])
    except (IndexError, ValueError) as error:
        raise ValueError("Choose a single-molecule XYZ file.") from error
    if not 1 <= size <= 64 or len(lines) < size + 2 or any(
        line.strip() for line in lines[size + 2:]
    ):
        raise ValueError("Use one XYZ frame containing 1–64 atoms.")
    try:
        guest = read(StringIO("\n".join(lines)), format="extxyz")
    except (ValueError, KeyError, IndexError, OSError, StopIteration) as error:
        raise ValueError("Choose a valid single-molecule XYZ file.") from error
    if len(guest) != size or any(guest.pbc) or not guest.numbers.all():
        raise ValueError("The XYZ must describe one nonperiodic molecule.")
    positions = guest.get_positions()
    if not np.isfinite(positions).all():
        raise ValueError("Guest coordinates must be finite.")
    guest_atoms = [
        Atom(symbol=symbol, position=position.tolist())
        for symbol, position in zip(guest.get_chemical_symbols(), positions, strict=True)
    ]
    diameter = np.linalg.norm(positions[:, None] - positions, axis=-1).max()
    if diameter + MIN_SEPARATION >= np.diag(cell).min():
        raise ValueError("The guest is too large for this cell. Build a larger supercell.")

    host_atoms = [Atom(symbol=atom.symbol, position=atom.position) for atom in framework.atoms]
    if not np.isfinite([a.position for a in host_atoms]).all():
        raise ValueError("Framework coordinates must be finite.")
    host_path = workdir / "framework.rst"
    guest_path = workdir / "guest.rst"
    host_path.write_text(format_pq_restart(framework.model_copy(update={"atoms": host_atoms})))
    guest_path.write_text(format_pq_restart(Structure(atoms=guest_atoms)))
    try:
        host_system = read_restart_file(str(host_path))
        guest_system = read_restart_file(str(guest_path))
        fitted = host_system.fit_atomic_system(
            guest_system, number_of_additions=count, max_iterations=100,
            distance_cutoff=MIN_SEPARATION, rotation_angle_step=90,
        )
    except AtomicSystemError as error:
        raise ValueError("Could not place all guests. Try fewer molecules or a larger cell.") from error
    except PQException as error:
        raise ValueError("PQAnalysis could not read the framework or guest geometry.") from error
    loaded = list(host_atoms)
    for molecule in [fitted] if count == 1 else fitted:
        loaded.extend(
            Atom(symbol=atom.symbol, position=position.tolist())
            for atom, position in zip(guest_atoms, molecule.pos, strict=True)
        )
    return format_pq_restart(framework.model_copy(update={"atoms": loaded}))
