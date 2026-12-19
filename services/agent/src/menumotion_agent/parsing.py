"""Offline source parsing. Run only inside the credential-free parser sandbox."""

import base64
import csv
import hashlib
import importlib
import io
import json
import math
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ALGORITHM_VERSION = "parse-v4-tables"
MAX_REPORT = 8 * 1024 * 1024


def canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def dictionary_sections(text: str) -> dict[str, dict[str, str]]:
    result = {}
    for match in re.finditer(
        r"^###\s+([^\s]+\.csv).*\n([\s\S]*?)(?=^###|^## |\Z)", text, re.MULTILINE
    ):
        columns = {}
        description = match.group(2)
        entries = list(
            re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*(?:,\s*[A-Za-z_][A-Za-z0-9_]*)*):", description)
        )
        for index, entry in enumerate(entries):
            value = description[
                entry.end() : entries[index + 1].start()
                if index + 1 < len(entries)
                else len(description)
            ].strip()
            # Later commentary can describe a different quantity (for example
            # speed noise after a temperature definition). It supplies no unit
            # provenance for this column.
            value = re.split(r"(?<=[.!?])\s+(?=[A-Z])", value, maxsplit=1)[0]
            for column in re.split(r",\s*", entry.group(1)):
                columns[column] = value
        result[match.group(1)] = columns
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0].endswith(".csv") and re.fullmatch(r"\w+", cells[1]):
            result.setdefault(cells[0], {})[cells[1]] = cells[2]
    return result


def unit_from_description(text: str) -> str | None:
    if "unspecified" in text.lower():
        return None
    rules = [
        (r"[μµ]m\s*/\s*s", "µm/s"),
        (r"[μµ]m[²2]", "µm²"),
        (r"[μµ]m", "µm"),
        (r"°C|\bdegC\b", "°C"),
        (r"weight percent|wt_pct", "wt%"),
        (r"\bseconds?\b|\btime in s\b", "s"),
        (r"\bradians?\b", "rad"),
        (r"\bdimensionless\b|\bcounts?\b|\bID\b|\bfractions?\b", "1"),
    ]
    for pattern, unit in rules:
        if re.search(pattern, text, re.IGNORECASE):
            return unit
    if text.strip() in {"s", "rad", "1", "wt%", "µm/s", "µm²", "µm", "°C"}:
        return text.strip()
    return None


def column_unit(column: str, description: str) -> tuple[str | None, str]:
    header = None
    for suffix, unit in [
        ("_um_per_s", "µm/s"),
        ("_wt_pct", "wt%"),
        ("_um2", "µm²"),
        ("_um", "µm"),
        ("_rad", "rad"),
        ("_s", "s"),
        ("_C", "°C"),
    ]:
        if column.endswith(suffix):
            header = unit
            break
    if header is None and (
        column.endswith("_id")
        or column == "seed"
        or column.startswith("n_")
        or column.endswith("_captured")
    ):
        header = "1"
    described = unit_from_description(description)
    if header is not None and described is not None and header != described:
        return None, "conflict"
    if header is not None:
        return header, "column_name"
    return (described, "data_dictionary") if described else (None, "unresolved")


