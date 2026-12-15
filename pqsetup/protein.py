"""Adapter for the guided protein workflow."""

from functools import cache
from pathlib import Path

from .amber import AmberImport, amber_available, import_amber


class ProteinImport(AmberImport):
    water_molecules: int
    ions: int


@cache
def protein_available() -> bool:
    try:
        import openmm  # noqa: F401
        from PQAnalysis.io.protein import prepare_protein
    except ImportError:
        return False
    return callable(prepare_protein) and amber_available()


def prepare_protein_import(source: Path, output: Path, padding_nm: float) -> ProteinImport:
    from PQAnalysis.io.protein import prepare_protein

    with source.open() as stream:
        for line in stream:
            if line.startswith("ENDMDL"):
                break
            if line.startswith(("ATOM  ", "HETATM")) and line[16:17] not in {" ", ""}:
                raise ValueError("Resolve alternate atom locations in the first PDB model before preparing.")
    try:
        prepared = prepare_protein(source, output, padding_nm=padding_nm)
    except (ValueError, IndexError, KeyError) as error:
        raise ValueError(
            "Could not prepare this PDB with ff14SB/TIP3P. Check for missing heavy atoms or unsupported residues."
        ) from error
    result = import_amber(prepared.topology, prepared.coordinates, output)
    return ProteinImport(
        **result.model_dump(), water_molecules=prepared.water_molecules, ions=prepared.ions,
    )
