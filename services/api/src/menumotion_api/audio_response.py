"""Private media responses with single byte ranges for browser seeking."""

import re

from fastapi.responses import Response


def audio_response(raw: bytes, range_header: str | None = None) -> Response:
    return media_response(raw, range_header, media_type="audio/wav")


def media_response(raw: bytes, range_header: str | None, *, media_type: str) -> Response:
    headers = {"Cache-Control": "private, no-store", "Accept-Ranges": "bytes"}
    size = len(raw)
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", range_header or "")
    # Ignore unsupported/malformed ranges, including multipart requests.
    if match is None or not any(match.groups()):
        return Response(raw, media_type=media_type, headers=headers)
    first, last = match.groups()
    start = int(first) if first else max(0, size - int(last))
    end = min(size - 1, int(last)) if first and last else size - 1
    if start >= size or end < start or (not first and int(last) == 0):
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return Response(raw[start : end + 1], status_code=206, media_type=media_type, headers=headers)
