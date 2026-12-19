"""Create the synthetic speech source asset for T10 using local Flite libraries.

Normal variant builds use the checked-in WAV, so they need no speech engine.
This is synthesized speech; no person was recorded or imitated.
"""

import ctypes
import hashlib
import json
import tempfile
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT.parent / "janus-feedback-voiceover"


def build():
    engine = ctypes.CDLL("libflite.so.1", mode=ctypes.RTLD_GLOBAL)
    voice = ctypes.CDLL("libflite_cmu_us_slt.so.1", mode=ctypes.RTLD_GLOBAL)
    engine.flite_init()
    voice.register_cmu_us_slt.argtypes = [ctypes.c_char_p]
    voice.register_cmu_us_slt.restype = ctypes.c_void_p
    speaker = voice.register_cmu_us_slt(None)
    engine.flite_text_to_speech.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_char_p]
    engine.flite_text_to_speech.restype = ctypes.c_float
    scenes = json.loads((ROOT / "editorial/storyboard.json").read_text())
    chunks = []
    with tempfile.TemporaryDirectory() as work:
        for scene in scenes:
            path = Path(work) / "speech.wav"
            engine.flite_text_to_speech(scene["narration"].encode(), speaker, str(path).encode())
            with wave.open(str(path)) as recording:
                assert recording.getsampwidth() == 2 and recording.getnchannels() == 1
                original = np.frombuffer(recording.readframes(recording.getnframes()), dtype="<i2")
            length = (scene["end_s"] - scene["start_s"]) * 8000
            # Retiming is explicit fixture preparation, not measured human timing.
            resampled = np.interp(
                np.linspace(0, len(original) - 1, length), np.arange(len(original)), original
            ).astype("<i2")
            chunks.append(resampled.tobytes())
    ASSET.mkdir(exist_ok=True)
    path = ASSET / "voiceover.wav"
    with wave.open(str(path), "wb") as recording:
        recording.setnchannels(1)
        recording.setsampwidth(2)
        recording.setframerate(8000)
        recording.writeframes(b"".join(chunks))
    metadata = dict(
        provenance="Locally synthesized using Flite cmu_us_slt; not a human recording or voice imitation. Resampled per scene to the editorial target durations.",
        sample_rate_hz=8000,
        duration_s=125,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        segments=[
            dict(start_s=s["start_s"], end_s=s["end_s"], text=s["narration"]) for s in scenes
        ],
    )
    (ASSET / "reference.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    build()
