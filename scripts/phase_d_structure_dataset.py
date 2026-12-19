"""Convert a deposited mmCIF file into a C-alpha CSV for ``structure_trace@1``.

Bounded and read-only: first model only, alternate location ``.`` or ``A``, one
C-alpha per (chain, residue). Helix ranges come from the deposited ``_struct_conf``
annotation, never from inference. The output records the source hash so the
dataset stays bound to the exact deposited file.

Run: ``python -m scripts.phase_d_structure_dataset --cif .cache/phase-d/sources/paper-047/3OCR.cif``
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shlex
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024


def loops(text: str) -> dict[str, list[dict[str, str]]]:
    """Minimal mmCIF loop reader for _atom_site and _struct_conf (no multi-line values)."""
    result: dict[str, list[dict[str, str]]] = {}
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].strip() != "loop_":
            index += 1
            continue
        index += 1
        names: list[str] = []
        while index < len(lines) and lines[index].startswith("_"):
            names.append(lines[index].strip())
            index += 1
        category = names[0].split(".")[0] if names else ""
        rows: list[dict[str, str]] = []
        while index < len(lines):
            line = lines[index]
            if not line.strip() or line.startswith(("loop_", "_", "#", ";")):
                break
            values = shlex.split(line, posix=True)
            while len(values) < len(names) and index + 1 < len(lines):
                index += 1
                values += shlex.split(lines[index], posix=True)
            if len(values) == len(names):
                rows.append({n.split(".", 1)[1]: v for n, v in zip(names, values, strict=True)})
            index += 1
        if category in ("_atom_site", "_struct_conf"):
            result[category] = rows
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cif", type=Path, required=True)
    parser.add_argument("--pdb-id", default="3OCR")
    parser.add_argument(
        "--output", type=Path, default=Path("docs/benchmarks/phase_d_batch_02/3OCR_ca.csv")
    )
    args = parser.parse_args()
    raw = args.cif.read_bytes()
    if len(raw) > MAX_BYTES:
        raise SystemExit("mmCIF exceeds the bounded size")
    tables = loops(raw.decode("utf-8"))
    atoms = tables.get("_atom_site", [])
    first_model = min(int(a.get("pdbx_PDB_model_num", "1")) for a in atoms)
    seen: set[tuple[str, int]] = set()
    rows = []
    for atom in atoms:
        if (
            atom.get("group_PDB") != "ATOM"
            or atom.get("label_atom_id") != "CA"
            or atom.get("label_alt_id", ".") not in (".", "A")
            or int(atom.get("pdbx_PDB_model_num", "1")) != first_model
        ):
            continue
        key = (atom["auth_asym_id"], int(atom["auth_seq_id"]))
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "chain": key[0],
                "residue": key[1],
                "x": float(atom["Cartn_x"]),
                "y": float(atom["Cartn_y"]),
                "z": float(atom["Cartn_z"]),
            }
        )
    rows.sort(key=lambda r: (r["chain"], r["residue"]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["chain", "residue", "x", "y", "z"])
        writer.writeheader()
        writer.writerows(rows)
    helices = [
        {
            "id": h.get("id", ""),
            "chain": h.get("beg_auth_asym_id", ""),
            "start": int(h["beg_auth_seq_id"]),
            "end": int(h["end_auth_seq_id"]),
        }
        for h in tables.get("_struct_conf", [])
        if h.get("conf_type_id", "").startswith("HELX")
    ]
    provenance = {
        "pdb_id": args.pdb_id,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "model": first_model,
        "rows": len(rows),
        "chains": sorted({str(r["chain"]) for r in rows}),
        "helices": helices,
        "csv_sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
    }
    args.output.with_suffix(".provenance.json").write_text(json.dumps(provenance, indent=1) + "\n")
    print(json.dumps({k: provenance[k] for k in ("rows", "chains", "csv_sha256")}))


if __name__ == "__main__":
    main()
