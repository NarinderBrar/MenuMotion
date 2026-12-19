"""Coordinate files to asset builds, deterministically (plan Phase 7, increment C).

Atoms and bonds are copied from the file: PDB ATOM/HETATM coordinates and CONECT
records, or XYZ coordinates (which state no bonds, so none are drawn). Nothing here
calls a model, infers connectivity from distances, or adds atoms. Angstrom input is
stored in nanometres. Supported scope: small structures up to 2000 atoms; no
secondary-structure, surface or cartoon representations yet, and no intake route
that supplies structure files (a paper-linked upload path is still to be built).
"""

from typing import Literal

from menumotion_specs.models import (
    AssetBuildSpec,
    AssetPart,
    AssetSpec,
    Atom,
    GeometryRequirement,
)

ANGSTROM_TO_NM = 0.1
MAX_ATOMS = 2000


def parse_pdb(text: str) -> tuple[list[Atom], list[list[int]]]:
    atoms: list[Atom] = []
    serials: dict[int, int] = {}
    bonds: set[tuple[int, int]] = set()
    for line in text.splitlines():
        record = line[:6].strip()
        if record in {"ATOM", "HETATM"}:
            element = (line[76:78].strip() or line[12:16].strip()[:1]).capitalize()
            serials[int(line[6:11])] = len(atoms)
            atoms.append(
                Atom(
                    element=element,
                    x=round(float(line[30:38]) * ANGSTROM_TO_NM, 6),
                    y=round(float(line[38:46]) * ANGSTROM_TO_NM, 6),
                    z=round(float(line[46:54]) * ANGSTROM_TO_NM, 6),
                )
            )
        elif record == "CONECT":
            fields = [line[i : i + 5].strip() for i in range(6, 31, 5)]
            numbers = [int(f) for f in fields if f]
            for other in numbers[1:]:
                if numbers[0] in serials and other in serials:
                    pair = sorted((serials[numbers[0]], serials[other]))
                    if pair[0] != pair[1]:
                        bonds.add((pair[0], pair[1]))
        if len(atoms) > MAX_ATOMS:
            raise ValueError("Structure exceeds the supported atom count")
    if not atoms:
        raise ValueError("No atom coordinates found")
    return atoms, [list(pair) for pair in sorted(bonds)]


def parse_xyz(text: str) -> tuple[list[Atom], list[list[int]]]:
    lines = text.splitlines()
    count = int(lines[0].split()[0])
    if not 0 < count <= MAX_ATOMS or len(lines) < count + 2:
        raise ValueError("XYZ atom count is missing, too large or inconsistent")
    atoms = []
    for line in lines[2 : 2 + count]:
        element, x, y, z = line.split()[:4]
        atoms.append(
            Atom(
                element=element.capitalize(),
                x=round(float(x) * ANGSTROM_TO_NM, 6),
                y=round(float(y) * ANGSTROM_TO_NM, 6),
                z=round(float(z) * ANGSTROM_TO_NM, 6),
            )
        )
    return atoms, []


def coordinate_build(
    text: str,
    file_format: Literal["pdb", "xyz"],
    *,
    asset_id: str,
    subject: str,
    evidence_id: str,
) -> AssetBuildSpec:
    """A source-derived molecular asset: one part per element, plus stated bonds."""
    atoms, bonds = parse_pdb(text) if file_format == "pdb" else parse_xyz(text)
    elements = sorted({atom.element for atom in atoms})
    parts = [
        AssetPart(name=e.lower(), role=f"{e} atoms", material=f"element_{e.lower()}")
        for e in elements
    ]
    if bonds:
        parts.append(AssetPart(name="bonds", role="Bonds stated by the file", material="bond"))
    if len(parts) > 16:
        raise ValueError("Structure has more element kinds than supported parts")
    spec = AssetSpec(
        id=asset_id,
        subject=subject,
        kind="molecular",
        status="source_derived",
        unit="nm",
        parts=parts,
        requirements=[
            GeometryRequirement(
                id=f"{part.name}_present",
                kind="part_present",
                part=part.name,
                evidence_ids=[evidence_id],
            )
            for part in parts
        ],
        sources=[evidence_id],
        missing=[] if bonds or file_format == "pdb" else ["XYZ files state no bonds"],
    )
    return AssetBuildSpec(asset=spec, atoms=atoms, bonds=bonds)
