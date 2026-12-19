"""Compare PNG stills or thumbnails with a baseline and print a numeric verdict.

    make compare-images BASE=path/or/dir CAND=path/or/dir [DIFF=dir]

Adopted from the RobotLens E2E orchestrator's `artifacts.compare_images`: same verdict
thresholds (fail: blank, resized or SSIM < 0.60; warn: SSIM < 0.90 or more than 15% of
pixels changed; else pass), computed with the standard library so no image packages are
needed. With directories, files are matched by name. A diff PNG marks changed pixels red
over a dimmed candidate. Looking at numbers first saves opening images.
"""

import argparse
import json
import struct
import sys
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path

from menumotion_api.preview_stamp import pixels

CHANGED_THRESHOLD = 16  # per-channel difference that counts as a changed pixel
BLOCK = 8


@dataclass
class Comparison:
    name: str
    verdict: str
    ssim: float
    changed_fraction: float
    mean_abs_diff: float
    blank: bool
    resized: bool
    diff: str | None = None

    def line(self) -> str:
        if self.resized:
            return f"FAIL  {self.name}: sizes differ"
        return (
            f"{self.verdict.upper():<5} {self.name}: ssim {self.ssim:.3f}, "
            f"changed {self.changed_fraction:.1%}, mean diff {self.mean_abs_diff:.1f}"
            + (", BLANK" if self.blank else "")
            + (f", diff {self.diff}" if self.diff else "")
        )


def luminance(data: bytearray, channels: int) -> list[float]:
    return [
        0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
        for i in range(0, len(data), channels)
    ]


def block_ssim(a: list[float], b: list[float], width: int, height: int) -> float:
    """Mean SSIM over non-overlapping 8x8 luminance blocks."""
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    scores = []
    for top in range(0, height - BLOCK + 1, BLOCK):
        for left in range(0, width - BLOCK + 1, BLOCK):
            xs = [a[(top + y) * width + left + x] for y in range(BLOCK) for x in range(BLOCK)]
            ys = [b[(top + y) * width + left + x] for y in range(BLOCK) for x in range(BLOCK)]
            n = len(xs)
            mx, my = sum(xs) / n, sum(ys) / n
            vx = sum((v - mx) ** 2 for v in xs) / n
            vy = sum((v - my) ** 2 for v in ys) / n
            cov = sum((p - mx) * (q - my) for p, q in zip(xs, ys, strict=True)) / n
            scores.append(
                ((2 * mx * my + c1) * (2 * cov + c2)) / ((mx * mx + my * my + c1) * (vx + vy + c2))
            )
    return sum(scores) / len(scores) if scores else 1.0


def encode_png(width: int, height: int, rgb: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))
        )

    rows = b"".join(b"\0" + rgb[y * width * 3 : (y + 1) * width * 3] for y in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 6))
        + chunk(b"IEND", b"")
    )


def compare(baseline: Path, candidate: Path, diff_dir: Path | None = None) -> Comparison:
    bw, bh, bc, bdata = pixels(baseline.read_bytes())
    cw, ch, cc, cdata = pixels(candidate.read_bytes())
    name = candidate.name
    if (bw, bh) != (cw, ch):
        return Comparison(name, "fail", 0.0, 1.0, 255.0, False, True)
    width, height = cw, ch
    count = width * height
    changed = 0
    total = 0
    overlay = bytearray(count * 3)
    for p in range(count):
        a = bdata[p * bc : p * bc + 3]
        b = cdata[p * cc : p * cc + 3]
        delta = max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))
        total += abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])
        if delta > CHANGED_THRESHOLD:
            changed += 1
            overlay[p * 3 : p * 3 + 3] = b"\xff\x00\x00"
        else:
            grey = (b[0] + b[1] + b[2]) // 6 + 128
            overlay[p * 3 : p * 3 + 3] = bytes((grey, grey, grey))
    lb, lc = luminance(bdata, bc), luminance(cdata, cc)
    mean_c = sum(lc) / count
    blank = (sum((v - mean_c) ** 2 for v in lc) / count) ** 0.5 < 2.0
    ssim = block_ssim(lb, lc, width, height)
    fraction = changed / count
    if blank or ssim < 0.60:
        verdict = "fail"
    elif ssim < 0.90 or fraction > 0.15:
        verdict = "warn"
    else:
        verdict = "pass"
    diff_path = None
    if diff_dir is not None and changed:
        diff_dir.mkdir(parents=True, exist_ok=True)
        target = diff_dir / f"{candidate.stem}.diff.png"
        target.write_bytes(encode_png(width, height, bytes(overlay)))
        diff_path = str(target)
    return Comparison(name, verdict, ssim, fraction, total / (count * 3), blank, False, diff_path)


def pairs(baseline: Path, candidate: Path) -> tuple[list[tuple[Path, Path]], list[str]]:
    if baseline.is_file() and candidate.is_file():
        return [(baseline, candidate)], []
    if baseline.is_dir() and candidate.is_dir():
        base = {p.name: p for p in baseline.glob("*.png")}
        cand = {p.name: p for p in candidate.glob("*.png")}
        missing = sorted(set(base) ^ set(cand))
        return [(base[n], cand[n]) for n in sorted(set(base) & set(cand))], missing
    raise SystemExit("BASE and CAND must both be PNG files or both be directories")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--diff", type=Path, default=None, help="directory for diff PNGs")
    parser.add_argument("--json", action="store_true", help="print JSON instead of lines")
    args = parser.parse_args()
    matched, unmatched = pairs(args.baseline, args.candidate)
    results = []
    for base, cand in matched:
        try:
            results.append(compare(base, cand, args.diff))
        except ValueError as error:
            results.append(Comparison(cand.name, "fail", 0.0, 1.0, 255.0, False, False, str(error)))
    if args.json:
        print(json.dumps({"results": [asdict(r) for r in results], "unmatched": unmatched}))
    else:
        for result in results:
            print(result.line())
        for name in unmatched:
            print(f"MISS  {name}: only in one directory")
        counts = {v: sum(r.verdict == v for r in results) for v in ("pass", "warn", "fail")}
        print(
            f"{counts['pass']} pass, {counts['warn']} warn, {counts['fail']} fail, "
            f"{len(unmatched)} unmatched"
        )
    return 1 if any(r.verdict == "fail" for r in results) or unmatched else 0


if __name__ == "__main__":
    sys.exit(main())
