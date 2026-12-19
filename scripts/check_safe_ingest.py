"""Run the real fixture archive failures and code canary under gVisor."""

import io
import json
import shutil
import tempfile
import threading
import zipfile
from pathlib import Path

from menumotion_agent.ingest_runner import run_ingest


def long_pdf() -> bytes:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        (
            "<< /Type /Pages /Count 101 /Kids ["
            + " ".join(f"{index} 0 R" for index in range(3, 104))
            + "] >>"
        ).encode(),
    ]
    objects.extend(
        [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Resources <<>> >>"] * 101
    )
    payload = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, value in enumerate(objects, 1):
        offsets.append(len(payload))
        payload.extend(f"{index} 0 obj\n".encode() + value + b"\nendobj\n")
    xref = len(payload)
    payload.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        payload.extend(f"{offset:010d} 00000 n \n".encode())
    payload.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(payload)


def main() -> None:
    cases = {
        name: json.loads(path.read_text())
        for path in Path("evals/variants/janus-feedback").glob("*.json")
        if (name := path.stem).startswith("T1-") or name == "T9"
    }
    cases["T0"] = {"expected": {"outcome": "accepted"}}
    cases["AV-EICAR"] = {"expected": {"issue": "malware"}}
    cases["PDF-pages"] = {"expected": {"issue": "pdf_page_limit"}}
    results = {}
    artifact_root = Path(".cache/ingest")
    artifact_root.mkdir(parents=True, exist_ok=True)
    for name, case in sorted(cases.items()):
        archive = (
            Path("evals/fixtures/janus-feedback/janus-feedback-upload.zip")
            if name == "T0"
            else Path(".cache/fixtures/janus-feedback-variants") / name / "upload.zip"
        )
        if name not in {"AV-EICAR", "PDF-pages"} and not archive.is_file():
            raise RuntimeError("Build synthetic variants with make fixture-variants first")
        with tempfile.TemporaryDirectory(prefix="menumotion-ingest-check-") as temporary:
            root = Path(temporary)
            source, output = root / "input", root / "output"
            source.mkdir()
            output.mkdir()
            if name == "AV-EICAR":
                raw = io.BytesIO()
                with zipfile.ZipFile(raw, "w") as packed:
                    packed.writestr(
                        "eicar.txt",
                        b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR"
                        + b"-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*",
                    )
                (source / "payload").write_bytes(raw.getvalue())
            elif name == "PDF-pages":
                (source / "payload").write_bytes(long_pdf())
            else:
                shutil.copyfile(archive, source / "payload")
            (source / "request.json").write_text(
                json.dumps({"filename": "long.pdf" if name == "PDF-pages" else "upload.zip"})
            )
            report = run_ingest(source, output, lambda: None, threading.Event())
            (artifact_root / (name + ".json")).write_text(json.dumps(report, indent=2))
            if (output / "scan-status.json").exists():
                shutil.copyfile(output / "scan-status.json", artifact_root / (name + "-scan.json"))
            if name.startswith("T1-") or name in {"AV-EICAR", "PDF-pages"}:
                assert (
                    report["status"] == "rejected" and report["reason"] == case["expected"]["issue"]
                ), (name, report)
            else:
                assert report["status"] == "accepted", (name, report)
                if name == "T9":
                    model = next(item for item in report["files"] if item["path"] == "model.py")
                    assert model["stored_only"]
                    assert not list(root.rglob("MENUMOTION_MODEL_EXECUTED.txt"))
            report["isolation"] = json.loads((output / "isolation.json").read_text())
            results[name] = report
            print(name, report["status"], report.get("reason", "clean"), flush=True)
    path = artifact_root / "fixture-results.json"
    path.write_text(json.dumps({"status": "passed", "cases": results}, indent=2) + "\n")
    print("T0, T1 and T9 ingest checks passed; evidence:", path)


if __name__ == "__main__":
    main()
