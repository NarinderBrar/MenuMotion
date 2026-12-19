# Kokoro text-to-speech sandbox (Apache-2.0 model, MIT kokoro-onnx). No network at run time.
# Build: make tts-build (stages the script and the model files as the build context).
FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
RUN pip install --no-cache-dir kokoro-onnx==0.4.9 soundfile==0.13.1 \
    # phonemizer copies libespeak-ng into a temp dir and loads the copy; the sandbox
    # mounts /tmp noexec, so load the installed library instead (one instance per run).
    && python -c "import pathlib, phonemizer.backend.espeak.api as m; p = pathlib.Path(m.__file__); s = p.read_text(); old = 'ctypes.cdll.LoadLibrary(str(espeak_copy))'; assert s.count(old) == 1; p.write_text(s.replace(old, 'ctypes.cdll.LoadLibrary(str(library_path))'))" \
    && useradd --create-home --uid 10001 studio \
    && mkdir /models
COPY kokoro-v1.0.onnx voices-v1.0.bin /models/
COPY tts_sandbox.py /app/tts_sandbox.py
ENV HOME=/tmp
USER studio
WORKDIR /app
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "900", "python", "-I", "/app/tts_sandbox.py"]