def csv_profile(
    path: Path, logical_path: str, dictionary: dict[str, dict[str, str]], policy: dict[str, Any]
) -> dict[str, Any]:
    duckdb = importlib.import_module("duckdb")
    csv.field_size_limit(1024 * 1024)
    multiline = False
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        headers = next(reader, [])
        if (
            not headers
            or len(headers) > 200
            or len({name.casefold() for name in headers}) != len(headers)
            or any(not name or len(name) > 200 for name in headers)
        ):
            raise ValueError("Invalid or duplicate CSV headers")
        previous = reader.line_num
        for _ in reader:
            multiline |= reader.line_num - previous > 1
            previous = reader.line_num
    conn = duckdb.connect(
        config={
            "threads": 2,
            "memory_limit": "512MB",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        }
    )
    try:
        ordinal = "_menumotion_row"
        while ordinal.casefold() in {header.casefold() for header in headers}:
            ordinal += "_"
        conn.execute(
            f'CREATE TABLE data AS SELECT row_number() OVER () AS "{ordinal}", * '
            "FROM read_csv(?,header=true,all_varchar=true,parallel=false,"
            "strict_mode=true,nullstr=[''])",
            [str(path)],
        )
        conn.execute("SET enable_external_access=false")
        row_count = conn.execute("SELECT count(*) FROM data").fetchone()[0]
        columns = {}
        issues: list[dict[str, Any]] = []
        row_label = (
            "1-based logical data rows; embedded newlines change physical lines"
            if multiline
            else "1-based data rows; CSV line = data row + 1"
        )
        for name in headers:
            quoted = '"' + name.replace('"', '""') + '"'
            numeric = f"try_cast({quoted} AS DOUBLE)"
            count, non_null, castable = conn.execute(
                f"SELECT count(*),count({quoted}),count({numeric}) FROM data"
            ).fetchone()
            is_numeric = non_null > 0 and castable == non_null
            stats = {"type": "DOUBLE" if is_numeric else "VARCHAR", "null_count": count - non_null}
            if not is_numeric:
                stats.update(unit=None, unit_source="not_numeric")
                # Up to 50 distinct values with counts, so a column that marks row kinds
                # (e.g. measured vs interpolated) can be recognised and checked exactly.
                values = conn.execute(
                    f"SELECT {quoted} AS v, count(*) AS n FROM data WHERE {quoted} IS NOT NULL "
                    f"GROUP BY {quoted} ORDER BY n DESC, v LIMIT 51"
                ).fetchall()
                stats["distinct_values"] = [
                    {"value": str(value)[:200], "count": int(n)} for value, n in values[:50]
                ]
                stats["distinct_truncated"] = len(values) > 50
                if count > non_null:
                    null_rows = [
                        int(row[0])
                        for row in conn.execute(
                            f'SELECT "{ordinal}" FROM data WHERE {quoted} IS NULL '
                            f'ORDER BY "{ordinal}" LIMIT 1000'
                        ).fetchall()
                    ]
                    issues.append(
                        {
                            "code": "dirty_csv",
                            "column": name,
                            "null_data_rows": null_rows,
                            "negative_data_rows": [],
                            "outlier_data_rows": [],
                            "outlier_threshold": None,
                            "row_numbering": row_label,
                        }
                    )
                columns[name] = stats
                continue
            unit, unit_source = column_unit(name, dictionary.get(logical_path, {}).get(name, ""))
            stats.update(unit=unit, unit_source=unit_source)
            if unit is None:
                issues.append(
                    {
                        "code": "unit_conflict" if unit_source == "conflict" else "missing_unit",
                        "column": name,
                        "confirmation_blocked": True,
                    }
                )
            minimum, maximum = conn.execute(
                f"SELECT min({numeric}),max({numeric}) FROM data WHERE isfinite({numeric})"
            ).fetchone()
            stats.update(min=minimum, max=maximum)

            def rows(condition: str, parameters: list[object] | None = None) -> list[int]:
                return [
                    int(row[0])
                    for row in conn.execute(
                        f'SELECT "{ordinal}" FROM data WHERE {condition} '
                        f'ORDER BY "{ordinal}" LIMIT 1000',
                        parameters or [],
                    ).fetchall()
                ]

            nulls = rows(f"{quoted} IS NULL")
            negatives = rows(f"{numeric}<0")
            non_finite = rows(f"{quoted} IS NOT NULL AND NOT isfinite({numeric})")
            high = policy.get("upper_bounds", {}).get(name)
            low = policy.get("lower_bounds", {}).get(name)
            outliers = rows(f"{numeric}>?", [high]) if high is not None else []
            below = rows(f"{numeric}<?", [low]) if low is not None else []
            stats.update(
                null_data_rows=nulls,
                negative_data_rows=negatives,
                non_finite_data_rows=non_finite,
                outlier_data_rows=outliers,
                below_minimum_data_rows=below,
                diagnostic_row_limit=1000,
            )
            if nulls or non_finite or outliers or below:
                issues.append(
                    {
                        "code": "dirty_csv",
                        "column": name,
                        "null_data_rows": nulls,
                        "negative_data_rows": negatives if low == 0 else [],
                        "outlier_data_rows": outliers,
                        "outlier_threshold": high,
                        "non_finite_data_rows": non_finite,
                        "row_numbering": row_label,
                        "threshold_source": "explicit_policy"
                        if high is not None or low is not None
                        else "missing_or_nonfinite_values",
                    }
                )
            columns[name] = stats
        records = conn.execute(
            f'SELECT * EXCLUDE ("{ordinal}") FROM data ORDER BY "{ordinal}" LIMIT 5'
        ).fetchall()
        samples = [
            {
                name: (value[:512] if isinstance(value, str) else value)
                for name, value in zip(headers, row, strict=True)
            }
            for row in records
        ]
        return {
            "kind": "csv",
            "row_count": row_count,
            "columns": columns,
            "sample_rows": samples,
            "issues": issues,
            "row_numbering": row_label,
        }
    finally:
        conn.close()


