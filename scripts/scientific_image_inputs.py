"""Host-side compatibility shim for the trusted scientific TIFF input contract.

Production code lives in ``menumotion_agent.adapters.scientific_image_inputs``.
"""

from menumotion_agent.adapters.scientific_image_inputs import (
    MAX_BYTES,
    MAX_PIXELS,
    VERSION,
    DisplayWindow,
    NativeFrame,
    display_png,
    display_values,
    native_bytes,
    preview,
    read_frame,
    sha256,
)

__all__ = [
    "MAX_BYTES",
    "MAX_PIXELS",
    "VERSION",
    "DisplayWindow",
    "NativeFrame",
    "display_png",
    "display_values",
    "native_bytes",
    "preview",
    "read_frame",
    "sha256",
]
