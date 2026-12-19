"""Deterministic stored NPZ with a deliberately small, portable NPY v1 subset."""

import ast
import io
import json
import math
import re
import struct
import zipfile
from typing import Any

from menumotion_specs.canonical import canonical_json

MAX_ROWS = 50_000
MAX_COLUMNS = 64
MAX_BYTES = 128 * 1024 * 1024
# v2 adds evidence_label to metadata; v1 results stay readable but are rebuilt.
BUILDER_VERSION = "canonical-csv-v2"


def builder_key(row_filter: object | None) -> str:
    """Cache identity for a dataset's result: rows from one file split by a row filter
    must not share the unfiltered file's cached result."""
    if row_filter is None:
        return BUILDER_VERSION
    import hashlib
    import json

    model_dump = getattr(row_filter, "model_dump", None)
    value = model_dump(mode="json") if callable(model_dump) else row_filter
    digest = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]
    return f"{BUILDER_VERSION}+rows-{digest}"


Array = list[float] | list[str]


def npy(values: Array, kind: str) -> bytes:
    if len(values) > MAX_ROWS:
        raise ValueError("Result exceeds 50000 rows")
    if kind == "number":
        if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ValueError("Number columns require finite numbers")
        descr = "<f8"
        data = struct.pack(f"<{len(values)}d", *values)
    elif kind == "text":
        if any(not isinstance(v, str) or "\x00" in v for v in values):
            raise ValueError("Text columns require strings without NUL")
        width = max(1, max((len(str(v)) for v in values), default=0))
        if width * 4 * len(values) > MAX_BYTES:
            raise ValueError("Result exceeds size limit")
        descr = f"<U{width}"
        data = b"".join(str(v).encode("utf-32-le").ljust(width * 4, b"\0") for v in values)
    else:
        raise ValueError("Unsupported column kind")
    header = repr({"descr": descr, "fortran_order": False, "shape": (len(values),)}).encode("ascii")
    header += b" " * ((-10 - len(header) - 1) % 64) + b"\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header + data


def read_npy(raw: bytes) -> tuple[str, Array]:
    if len(raw) < 10 or raw[:8] != b"\x93NUMPY\x01\x00":
        raise ValueError("Expected NPY v1.0")
    length = struct.unpack_from("<H", raw, 8)[0]
    if 10 + length > len(raw) or (10 + length) % 64 or not raw[9 + length : 10 + length] == b"\n":
        raise ValueError("Invalid NPY header length")
    try:
        header = ast.literal_eval(raw[10 : 10 + length].decode("ascii").strip())
    except (ValueError, SyntaxError, UnicodeError) as error:
        raise ValueError("Invalid NPY header") from error
    if (
        not isinstance(header, dict)
        or set(header) != {"descr", "fortran_order", "shape"}
        or header["fortran_order"] is not False
        or not isinstance(header["shape"], tuple)
        or len(header["shape"]) != 1
        or type(header["shape"][0]) is not int
        or not 0 <= header["shape"][0] <= MAX_ROWS
    ):
        raise ValueError("Only bounded one-dimensional C arrays are supported")
    count = header["shape"][0]
    data = raw[10 + length :]
    descr = header["descr"]
    if descr == "<f8":
        if len(data) != count * 8:
            raise ValueError("Invalid float payload length")
        numbers = list(struct.unpack(f"<{count}d", data))
        if any(not math.isfinite(value) for value in numbers):
            raise ValueError("Nonfinite result")
        return "number", numbers
    match = re.fullmatch(r"<U([1-9][0-9]*)", descr) if isinstance(descr, str) else None
    if match is None:
        raise ValueError("Unsupported dtype")
    width = int(match[1]) * 4
    if len(data) != count * width:
        raise ValueError("Invalid string payload length")
    try:
        return "text", [
            data[i : i + width].decode("utf-32-le").rstrip("\x00")
            for i in range(0, len(data), width)
        ]
    except UnicodeError as error:
        raise ValueError("Invalid UTF-32") from error