MAX_TABLES = 40
MAX_TABLE_ROWS = 200
MAX_TABLE_COLUMNS = 40
MAX_CELL_TEXT = 200


def table_grid(cells: list[Any], rows: int, columns: int) -> tuple[list[list[str]], list[bool]]:
    """Cell text per grid position (spans repeat their text) and per-row header flags."""
    grid = [["" for _ in range(columns)] for _ in range(rows)]
    header = [False] * rows
    for cell in cells:
        text = " ".join(str(cell.text or "").split())[:MAX_CELL_TEXT]
        for row in range(cell.start_row_offset_idx, min(cell.end_row_offset_idx, rows)):
            if cell.column_header:
                header[row] = True
            for column in range(cell.start_col_offset_idx, min(cell.end_col_offset_idx, columns)):
                grid[row][column] = text
    return grid, header


def table_record(item: Any, document: Any) -> dict[str, Any] | None:
    """Raw extracted cells only; the API verifies every value against the page text."""
    data = item.data
    rows, columns = int(data.num_rows), int(data.num_cols)
    if rows < 1 or columns < 1 or rows > MAX_TABLE_ROWS or columns > MAX_TABLE_COLUMNS:
        return None
    grid, header = table_grid(list(data.table_cells), rows, columns)
    leading = 0
    while leading < rows and header[leading]:
        leading += 1
    footnotes = []
    for ref in getattr(item, "footnotes", None) or []:
        try:
            text = str(getattr(ref.resolve(document), "text", "") or "").strip()
        except (AttributeError, IndexError, KeyError, ValueError):
            continue
        if text:
            footnotes.append(text[:1000])
    return {
        "page": item.prov[0].page_no,
        "bbox": item.prov[0].bbox.model_dump(mode="json"),
        "caption": item.caption_text(document).strip()[:2000],
        "headers": grid[:leading],
        "rows": grid[leading:],
        "footnotes": footnotes[:20],
    }


