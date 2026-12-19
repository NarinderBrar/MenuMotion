"""Browser seeking receives actual byte ranges, preserving private response policy."""

import pytest
from menumotion_api.audio_response import audio_response, media_response


@pytest.mark.parametrize("media_type", ["audio/wav", "video/mp4"])
@pytest.mark.parametrize(
    "header,status,body,content_range",
    [
        (None, 200, b"0123456789", None),
        ("bytes=3-6", 206, b"3456", "bytes 3-6/10"),
        ("bytes=3-", 206, b"3456789", "bytes 3-9/10"),
        ("bytes=-3", 206, b"789", "bytes 7-9/10"),
        ("bytes=-30", 206, b"0123456789", "bytes 0-9/10"),
        ("bytes=7-30", 206, b"789", "bytes 7-9/10"),
        ("bytes=10-", 416, b"", "bytes */10"),
        ("bytes=8-3", 416, b"", "bytes */10"),
        ("bytes=-0", 416, b"", "bytes */10"),
        ("bytes=0-1,4-5", 200, b"0123456789", None),
        ("invalid", 200, b"0123456789", None),
    ],
)
def test_audio_ranges(
    header: str | None, status: int, body: bytes, content_range: str | None, media_type: str
) -> None:
    response = (
        audio_response(b"0123456789", header)
        if media_type == "audio/wav"
        else media_response(b"0123456789", header, media_type=media_type)
    )
    assert response.status_code == status and response.body == body
    assert response.headers.get("content-range") == content_range
    assert response.headers["content-length"] == str(len(body))
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["cache-control"] == "private, no-store"
    if status != 416:
        assert response.headers["content-type"] == media_type
