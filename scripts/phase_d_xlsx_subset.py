"""Extract a declared subset of an .xlsx supplement into a CSV with provenance.

Standard library only (zipfile + XML); no formulas are evaluated, values are read as
stored. The row filter and column selection are recorded next to the CSV together
with the source hash, so the derived dataset stays bound to the exact supplement.

Example::

    python -m scripts.phase_d_xlsx_subset \\
        --xlsx .cache/phase-d/sources/paper-046/pone.0324689.s011.xlsx --header-row 2 \\
        --columns genename avg_log2FC p_val_adj --where "cell=Glutamatergic neuron" \\
        --output docs/benchmarks/phase_d_batch_04/paper-046_glutamatergic_volcano.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def column_index(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference)
    assert letters is not None
    value = 0
    for char in letters.group(0):
        value = value * 26 + ord(char) - 64
    return value - 1


def read_sheet(path: Path, sheet: int = 1) -> list[list[str]]:
    with zipfile.ZipFile(path) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in item.iter(f"{{{NS['m']}}}t")))
        root = ElementTree.fromstring(archive.read(f"xl/worksheets/sheet{sheet}.xml"))
    rows: list[list[str]] = []
    for row in root.iter(f"{{{NS['m']}}}row"):
        values: dict[int, str] = {}
        for cell in row.findall("m:c", NS):
            raw = cell.find("m:v", NS)
            if raw is None or raw.text is None:
                inline = cell.find("m:is", NS)
                text = "".join(t.text or "" for t in inline.iter()) if inline is not None else ""
            elif cell.get("t") == "s":
                text = shared[int(raw.text)]
            else:
                text = raw.text
            values[column_index(cell.get("r", "A1"))] = text
        if values:
            rows.append([values.get(i, "") for i in range(max(values) + 1)])
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, required=True)
    parser.add_argument("--sheet", type=int, default=1)
    parser.add_argument(
        "--header-row", type=int, default=1, help="1-based row holding column names"
    )
    parser.add_argument("--columns", nargs="+", required=True)
    parser.add_argument("--where", nargs="*", default=[], help="column=value filters")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = read_sheet(args.xlsx, args.sheet)
    header, body = rows[args.header_row - 1], rows[args.header_row :]
    filters = [item.split("=", 1) for item in args.where]
    missing = [c for c in args.columns + [k for k, _ in filters] if c not in header]
    if missing:
        raise SystemExit(f"Unknown columns: {missing}")
    selected = [
        {
            name: row[header.index(name)] if header.index(name) < len(row) else ""
            for name in args.columns
        }
        for row in body
        if all(header.index(k) < len(row) and row[header.index(k)] == v for k, v in filters)
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=args.columns)
        writer.writeheader()
        writer.writerows(selected)
    provenance = {
        "source": str(args.xlsx),
        "source_sha256": hashlib.sha256(args.xlsx.read_bytes()).hexdigest(),
        "sheet": args.sheet,
        "header_row": args.header_row,
        "columns": args.columns,
        "filters": dict(filters),
        "rows": len(selected),
        "csv_sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
    }
    args.output.with_suffix(".provenance.json").write_text(json.dumps(provenance, indent=1) + "\n")
    print(json.dumps({k: provenance[k] for k in ("rows", "csv_sha256")}))


if __name__ == "__main__":
    main()