def pdf_report(path: Path, models: Path) -> dict[str, Any]:
    native = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout
    info = subprocess.run(
        ["pdfinfo", str(path)], check=True, capture_output=True, text=True, timeout=10
    ).stdout
    pages = int(
        next(line.partition(":")[2] for line in info.splitlines() if line.startswith("Pages:"))
    )
    if pages > 100:
        raise ValueError("PDF exceeds 100 pages")
    if not native.strip():
        return {
            "kind": "pdf",
            "pages": pages,
            "extractable_text": False,
            "chunks": [],
            "issues": [{"code": "no_extractable_text", "confirmation_blocked": True}],
        }
    converter_module = importlib.import_module("docling.document_converter")
    options_module = importlib.import_module("docling.datamodel.pipeline_options")
    base = importlib.import_module("docling.datamodel.base_models")
    accelerator = importlib.import_module("docling.datamodel.accelerator_options")
    options = options_module.PdfPipelineOptions(
        artifacts_path=models / "docling",
        do_ocr=False,
        do_table_structure=True,
        table_structure_options=options_module.TableStructureOptions(
            do_cell_matching=True, mode=options_module.TableFormerMode.ACCURATE
        ),
        generate_page_images=False,
        generate_picture_images=True,
        images_scale=4.0,
        enable_remote_services=False,
        allow_external_plugins=False,
        document_timeout=150,
        accelerator_options=accelerator.AcceleratorOptions(
            device=accelerator.AcceleratorDevice.CPU, num_threads=2
        ),
    )
    converter = converter_module.DocumentConverter(
        format_options={
            base.InputFormat.PDF: converter_module.PdfFormatOption(pipeline_options=options)
        }
    )
    result = converter.convert(
        base.DocumentStream(name="manuscript.pdf", stream=io.BytesIO(path.read_bytes())),
        max_num_pages=100,
    )
    chunks = []
    figures: list[dict[str, Any]] = []
    figure_bytes = 0
    pictures_seen = 0
    tables: list[dict[str, Any]] = []
    tables_seen = 0
    for item, _ in result.document.iterate_items():
        if getattr(item, "label", None) == "table":
            tables_seen += 1
            if item.prov and len(tables) < MAX_TABLES:
                table = table_record(item, result.document)
                if table is not None:
                    tables.append(table)
        if getattr(item, "label", None) == "picture":
            pictures_seen += 1
        if getattr(item, "label", None) == "picture" and item.prov and len(figures) < 24:
            image = item.get_image(result.document)
            caption = item.caption_text(result.document).strip()
            if caption:
                chunks.append(
                    {
                        "text": caption[:8192],
                        "anchor": {"page": item.prov[0].page_no, "layer": "figure_caption"},
                    }
                )
            if image is not None and caption and image.width * image.height <= 16_000_000:
                image = image.convert("RGB")
                image.thumbnail((1600, 1600))
                buffer = io.BytesIO()
                image.save(buffer, format="PNG", optimize=True)
                raw = buffer.getvalue()
                while len(raw) > 512 * 1024 and max(image.size) > 256:
                    image.thumbnail((round(image.width * 0.8), round(image.height * 0.8)))
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG", optimize=True)
                    raw = buffer.getvalue()
                if len(raw) <= 512 * 1024 and figure_bytes + len(raw) <= 3 * 1024 * 1024:
                    figure_bytes += len(raw)
                    prov = item.prov[0]
                    figures.append(
                        {
                            "page": prov.page_no,
                            "bbox": prov.bbox.model_dump(mode="json"),
                            "caption": caption[:8192],
                            "width": image.width,
                            "height": image.height,
                            "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                            "png_base64": base64.b64encode(raw).decode("ascii"),
                        }
                    )
        text = getattr(item, "text", None)
        if not text:
            continue
        for provenance in item.prov:
            chunks.append(
                {
                    "text": text[:8192],
                    "anchor": {
                        "page": provenance.page_no,
                        "bbox": provenance.bbox.model_dump(mode="json"),
                    },
                }
            )
    if not chunks:
        raise RuntimeError("Docling did not preserve the nonempty native text layer")
    # Retain a page-level native layer as well; table cells are verified against it later.
    for page, text in enumerate(native.split("\f"), 1):
        if page > pages or not text.strip():
            continue
        for offset in range(0, len(text), 8192):
            chunks.append(
                {
                    "text": text[offset : offset + 8192],
                    "anchor": {"page": page, "offset": offset, "layer": "native_pdf_text"},
                }
            )

    return {
        "kind": "pdf",
        "pages": pages,
        "extractable_text": True,
        "chunks": chunks,
        "issues": [],
        "figures": figures,
        "figure_extraction": {
            "pictures_detected": pictures_seen,
            "figures_saved": len(figures),
            "unmatched_or_limited": max(0, pictures_seen - len(figures)),
        },
        "tables": tables,
        "table_extraction": {
            "tables_detected": tables_seen,
            "tables_saved": len(tables),
            "unmatched_or_limited": max(0, tables_seen - len(tables)),
        },
        "options": {
            "picture_images": True,
            "ocr": False,
            "table_structure": True,
            "remote_services": False,
        },
    }


def audio_report(path: Path, models: Path) -> dict[str, Any]:
    whisper = importlib.import_module("faster_whisper")
    model = whisper.WhisperModel(
        str(models / "whisper"),
        device="cpu",
        compute_type="int8",
        cpu_threads=2,
        local_files_only=True,
    )
    segments, info = model.transcribe(
        str(path), language="en", word_timestamps=True, vad_filter=False, beam_size=5
    )
    chunks = []
    for segment in segments:
        words = [
            {
                "word": word.word,
                "start": word.start,
                "end": word.end,
                "probability": word.probability,
            }
            for word in segment.words or []
        ]
        if any(
            not math.isfinite(word["start"])
            or not 0 <= word["start"] <= word["end"] <= info.duration + 1
            for word in words
        ):
            raise RuntimeError("Invalid word timestamps")
        chunks.append(
            {
                "text": segment.text,
                "anchor": {"start": segment.start, "end": segment.end},
                "words": words,
            }
        )
    return {
        "kind": "audio",
        "language": info.language,
        "duration": info.duration,
        "chunks": chunks,
        "issues": [],
        "transcript_status": "unreviewed",
        "model": "faster-whisper-tiny.en",
    }