def validate_metadata(metadata: dict[str, Any]) -> None:
    if (
        metadata.get("format") != "menumotion-result-npz"
        or type(metadata.get("format_version")) is not int
        or metadata["format_version"] != 1
        or type(metadata.get("row_count")) is not int
        or not 0 <= metadata["row_count"] <= MAX_ROWS
        or not isinstance(metadata.get("columns"), dict)
        or not 1 <= len(metadata["columns"]) <= MAX_COLUMNS
        or not isinstance(metadata.get("dataset_hash"), str)
        or re.fullmatch(r"sha256:[0-9a-f]{64}", metadata["dataset_hash"]) is None
        or not isinstance(metadata.get("builder_version"), str)
        or not isinstance(metadata.get("parameters"), dict)
        or not isinstance(metadata.get("reference_checks"), list)
        or not (metadata.get("model_version") is None or isinstance(metadata["model_version"], str))
        or not (metadata.get("seed") is None or type(metadata["seed"]) is int)
        or not {"model_version", "seed"} <= metadata.keys()
        or metadata.get("evidence_label", "model_output") not in ("recorded_data", "model_output")
    ):
        raise ValueError("Invalid result metadata or unsupported version")
    for name, column in metadata["columns"].items():
        if (
            not isinstance(name, str)
            or not name
            # Paper tables use headings such as "Horizontal / Neutral". ZIP
            # members may be relative paths, but never absolute or traversals.
            or any(c in name for c in ("\\", "\x00"))
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or re.match(r"^[A-Za-z]:", name) is not None
            or len(name.encode("utf-8")) > 65531
            or not isinstance(column, dict)
            or column.get("kind") not in ("number", "text")
            or not isinstance(column.get("unit"), str)
            or not column["unit"]
        ):
            raise ValueError("Invalid result column metadata")


def write_result(metadata: dict[str, Any], columns: dict[str, Array]) -> bytes:
    validate_metadata(metadata)
    if set(columns) != set(metadata["columns"]):
        raise ValueError("Column set differs")
    entries = {"metadata.json": canonical_json(metadata)}
    for name, values in columns.items():
        if len(values) != metadata["row_count"]:
            raise ValueError("Ragged result")
        entries[name + ".npy"] = npy(values, metadata["columns"][name]["kind"])
        if sum(map(len, entries.values())) > MAX_BYTES:
            raise ValueError("Result exceeds size limit")
    if sum(map(len, entries.values())) > MAX_BYTES:
        raise ValueError("Result exceeds size limit")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, raw in sorted(entries.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o600 << 16
            archive.writestr(info, raw)
    return buffer.getvalue()


def reject_constant(value: str) -> Any:
    raise ValueError("Nonfinite metadata value: " + value)


def read_result(raw: bytes) -> tuple[dict[str, Any], dict[str, Array]]:
    if len(raw) > MAX_BYTES + 65536:
        raise ValueError("Result exceeds size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if (
                len(names) != len(set(names))
                or not 2 <= len(names) <= MAX_COLUMNS + 1
                or "metadata.json" not in names
                or any(i.compress_type != zipfile.ZIP_STORED or i.flag_bits & 1 for i in infos)
                or sum(i.file_size for i in infos) > MAX_BYTES
            ):
                raise ValueError("Invalid stored NPZ entries")
            metadata = json.loads(archive.read("metadata.json"), parse_constant=reject_constant)
            if not isinstance(metadata, dict):
                raise ValueError("Invalid metadata object")
            validate_metadata(metadata)
            if set(names) != {"metadata.json", *(name + ".npy" for name in metadata["columns"])}:
                raise ValueError("Unexpected result entries")
            columns: dict[str, Array] = {}
            for name, column in metadata["columns"].items():
                kind, values = read_npy(archive.read(name + ".npy"))
                if kind != column["kind"] or len(values) != metadata["row_count"]:
                    raise ValueError("Array differs from metadata")
                columns[name] = values
            return metadata, columns
    except (zipfile.BadZipFile, KeyError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid canonical result archive") from error
