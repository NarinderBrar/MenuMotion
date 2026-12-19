"""Deterministic RGB/RGBA PNG footer; stdlib only, fixed bitmap lettering."""

import struct
import zlib

from menumotion_specs.models import EvidenceLabel

LABELS: dict[EvidenceLabel, str] = {
    "recorded_data": "RECORDED DATA",
    "model_output": "MODEL OUTPUT",
    "illustration": "ILLUSTRATION",
    "ai_illustration": "AI ILLUSTRATION",
}
# Five columns, seven rows, one bit per pixel; only the fixed label alphabet.
GLYPHS = dict(
    zip(
        "ACDEILMNOPRSTU ",
        [
            "0E11111F111111",
            "0F10101010100F",
            "1E11111111111E",
            "1F10101E10101F",
            "0E04040404040E",
            "1010101010101F",
            "111B1515111111",
            "11191513111111",
            "0E11111111110E",
            "1E11111E101010",
            "1E11111E141211",
            "0F10100E01011E",
            "1F040404040404",
            "1111111111110E",
            "00000000000000",
        ],
        strict=True,
    )
)


def block(kind: bytes, data: bytes) -> bytes:
    return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))


def pixels(png: bytes) -> tuple[int, int, int, bytearray]:
    """Decode bounded, noninterlaced 8-bit RGB(A), including all five PNG filters."""
    if png[:8] != b"\x89PNG\r\n\x1a\n" or len(png) > 2 * 1024 * 1024:
        raise ValueError("Invalid PNG")
    offset, payload, header = 8, bytearray(), b""
    while offset < len(png):
        size = struct.unpack("!I", png[offset : offset + 4])[0]
        kind = png[offset + 4 : offset + 8]
        data = png[offset + 8 : offset + 8 + size]
        crc = png[offset + 8 + size : offset + 12 + size]
        if len(crc) != 4 or struct.unpack("!I", crc)[0] != zlib.crc32(kind + data):
            raise ValueError("Invalid PNG checksum")
        if kind == b"IHDR":
            header = data
        elif kind == b"IDAT":
            payload.extend(data)
        offset += 12 + size
    width, height, depth, colour, compression, filtering, interlace = struct.unpack(
        "!IIBBBBB", header
    )
    if not (1 <= width <= 1920 and 1 <= height <= 1080) or (
        depth,
        colour,
        compression,
        filtering,
        interlace,
    ) not in ((8, 2, 0, 0, 0), (8, 6, 0, 0, 0)):
        raise ValueError("Unsupported PNG")
    channels = 3 if colour == 2 else 4
    stride = width * channels
    expected = (stride + 1) * height
    decoder = zlib.decompressobj()
    raw = decoder.decompress(payload, expected + 1)
    if len(raw) != expected or not decoder.eof:
        raise ValueError("Invalid PNG payload")
    output = bytearray(stride * height)
    for y in range(height):
        mode = raw[y * (stride + 1)]
        if mode > 4:
            raise ValueError("Invalid PNG filter")
        row = raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)]
        for x, value in enumerate(row):
            index = y * stride + x
            left = output[index - channels] if x >= channels else 0
            up = output[index - stride] if y else 0
            corner = output[index - stride - channels] if y and x >= channels else 0
            p = left + up - corner
            distances = [abs(p - left), abs(p - up), abs(p - corner)]
            paeth = (left, up, corner)[distances.index(min(distances))]
            prediction = (0, left, up, (left + up) // 2, paeth)[mode]
            output[index] = (value + prediction) & 255
    return width, height, channels, output


def stamp(png: bytes, label: EvidenceLabel) -> bytes:
    text = LABELS[label]  # No caller-supplied caption text is accepted.
    width, height, channels, image = pixels(png)
    scale = 3 if width >= 320 else 1
    footer_height = 11 * scale
    if width < (len(text) * 6 + 4) * scale:
        raise ValueError("Still too narrow for evidence label")
    background = bytes((15, 23, 42, 255)[:channels])
    image.extend(background * width * footer_height)
    for letter, char in enumerate(text):
        rows = bytes.fromhex(GLYPHS[char])
        for y, bits in enumerate(rows):
            for x in range(5):
                if bits & (1 << (4 - x)):
                    for dy in range(scale):
                        for dx in range(scale):
                            index = (
                                (height + 2 * scale + y * scale + dy) * width
                                + (2 + letter * 6 + x) * scale
                                + dx
                            ) * channels
                            image[index : index + channels] = bytes((255,) * channels)
    stride = width * channels
    raw = b"".join(b"\0" + image[i : i + stride] for i in range(0, len(image), stride))
    return (
        b"\x89PNG\r\n\x1a\n"
        + block(
            b"IHDR",
            struct.pack(
                "!IIBBBBB", width, height + footer_height, 8, 2 if channels == 3 else 6, 0, 0, 0
            ),
        )
        + block(b"IDAT", zlib.compress(raw, 9))
        + block(b"IEND", b"")
    )