STEP_DETAIL = {
    ".pdf": "text, figures and tables",
    ".csv": "columns, units and values",
    ".wav": "transcribing audio",
}


def progress_writer(output: Path) -> Callable[[str], None]:
    """Publish a one-line status the host reads with each heartbeat; best effort only."""

    def write(message: str) -> None:
        try:
            temporary = output / "progress.json.tmp"
            temporary.write_text(json.dumps({"message": message[:200]}))
            temporary.replace(output / "progress.json")
        except OSError:
            pass

    return write


def parse_sources(
    request: dict[str, Any],
    root: Path,
    models: Path,
    progress: Callable[[str], None] = lambda message: None,
) -> dict[str, Any]:
    dictionary = {}
    for source in request["sources"]:
        if source["path"].lower().endswith(".md"):
            text = (root / source["sha256"][7:]).read_text(encoding="utf-8-sig")
            dictionary.update(dictionary_sections(text))
    runtime = json.loads((models / "runtime.json").read_text())
    if request.get("runtime_version", runtime["runtime_version"]) != runtime["runtime_version"]:
        raise RuntimeError("Parser runtime differs from queued version")
    profiles = []
    total = len(request["sources"])
    for number, source in enumerate(request["sources"], start=1):
        name = Path(source["path"]).name
        if source.get("cached_report") is not None:
            profiles.append(
                {
                    "source_id": source["source_id"],
                    "sha256": source["sha256"],
                    "path": source["path"],
                    "report": source["cached_report"],
                    "cache_hit": True,
                }
            )
            continue
        path = root / source["sha256"][7:]
        suffix = Path(source["path"]).suffix.lower()
        detail = "" if source.get("stored_only") else STEP_DETAIL.get(suffix, "")
        progress(f"Reading {name} ({number} of {total})" + (f": {detail}" if detail else ""))
        report: dict[str, Any]
        if source.get("stored_only"):
            report = {"kind": "stored_code", "issues": [], "chunks": []}
        elif suffix == ".pdf":
            report = pdf_report(path, models)
        elif suffix == ".csv":
            report = csv_profile(path, source["path"], dictionary, request.get("policy", {}))
        elif suffix == ".wav":
            report = audio_report(path, models)
        elif suffix in {".md", ".txt"}:
            text = path.read_text(encoding="utf-8-sig")
            report = {
                "kind": "text",
                "chunks": [
                    {"text": text[index : index + 8192], "anchor": {"offset": index}}
                    for index in range(0, len(text), 8192)
                ],
                "issues": [],
            }
        else:
            report = {"kind": "binary", "issues": [], "chunks": []}
        profiles.append(
            {
                "source_id": source["source_id"],
                "sha256": source["sha256"],
                "path": source["path"],
                "report": report,
                "cache_hit": False,
            }
        )
    progress("Packing the results")
    runtime = json.loads((models / "runtime.json").read_text())
    return {
        "version": 1,
        "algorithm_version": ALGORITHM_VERSION,
        "runtime_version": runtime["runtime_version"],
        "policy": request.get("policy", {}),
        "profiles": profiles,
    }


def main() -> None:
    root = Path("/input")
    output = Path("/output")
    try:
        request = json.loads((root / "request.json").read_text())
        report = parse_sources(request, root, Path("/models"), progress_writer(output))
        content = canonical(report)
        if len(content) > MAX_REPORT:
            raise RuntimeError("Parse report exceeds its limit")
        sha = hashlib.sha256(content).hexdigest()
        (output / "files").mkdir()
        (output / "files" / sha).write_bytes(content)
        result = {
            "status": "accepted",
            "files": [
                {"sha256": "sha256:" + sha, "size_bytes": len(content), "path": "parse-report.json"}
            ],
        }
    except Exception as error:
        result = {
            "status": "rejected",
            "reason": "parsing_failed",
            "error_type": type(error).__name__,
            "error": str(error)[:2000],
        }
    (output / "result.json").write_text(json.dumps(result))
    deadline = time.monotonic() + 30
    while not (output / "host_ack").exists() and time.monotonic() < deadline:
        time.sleep(0.1)


if __name__ == "__main__":
    main()
